"""Read public structured recruitment fields from JOB-ALIO detail pages."""
import re
from datetime import date
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup


HOST = "job.alio.go.kr"
LIST_URL = f"https://{HOST}/recruit.do"
PATHS = {"/recruitview.do", "/mobile2021/recruit/recruitView.do"}
BOHUN_HOSTS = {"bohun.or.kr", "www.bohun.or.kr"}
BOHUN_PATH = "/main/na/ntt/selectNttInfo.do"
# Verified against the original URL published on the corresponding JOB-ALIO notice.
BOHUN_NOTICES = {"187675": "302970"}


def notice_id(url):
    ids = url.params.get_list("idx")
    if url.host == HOST and url.path in PATHS and len(ids) == 1 and re.fullmatch(r"[1-9][0-9]{0,9}", ids[0]):
        return ids[0]
    return None


def bohun_id(url):
    if url.host not in BOHUN_HOSTS or url.path != BOHUN_PATH:
        return None
    for name, expected in (("bbsId", "1158"), ("bbsSysId", "main")):
        values = url.params.get_list(name)
        if values and values != [expected]:
            return None
    ids = url.params.get_list("nttSn")
    return ids[0] if len(ids) == 1 else None


def canonical(notice):
    return f"https://{HOST}/recruitview.do?idx={notice}"


def clean(node):
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def detail_lines(node):
    return [" ".join(line.split()) for value in node.stripped_strings for line in value.splitlines() if line.strip()]


DOMESTIC = set("전국 서울 부산 대구 인천 광주 대전 울산 세종 경기 강원 충북 충남 전북 전남 경북 경남 제주 전남광주".split())


def parse_list(html, charset=None, *, ongoing_only=True):
    doc = BeautifulSoup(html, "html.parser", from_encoding=charset)
    for table in doc.find_all("table"):
        headers = [clean(h) for h in table.select("thead th")]
        if not {"채용제목", "기관명", "근무지", "고용형태", "마감일", "상태"}.issubset(headers):
            continue
        rows = {}
        for tr in table.select("tbody > tr"):
            cells = tr.find_all("td", recursive=False)
            if len(cells) != len(headers):
                continue
            fields = dict(zip(headers, cells))
            link = fields["채용제목"].find("a", href=True)
            if not link or not link["href"].startswith("/recruitview.do?"):
                continue
            ids = parse_qs(urlsplit(link["href"]).query).get("idx", [])
            if len(ids) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", ids[0]):
                continue
            state = clean(fields["상태"]).replace(" ", "")
            if ongoing_only and state != "진행중":
                continue
            place = clean(fields["근무지"])
            if not set(re.split(r"[,/·\s]+", place)).issubset(DOMESTIC):
                continue
            title, company = clean(fields["채용제목"]), clean(fields["기관명"])
            match = re.match(r"^(20\d{2}|\d{2})\.(\d{2})\.(\d{2})(?!\d)", clean(fields["마감일"]))
            if not title or not company or not match:
                continue
            y, m, d = map(int, match.groups())
            try:
                deadline = date(y if y >= 2000 else y + 2000, m, d)
            except ValueError:
                continue
            rows[ids[0]] = dict(title=title, company=company, location=place, deadline=deadline.isoformat(), open=state == "진행중",
                                employment=clean(fields["고용형태"]))
        return rows
    return None


def attachments(html, charset):
    doc = BeautifulSoup(html, "html.parser", from_encoding=charset)
    candidates = []
    for row in doc.select("#contentRV #tab-3 tr"):
        label = clean(row.find("th"))
        if label not in ("공고문", "직무기술서"):
            continue
        for link in row.select("a[href]"):
            name = clean(link)
            if name.lower().endswith((".pdf", ".png", ".jpg", ".jpeg", ".hwp", ".hwpx")):
                candidates.append({"url": link["href"], "kind": label, "name": name})
                break
    return candidates[:2]


def parse(html, charset):
    doc = BeautifulSoup(html, "html.parser", from_encoding=charset)
    detail = doc.select_one("#contentRV")
    if detail is None:
        return None
    title = clean(detail.select_one(".topInfo .titleH2"))
    organization = clean(detail.select_one(".topInfo h2"))
    if not title or not organization:
        return None

    rows = [title, f"회사: {organization}"]
    roles = list(dict.fromkeys(clean(node) for node in detail.select("#tab-2 .interviewName") if clean(node)))
    if len(roles) > 1:
        rows.extend(["## 모집분야", *roles])
    if detail.select_one(".topInfo .end .recruitvEnd"):
        rows.append("접수상태: 마감")
    link = detail.select_one(".topInfo .infoLink a[href]")
    if link:
        href = link["href"]
        if href.startswith("https://") and len(href) <= 2048 and not any(c.isspace() for c in href):
            rows.append(f"기관 공고 URL: {href}")

    fields = {}
    for row in detail.select(".detailTxt tbody tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        for name, value in zip(cells[::2], cells[1::2]):
            if name.name == "th" and value.name == "td":
                fields.setdefault(clean(name), clean(value))
    for label, section in (("근무지", "근무지역"), ("고용형태", "근무조건"),
                           ("채용구분", "경력"), ("채용인원", "모집인원"),
                           ("표준직무(NCS)", "직무분류"), ("학력정보", "공시 학력"),
                           ("채용기간", "접수기간")):
        if fields.get(label):
            rows.append(f"{section}: {fields[label]}")

    tab = detail.select_one("#tab-1")
    headings = {"응시자격": "필수조건", "우대내용": "우대사항", "결격사유": "결격사유",
                "전형절차/방법": "채용절차", "주요업무": "주요업무", "직무내용": "주요업무"}
    sections = {}
    if tab:
        for heading in tab.find_all("h4"):
            section = headings.get(clean(heading))
            if section:
                content = []
                for sibling in heading.find_next_siblings():
                    if sibling.name == "h4":
                        break
                    content.extend(detail_lines(sibling))
                sections.setdefault(section, []).extend(content)
    if not sections.get("우대사항") and fields.get("우대조건"):
        sections["우대사항"] = [fields["우대조건"]]
    for section in ("필수조건", "우대사항"):
        values = sections.get(section, [])
        conditions = []
        for item in values:
            condition, separator, note = item.partition("※")
            if separator and re.match(r"\s*(?:기타\s*)?자세한\s*사항은", note) and "참조" in note:
                sections.setdefault("공고 안내", []).append("※" + note)
                if condition.strip():
                    conditions.append(condition.strip())
            else:
                conditions.append(item)
        if section in sections:
            sections[section] = conditions
    for section, items in sections.items():
        if items:
            rows.extend([f"## {section}", *items])
    return "\n".join(rows).replace("\x00", "")
