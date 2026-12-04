"""Shared public catalog. Personal uploads are never written to these tables."""
import argparse
import asyncio
import json
import re
from datetime import datetime
import os
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup
from psycopg.types.json import Jsonb

import alio
from posting_fetch import FetchError, download_number, fetch_posting, get_bytes, public_url, text_lines
from sections import describe, entries, index_sections


ADAPTERS = {
    "Lever": None,
    "잡알리오": None,
    "원티드": "사전 허락이 필요한 자동 수집은 연결하지 않았습니다.",
    "사람인": None,
    "잡코리아": None,
}
SOURCE_CHECKS = {
    "원티드": {
        "listing": "https://www.wanted.co.kr/wdlist",
        "detail": "https://www.wanted.co.kr/wd/396190",
        "policy": "https://www.wanted.co.kr/terms",
        "access": "목록 페이지 공개 · 확인한 상세에 업무·자격요건 표시",
        "status": "사전 승인 필요",
    },
    "사람인": {
        "listing": "https://www.saramin.co.kr/zf_user/jobs/list/job-category",
        "detail": "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55632775",
        "policy": "https://oapi.saramin.co.kr/guide/job-search-id",
        "access": "공개 목록에서 발견한 텍스트형 상세를 소량 수집",
        "status": "로컬 수동 수집",
    },
    "잡코리아": {
        "listing": "https://www.jobkorea.co.kr/recruit/joblist",
        "detail": "https://www.jobkorea.co.kr/Recruit/GI_Read/50352489",
        "policy": "https://www.jobkorea.co.kr/network/Popup_Xml.asp",
        "access": "일반 Chrome이 읽은 상세 모집요강의 텍스트형 본문을 소량 수집",
        "status": "로컬 수동 수집",
    },
}
FIELDS = """id,platform,title,company,occupation,location,deadline,source_url,
            external_url,synced_at,active,collection_issue,employment,recruit_open"""
OPEN_NOTICE = """(CASE WHEN platform='잡알리오' THEN (recruit_open IS NOT FALSE AND deadline >= to_char(now() AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD'))
    WHEN platform IN ('사람인','잡코리아') THEN (recruit_open IS NOT FALSE AND (closing_at IS NULL OR closing_at >= now()))
    ELSE true END)"""
VISIBLE = f"active AND domestic AND {OPEN_NOTICE}"
PAGE_SIZE = 10
MAX_PAGES = 10


def line(value):
    return " ".join(value.replace("\x00", "").split()) if isinstance(value, str) else ""


def html_text(value):
    return text_lines(BeautifulSoup(value, "html.parser")) if isinstance(value, str) else ""


def domestic_location(country, primary):
    if code := line(country).upper():
        return code == "KR"
    return line(primary).casefold() in {"seoul", "seoul, south korea", "south korea", "서울", "서울특별시", "대한민국"}


def material_status(body, coverage=None):
    document = describe(body)
    groups = index_sections(body)
    coverage = coverage or {}
    if (not coverage.get("needs_material") and not document["partial"] and entries(groups, "주요업무")
            and entries(groups, "필수조건")):
        return "본문 확보"
    return "부분 확보" if coverage.get("raw_text") or any(entries(groups, s) for s in (
        "주요업무", "필수조건", "우대사항", "제출물", "채용절차")) else "기본정보"


def material_state(body, coverage=None):
    return {"본문 확보": "body_ready", "부분 확보": "body_partial", "기본정보": "metadata_only"}[material_status(body, coverage)]


def lever_posting(row, board, company, eu=False):
    identifier = str(UUID(row["id"]))
    title = line(row["text"])
    if not title:
        raise ValueError("공고 제목 누락")
    host = "jobs.eu.lever.co" if eu else "jobs.lever.co"
    original = f"https://{host}/{board}/{identifier}"
    hosted = public_url(row["hostedUrl"])
    if hosted.host != host or hosted.path != f"/{board}/{identifier}":
        raise ValueError("공개 공고 주소와 공고 ID 불일치")
    candidate = public_url(row["applyUrl"]) if row.get("applyUrl") else None
    apply_url = str(candidate) if candidate and candidate.host == host and candidate.path == hosted.path + "/apply" else None
    category = row.get("categories") or {}
    occupation = line(category.get("team")) or line(category.get("department"))
    location = line(category.get("location"))
    domestic = domestic_location(row.get("country"), location)
    metadata = [title, f"회사: {company}", f"공고번호: {identifier}"]
    metadata += [f"{label}: {value}" for label, value in (
        ("근무지역", location), ("팀", occupation), ("근무조건", line(category.get("commitment"))),
    ) if value]
    blocks = []
    if description := html_text(row.get("description") or row.get("descriptionBody")):
        blocks.extend(["## 소개", description])
    for part in row.get("lists") or []:
        if text := html_text(part.get("content")):
            name = line(part.get("text")).rstrip(":") or "공고 안내"
            name = {
                "業務内容 (Responsibilities)": "주요업무",
                "必須条件 (Requirements)": "필수조건",
                "歓迎条件 (Plus if you have)": "우대사항",
                "Responibilities": "주요업무",
                "Additional Responsibilities": "주요업무",
            }.get(name, name)
            blocks.extend(["## " + name, text])
    if extra := html_text(row.get("additional")):
        blocks.extend(["## 공고 안내", extra])
    if len("\n".join(metadata + blocks)) > 20000:
        blocks = ["본문 일부 생략"]
    body = "\n".join(metadata + blocks)
    dates = next((s["rows"] for s in describe(body)["sections"] if s["name"] == "마감"), [])
    return (uuid4(), "Lever", ("eu:" + board) if eu else board, identifier, title, company, occupation or None, location or None,
            dates[-1]["quote"] if dates else None, original, apply_url, body, domestic)


async def lever_feed(board, company, eu=False):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", board):
        raise ValueError("Lever 보드 이름만 입력하세요.")
    host = "api.eu.lever.co" if eu else "api.lever.co"
    rows, skipped = {}, 0
    async with asyncio.timeout(75):
        for page in range(MAX_PAGES):
            url = public_url(f"https://{host}/v0/postings/{board}?mode=json&skip={page * PAGE_SIZE}&limit={PAGE_SIZE}")
            try:
                redirect, raw, _ = await get_bytes(url, json_feed=True)
            except httpx.TimeoutException:
                redirect, raw, _ = await get_bytes(url, json_feed=True)
            if redirect:
                raise FetchError("공개 공고 피드의 리다이렉트는 따르지 않습니다.")
            data = json.loads(raw)
            if not isinstance(data, list) or len(data) > PAGE_SIZE:
                raise ValueError("Lever 피드 응답이 올바르지 않습니다.")
            for item in data:
                try:
                    row = lever_posting(item, company=company, board=board, eu=eu)
                    rows[row[3]] = row
                except (ValueError, TypeError, KeyError, AttributeError):
                    skipped += 1
            if len(data) < PAGE_SIZE:
                return list(rows.values()), skipped, skipped == 0
    return list(rows.values()), skipped, False


async def alio_page(number, ongoing_only):
    url = public_url(alio.LIST_URL).copy_merge_params({"pageNo": number, "pageSet": 10,
                                                       **({"ing": 2} if ongoing_only else {})})
    try:
        async with asyncio.timeout(12):
            redirect, raw, charset = await get_bytes(url)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FetchError("잡알리오 목록 응답 시간이 초과되었습니다.", "timeout") from exc
    except (OSError, httpx.HTTPError) as exc:
        raise FetchError("잡알리오 목록에 연결하지 못했습니다.", "network_failed") from exc
    if redirect:
        raise FetchError("잡알리오 공개 목록이 다른 주소로 이동했습니다.", "invalid_response")
    listing = await asyncio.to_thread(alio.parse_list, raw, charset, ongoing_only=ongoing_only)
    if listing is None:
        raise FetchError("잡알리오 채용 목록 구조를 찾지 못했습니다.", "extraction_failed")
    if number > 1:
        doc = BeautifulSoup(raw, "html.parser", from_encoding=charset)
        page = doc.select_one("input[name=pageNo]")
        if not page or page.get("value") != str(number):
            raise FetchError("요청한 잡알리오 목록 페이지를 확인하지 못했습니다.", "extraction_failed")
    return listing


async def collect_alio(limit, *, max_pages=1, ongoing_only=True, report=None):
    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    report = report if report is not None else {"pages": 0, "errors": []}
    rows = []
    seen = set()
    for number in range(1, max_pages + 1):
        try:
            listing = await alio_page(number, ongoing_only)
        except FetchError as exc:
            if not report["pages"]:
                raise
            report["errors"].append({"page": number, "code": exc.code, "reason": str(exc)})
            break
        report["pages"] += 1
        fresh = [(k, v) for k, v in listing.items() if k not in seen]
        if not fresh:
            break
        seen.update(listing)
        for identifier, entry in fresh:
            if ongoing_only and entry["deadline"] < today:
                continue
            if rows:
                await asyncio.sleep(0.15)
            row = await alio_detail_row(identifier, entry)
            if row is not None:
                rows.append(row)
                if row[14] and row[14]["code"] in {"rate_limited", "access_blocked"}:
                    return rows
            if len(rows) >= limit:
                return rows
    return rows


async def alio_detail_row(identifier, entry):
        source = alio.canonical(identifier)
        title, company, location = (entry[k] for k in ("title", "company", "location"))
        body = "\n".join((title, f"회사: {company}", f"근무지역: {location}", f"마감: {entry['deadline']}"))
        attachments, occupation, issue = [], None, None
        try:
            fetched = await fetch_posting(source, approved_only=True)
            detail = index_sections(fetched.get("body", ""))
            if (fetched["source_url"] != source or not detail.get("회사") or not detail.get("직무명")
                    or line(detail["회사"][0]["quote"]) != company or line(detail["직무명"][0]["quote"]) != title):
                raise FetchError("목록과 같은 기관·공고인지 확인하지 못했습니다.", "extraction_failed")
            if any(r["quote"] == "마감" for r in detail.get("접수상태", [])):
                entry = entry | {"open": False}
            body = fetched["body"]
            if detail.get("직무분류"):
                occupation = detail["직무분류"][0]["quote"]
            for candidate in fetched.get("attachments", []):
                try:
                    download_number(public_url(candidate["url"]))
                except FetchError:
                    continue
                attachments.append(candidate)
        except FetchError as exc:
            issue = {"code": exc.code, "reason": str(exc)}
        return (uuid4(), "잡알리오", "official", identifier, title, company, occupation, location,
                entry["deadline"], source, None, body, True, attachments, issue, entry["employment"], entry["open"])


def sync_rows(conn, rows, board, complete, platform="Lever"):
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s)::bigint)", (f"catalog:{platform}:{board}",))
    for row in rows:
        base, extra = row[:13], row[13:]
        attachments, issue, employment, opened = extra if extra else ([], None, None, None)
        conn.execute("""INSERT INTO catalog_postings
            (id,platform,board,external_id,title,company,occupation,location,deadline,source_url,external_url,
             body,domestic,attachments,collection_issue,employment,recruit_open)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (platform,board,external_id) DO UPDATE SET
                title=excluded.title, company=excluded.company,
                occupation=CASE WHEN excluded.collection_issue IS NULL THEN excluded.occupation ELSE catalog_postings.occupation END,
                location=excluded.location, deadline=excluded.deadline, source_url=excluded.source_url,
                external_url=excluded.external_url, domestic=excluded.domestic,
                body=CASE WHEN excluded.collection_issue IS NULL THEN excluded.body ELSE catalog_postings.body END,
                attachments=CASE WHEN excluded.collection_issue IS NULL THEN excluded.attachments ELSE catalog_postings.attachments END,
                collection_issue=excluded.collection_issue, employment=excluded.employment,
                recruit_open=excluded.recruit_open, synced_at=now(), active=true""",
                     (*base, Jsonb(attachments), Jsonb(issue) if issue else None, employment, opened))
    if complete:
        conn.execute("""UPDATE catalog_postings SET active=false
            WHERE platform=%s AND board=%s AND active AND NOT (external_id=ANY(%s))""",
                     (platform, board, [row[3] for row in rows]))


def configured_int(name, default, lo, hi):
    try:
        return max(lo, min(hi, int(os.getenv(name, str(default)))))
    except ValueError:
        return default


def alio_settings():
    return {"limit": configured_int("ALIO_SYNC_MAX_POSTINGS", 20, 1, 100),
            "max_pages": configured_int("ALIO_SYNC_MAX_PAGES", 3, 1, 10),
            "ongoing_only": os.getenv("ALIO_SYNC_ONGOING_ONLY", "true").lower() not in ("0", "false", "no")}


def mark_interrupted_runs(conn):
    conn.execute("""UPDATE alio_sync_runs SET status='failed',finished_at=now(),failed=1,
        errors='[{"code":"interrupted","reason":"이전 동기화가 중단되었습니다."}]'
        WHERE status='running'""")


async def run_alio_sync(db, *, trigger="manual", **options):
    identifier = uuid4()
    with db() as lease:
        if not lease.execute("SELECT pg_try_advisory_lock(714852) AS acquired").fetchone()["acquired"]:
            return None
        lease.commit()
        with db() as conn:
            mark_interrupted_runs(conn)
            conn.execute("INSERT INTO alio_sync_runs(id,status,trigger) VALUES(%s,'running',%s)", (identifier, trigger))
        report = {"pages": 0, "errors": []}
        rows = []
        try:
            rows = await collect_alio(**options, report=report)
            report["errors"].extend({"notice": row[3], **row[14]} for row in rows if row[14])
            with db() as conn:
                sync_rows(conn, rows, "official", False, "잡알리오")
        except (FetchError, OSError, httpx.HTTPError) as exc:
            report["errors"].append({"code": getattr(exc, "code", "network_failed"), "reason": str(exc)})
            rows = []
        succeeded = sum(row[14] is None for row in rows)
        state = "partial" if rows and report["errors"] else "failed" if report["errors"] else "complete"
        with db() as conn:
            return conn.execute("""UPDATE alio_sync_runs SET finished_at=now(),status=%s,pages=%s,saved=%s,
                succeeded=%s,failed=%s,errors=%s WHERE id=%s
                RETURNING status,pages,saved,succeeded,failed,errors""",
                (state, report["pages"], len(rows), succeeded, len(report["errors"]), Jsonb(report["errors"]), identifier)).fetchone()


def main():
    from app import db, migrate, owner

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", nargs="?", help="Lever 보드 이름")
    parser.add_argument("--company", help="보드에 대응하는 기업의 공식 이름")
    parser.add_argument("--eu", action="store_true")
    parser.add_argument("--alio", action="store_true", help="잡알리오 공식 공개 목록 첫 페이지")
    parser.add_argument("--limit", type=int, choices=range(1, 101), help="잡알리오 상세 최대 건수")
    parser.add_argument("--pages", type=int, choices=range(1, 11), help="잡알리오 목록 최대 페이지")
    parser.add_argument("--ongoing-only", action=argparse.BooleanOptionalAction, default=None)
    args = parser.parse_args()
    company = line(args.company)
    if args.alio and (args.board or args.company or args.eu):
        parser.error("잡알리오 수집에는 Lever 설정을 함께 사용하지 마세요.")
    if not args.alio and (not args.board or not company or len(company) > 200):
        parser.error("회사명을 확인하세요.")
    owner()
    migrate()
    try:
        if args.alio:
            options = alio_settings()
            for key, value in (("limit", args.limit), ("max_pages", args.pages), ("ongoing_only", args.ongoing_only)):
                if value is not None:
                    options[key] = value
            result = asyncio.run(run_alio_sync(db, **options))
            print(result if result else "잡알리오 동기화가 이미 진행 중입니다.")
            if result and result["status"] == "failed":
                raise SystemExit(1)
            return
        rows, skipped, complete = asyncio.run(lever_feed(args.board, company, args.eu))
    except (ValueError, OSError, httpx.HTTPError) as exc:
        label = "잡알리오" if args.alio else "Lever"
        code = exc.code if isinstance(exc, FetchError) else "timeout" if isinstance(exc, TimeoutError) else "invalid_response"
        parser.exit(1, f"{label} 수집 실패 [{code}] (기존 목록 유지): {exc or '응답 시간 초과'}\n")
    with db() as conn:
        sync_rows(conn, rows, ("eu:" + args.board) if args.eu else args.board, complete)
    print(f"Lever/{args.board}: fetched={len(rows)}, skipped={skipped}, complete={complete}")


if __name__ == "__main__":
    main()
