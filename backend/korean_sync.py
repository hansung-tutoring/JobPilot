"""Persist manual collection runs and materialize each public result as it arrives."""
import asyncio
import json
import os
import re
from contextlib import aclosing
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import psycopg
from psycopg.types.json import Jsonb

from catalog import material_state
from catalog_media import collect_images
from catalog_text import classify
from korean_catalog import BOARD, ID, catalog_row, saramin_events
from posting_fetch import FetchError
from sections import entries, index_sections


PLATFORMS = {"saramin": "사람인", "jobkorea": "잡코리아"}
STATS = dict.fromkeys(("found", "attempted", "inserted", "updated", "unchanged", "body_ready",
                       "incomplete", "unsupported", "failed", "unattempted"), 0)
UNSUPPORTED = {"image_only", "embedded_content", "document_required", "unsupported_template", "role_unresolved",
               "iframe_missing", "body_not_found"}
SEOUL = ZoneInfo("Asia/Seoul")
IMAGE_REASONS = {
    "image_timeout": "이미지 다운로드 또는 OCR 시간 한도를 넘었습니다.",
    "xhr_timeout": "이미지 응답을 받지 못했습니다.",
    "image_source_unverified": "확인된 공개 이미지 호스트·형식이 아닙니다.",
    "image_limit": "공고당 이미지 처리 상한을 넘었습니다.",
    "ocr_unreadable": "이미지 해상도·파일 상태 또는 글자 판독 신뢰도가 부족합니다.",
    "size_limit": "공고 이미지 응답 크기 한도를 넘었습니다.",
    "image_redirect": "다른 주소로 이동한 이미지입니다.",
    "image_network_failed": "공개 이미지 출처에 연결하지 못했습니다.",
    "access_blocked": "사이트가 이 이미지에 대한 접근을 제한했습니다.",
    "rate_limited": "사이트 요청 제한에 도달했습니다.",
}


def closing_at(label):
    match = re.match(r"^(20\d{2})[./-](\d{1,2})[./-](\d{1,2})(?:\([가-힣]+\))?(?:\s+(\d{1,2}):(\d{2}))?$", label or "")
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    try:
        return datetime(int(year), int(month), int(day), int(hour or 23), int(minute or 59), tzinfo=SEOUL)
    except ValueError:
        return None


async def prepare_capture(platform, payload):
    data = dict(payload)
    if "tokens" in data:
        tokens = data.pop("tokens")
        data["sections"] = classify(tokens)
        data["raw_text"] = "\n".join(value for value, _ in tokens)[:20000]
    if data.get("role_matrix"):
        data["sections"] = []
        data["issue"] = {"code": "role_unresolved", "reason": "모집분야별 조건을 분리하지 못해 판정에서 제외했습니다."}
    bounded, used = [], 0
    for name, quotes in data.get("sections", []):
        used += len(name) + 5
        kept = []
        for quote in quotes:
            used += len(quote) + 1
            if used > 17000:
                data["raw_truncated"] = True
                break
            kept.append(quote)
        if kept:
            bounded.append([name, kept])
        if used > 17000:
            break
    data["sections"] = bounded
    if data.get("raw_truncated"):
        data["issue"] = {"code": "body_truncated", "reason": "원문 길이 한도 때문에 일부 자료가 누락되었습니다."}
    core = {name for name, rows in data.get("sections", []) if rows}
    if {"주요업무", "필수조건"} <= core and not data.get("images"):
        return data, None
    docs, outcomes, stop = await collect_images(platform, data.get("images", []))
    data["captured_documents"], data["image_outcomes"] = docs, outcomes
    if stop:
        data["issue"] = {"code": stop, "reason": "공고 본문 이미지 접근이 제한되어 수집을 중단했습니다."}
    elif docs and (data.get("issue") or {}).get("code") != "role_unresolved":
        partial = any(outcome["status"] != "판독" for outcome in outcomes)
        data["issue"] = {"code": "ocr_partial" if partial else "ocr_review_required",
                         "reason": "공고 이미지 일부를 판독했습니다. 모집분야와 조건은 원본으로 확인하세요." if partial else
                         "공고 이미지의 텍스트를 확보했습니다. 모집분야·지원 조건 확인 전에는 판정에 사용하지 않습니다."}
    elif not data.get("issue"):
        data["issue"] = ({"code": "image_unread", "reason": "HTML 업무·자격요건은 확보했지만 본문 이미지 자료는 읽지 못했습니다."}
                         if outcomes and {"주요업무", "필수조건"} <= core else
                         {"code": "image_only", "reason": "이미지형 공고에서 사용할 수 있는 OCR 본문을 확보하지 못했습니다."}
                         if outcomes else {"code": "classification_unavailable" if data.get("raw_text") else "body_not_found",
                                           "reason": "업무와 필수조건을 모두 분류할 수 있는 텍스트가 없습니다."})
    return data, stop


def stage(conn, platform, identifier, data):
    row = catalog_row(platform, identifier, data, allow_partial=True)
    preferred = data.get("preferred", "unknown")
    if preferred not in {"found", "not_listed", "unknown"}:
        preferred = "unknown"
    groups = index_sections(row[11])
    if entries(groups, "우대사항") and preferred != "not_listed":
        preferred = "found"
    raw = data.get("raw_text") or None
    docs = data.get("captured_documents", [])
    coverage = {"preferred": preferred, "raw_text": bool(raw or docs), "html_text": bool(raw),
                "duties": bool(entries(groups, "주요업무")), "qualifications": bool(entries(groups, "필수조건")),
                "needs_material": not (entries(groups, "주요업무") and entries(groups, "필수조건"))
                or bool(data.get("raw_truncated") or data.get("image_outcomes")),
                "images": data.get("image_outcomes", [])}
    state = material_state(row[11], coverage)
    ready = state == "body_ready"
    issue = data.get("issue") if not ready else None
    if not ready and not issue:
        issue = {"code": "partial_body", "reason": "주요업무와 필수조건을 모두 확보하지 못했습니다."}
    deadline = closing_at(row[8])
    fields = {"title": row[4], "company": row[5], "location": row[7], "deadline": row[8],
              "body": row[11], "employment": row[15], "recruit_open": False if data.get("closed") is True else None,
              "closing_at": deadline, "collection_issue": issue, "source_coverage": coverage,
              "capture_text": raw, "captured_documents": docs}
    # Share the existing CLI's catalog write lock and identity, preserving existing local URLs.
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s)::bigint)", (f"catalog:{platform}:{BOARD}",))
    previous = conn.execute("SELECT * FROM catalog_postings WHERE platform=%s AND board=%s AND external_id=%s",
                            (platform, BOARD, identifier)).fetchone()
    if previous:
        for field in ("deadline", "closing_at", "employment", "recruit_open"):
            if fields[field] is None:
                fields[field] = previous[field]
        if row[8] and row[8] != previous["deadline"] and deadline is None:
            # A short or unknown deadline cannot supersede a previously verified full date.
            if previous["closing_at"] is not None:
                fields["deadline"] = previous["deadline"]
        old_state = material_state(previous["body"], previous["source_coverage"])
        if ((old_state == "body_ready" and (not coverage["duties"] or not coverage["qualifications"] or data.get("raw_truncated")))
                or (state == "metadata_only" and old_state == "body_partial")
                or (not ready and previous["captured_documents"] and not docs and not coverage["duties"] and not coverage["qualifications"])):
            for field in ("title", "company", "location", "deadline", "closing_at", "employment",
                          "body", "collection_issue", "source_coverage", "capture_text", "captured_documents"):
                fields[field] = previous[field]
        if fields == {field: previous[field] for field in fields}:
            return "unchanged", state, issue

    conn.execute("""INSERT INTO catalog_postings
        (id,platform,board,external_id,source_url,domestic,title,company,location,deadline,body,employment,
         recruit_open,closing_at,collection_issue,source_coverage,capture_text,captured_documents,material_changed_at)
        VALUES (%s,%s,%s,%s,%s,true,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now())
        ON CONFLICT (platform,board,external_id) DO UPDATE SET
          title=excluded.title, company=excluded.company, location=excluded.location, deadline=excluded.deadline,
          body=excluded.body, employment=excluded.employment, recruit_open=excluded.recruit_open,
          closing_at=excluded.closing_at, collection_issue=excluded.collection_issue,
          source_coverage=excluded.source_coverage, capture_text=excluded.capture_text,
          captured_documents=excluded.captured_documents, synced_at=now(),
          material_changed_at=CASE WHEN (catalog_postings.title,catalog_postings.company,catalog_postings.location,
                catalog_postings.deadline,catalog_postings.body,catalog_postings.employment,catalog_postings.recruit_open,
                catalog_postings.capture_text,catalog_postings.captured_documents)
              IS DISTINCT FROM (excluded.title,excluded.company,excluded.location,excluded.deadline,excluded.body,
                excluded.employment,excluded.recruit_open,excluded.capture_text,excluded.captured_documents) THEN now()
              ELSE coalesce(catalog_postings.material_changed_at,catalog_postings.synced_at) END""",
        (row[0], platform, BOARD, identifier, row[9], *[fields[k] for k in (
            "title", "company", "location", "deadline", "body", "employment", "recruit_open", "closing_at")],
         Jsonb(fields["collection_issue"]) if fields["collection_issue"] else None,
         Jsonb(fields["source_coverage"]) if fields["source_coverage"] else None, fields["capture_text"],
         Jsonb(fields["captured_documents"])))
    return "updated" if previous else "inserted", state, issue


def start(db, platform, keyword, limit):
    with db() as conn:
        return conn.execute("""INSERT INTO korean_sync_runs(id,platform,keyword,detail_limit,status,stats)
            VALUES (%s,%s,%s,%s,'queued',%s) ON CONFLICT DO NOTHING RETURNING *""",
            (uuid4(), platform, keyword, limit, Jsonb(STATS))).fetchone()


def latest(db, platform):
    with db() as conn:
        return conn.execute("SELECT * FROM korean_sync_runs WHERE platform=%s ORDER BY requested_at DESC LIMIT 1",
                            (platform,)).fetchone()


def claim(db, platform):
    with db() as conn:
        conn.execute("""UPDATE korean_sync_runs SET status='failed',finished_at=now(),current_id=NULL,
                stats=jsonb_set(stats,'{failed}',to_jsonb((stats->>'failed')::int + 1)),
                errors=errors || '[{"code":"interrupted","reason":"이전 수집이 중단되었습니다. 저장된 공고는 유지됩니다."}]'::jsonb
                WHERE platform=%s AND status='running' AND started_at < now() - interval '6 minutes'""", (platform,))
        return conn.execute("""UPDATE korean_sync_runs SET status='running',started_at=now()
            WHERE id=(SELECT id FROM korean_sync_runs WHERE platform=%s AND status='queued'
                       ORDER BY requested_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""", (platform,)).fetchone()


def record(db, run, event):
    with db() as conn:
        row = conn.execute("SELECT stats,errors,current_id,status FROM korean_sync_runs WHERE id=%s FOR UPDATE",
                           (run["id"],)).fetchone()
        if row["status"] != "running":
            return
        stats, errors, current = row["stats"], row["errors"], row["current_id"]
        kind, identifier = event["type"], event.get("id")
        if kind == "found":
            stats["found"] = max(0, event["count"])
        elif kind == "attempt":
            stats["attempted"] += 1
            current = identifier
        elif kind == "result":
            data = event["data"]
            try:
                change, material, issue = stage(conn, run["platform"], identifier, data)
            except FetchError as exc:
                issue = data.get("issue") if exc.code == "metadata_unverified" else None
                issue = issue or {"code": exc.code, "reason": str(exc)}
                stats["unsupported" if issue["code"] in UNSUPPORTED else "failed"] += 1
            else:
                stats[change] += 1
                stats["body_ready" if material == "body_ready" else "incomplete"] += 1
                if issue and issue["code"] in UNSUPPORTED:
                    stats["unsupported"] += 1
            if issue:
                errors.append({"id": identifier, **issue})
            current = None
        elif kind == "issue":
            errors.append({"id": identifier or current, "code": event["code"], "reason": event["reason"]})
            stats["unsupported" if event["code"] in UNSUPPORTED else "failed"] += 1
            current = None
        stats["unattempted"] = max(0, stats["found"] - stats["attempted"])
        conn.execute("UPDATE korean_sync_runs SET stats=%s,errors=%s,current_id=%s WHERE id=%s",
                     (Jsonb(stats), Jsonb(errors), current, run["id"]))


def finish(db, run):
    with db() as conn:
        conn.execute("""UPDATE korean_sync_runs SET status=CASE
            WHEN jsonb_array_length(errors)=0 THEN 'complete'
            WHEN (stats->>'body_ready')::int + (stats->>'incomplete')::int > 0 THEN 'partial'
            ELSE 'failed' END, current_id=NULL, finished_at=now() WHERE id=%s AND status='running'""", (run["id"],))


async def jobkorea_events(limit, keyword, *, detail_id=None):
    address = os.getenv("JOBKOREA_WORKER")
    if not address:
        raise FetchError("잡코리아 내부 브라우저 작업자가 설정되지 않았습니다.", "worker_unavailable")
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(65, connect=4)) as client:
            options = {"keyword": keyword, "limit": limit}
            if detail_id is not None:
                options["detailId"] = detail_id
            async with client.stream("POST", address, json=options) as response:
                if response.status_code != 200:
                    raise FetchError("잡코리아 내부 브라우저 작업자가 실행을 받지 못했습니다.", "worker_unavailable")
                async for raw in response.aiter_lines():
                    if len(raw) > 38000:
                        raise FetchError("브라우저 작업자 응답 크기 한도를 넘었습니다.", "size_limit")
                    event = json.loads(raw)
                    if event["type"] == "end":
                        return
                    yield event
    except httpx.TimeoutException as exc:
        raise FetchError("잡코리아 브라우저 작업자 응답 시간이 초과되었습니다.", "timeout") from exc
    except httpx.HTTPError as exc:
        raise FetchError("잡코리아 내부 브라우저 작업자에 연결하지 못했습니다.", "worker_unavailable") from exc
    raise FetchError("잡코리아 브라우저의 응답이 중간에 끊겼습니다.", "worker_unavailable")


async def execute(db, run):
    can_finish = False
    try:
        stream = saramin_events if run["platform"] == "사람인" else jobkorea_events
        seen, active = set(), None
        async with asyncio.timeout(340), aclosing(stream(run["detail_limit"], run["keyword"])) as events:
            async for event in events:
                identifier, kind = event.get("id"), event["type"]
                if kind == "attempt":
                    if active or not isinstance(identifier, str) or not ID.fullmatch(identifier) or identifier in seen or len(seen) >= run["detail_limit"]:
                        raise ValueError("잘못된 상세 조회 이벤트")
                    seen.add(identifier)
                    active = identifier
                elif kind in {"result", "issue"}:
                    if identifier and identifier != active:
                        raise ValueError("공고 ID 불일치")
                    active = None
                stop = None
                if kind == "result":
                    event["data"], stop = await prepare_capture(run["platform"], event["data"])
                await asyncio.to_thread(record, db, run, event)
                if stop:
                    await asyncio.to_thread(record, db, run, {"type": "issue", "code": stop,
                                                             "reason": "이미지 접근 제한으로 후속 상세를 시도하지 않았습니다."})
                    break
            if active:
                raise ValueError("상세 조회가 종료되지 않았습니다.")
        can_finish = True
    except (FetchError, TimeoutError, ValueError, KeyError, TypeError) as exc:
        code, reason = ((exc.code, str(exc)) if isinstance(exc, FetchError) else
                        ("timeout", "전체 수집 시간이 초과되었습니다.") if isinstance(exc, TimeoutError) else
                        ("worker_failed", "수집 작업자 응답을 처리하지 못했습니다."))
        await asyncio.to_thread(record, db, run, {"type": "issue", "code": code, "reason": reason})
        can_finish = True
    except asyncio.CancelledError:
        await asyncio.to_thread(record, db, run, {"type": "issue", "code": "interrupted", "reason": "수집 서비스가 중단되었습니다."})
        can_finish = True
        raise
    finally:
        if can_finish:
            await asyncio.to_thread(finish, db, run)


async def worker(db, platform):
    while True:
        try:
            if run := await asyncio.to_thread(claim, db, platform):
                await execute(db, run)
                continue
        except psycopg.Error:
            pass
        await asyncio.sleep(1)
