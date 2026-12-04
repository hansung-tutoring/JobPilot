"""Small local batches for the Korean catalog, separate from arbitrary URL acquisition."""
import argparse
import asyncio
import json
import re
import sys
from uuid import uuid4

import httpx
from bs4 import BeautifulSoup

from catalog import line, material_state, sync_rows
from catalog_media import saramin_images
from catalog_text import LABELS, classify, html_tokens, label as body_label, role_matrix
from posting_fetch import FetchError, get_bytes, public_url, text_lines
from sections import key


SARAMIN = "https://www.saramin.co.kr"
JOBKOREA = "https://www.jobkorea.co.kr"
BOARD = "public-web"
MAX_BATCH = 10
PAUSE = 2
ID = re.compile(r"[1-9][0-9]{0,11}")
REGION = re.compile(r"^(?:서울|경기|인천|부산|대구|대전|광주|울산|세종|강원|충북|충남|충청|전북|전남|전라|경북|경남|경상|제주|대한민국|전국)")
SECTIONS = LABELS


def saramin_ids(raw, charset, base):
    result = {}
    doc = BeautifulSoup(raw, "html.parser", from_encoding=charset)
    for anchor in doc.select("a[href*='rec_idx=']"):
        try:
            target = base.join(anchor["href"])
        except httpx.InvalidURL:
            continue
        if target.scheme != "https" or target.host != base.host or target.path not in {
            "/zf_user/jobs/relay/view", "/zf_user/jobs/view"
        }:
            continue
        ids = target.params.get_list("rec_idx")
        if len(ids) == 1 and ID.fullmatch(ids[0]) and anchor.get_text(strip=True):
            result[ids[0]] = None
    if not result and doc.select_one("#captcha:not([hidden]), form[action*='captcha']:not([hidden])"):
        raise FetchError("사람인 목록에서 접근 확인을 요청했습니다.", "access_blocked")
    return list(result)


def section_name(text):
    return SECTIONS.get(key(re.sub(r"^[^\w가-힣]+", "", text).rstrip(":： ")))


def repeated_role_headings(groups):
    def headings(rows):
        return [m[1] for current, following in zip(rows, rows[1:])
                if (m := re.fullmatch(r"•\s*([^•:：.?!]{2,45})", current)) and following.startswith("- ")]
    work = headings(list(groups.get("주요업무", {}).values()))
    required = headings(list(groups.get("필수조건", {}).values()))
    return list(dict.fromkeys(work)) if len(set(work)) > 1 and set(work) == set(required) else []


def saramin_detail(raw, charset, *, allow_partial=False):
    doc = BeautifulSoup(raw, "html.parser", from_encoding=charset)
    if doc.select_one(".jv_header .tit_job") is None and doc.select_one("#captcha, form[action*='captcha']"):
        raise FetchError("공고 사이트가 접근 확인을 요청했습니다.", "access_blocked")
    content = doc.select_one("div.job-content")
    root = content or doc.select_one(".jv_detail .user_content")
    tokens = html_tokens(root) if root is not None else []
    raw_text = "\n".join(value for value, _ in tokens)
    blocks = []
    headings = set()
    for header in content.select(".info-block__title, h2, h3, h4") if content else []:
        group = section_name(header.get_text(" ", strip=True))
        if not group:
            continue
        headings.add(group)
        if "info-block__title" in header.get("class", []):
            block = header.parent
            header.decompose()
            rows = text_lines(block).splitlines()
        else:
            rows = []
            for sibling in header.find_next_siblings():
                if sibling.name in {"h2", "h3", "h4"}:
                    break
                rows.extend(text_lines(sibling).splitlines())
        if rows:
            blocks.append([group, rows])
    if not blocks and root is not None:
        blocks = classify(tokens)
        headings.update(name for value, _ in tokens if (name := body_label(value)))
    candidates = saramin_images(root) if root is not None else []
    issue = None
    if root is not None and (role_matrix(root) or len(root.select("#template_recruitment_field .job-item")) > 1):
        blocks = []
        issue = {"code": "role_unresolved", "reason": "모집분야별 업무와 조건을 안전하게 분리하지 못했습니다."}
    if not {"주요업무", "필수조건"} <= {name for name, rows in blocks if rows} and issue is None:
        embedded = root.select_one("iframe, object") if root is not None else None
        if len(raw_text) >= 45:
            issue = {"code": "classification_partial" if blocks else "classification_unavailable",
                     "reason": "원문 텍스트를 확보했지만 업무와 필수조건을 모두 분류하지 못했습니다."}
        elif candidates:
            issue = {"code": "image_only", "reason": "상세요강이 본문 이미지로 게시되었습니다."}
        elif embedded:
            issue = {"code": "embedded_content", "reason": "상세요강의 별도 프레임·첨부 본문을 확보하지 못했습니다."}
        else:
            issue = {"code": "body_not_found", "reason": "공개 상세에 지원하는 본문 영역 또는 텍스트가 없습니다."}
        if not allow_partial:
            legacy_image = root is not None and root.select_one("img, iframe, object") and not blocks
            raise FetchError(issue["reason"], "document_required" if legacy_image else "extraction_failed")
    def selected(selector):
        node = doc.select_one(selector)
        return node.get_text(" ", strip=True) if node else ""
    fields = {}
    for dl in doc.select(".jv_summary dl"):
        label, value = dl.select_one("dt"), dl.select_one("dd")
        if label and value:
            for control in value.select("button, .toolTip, script"):
                control.decompose()
            fields[label.get_text(strip=True)] = value.get_text(" ", strip=True)
    preferred = next((rows for group, rows in blocks if group == "우대사항"), [])
    if preferred and all(key(q).rstrip(".") in {"없음", "해당없음", "미기재"} for q in preferred):
        preferred_state = "not_listed"
    elif preferred:
        preferred_state = "found"
    elif (content and content.select_one("#template_recruitment_field") and not fields.get("우대사항")
          and "우대사항" not in headings and {"주요업무", "필수조건"} <= headings):
        preferred_state = "not_listed"
    else:
        preferred_state = "unknown"
    closed = any(re.fullmatch(r"(?:접수\s*마감|마감된 공고(?:입니다)?)\.?", n.get_text(" ", strip=True))
                 for n in doc.select(".jv_header .btn_apply, .jv_howto .status, .jv_howto .btn_apply"))
    return {"title": selected(".jv_header .tit_job"), "company": selected(".jv_header .company"),
            "location": fields.get("근무지역", ""), "employment": fields.get("근무형태", ""),
            "deadline": selected(".jv_howto dt.end + dd"), "sections": blocks,
            "raw_text": raw_text[:20000], "raw_truncated": len(raw_text) > 20000,
            "images": candidates if issue else [], "closed": closed, "preferred": preferred_state, "issue": issue}


def catalog_row(platform, identifier, data, *, allow_partial=False):
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ValueError("공고 ID 형식이 올바르지 않습니다.")
    title, company, location, deadline, employment = (
        line(data.get(f)) for f in ("title", "company", "location", "deadline", "employment")
    )
    missing = [name for name, value in (("제목", title), ("기업", company), ("국내 근무지역", location
               if REGION.match(location) and not re.search(r"해외|외국", location) else "")) if not value]
    if missing:
        raise FetchError("확인하지 못한 공고 기본정보: " + ", ".join(missing), "metadata_unverified")
    if any(len(value) > 300 for value in (title, company, location, deadline, employment)):
        raise FetchError("공고 기본정보가 너무 깁니다.", "size_limit")
    source = (f"{SARAMIN}/zf_user/jobs/view?rec_idx={identifier}" if platform == "사람인"
              else f"{JOBKOREA}/Recruit/GI_Read/{identifier}")
    groups = {"직무명": {title: title}, "회사": {company: company}, "공고번호": {identifier: identifier},
              "근무지역": {location: location}}
    for name, value in (("마감", deadline), ("근무조건", employment)):
        if value:
            groups[name] = {value: value}
    for name, values in data.get("sections", classify(data.get("tokens", []))):
        name = section_name(name) if isinstance(name, str) else None
        if not name or not isinstance(values, list):
            continue
        group = groups.setdefault(name, {})
        for v in values:
            if quote := line(v):
                # A colon inside a requirement is part of the quote, not a new section.
                field = re.split(r"[:：]", quote, maxsplit=1)[0].strip().lstrip("•·*-").strip()
                if name in {"주요업무", "필수조건", "우대사항"} and field in {"경력", "기술·도구"}:
                    quote = "ㆍ " + quote
                group.setdefault(key(quote), quote)
    if platform == "사람인" and "모집분야" not in groups and (roles := repeated_role_headings(groups)):
        groups["모집분야"] = {r: r for r in roles}
    body = "\n".join(f"## {name}\n" + "\n".join(values.values()) for name, values in groups.items() if values)
    if len(body) > 20000:
        raise FetchError("공고 본문이 분석 한도를 넘습니다.", "size_limit")
    if not allow_partial and material_state(body) != "body_ready":
        raise FetchError("업무와 자격요건을 모두 검증할 수 없습니다.", "extraction_failed")
    return (uuid4(), platform, BOARD, identifier, title, company, None, location, deadline or None,
            source, None, body, True, [], None, employment or None, None)


async def saramin_page(url):
    try:
        async with asyncio.timeout(12):
            redirect, raw, charset = await get_bytes(url)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FetchError("사람인 사이트 응답 시간이 초과되었습니다.", "timeout") from exc
    except (OSError, httpx.HTTPError) as exc:
        raise FetchError("사람인 사이트에 연결하지 못했습니다.", "network_failed") from exc
    if redirect:
        code = "access_blocked" if re.search(r"auth|login|captcha", redirect.path, re.I) else "unexpected_redirect"
        raise FetchError("사람인 공개 주소의 이동은 따르지 않습니다.", code)
    return raw, charset


async def collect_saramin(limit, keyword):
    async for event in saramin_events(limit, keyword):
        if event["type"] == "result":
            try:
                yield catalog_row("사람인", event["id"], event["data"])
            except FetchError as exc:
                print(f"사람인 {event['id']}: [{exc.code}] {exc}", file=sys.stderr)
        if event["type"] == "issue":
            print(f"사람인 {event.get('id', '')}: [{event['code']}] {event['reason']}", file=sys.stderr)


async def saramin_events(limit, keyword):
    listing = (public_url(SARAMIN + "/zf_user/search/recruit").copy_merge_params({"searchword": keyword}) if keyword
               else public_url(SARAMIN + "/zf_user/jobs/list/job-category"))
    raw, charset = await saramin_page(listing)
    ids = await asyncio.to_thread(saramin_ids, raw, charset, listing)
    yield {"type": "found", "count": len(ids)}
    if not ids and not keyword:
        raise FetchError("공개 목록에서 상세 링크를 찾지 못했습니다.", "extraction_failed")
    for identifier in ids[:limit]:
        await asyncio.sleep(PAUSE)
        yield {"type": "attempt", "id": identifier}
        try:
            raw, charset = await saramin_page(public_url(f"{SARAMIN}/zf_user/jobs/view?rec_idx={identifier}"))
            yield {"type": "result", "id": identifier,
                   "data": await asyncio.to_thread(saramin_detail, raw, charset, allow_partial=True)}
        except FetchError as exc:
            yield {"type": "issue", "id": identifier, "code": exc.code, "reason": str(exc)}
            if exc.code in {"access_blocked", "rate_limited"}:
                break


def save_rows(rows, platform):
    from app import db, migrate

    migrate()
    with db() as conn:
        sync_rows(conn, rows, BOARD, False, platform)
        saved = conn.execute("""SELECT id,external_id,source_url FROM catalog_postings
                              WHERE platform=%s AND board=%s AND external_id=ANY(%s) ORDER BY external_id""",
                             (platform, BOARD, [row[3] for row in rows])).fetchall()
    for row in saved:
        print(f"{platform} {row['external_id']} {row['source_url']} /#catalog/{row['id']} body_ready")
    print(f"{platform}: saved={len(saved)} body_ready={len(saved)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("saramin", "jobkorea"))
    parser.add_argument("--limit", type=int, choices=range(1, MAX_BATCH + 1), default=4)
    parser.add_argument("--keyword", default="")
    args = parser.parse_args()
    label = "사람인" if args.platform == "saramin" else "잡코리아"
    try:
        if len(args.keyword) > 60:
            raise ValueError("검색어 길이 한도를 넘었습니다.")
        if args.platform == "saramin":
            async def collect():
                return [row async for row in collect_saramin(args.limit, args.keyword)]
            rows = asyncio.run(collect())
        else:
            # From the local Chrome collector only; no web API accepts this payload.
            payload = json.loads(sys.stdin.read(200001))
            if not isinstance(payload, list) or len(payload) > MAX_BATCH:
                raise ValueError("잡코리아 로컬 수집 배치 형식이 올바르지 않습니다.")
            rows = []
            for entry in payload:
                try:
                    rows.append(catalog_row(label, entry["id"], entry))
                except FetchError as exc:
                    print(f"{label} {entry['id']}: [{exc.code}] {exc}", file=sys.stderr)
        if not rows:
            raise FetchError("저장할 본문 확보 공고가 없습니다.", "no_body_ready")
        save_rows(rows, label)
    except (FetchError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"{label} [{getattr(exc, 'code', 'invalid_response')}] {exc} (기존 목록 유지)\n")


if __name__ == "__main__":
    main()
