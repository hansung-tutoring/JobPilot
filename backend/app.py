import asyncio
import base64
import binascii
import hashlib
import json
import logging
import os
import re
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import psycopg
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from analysis import AnalysisFailure, analyze, llm_request
from gemini import configuration_error, configured_model
import alio
import korean_sync
from korean_catalog import BOARD, saramin_detail, saramin_page
from catalog import (ADAPTERS, FIELDS as CATALOG_FIELDS, OPEN_NOTICE, SOURCE_CHECKS, VISIBLE,
                     alio_settings, configured_int, mark_interrupted_runs, material_state, material_status, run_alio_sync)
from document_input import DocumentError, extract_document
from domain import CATEGORIES, SAMPLE_BODY, SAMPLE_PROFILE, CatalogStart, FetchRequest, KoreanSyncStart, Posting, Profile, SourceUpdate, Start, URLStart
from posting_fetch import FetchError, fetch_posting, official_file, platform, public_url
from posting_sources import assemble, compatibility, extract_rows, reviewed_ocr_text, url_source
from sections import describe, entries, index_sections


LOCAL_USER = UUID("2b526d1d-845d-4db3-86e4-e30abd71f646")


def db():
    return psycopg.connect(row_factory=dict_row, connect_timeout=4)


def migrate():
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(714851)")
        conn.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)")
        for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            if not conn.execute("SELECT 1 FROM migrations WHERE name=%s", (path.name,)).fetchone():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO migrations VALUES (%s)", (path.name,))
        if os.getenv("APP_ENV") == "local":
            conn.execute("INSERT INTO users VALUES (%s,'로컬 사용자') ON CONFLICT DO NOTHING", (LOCAL_USER,))


def owner():
    if os.getenv("APP_ENV") != "local":
        raise HTTPException(403, "로컬 개발 환경에서만 사용할 수 있습니다.")
    return LOCAL_USER


def claim():
    with db() as conn:
        conn.execute("""UPDATE analyses SET status='failed', lease=NULL, error='처리가 중단되었습니다. 다시 시도하세요.'
                        WHERE status='running' AND claimed_at < now() - interval '90 seconds'""")
        return conn.execute("""UPDATE analyses SET status='running', lease=%s, claimed_at=now()
            WHERE id=(SELECT id FROM analyses WHERE status='queued' ORDER BY created_at
                      FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *,
                      (SELECT p.original_body FROM postings p WHERE p.id=analyses.posting_id) AS original_body,
                      (SELECT p.method FROM postings p WHERE p.id=analyses.posting_id) AS method""", (uuid4(),)).fetchone()


def finish(row, result, error):
    with db() as conn:
        conn.execute("""UPDATE analyses SET status=%s,result=%s,error=%s,lease=NULL
                        WHERE id=%s AND lease=%s AND status='running'""",
                     ("failed" if error else "done", Jsonb(result) if result else None, error, row["id"], row["lease"]))


async def worker():
    while True:
        try:
            row = await asyncio.to_thread(claim)
            if row:
                result, error = None, None
                try:
                    if row["mode"] == "llm" and (problem := configuration_error(row["model"])):
                        raise AnalysisFailure(problem)
                    result = await asyncio.wait_for(analyze(row), timeout=45)
                except AnalysisFailure as exc:
                    error = str(exc)
                    logging.getLogger("uvicorn.error").warning("analysis_id=%s attempt=%s %s", row["id"], row["attempts"], error)
                except TimeoutError:
                    error = "분석 시간이 초과되었습니다. 잠시 후 다시 시도하세요."
                except Exception:
                    error = "분석을 완료하지 못했습니다. 다시 시도하세요."
                await asyncio.to_thread(finish, row, result, error)
                continue
        except psycopg.Error:
            pass  # Reconnect on next poll; a lost claim expires independently.
        await asyncio.sleep(0.7)


async def alio_scheduler(interval):
    while True:
        try:
            with db() as conn:
                last = conn.execute("SELECT max(started_at) AS last FROM alio_sync_runs").fetchone()["last"]
            if not last or (datetime.now(last.tzinfo) - last).total_seconds() >= interval * 60:
                await run_alio_sync(db, trigger="scheduled", **alio_settings())
        except psycopg.Error:
            pass
        await asyncio.sleep(30)


@asynccontextmanager
async def lifespan(_):
    migrate()
    tasks = []
    if os.getenv("APP_ENV") == "local":
        with db() as conn:
            if conn.execute("SELECT pg_try_advisory_xact_lock(714852) AS acquired").fetchone()["acquired"]:
                mark_interrupted_runs(conn)
        tasks.append(asyncio.create_task(worker()))
        tasks.extend(asyncio.create_task(korean_sync.worker(db, name)) for name in korean_sync.PLATFORMS.values())
        interval = configured_int("ALIO_SYNC_INTERVAL_MINUTES", 0, 0, 1440)
        if interval:
            tasks.append(asyncio.create_task(alio_scheduler(max(interval, 5))))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task


api = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@api.exception_handler(RequestValidationError)
async def invalid(_, exc):
    return JSONResponse({"detail": "입력 항목과 글자 수를 확인하세요. 빈 항목은 삭제하거나 내용을 입력하세요."}, 422)


@api.get("/health")
def health():
    with db() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@api.get("/workspace")
def workspace(user=Depends(owner)):
    with db() as conn:
        profile = conn.execute("SELECT items FROM profiles WHERE owner=%s", (user,)).fetchone()
        posting = conn.execute("SELECT id,body,method,source_url,original_body FROM postings WHERE owner=%s ORDER BY created_at DESC LIMIT 1", (user,)).fetchone()
        history = conn.execute("""SELECT a.id, split_part(a.body,E'\n',1) AS title,
                                   a.status,a.mode,a.created_at,coalesce(c.platform,p.platform) AS platform,p.method,a.parent_id,
                                   a.result #>> '{document,partial}' AS partial,
                                   (SELECT s #>> '{rows,0,quote}'
                                    FROM jsonb_array_elements(a.result #> '{document,sections}') AS s
                                    WHERE s->>'name'='회사') AS company
                                   FROM analyses a JOIN postings p ON (p.owner=a.owner AND p.id=a.posting_id)
                                   LEFT JOIN catalog_postings c ON c.id=a.catalog_id
                                   WHERE a.owner=%s AND NOT EXISTS (
                                       SELECT 1 FROM analyses child
                                       WHERE child.parent_id=a.id AND child.owner=a.owner AND child.status='done'
                                   )
                                   ORDER BY a.created_at DESC LIMIT 50""", (user,)).fetchall()
    problem = configuration_error()
    return {"items": profile["items"] if profile else [], "posting": posting, "history": history,
            "categories": CATEGORIES, "llm_enabled": not problem, "llm_notice": problem,
            "example": {"items": SAMPLE_PROFILE, "body": SAMPLE_BODY}}


@api.put("/profile")
def save_profile(data: Profile, user=Depends(owner)):
    items = data.model_dump(mode="json")["items"]
    with db() as conn:
        conn.execute("""INSERT INTO profiles (owner,items,saved_at) VALUES (%s,%s,now()) ON CONFLICT(owner)
                        DO UPDATE SET items=excluded.items,saved_at=excluded.saved_at
                        WHERE profiles.items IS DISTINCT FROM excluded.items OR profiles.saved_at IS NULL""", (user, Jsonb(items)))
    return {"items": items}


@api.get("/profile/preset")
def local_profile_preset(user=Depends(owner)):
    path = Path("/run/jobpilot-local/profile.json")
    try:
        with path.open("rb") as source:
            content = source.read(96001)
        if len(content) > 96000:
            raise ValueError("local profile size")
        profile = Profile.model_validate_json(content)
    except FileNotFoundError:
        raise HTTPException(404, "로컬 기본 프로필 파일이 없습니다.")
    except (OSError, ValueError):
        raise HTTPException(422, "로컬 기본 프로필 파일 형식을 확인하세요.") from None
    return profile.model_dump(mode="json")


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@api.post("/postings/preview")
async def preview(data: FetchRequest, user=Depends(owner)):
    try:
        return await fetch_posting(data.url, approved_only=True)
    except FetchError as exc:
        raise HTTPException(422, str(exc)) from exc


@api.post("/postings")
def save_posting(data: Posting, user=Depends(owner)):
    with db() as conn:
        return store_posting(conn, user, data)


def store_posting(conn, user, data):
    key = digest(data.body if data.method == "paste" else [data.body, data.method, data.source_url, data.original_body])
    label = platform(public_url(data.source_url)) if data.source_url else "기타"
    return conn.execute("""INSERT INTO postings(id,owner,body,digest,method,source_url,original_body,platform)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT(owner,digest) DO UPDATE SET created_at=now() RETURNING id,body,method,source_url""",
                    (uuid4(), user, data.body, key, data.method, data.source_url, data.original_body, label)).fetchone()


@api.post("/postings/sections")
def preview_sections(data: Posting, user=Depends(owner)):
    return describe(data.body, data.original_body, data.method)


def lock_owner(conn, user):
    conn.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (user,))


def count_attempt(conn, user):
    count = conn.execute("""SELECT count(*) AS n FROM attempts WHERE owner=%s
                            AND at > now()-interval '1 hour'""", (user,)).fetchone()["n"]
    if count >= 10:
        raise HTTPException(429, "시간당 분석 횟수(10회)에 도달했습니다. 한 시간 뒤 다시 시도하세요.")
    conn.execute("INSERT INTO attempts(owner) VALUES(%s)", (user,))


@api.post("/analyses")
def start(data: Start, user=Depends(owner)):
    with db() as conn:
        lock_owner(conn, user)
        posting = conn.execute("SELECT body,method,source_url FROM postings WHERE owner=%s AND id=%s", (user, data.posting_id)).fetchone()
        if not posting:
            raise HTTPException(404, "공고를 먼저 입력하고 저장하세요.")
        source = url_source(posting["body"], posting["source_url"], "직접 입력")
        if len(extract_rows(source)[1]) > 1:
            return persist_sources(conn, user, [source], posting["source_url"], data.mode, None, None, [], "직접 입력")
        return queue_analysis(conn, user, data.posting_id, posting, data.mode)


def queue_analysis(conn, user, posting_id, posting, mode, *, snapshot=None, parent=None, catalog_id=None):
    profile = conn.execute("SELECT items,saved_at FROM profiles WHERE owner=%s", (user,)).fetchone() if parent is None else None
    items = parent["profile"] if parent else profile["items"] if profile else []
    saved_at = parent.get("profile_saved_at") if parent else profile["saved_at"] if profile else None
    if mode == "llm" and not items:
        raise HTTPException(422, "실제 AI 비교를 시작하려면 프로필을 저장하세요.")
    if mode == "llm" and (problem := configuration_error()):
        raise HTTPException(409, problem)
    day = parent["as_of"] if parent else datetime.now(ZoneInfo("Asia/Seoul")).date()
    model = configured_model() if mode == "llm" else "example-v6"
    identity = ["report-v8-gemini" if mode == "llm" else "report-v6", str(posting_id), items, posting["body"], mode, model, str(day)]
    if snapshot is not None:
        identity.extend([snapshot, str(parent["id"]) if parent else None])
    catalog_id = parent["catalog_id"] if parent else catalog_id
    if catalog_id:
        identity.append(str(catalog_id))
    key = digest(identity)
    existing = conn.execute("SELECT id FROM analyses WHERE owner=%s AND fingerprint=%s", (user, key)).fetchone()
    if existing:
        return existing
    if mode == "llm":
        try:
            llm_request(dict(body=posting["body"], profile=items, as_of=day, model=model, source_snapshot=snapshot))
        except AnalysisFailure as exc:
            raise HTTPException(422, str(exc)) from exc
    count_attempt(conn, user)
    return conn.execute("""INSERT INTO analyses(id,owner,posting_id,body,profile,as_of,mode,model,fingerprint,status,
                                                source_snapshot,parent_id,catalog_id,profile_saved_at)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'queued',%s,%s,%s,%s) RETURNING id""",
        (uuid4(), user, posting_id, posting["body"], Jsonb(items), day, mode, model, key,
         Jsonb(snapshot) if snapshot else None, parent["id"] if parent else None, catalog_id, saved_at)).fetchone()


async def resolve_url(value):
    try:
        url = public_url(value)
    except FetchError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        fetched = await fetch_posting(str(url), approved_only=True)
    except FetchError as exc:
        return {"id": None, "source_url": str(url), "platform": platform(url),
                "reason": str(exc), "reason_code": "fetch_failed", "collection_state": exc.code}
    if fetched.get("manual"):
        return {k: fetched[k] for k in ("source_url", "platform", "reason", "reason_code", "collection_state")} | {"id": None}
    return fetched


doc_slots = asyncio.Semaphore(2)


async def read_official(candidate):
    if candidate["name"].lower().endswith((".hwp", ".hwpx")):
        return None, {"name": candidate["name"], "status": "미확보", "reason": "HWP·HWPX 첨부 형식을 지원하지 않습니다."}
    try:
        raw = await official_file(candidate["url"])
        async with doc_slots:
            document = await asyncio.to_thread(extract_document, candidate["name"], raw,
                                               kind=candidate["kind"], url=candidate["url"], seconds=30)
        if is_official_correction(document):
            document["official_correction"] = True
        return document, None
    except (DocumentError, ValueError, TimeoutError, OSError) as exc:
        return None, {"name": candidate["name"], "status": "미확보",
                      "reason": str(exc) if isinstance(exc, (DocumentError, FetchError)) else "공식 첨부를 읽지 못했습니다."}
    except Exception:
        return None, {"name": candidate["name"], "status": "미확보", "reason": "공식 첨부를 읽지 못했습니다."}


def is_official_correction(document):
    first = document["pages"][0]["text"][:500].replace(" ", "")
    return ("정정공고" in document["name"].replace(" ", "") and "정정공고" in first
            and "마감" in first and document["pages"][0]["method"] == "text")


async def url_sources(fetched):
    if not fetched.get("body"):
        return [], [], "미확보"
    source = url_source(fetched["body"], fetched["source_url"])
    status = {"body_ready": "본문 확보", "body_partial": "본문 부분 확보", "metadata_only": "메타데이터 조회"}[
        material_state(fetched["body"], fetched.get("source_coverage"))]
    sources, issues = [source, *fetched.get("captured_documents", [])], []
    for doc, issue in await asyncio.gather(*(read_official(c) for c in fetched.get("attachments", []))):
        if doc:
            sources.append(doc)
        else:
            issues.append(issue)
    return sources, issues, status


def persist_sources(conn, user, sources, url, mode, parent, role, issues, url_status, catalog_id=None, material_at=None,
                    capture_text=None):
    try:
        body, report = assemble(sources, role)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if len(sources) == 1 and sources[0]["format"] == "html" and not report["roles"] and not report["role_unresolved"]:
        body = sources[0]["pages"][0]["text"]
        report["origins"] = {}
    by_section = index_sections(body)
    report["coverage"] = {label: bool(entries(by_section, section)) for label, section in (
        ("qualifications", "필수조건"), ("duties", "주요업무"))}
    if catalog_id and not any(entries(by_section, section) for section in ("주요업무", "필수조건", "우대사항")):
        raise HTTPException(422, "분석할 공고 내용이 없습니다. 공고 상세에서 주요업무 또는 조건 자료를 보완하세요.")
    report["coverage"]["incomplete"] = bool(issues or report["omitted_sections"] or report["role_unresolved"] or report["role_required"]
        or any(s.get("limit_reason") or any(not p["complete"] for p in s["pages"]) for s in sources))
    snapshot = {"sources": sources, "issues": issues, "url_status": url_status, **report}
    if parent and parent["catalog_id"]:
        stamp = (parent["source_snapshot"] or {}).get("catalog_material_at", parent["created_at"].isoformat())
        snapshot["catalog_material_at"] = stamp
        capture_text = (parent["source_snapshot"] or {}).get("capture_text")
    elif material_at is not None:
        snapshot["catalog_material_at"] = material_at.isoformat()
    if capture_text:
        snapshot["capture_text"] = capture_text
    if len(body) > 20000:
        raise HTTPException(422, "합친 본문이 20,000자를 넘어 기존 결과를 변경하지 않았습니다.")
    original = next((s["pages"][0]["text"] for s in sources if s["kind"] == "URL 본문"), "")
    kind = "url" if original and len(sources) == 1 else "url_edited" if url else "paste"
    posting = Posting(body=body, method=kind, source_url=url, original_body=original if url else None)
    saved = store_posting(conn, user, posting)
    return queue_analysis(conn, user, saved["id"], saved, mode, snapshot=snapshot, parent=parent, catalog_id=catalog_id)


def persist(user, *args):
    with db() as conn:
        lock_owner(conn, user)
        return persist_sources(conn, user, *args)


@api.get("/catalog")
def catalog_list(platform: str | None = None, page: int = 1, q: str = "", location: str = "",
                 employment: str = "", ongoing: bool = True, user=Depends(owner)):
    if ((platform is not None and platform not in ADAPTERS) or not 1 <= page <= 10000
            or any(len(value) > 100 for value in (q, location, employment))):
        raise HTTPException(422, "공고 출처와 페이지 번호를 확인하세요.")
    available = VISIBLE if ongoing else "active AND domestic"
    filters = f"""{available} AND (%s='' OR strpos(lower(concat_ws(' ',title,company,occupation)),lower(%s))>0)
        AND (%s='' OR location=%s) AND (%s='' OR split_part(employment,' 외',1)=%s)"""
    params = (q.strip(), q.strip(), location, location, employment, employment)
    with db() as conn:
        counts = {r["platform"]: r["n"] for r in conn.execute(
            f"SELECT platform,count(*) AS n FROM catalog_postings WHERE {filters} GROUP BY platform", params).fetchall()}
        rows = conn.execute(f"""SELECT {CATALOG_FIELDS},body,source_coverage FROM catalog_postings
            WHERE {filters} AND (%s::text IS NULL OR platform=%s)
            ORDER BY synced_at DESC, title, id LIMIT 24 OFFSET %s""",
                            (*params, platform, platform, (page - 1) * 24)).fetchall()
        options = conn.execute(f"""SELECT array_agg(DISTINCT location ORDER BY location)
            FILTER (WHERE location IS NOT NULL) AS locations,
            array_agg(DISTINCT split_part(employment,' 외',1) ORDER BY split_part(employment,' 외',1))
            FILTER (WHERE coalesce(employment,'')<>'') AS employment
            FROM catalog_postings WHERE {available} AND (%s::text IS NULL OR platform=%s)""",
                               (platform, platform)).fetchone()
        sync = conn.execute("""SELECT started_at,finished_at,status,pages,saved,succeeded,failed,trigger,errors
            FROM alio_sync_runs ORDER BY started_at DESC LIMIT 1""").fetchone()
        stats = conn.execute("""SELECT a.mode, count(DISTINCT a.catalog_id) AS count FROM analyses a
            JOIN catalog_postings c ON c.id=a.catalog_id
            WHERE a.owner=%s AND a.status='done' AND a.result IS NOT NULL
            AND (%s::text IS NULL OR c.platform=%s) GROUP BY a.mode""", (user, platform, platform)).fetchall()
    for row in rows:
        body = row.pop("body")
        row["materials"] = material_status(body, row["source_coverage"])
        row["material_state"] = material_state(body, row["source_coverage"])
    return {"items": rows, "filters": options, "alio_sync": sync,
            "analysis_counts": {"example": 0, "llm": 0} | {r["mode"]: r["count"] for r in stats},
            "platforms": [{"name": name, "count": counts.get(name, 0), "restriction": restriction,
                           "check": SOURCE_CHECKS.get(name),
                           "integration_state": "policy_hold" if restriction else "connected"}
                          for name, restriction in ADAPTERS.items()],
            "total": counts.get(platform, 0) if platform else sum(counts.values())}


@api.post("/catalog/sync-alio", status_code=202)
def sync_alio_now(tasks: BackgroundTasks, user=Depends(owner)):
    tasks.add_task(run_alio_sync, db, **alio_settings())
    return {"accepted": True}


@api.get("/catalog/sync/{source}")
def korean_sync_status(source: str, user=Depends(owner)):
    platform_name = korean_sync.PLATFORMS.get(source)
    if not platform_name:
        raise HTTPException(404, "지원하지 않는 수집 플랫폼입니다.")
    return {"run": korean_sync.latest(db, platform_name)}


@api.post("/catalog/sync/{source}", status_code=202)
def start_korean_sync(source: str, data: KoreanSyncStart, user=Depends(owner)):
    platform_name = korean_sync.PLATFORMS.get(source)
    if not platform_name:
        raise HTTPException(404, "지원하지 않는 수집 플랫폼입니다.")
    if source == "jobkorea" and not os.getenv("JOBKOREA_WORKER"):
        raise HTTPException(503, "잡코리아 브라우저 작업자를 시작하세요.")
    run = korean_sync.start(db, platform_name, data.keyword, data.limit)
    if not run:
        raise HTTPException(409, "이 플랫폼은 이미 수집 중입니다.")
    return {"run": run}


def catalog_row(identifier):
    with db() as conn:
        row = conn.execute(f"""SELECT {CATALOG_FIELDS},body,attachments,source_coverage,capture_text,captured_documents,
                           coalesce(material_changed_at,synced_at) AS material_at,
                           ({OPEN_NOTICE}) AS accepting,({VISIBLE}) AS visible FROM catalog_postings WHERE id=%s""",
                           (identifier,)).fetchone()
    if not row:
        raise HTTPException(404, "저장된 공고를 찾을 수 없습니다.")
    return row


@api.get("/catalog/{identifier}")
def catalog_detail(identifier: UUID, user=Depends(owner)):
    row = catalog_row(identifier)
    sections = index_sections(row["body"])
    with db() as conn:
        draft = conn.execute("SELECT draft FROM catalog_supplements WHERE owner=%s AND catalog_id=%s",
                             (user, identifier)).fetchone()
        latest = conn.execute("""SELECT id, mode, source_snapshot->'coverage' AS coverage,
                              coalesce((source_snapshot->>'catalog_material_at')::timestamptz,created_at) AS material_at
                              FROM analyses WHERE owner=%s AND catalog_id=%s AND status='done'
                              ORDER BY created_at DESC LIMIT 1""", (user, identifier)).fetchone()
    return row | {"materials": material_status(row["body"], row["source_coverage"]),
                  "material_state": material_state(row["body"], row["source_coverage"]),
                  "can_analyze_body": any(entries(sections, s) for s in ("주요업무", "필수조건", "우대사항")),
                  "supplement": draft["draft"]["preview"] if draft else None,
                  "document": describe(row["body"], method="url"),
                  "latest_analysis": latest["id"] if latest else None, "latest_materials": latest,
                  "reanalysis_needed": bool(latest and row["platform"] in korean_sync.PLATFORMS.values()
                                            and row["material_at"] > latest["material_at"])}


@api.post("/catalog/{identifier}/analyze")
async def analyze_catalog(identifier: UUID, data: CatalogStart, user=Depends(owner)):
    row = await asyncio.to_thread(catalog_row, identifier)
    fetched = {field: row[field] for field in (
        "body", "source_url", "attachments", "source_coverage", "capture_text", "captured_documents")}
    issues = []
    if row["collection_issue"]:
        issues.append({"name": "공시 상세" if row["platform"] == "잡알리오" else "플랫폼 상세",
                       "status": "부분 확보" if (row["source_coverage"] or {}).get("raw_text") else "미확보",
                       **row["collection_issue"]})
    for image in (row["source_coverage"] or {}).get("images", []):
        if image.get("status") != "판독":
            issues.append({"name": "공고 이미지 " + str(image.get("number", "")), "status": image["status"],
                           "reason": korean_sync.IMAGE_REASONS.get(image.get("code"), "일부 줄을 안정적으로 판독하지 못했습니다.")})
    if row["visible"] and material_status(row["body"]) == "기본정보" and row["platform"] == "Lever":
        refreshed = await resolve_url(row["source_url"])
        if refreshed.get("body") and refreshed["source_url"] == row["source_url"]:
            fetched["body"] = row["body"] + "\n## 기타\n" + refreshed["body"].partition("\n")[2]
            if len(fetched["body"]) > 20000:
                fetched["body"] = row["body"]
        else:
            issues.append({"name": "URL 본문", "status": "미확보",
                           "reason": refreshed.get("reason", "같은 공고인지 확인할 수 없어 저장된 자료만 사용합니다.")})
    return await persist_fetched(user, fetched, data.mode, catalog_id=identifier, extra_issues=issues, role=data.role,
                                 material_at=row["material_at"] if row["platform"] in korean_sync.PLATFORMS.values() else None)


@api.post("/analyses/from-url")
async def analyze_url(data: URLStart, user=Depends(owner)):
    try:
        url = public_url(data.url)
    except FetchError as exc:
        raise HTTPException(422, str(exc)) from exc
    label, board, key, canonical = direct_identity(url)
    async with direct_url_slot:
        with db() as conn:
            prior = conn.execute("SELECT id, body, attachments, source_coverage FROM catalog_postings "
                                 "WHERE platform=%s AND board=%s AND external_id=%s", (label, board, key)).fetchone()
        if prior and (material_state(prior["body"], prior["source_coverage"]) == "body_ready" or prior["attachments"]):
            identifier = prior["id"]
        else:
            identifier = await capture_direct(label, board, key, canonical, user)
    row = await asyncio.to_thread(catalog_row, identifier)
    groups = index_sections(row["body"])
    if not row["attachments"] and not any(entries(groups, s) for s in ("주요업무", "필수조건", "우대사항")):
        return {"id": None, "catalog_id": identifier}
    result = await analyze_catalog(identifier, CatalogStart(mode=data.mode), user)
    return result | {"catalog_id": identifier}


direct_url_slot = asyncio.Semaphore(1)


def direct_identity(url):
    label = platform(url)
    if url.host in {"www.saramin.co.kr", "saramin.co.kr"} and url.path in {"/zf_user/jobs/view", "/zf_user/jobs/relay/view"}:
        ids = url.params.get_list("rec_idx")
        if len(ids) == 1 and re.fullmatch(r"[1-9][0-9]{0,11}", ids[0]):
            return label, BOARD, ids[0], f"https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={ids[0]}"
    if url.host in {"www.jobkorea.co.kr", "jobkorea.co.kr"}:
        match = re.fullmatch(r"/Recruit/GI_Read/([1-9][0-9]{0,11})/?", url.path, re.I)
        if match:
            return label, BOARD, match[1], f"https://www.jobkorea.co.kr/Recruit/GI_Read/{match[1]}"
    if key := alio.notice_id(url) or alio.BOHUN_NOTICES.get(alio.bohun_id(url)):
        return "잡알리오", "official", key, alio.canonical(key)
    return label, "direct-url", digest(str(url)), str(url)


async def capture_direct(label, board, key, canonical, user):
    issue, body, attachments = None, "", []
    try:
        if board == BOARD:
            async with asyncio.timeout(75):
                if label == "사람인":
                    raw, charset = await saramin_page(public_url(canonical))
                    data = await asyncio.to_thread(saramin_detail, raw, charset, allow_partial=True)
                else:
                    data = None
                    async for event in korean_sync.jobkorea_events(1, "", detail_id=key):
                        if event["type"] == "issue":
                            raise FetchError(event["reason"], event["code"])
                        if event["type"] == "result" and event["id"] == key:
                            data = event["data"]
                    if data is None:
                        raise FetchError("같은 공고의 상세 본문을 받지 못했습니다.", "body_not_found")
                data, _ = await korean_sync.prepare_capture(label, data)
            with db() as conn:
                korean_sync.stage(conn, label, key, data)
        else:
            fetched = await resolve_url(canonical)
            body, attachments = fetched.get("body", ""), fetched.get("attachments", [])
            if not body:
                issue = {"code": fetched["collection_state"], "reason": fetched["reason"]}
    except (FetchError, TimeoutError) as exc:
        issue = ({"code": exc.code, "reason": str(exc)} if isinstance(exc, FetchError) else
                 {"code": "timeout", "reason": "공고 자료 확인 시간이 초과되었습니다."})
    groups = index_sections(body)
    def first(name, default=None):
        return next((r["quote"] for r in entries(groups, name)), default)

    with db() as conn:
        conn.execute("""INSERT INTO catalog_postings
            (id,platform,board,external_id,title,company,source_url,body,attachments,collection_issue,domestic,deadline)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (platform,board,external_id) DO UPDATE SET
              title=excluded.title,company=excluded.company,body=excluded.body,attachments=excluded.attachments,
              deadline=excluded.deadline,domestic=excluded.domestic,collection_issue=NULL,material_changed_at=now()
            WHERE catalog_postings.body='' AND excluded.body<>''""",
            (uuid4(), label, board, key, first("직무명", "URL 공고"), first("회사", "기관 미확보"), canonical, body,
             Jsonb(attachments), Jsonb(issue) if issue else None, board == "official" and bool(body), first("마감")))
        if issue and board == "direct-url":
            conn.execute("""UPDATE catalog_postings SET collection_issue=%s
                WHERE platform=%s AND board=%s AND external_id=%s AND body=''
                  AND collection_issue IS DISTINCT FROM %s""", (Jsonb(issue), label, board, key, Jsonb(issue)))
        return conn.execute("SELECT id FROM catalog_postings WHERE platform=%s AND board=%s AND external_id=%s",
                            (label, board, key)).fetchone()["id"]


async def persist_fetched(user, fetched, mode, *, catalog_id=None, extra_issues=(), role=None, material_at=None):
    sources, issues, status = await url_sources(fetched)
    issues = [*extra_issues, *issues]
    if catalog_id:
        try:
            assembled, report = assemble(sources, role)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if role and role not in report["roles"]:
            raise HTTPException(422, "이 공고에서 확인된 모집분야를 선택하세요.")
        if report["role_required"]:
            return {"id": None, "roles": report["roles"], "role_unresolved": report["role_unresolved"]}
        scoped = index_sections(assembled)
        if report["role_unresolved"] or not any(entries(scoped, s) for s in ("주요업무", "필수조건", "우대사항")):
            return {"id": None, "issues": issues, "role_unresolved": report["role_unresolved"]}
    return await asyncio.to_thread(persist, user, sources, fetched["source_url"], mode, None, role,
                                   issues, status, catalog_id, material_at, fetched.get("capture_text"))


def source_parent(user, identifier):
    with db() as conn:
        return conn.execute("""SELECT a.*,p.source_url,p.method,p.original_body FROM analyses a
                              JOIN postings p ON a.posting_id=p.id AND a.owner=p.owner
                              WHERE a.id=%s AND a.owner=%s AND a.status='done'""", (identifier, user)).fetchone()


@api.post("/analyses/documents")
async def revise(data: SourceUpdate, user=Depends(owner)):
    parent = None
    catalog_material = None
    reviewed_image = None
    if (data.preview_only or data.use_saved_draft or data.material_url) and not data.catalog_id:
        raise HTTPException(422, "저장 공고의 보완 화면에서 자료를 추가하세요.")
    if data.catalog_id and (data.parent_id or data.url):
        raise HTTPException(422, "보완할 저장 공고 하나를 선택하세요.")
    if data.ocr_source_id and (not data.catalog_id or not data.text):
        raise HTTPException(422, "OCR 이미지와 원본을 대조한 텍스트가 필요합니다.")
    if data.use_saved_draft:
        if data.documents or data.text or data.preview_only:
            raise HTTPException(422, "변경한 자료는 먼저 저장하고 추출 결과를 확인하세요.")
        with db() as conn:
            saved = conn.execute("SELECT draft FROM catalog_supplements WHERE owner=%s AND catalog_id=%s",
                                 (user, data.catalog_id)).fetchone()
        if not saved:
            raise HTTPException(422, "먼저 자료를 저장하고 추출 결과를 확인하세요.")
        draft = saved["draft"]
        current = await asyncio.to_thread(catalog_row, data.catalog_id)
        if draft["material_at"] != current["material_at"].isoformat():
            raise HTTPException(409, "공고 자료가 바뀌었습니다. 보완 자료를 다시 저장해 확인하세요.")
        role = data.role or draft["preview"]["role"]
        if role and role not in draft["preview"]["roles"]:
            raise HTTPException(422, "자료에 명시된 지원 직군을 선택하세요.")
        _, scoped = assemble(draft["sources"], role)
        if scoped["role_required"] or scoped["role_unresolved"]:
            raise HTTPException(422, "공통조건과 직군별 조건이 명확히 표시된 자료를 확인하세요.")
        return await asyncio.to_thread(persist, user, draft["sources"], current["source_url"], data.mode, None,
                                       role, draft["issues"], draft["status"], data.catalog_id, current["material_at"])
    if data.parent_id:
        parent = await asyncio.to_thread(source_parent, user, data.parent_id)
        if not parent:
            raise HTTPException(404, "보완할 분석 기록을 찾을 수 없습니다.")
        previous = parent["source_snapshot"] or {}
        url, mode = parent["source_url"], parent["mode"]
        status = previous.get("url_status", "직접 입력" if parent["method"] != "url" else "URL 본문")
        sources = list(previous.get("sources") or [url_source(parent["body"], url, status if status == "직접 입력" else "URL 본문")])
        issues = list(previous.get("issues", []))
        role = data.role or previous.get("role")
    elif data.catalog_id:
        if not data.documents and not data.text:
            raise HTTPException(422, "보완할 문서나 공고 텍스트를 추가하세요.")
        catalog_material = await asyncio.to_thread(catalog_row, data.catalog_id)
        url, mode, role = catalog_material["source_url"], data.mode, data.role
        sources, issues, status = await url_sources(catalog_material)
        if data.ocr_source_id:
            reviewed_image = next((s for s in sources if s["id"] == data.ocr_source_id and s.get("review_only")), None)
            if not reviewed_image:
                raise HTTPException(422, "이 공고에서 확보한 OCR 이미지를 찾을 수 없습니다.")
    else:
        if not data.url or not data.documents:
            raise HTTPException(422, "공고 URL과 추가 문서를 선택하세요.")
        fetched = await resolve_url(data.url)
        url, mode = fetched["source_url"], data.mode
        sources, issues, status = await url_sources(fetched)
        if not sources:
            issues.append({"name": "URL 본문", "status": "미확보", "reason": fetched["reason"]})
        role = data.role

    added = []
    seen = {s["id"] for s in sources}
    for incoming in data.documents:
        try:
            raw = base64.b64decode(incoming.content, validate=True)
            checksum = hashlib.sha256(raw).hexdigest()
            if checksum in seen:
                continue
            async with doc_slots:
                doc = await asyncio.to_thread(extract_document, incoming.name, raw)
        except (binascii.Error, DocumentError) as exc:
            raise HTTPException(422, str(exc) if isinstance(exc, DocumentError) else "파일 인코딩을 읽지 못했습니다.") from exc

        match = compatibility((sources + added)[0], doc) if sources or added else "unverified"
        if match == "different":
            raise HTTPException(409, "공고번호·기관·모집분야가 다른 문서입니다. 기존 결과에 합치지 않았습니다.")
        if match == "unverified" and not data.confirm_unverified:
            return {"id": None, "confirmation": "공고 번호와 회차가 동일한지 자동 확인하지 못했습니다. 같은 공고의 자료인지 확인하세요."}
        if match != "verified":
            doc["confirmed"] = True
        if not any(extract_rows(doc)[0][s] for s in ("주요업무", "필수조건", "우대사항", "마감", "제출물", "채용절차")):
            raise HTTPException(422, "문서는 읽었지만 보완할 채용공고 항목을 구분하지 못했습니다. 기존 분석은 변경되지 않았습니다.")
        added.append(doc)
        seen.add(checksum)
    if data.text:
        if not parent and not data.catalog_id:
            raise HTTPException(422, "보완할 공고의 분석을 먼저 실행하세요.")
        text_id = digest(["text", data.text, data.ocr_source_id]) if data.ocr_source_id else digest(["text", data.text])
        if text_id not in seen:
            try:
                material_url = str(public_url(data.material_url)) if data.material_url else None
            except FetchError as exc:
                raise HTTPException(422, str(exc)) from exc
            source = (reviewed_ocr_text(data.text, reviewed_image) if reviewed_image else
                      url_source(data.text, material_url, "사용자 확인 텍스트")) | {"id": text_id, "format": "text"}
            baseline = sources or added
            match = compatibility(baseline[0], source) if baseline else "unverified"
            if match == "different":
                raise HTTPException(409, "공고번호·기관·모집분야가 다른 텍스트입니다. 기존 결과에 합치지 않았습니다.")
            if not any(extract_rows(source)[0][s] for s in ("주요업무", "필수조건", "우대사항", "마감", "제출물", "채용절차")):
                raise HTTPException(422, "텍스트에 주요업무·자격요건·마감 등의 섹션 제목을 포함해 주세요.")
            if match == "unverified" and not data.confirm_unverified:
                return {"id": None, "confirmation": "같은 공고의 자료인지 확인하세요. 확인 전에는 기존 결과에 합치지 않습니다."}
            source["confirmed"] = match != "verified"
            added.append(source)
    if parent and not added and (not data.role or data.role == (parent["source_snapshot"] or {}).get("role")):
        return {"id": parent["id"]}
    if not sources and not added:
        raise HTTPException(422, "분석할 수 있는 문서가 없습니다.")
    if sum(s["format"] != "html" and not s.get("review_only") for s in sources + added) > 5:
        raise HTTPException(422, "공고당 문서·텍스트를 합쳐 5개까지 보완할 수 있습니다.")
    if role and role not in set.union(set(), *(extract_rows(s)[1] for s in sources + added)):
        raise HTTPException(422, "이 공고에 있는 모집분야를 선택하세요.")
    if catalog_material and added:
        try:
            preview_body, preview = assemble(sources + added, role)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if data.preview_only:
            groups = index_sections(preview_body)
            scopes = []
            for candidate in preview["roles"][:20]:
                scoped_body, scoped_report = assemble(sources + added, candidate)
                scoped_groups = index_sections(scoped_body)
                scopes.append({"role": candidate, "ready": not scoped_report["role_unresolved"]
                               and any(entries(scoped_groups, s) for s in ("주요업무", "필수조건", "우대사항")),
                               "sections": [s for s in describe(scoped_body)["sections"]
                                            if s["name"] in ("주요업무", "필수조건", "우대사항")]})
            view = {"text": data.text or "", "material_url": data.material_url or "",
                    "roles": preview["roles"], "role": preview["role"], "role_required": preview["role_required"], "scopes": scopes,
                    "role_unresolved": preview["role_unresolved"], "counts": {
                        name: len(entries(groups, name)) for name in ("주요업무", "필수조건", "우대사항")},
                    "sections": describe(preview_body)["sections"],
                    "files": [{"name": s["name"], "pages": len(s["pages"]), "partial":
                               bool(s.get("limit_reason") or any(not p["complete"] for p in s["pages"]))} for s in added]}
            draft = {"preview": view, "sources": sources + added, "issues": issues,
                     "status": status, "material_at": catalog_material["material_at"].isoformat()}
            with db() as conn:
                conn.execute("""INSERT INTO catalog_supplements(owner,catalog_id,draft) VALUES(%s,%s,%s)
                                ON CONFLICT(owner,catalog_id) DO UPDATE SET draft=excluded.draft,updated_at=now()""",
                             (user, data.catalog_id, Jsonb(draft)))
            return {"id": None, "preview": view}
        if preview["role_required"]:
            return {"id": None, "roles": preview["roles"], "role_unresolved": preview["role_unresolved"]}
    return await asyncio.to_thread(persist, user, sources + added, url, mode, parent, role, issues, status,
                                   data.catalog_id, catalog_material["material_at"] if catalog_material else None)


@api.get("/analyses/{analysis_id}")
def detail(analysis_id: UUID, user=Depends(owner)):
    with db() as conn:
        row = conn.execute("""SELECT a.id,a.body,a.profile,a.as_of,a.created_at,a.mode,a.model,a.status,a.result,a.error,a.attempts,
                                     a.source_snapshot,a.parent_id,a.catalog_id,a.profile_saved_at,
                                     a.profile IS DISTINCT FROM coalesce(pr.items,'[]'::jsonb) AS profile_changed,
                                     coalesce(c.platform IN ('사람인','잡코리아') AND coalesce(c.material_changed_at,c.synced_at) >
                                        coalesce((a.source_snapshot->>'catalog_material_at')::timestamptz,a.created_at),false) AS reanalysis_needed,
                                     p.method,p.source_url,coalesce(c.platform,p.platform) AS platform,
                                     coalesce(p.method='url_edited' AND p.original_body='', false) AS source_manual
                              FROM analyses a JOIN postings p
                                     ON (a.posting_id=p.id AND a.owner=p.owner)
                              LEFT JOIN catalog_postings c ON c.id=a.catalog_id
                              LEFT JOIN profiles pr ON pr.owner=a.owner
                              WHERE a.owner=%s AND a.id=%s""", (user, analysis_id)).fetchone()
        previous = (conn.execute("SELECT result,source_snapshot FROM analyses WHERE owner=%s AND id=%s", (user, row["parent_id"])).fetchone()
                    if row and row["parent_id"] and row["result"] else None)
    if not row:
        raise HTTPException(404, "분석 기록을 찾을 수 없습니다.")
    snapshot = row.pop("source_snapshot")
    if snapshot:
        if snapshot.get("capture_text"):
            row["capture_text"] = snapshot["capture_text"]
        row["materials"] = {
            **{key: snapshot.get(key) for key in ("url_status", "origins", "conflicts", "roles", "role",
                                                 "role_required", "role_unresolved", "coverage", "omitted_sections",
                                                 "issues", "unclassified")},
            "files": [
                {"name": s["name"], "kind": s["kind"], "format": s["format"], "url": s["url"],
                 "confirmed": s.get("confirmed", False), "review_only": s.get("review_only", False),
                 "page_total": s.get("page_total", len(s["pages"])),
                 "limit_reason": s.get("limit_reason"),
                 "pages": [{"number": p["number"], "method": p["method"], "complete": p["complete"],
                            "read": bool(p["text"]), **({"text": p["text"], "line_regions": p.get("line_regions", []),
                                                        "image_size": p.get("image_size")} if s.get("review_only") else {})}
                           for p in s["pages"]]}
                for s in snapshot["sources"] if s["format"] != "html"
            ],
        }
    if previous and previous["result"]:
        row["changes"] = compare_versions(previous["result"], row["result"])
        old_ids = {s["id"] for s in (previous["source_snapshot"] or {}).get("sources", [])}
        row["changes"]["sources_added"] = [s["name"] for s in (snapshot or {}).get("sources", [])
                                            if s["id"] not in old_ids and s["format"] != "html"]
    return row


def compare_versions(previous, current):
    def by_quote(result, name):
        return {(r["section"] if "section" in r else r["kind"], r["quote"]): r for r in result.get(name, [])}
    old_conditions, new_conditions = (by_quote(item, "conditions") for item in (previous, current))
    old_tasks, new_tasks = (by_quote(item, "relevance") for item in (previous, current))
    changed = [
        {"quote": key[1], "before": old_conditions[key]["verdict"], "after": value["verdict"]}
        for key, value in new_conditions.items() if key in old_conditions
        and old_conditions[key]["verdict"] != value["verdict"]
    ]
    return {
        "added": [key[1] for new, old in ((new_conditions, old_conditions), (new_tasks, old_tasks)) for key in new if key not in old],
        "removed": [key[1] for old, new in ((old_conditions, new_conditions), (old_tasks, new_tasks)) for key in old if key not in new],
        "changed": changed,
        "match_before": previous.get("match", {}).get("percent"),
        "match_after": current.get("match", {}).get("percent"),
    }


@api.post("/analyses/{analysis_id}/retry")
def retry(analysis_id: UUID, user=Depends(owner)):
    with db() as conn:
        lock_owner(conn, user)
        row = conn.execute("SELECT id,status,attempts,mode,model FROM analyses WHERE id=%s AND owner=%s FOR UPDATE",
                           (analysis_id, user)).fetchone()
        if not row:
            raise HTTPException(404, "분석 기록을 찾을 수 없습니다.")
        if row["status"] == "failed":
            if row["mode"] == "llm" and (problem := configuration_error(row["model"])):
                raise HTTPException(409, problem)
            if row["attempts"] >= 3:
                raise HTTPException(429, "재시도 한도에 도달했습니다. 입력을 검토한 뒤 새 분석을 시작하세요.")
            count_attempt(conn, user)
            conn.execute("UPDATE analyses SET status='queued',error=NULL,attempts=attempts+1 WHERE id=%s", (analysis_id,))
        return {"id": analysis_id}
