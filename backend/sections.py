"""Index the user-confirmed text without changing its evidence line numbers."""
import re
from collections import OrderedDict

ALIASES = {
    "직무명": ["직무명", "포지션명", "job title"], "회사": ["회사", "회사명", "기업명"],
    "팀": ["팀", "소속팀", "부서"], "소개": ["회사 소개", "팀 소개", "포지션 상세", "회사소개", "about us", "about the role"],
    "주요업무": ["주요 업무", "담당업무", "업무 내용", "직무내용", "직무수행내용", "responsibilities", "what you'll do", "what you will do"],
    "필수조건": ["필수조건", "지원자격", "응시자격", "필수요건", "자격요건", "공통 자격요건", "필수 자격요건", "requirements", "qualifications", "minimum qualifications"],
    "우대사항": ["우대사항", "우대조건", "우대요건", "nice to have", "preferred qualifications", "plus if you have"],
    "경력": ["경력", "경력 요건"], "기술·도구": ["기술 스택", "기술 스택 • 툴", "기술·도구", "tools"],
    "근무지역": ["근무지역", "근무지", "location"], "근무조건": ["근무조건", "고용형태", "급여", "연봉"],
    "마감": ["마감", "마감일", "접수기간"], "제출물": ["제출물", "제출서류", "지원서류"],
    "접수상태": [], "기관 공고 URL": [], "공고번호": ["공시번호"], "모집인원": [], "직무분류": [], "공시 학력": [],
    "공고 안내": [], "결격사유": [],
    "모집분야": [],
    "채용절차": ["채용절차", "전형절차", "채용 과정"], "복리후생": ["복리후생", "혜택 및 복지", "benefits"],
}


def key(text):
    return re.sub(r"\s+", "", text.strip().lstrip("•·*- ").casefold())


HEADINGS = {key(name): section for section, names in ALIASES.items() for name in [section, *names]}
ABSENT = {"원문미기재", "해당없음", "없음", "미기재"}
OMITTED = {"상세정보더보기", "이하생략", "본문일부생략"}


def index_sections(body, *, deduplicate=True):
    groups = OrderedDict()
    seen = set()
    current = "기타"
    for n, raw in enumerate(body.splitlines(), 1):
        text = raw.strip()
        if not text:
            continue
        if key(text) in OMITTED:
            continue
        head, sep, rest = re.split(r"([:：])", text, maxsplit=1) if re.search("[:：]", text) else (text, "", "")
        heading = HEADINGS.get(key(head.strip("#[] ")))
        if heading or text.startswith("## "):
            current = heading or (text.removeprefix("## ").strip() if text.startswith("## ") else "기타")
            groups.setdefault(current, [])
            if not sep or not rest.strip():
                continue
            text = rest.strip()
        elif not groups and not text.startswith(("•", "-", "*")):
            groups["직무명"] = [{"line": n, "quote": text}]
            continue
        marker = (current, key(text))
        if not deduplicate or marker not in seen:
            groups.setdefault(current, []).append({"line": n, "quote": text})
            seen.add(marker)
    return groups


def entries(groups, section):
    rows = groups.get(section, [])
    if section == "우대사항":
        for i, row in enumerate(rows):
            if re.fullmatch(r"구\s*분\s*가\s*점\s*제\s*출\s*서\s*류", row["quote"].strip()):
                headings = [r for r in rows[:i] if r["quote"].lstrip().startswith("□")]
                if len(headings) >= 2 and all(r["quote"].lstrip().startswith(("□", "-", "※", "•")) for r in rows[:i]):
                    rows = headings
                break
    return [r for r in rows if key(r["quote"]) not in ABSENT
            and (section not in ("필수조건", "우대사항") or not is_notice(r["quote"]))]


def is_notice(text):
    value = text.strip().strip("[]")
    return (key(value) in HEADINGS or
            bool(re.match(r"^[※\s]*(?:기타\s*)?자세한\s*(?:내용|사항).*공고문.*(?:확인|참조)", value)) or
            bool(re.search(r"제한\s*없음\s*[.。]?$", value)))


def describe(body, original=None, method="paste"):
    groups = index_sections(body)
    baseline = index_sections(original) if original is not None else {}
    def augment(document):
        def infer(name, rows, pattern):
            if not document.get(name):
                found = [r for r in rows if re.search(pattern,r["quote"],re.I)]
                if found:
                    document[name] = found
        requirements = document.get("필수조건",[]) + document.get("우대사항",[])
        infer("경력",requirements,r"경력.*\d+\s*(?:[~～–-]\s*\d+)?\s*년")
        infer("기술·도구",requirements,r"도구|\b(?:Figma|Adobe|Java|Python|SQL)\b")
        infer("팀",document.get("직무명",[]),r"\[[^\]]+팀\]")
    augment(groups)
    augment(baseline)
    sections = []
    for name in dict.fromkeys([*groups, *ALIASES]):
        rows = groups.get(name, [])
        present = entries(groups, name)
        if present:
            same = [r["quote"] for r in rows] == [r["quote"] for r in baseline.get(name, [])]
            state = "수집됨" if method == "url" or (method == "url_edited" and same) else "사용자 입력"
        elif rows:
            state = "원문 미기재"
        else:
            state = "미확보"
        sections.append(dict(name=name, state=state, rows=rows))
    missing = [name for name in ("주요업무", "필수조건") if not groups.get(name)]
    if any(key(line) in OMITTED for line in body.splitlines()):
        missing.append("생략된 상세 정보")
    return {"sections": sections, "missing": missing, "partial": bool(missing)}
