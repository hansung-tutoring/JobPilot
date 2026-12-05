"""Retrieve static job descriptions from public HTTPS, with no ambient credentials."""
import asyncio
import ipaddress
import json
import re
import socket

import httpx
from bs4 import BeautifulSoup
import alio
from document_input import MAX_FILE
from sections import HEADINGS, OMITTED, describe, key, index_sections


MAX_BYTES = 1024 * 1024
HTML_LIMITS = {"www.saramin.co.kr": 2 * MAX_BYTES, "www.jobkorea.co.kr": 2 * MAX_BYTES,
               alio.HOST: 2 * MAX_BYTES}
MAX_REDIRECTS = 3
TOTAL_SECONDS = 12
REDIRECTS = {301, 302, 303, 307, 308}
AUTO_HOSTS = {"jobs.lever.co", "jobs.eu.lever.co"}
PLATFORMS = {
    "wanted.co.kr": "원티드",
    "saramin.co.kr": "사람인",
    "jobkorea.co.kr": "잡코리아",
}
MANUAL_REASONS = {
    "원티드": "원티드 공고는 무단 크롤링 제한 고지에 따라 자동 수집을 보류합니다. 접근 오류가 아닙니다. 원문을 열고 같은 공고의 자료를 추가하세요.",
}
CATALOG_ONLY = {"사람인", "잡코리아"}


def platform(url):
    host = url.host
    if host == alio.HOST:
        return "잡알리오"
    return next((label for root, label in PLATFORMS.items()
                 if host == root or host.endswith("." + root)), "기타")


class FetchError(ValueError):
    """A reason that can be displayed next to the paste fallback."""

    def __init__(self, message, code="invalid_response"):
        super().__init__(message)
        self.code = code


def public_url(value: str) -> httpx.URL:
    if len(value) > 2048 or any(ord(c) < 33 or ord(c) == 127 or c == "\\" for c in value):
        raise FetchError("공개 HTTPS 공고 주소를 확인하세요.")
    try:
        url = httpx.URL(value)
        host = url.raw_host.decode("ascii")
        port = url.port
    except (httpx.InvalidURL, ValueError) as exc:
        raise FetchError("공고 주소 형식을 확인하세요.") from exc
    if url.scheme != "https" or port not in (None, 443) or url.userinfo:
        raise FetchError("로그인 정보가 없는 HTTPS 기본 포트 주소만 가져올 수 있습니다.")
    if (not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", host)
            or host.endswith((".local", ".localhost", ".internal", ".home.arpa"))):
        raise FetchError("공개 도메인의 공고 주소를 입력하세요.")
    return url.copy_with(fragment=None)


def public_ip(value):
    ip = ipaddress.ip_address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or value == "168.63.129.16":
        return False
    if ip.version == 6:
        return (ip in ipaddress.ip_network("2000::/3") and not ip.sixtofour
                and not ip.teredo and not ip.ipv4_mapped)
    return True


async def destination(url):
    records = await asyncio.get_running_loop().getaddrinfo(
        url.raw_host.decode(), 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    addresses = [record[4][0] for record in records]
    if not addresses or not all(public_ip(ip) for ip in addresses):
        raise FetchError("이 주소의 네트워크 목적지에는 연결할 수 없습니다.", "unsafe_destination")
    return next((ip for ip in addresses if ":" not in ip), addresses[0])


def text_lines(node):
    for unwanted in node.select("script, style, form, nav, noscript, [hidden], [aria-hidden=true]"):
        unwanted.decompose()
    for tr in node.find_all("tr"):
        cells = tr.find_all(["td","th"], recursive=False)
        if len(cells) == 2 and key(cells[0].get_text(strip=True)) in HEADINGS:
            tr.replace_with("\n" + cells[0].get_text(strip=True) + ": " + cells[1].get_text(" ",strip=True) + "\n")
    for cell in node.find_all(["td", "th"]):
        if cell.find_next_sibling(["td", "th"]):
            cell.append(" | ")
    for heading in node.find_all(["h2","h3","h4","h5","h6"]):
        heading.insert(0, "## ")
    for block in node.find_all(["p", "li", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "dt", "dd"]):
        block.insert_before("\n")
        block.insert_after("\n")
    return "\n".join(clean for line in node.get_text().splitlines() if (clean := " ".join(line.split())))


def job_nodes(doc):
    nodes = []
    for script in doc.find_all("script", type="application/ld+json"):
        try:
            obj = json.loads(script.string or "")
        except (ValueError, RecursionError):
            continue
        pending = obj if isinstance(obj, list) else [obj]
        for entry in pending:
            if not isinstance(entry, dict):
                continue
            if isinstance(entry.get("@graph"), list):
                pending.extend(entry["@graph"])
            kinds = entry.get("@type")
            if kinds == "JobPosting" or isinstance(kinds, list) and "JobPosting" in kinds:
                nodes.append(entry)
    return nodes


def extract(html, charset=None, *, login_route=False):
    doc = BeautifulSoup(html, "html.parser", from_encoding=charset)
    jobs = job_nodes(doc)
    if len(jobs) > 1:
        raise FetchError("공고 여러 개가 있는 페이지입니다. 개별 공고 주소를 입력하세요.", "extraction_failed")
    job = jobs[0] if jobs else {}
    heading = doc.select_one(".posting-headline h2, h1")
    title = job.get("title") or (heading.get_text(" ", strip=True) if heading else "")
    title = title if isinstance(title, str) else ""
    detail = doc.select_one("article, main, [role=main]")
    blocks = doc.select("[data-qa=job-description], .section:has([data-qa=posting-requirements]), .job__description, #job_description")
    if detail and (job or any(key(h.get_text(strip=True)) in HEADINGS for h in detail.select("h2,h3,h4,dt"))):
        blocks = [detail]
    sources = ["\n".join(text_lines(block) for block in blocks)]
    if isinstance(job.get("description"), str):
        sources.append(text_lines(BeautifulSoup(job["description"], "html.parser")))
    fields = {"responsibilities":"주요업무","qualifications":"필수조건","skills":"기술·도구",
              "experienceRequirements":"경력","employmentType":"근무조건","validThrough":"마감","jobBenefits":"복리후생"}
    for field, section in fields.items():
        value = job.get(field, [])
        values = [v for v in (value if isinstance(value,list) else [value]) if isinstance(v,str)]
        if values:
            sources.append(section + "\n" + text_lines(BeautifulSoup("\n".join(values), "html.parser")))
    organization = job.get("hiringOrganization")
    if isinstance(organization, dict) and isinstance(organization.get("name"), str):
        sources.append("회사: " + organization["name"])
    location = job.get("jobLocation")
    for place in location if isinstance(location,list) else [location]:
        address = place.get("address") if isinstance(place,dict) else None
        if isinstance(address,dict):
            address = " ".join(str(address[k]) for k in ("addressRegion","addressLocality","streetAddress") if address.get(k))
        if isinstance(address,str) and address:
            sources.append("근무지역: " + address)
    merged = {}
    for source in sources:
        for section, rows in index_sections("## 기타\n" + source).items():
            bucket = merged.setdefault(section, {})
            for row in rows:
                if key(row["quote"]) != key(title):
                    bucket.setdefault(key(row["quote"]), row["quote"])
    classified = {k for s, bucket in merged.items() if s != "기타" for k in bucket}
    if "기타" in merged:
        merged["기타"] = {k:v for k,v in merged["기타"].items() if k not in classified}
    body = "\n".join("\n".join(["## " + s, *bucket.values()]) for s,bucket in merged.items() if bucket)
    if any(key(line.removeprefix("## ")) in OMITTED for source in sources for line in source.splitlines()):
        body += "\n본문 일부 생략"
    if len(body.strip()) < 80:
        if login_route and doc.select_one("form input[type=password]"):
            raise FetchError("로그인이 필요한 주소로 이동했습니다.", "access_blocked")
        if doc.select_one('iframe[src$=".pdf" i], a[href$=".pdf" i], object[type="application/pdf"]'):
            raise FetchError("PDF 첨부 공고입니다. 문서로 보완할 수 있습니다.", "document_required")
        if doc.select_one("article img, main img, .job__description img") and not body.strip():
            raise FetchError("이미지가 있고 추출할 공고 본문이 부족합니다.", "document_required")
        if doc.select_one("script") and len(doc.get_text(" ", strip=True)) < 80:
            raise FetchError("스크립트 실행이 필요한 페이지여서 본문을 가져오지 못했습니다.", "extraction_failed")
        raise FetchError("정적 HTML에서 충분한 공고 본문을 찾지 못했습니다.", "extraction_failed")
    full = (((" ".join(title.split()) + "\n") if isinstance(title, str) and title.strip() else "") + body).replace("\x00", "")
    if len(full) > 20000:
        raise FetchError("본문이 20,000자를 넘습니다. 분석할 부분을 직접 붙여넣으세요.", "size_limit")
    return full.strip()


async def get_bytes(url, *, attachment=False, json_feed=False, image=False):
    ip = await destination(url)
    hostname = url.raw_host.decode()
    limit = 5 * MAX_BYTES if image else MAX_FILE if attachment else MAX_BYTES if json_feed else HTML_LIMITS.get(hostname, MAX_BYTES)
    if (not image and not attachment and not json_feed and hostname == "www.saramin.co.kr"
            and url.path in {"/zf_user/jobs/list/job-category", "/zf_user/search/recruit"}):
        limit = 3 * MAX_BYTES
    # The transport dials the numeric address; HTTP Host and TLS authenticate the original name.
    headers = {"Host": hostname, "Accept": "image/png,image/jpeg" if image else "*/*" if attachment else "application/json" if json_feed else "text/html", "Accept-Encoding": "identity",
               "User-Agent": "JobPilot/0.2 (job posting preview)"}
    async with httpx.AsyncClient(trust_env=False, timeout=12 if json_feed else 6, follow_redirects=False) as client:
        async with client.stream("GET", url.copy_with(host=ip), headers=headers,
                                 extensions={"sni_hostname": hostname}) as response:
            if response.status_code in REDIRECTS:
                location = response.headers.get("location")
                if not location:
                    raise FetchError("이동할 주소가 없는 리다이렉트입니다.")
                return public_url(str(url.join(location))), None, None
            if response.status_code in (401, 403):
                raise FetchError("사이트가 로그인을 요구하거나 자동 접근을 제한했습니다.", "access_blocked")
            if response.status_code == 429:
                raise FetchError("공고 사이트의 요청 횟수 제한에 도달했습니다.", "rate_limited")
            if response.status_code != 200:
                raise FetchError(f"공고 사이트가 HTTP {response.status_code}를 반환했습니다.", "http_error")
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if not image and not attachment and (mime == "application/pdf" or mime.startswith("image/")):
                raise FetchError("PDF 또는 이미지 공고입니다. 문서로 보완할 수 있습니다.", "document_required")
            allowed = ({"image/png", "image/jpeg"} if image else {"application/pdf", "application/octet-stream", "image/png", "image/jpeg"} if attachment
                       else {"application/json"} if json_feed else {"text/html", "application/xhtml+xml"})
            if mime not in allowed:
                raise FetchError("공고 출처의 응답 형식이 올바르지 않습니다.")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise FetchError("이 사이트의 압축 응답을 처리할 수 없습니다.")
            length = response.headers.get("content-length", "")
            if length.isascii() and length.isdecimal() and len(length) < 20 and int(length) > limit:
                raise FetchError("공고 페이지 또는 문서가 수집 크기 제한을 넘었습니다.", "size_limit")
            raw = bytearray()
            async for chunk in response.aiter_raw(chunk_size=32768):
                if len(raw) + len(chunk) > limit:
                    raise FetchError("공고 페이지 또는 문서가 수집 크기 제한을 넘었습니다.", "size_limit")
                raw.extend(chunk)
            return None, bytes(raw), response.charset_encoding


async def get_page(url):
    next_url, raw, charset = await get_bytes(url)
    if next_url:
        return next_url, None
    if url.host == alio.HOST:
        body = await asyncio.to_thread(alio.parse, raw, charset)
        if not body:
            raise FetchError("잡알리오 개별 공시를 찾지 못했습니다.", "extraction_failed")
        if len(body) > 20000:
            raise FetchError("공고 본문이 수집 글자 수 한도를 넘었습니다.", "size_limit")
        return None, {"body": body, "attachments": await asyncio.to_thread(alio.attachments, raw, charset)}
    login_route = bool(re.search(r"(?:^|/)(?:login|signin)(?:[/.-]|$)", url.path, re.I))
    return None, await asyncio.to_thread(extract, raw, charset, login_route=login_route)


def download_number(url):
    candidates = url.params.get_list("fileNo")
    if (url.host not in {"www.alio.go.kr", "alio.go.kr"} or url.path != "/download/download.json"
            or set(url.params.keys()) != {"fileNo"} or len(candidates) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,10}", candidates[0])):
        raise FetchError("공식 첨부 다운로드 주소가 허용된 형식이 아닙니다.")
    return candidates[0]


async def official_file(value):
    url = public_url(value)
    identifier = download_number(url)
    async with asyncio.timeout(9):
        for _ in range(MAX_REDIRECTS + 1):
            if download_number(url) != identifier:
                raise FetchError("다른 첨부로 이동해 다운로드하지 않았습니다.")
            next_url, raw, _ = await get_bytes(url, attachment=True)
            if not next_url:
                return raw
            url = next_url
    raise FetchError("첨부 이동 횟수 한도를 넘었습니다.")


async def fetch_posting(value, *, approved_only=False):
    try:
        async with asyncio.timeout(TOTAL_SECONDS):
            url = public_url(value)
            origin_id = alio.bohun_id(url)
            alio_id = alio.notice_id(url) or alio.BOHUN_NOTICES.get(origin_id)
            if alio_id:
                url = public_url(alio.canonical(alio_id))
            for _ in range(MAX_REDIRECTS + 1):
                label = platform(url)
                if alio_id and alio.notice_id(url) != alio_id:
                    raise FetchError("잡알리오가 다른 주소로 이동해 동일 공고를 확인하지 못했습니다.")
                if not alio_id and label in CATALOG_ONLY:
                    return {"source_url": str(url), "body": "", "manual": True, "platform": label,
                            "collection_state": "catalog_only", "reason_code": "catalog_only",
                            "reason": f"{label}은 저장된 카탈로그 공고 상세에서 분석할 수 있습니다."}
                if not alio_id and (label in MANUAL_REASONS or (approved_only and url.host not in AUTO_HOSTS)):
                    code = "integration_required" if label in MANUAL_REASONS else "unsupported_source"
                    reason = MANUAL_REASONS.get(label, "자동 수집을 지원하지 않는 공고 출처입니다.")
                    if url.host == alio.HOST:
                        reason = "잡알리오 목록이 아닌 개별 공고 상세 URL을 입력하세요."
                    elif url.host in alio.BOHUN_HOSTS:
                        reason = "이 기관 공고와 일치하는 잡알리오 상세 주소가 아직 확인되지 않았습니다."
                    return {"source_url": str(url), "body": "", "manual": True,
                            "collection_state": "policy_hold" if label in MANUAL_REASONS else "unsupported_source",
                            "platform": label, "reason_code": code, "reason": reason}
                next_url, body = await get_page(url)
                if next_url is None:
                    attachments = []
                    if isinstance(body, dict):
                        attachments, body = body["attachments"], body["body"]
                    if origin_id:
                        refs = index_sections(body).get("기관 공고 URL", [])
                        if not refs or alio.bohun_id(public_url(refs[0]["quote"])) != origin_id:
                            raise FetchError("잡알리오 공시의 기관 원문 주소와 입력한 공고가 일치하지 않습니다.")
                    return {"source_url": str(url), "body": body, "document": describe(body, method="url"),
                            "attachments": attachments}
                url = next_url
            raise FetchError("공고 주소의 리다이렉트 횟수가 너무 많습니다.")
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FetchError("공고 사이트 응답 시간이 초과되었습니다.", "timeout") from exc
    except (OSError, httpx.HTTPError, httpx.InvalidURL) as exc:
        raise FetchError("공고 사이트에 안전하게 연결할 수 없습니다. 주소를 확인하세요.", "network_failed") from exc
