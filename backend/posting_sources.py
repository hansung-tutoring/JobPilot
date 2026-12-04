"""Assemble evidence-backed, versioned inputs for the existing comparison engine."""
import re
from collections import defaultdict
from datetime import date

from sections import HEADINGS, OMITTED, index_sections, is_notice, key


GROUPS = ("필수조건", "우대사항", "주요업무")
IDENTITY = ("회사", "공고번호", "직무명")
DOCUMENT_FIELDS = (*GROUPS, "마감", "제출물", "채용절차")
SCOPED = re.compile(r"^(?:[•·*-]\s*)?((?:기간제|계약직|정규직|공무직|보건직|기술직|모집분야)[^:：]{0,45}?\([^()]{1,28}\))\s*[:：]\s*(.*)$")
COMMON = re.compile(r"^\s*(?:##\s*)?[\[【(□■○•-]?\s*(?:공통|전체)(?:\s*(?:사항|조건|자격요건|지원자격|업무))?\s*[\]】)]?\s*[:：]?\s*$")
UNRESOLVED_ROLES = re.compile(r"(?:직군|직렬|직무|모집\s*분야|채용\s*분야)별\s*(?:상이|다름|별도|지원\s*자격|자격\s*요건|응시\s*자격|주요\s*업무)")
ROLE_NUMBER = re.compile(r"\(연번\s*(\d{1,3})(?:\s*[~～–-]\s*(\d{1,3}))?\)")
NUMBERED_NAME = re.compile(r"^연번\s*(\d{1,3})\s*[.]")
DATE_RE = re.compile(r"(?<!\d)(?:(20\d\d|\d\d)[.\s/-]+)?(\d{1,2})[.\s/-]+(\d{1,2})(?!\d)")
JD_CONTEXT = re.compile(
    r"^(?:[□■○◦•·-]\s*)?(?:필요\s*(?:지식|기술|능력)|직무\s*수행\s*태도|"
    r"직업\s*기초\s*능력|자격\s*사항|참고\s*사이트)(?=$|\s|[:：])"
)


def url_source(body, url, name="URL 본문"):
    return {"id": "url", "name": name, "kind": name, "format": "html",
            "url": url, "pages": [{"number": None, "method": "text", "complete": True, "text": body}]}


def reviewed_ocr_text(body, image):
    source = url_source(body, image["url"], "원본 이미지 대조 텍스트")
    found = defaultdict(list)
    for page in image["pages"]:
        for n, value in enumerate(page["text"].splitlines(), 1):
            boxes = page.get("line_regions", [])
            found[clean_identity(value)].append({"page": page["number"], "line": n,
                                                "image_region": boxes[n-1] if n <= len(boxes) else None})
    source["ocr_matches"] = {}
    for n, line in enumerate(body.splitlines(), 1):
        marker = clean_identity(line)
        if len(marker) >= 5 and len(found.get(marker, [])) == 1:
            source["ocr_matches"][str(n)] = found[marker][0]
    return source


def table_duties(lines):
    # HWP-exported tables can center the row label vertically instead of putting it first.
    anchors = [i for i, line in enumerate(lines) if re.match(r"^\s*직무\s*수행\s{2,}[-○]", line)]
    if not anchors:
        return {}
    anchor = anchors[0]
    start = next((i + 1 for i in range(anchor - 1, -1, -1)
                  if re.match(r"^\s*(?:전공|학력|교육요건)\s{2,}", lines[i])), anchor)
    core, seen = {}, set()
    for i in range(start, len(lines)):
        cell = re.sub(r"^\s*내용\s{2,}", "", lines[i].strip())
        if re.match(r"^\s*필요\s*(?:지식|기술)\s{2,}", lines[i]):
            break
        marker = re.match(r"^\s*○\s*(\([^()]+\))\s+(.+)$", cell)
        if marker:
            if marker[1] in seen and i > anchor:
                break
            seen.add(marker[1])
            core[i] = cell.strip()
    return core


def extract_rows(source):
    if source.get("review_only"):
        return defaultdict(list), set(), True
    raw, positions = [], []
    for page in source["pages"]:
        page_lines = page["text"].splitlines()
        duties = table_duties(page_lines) if source["kind"] == "직무기술서" else {}
        submission = False
        after_deadline = False
        for n, value in enumerate(page_lines, 1):
            line = " ".join(value.replace("\x00", "").split())
            if not line:
                raw.append("")
                positions.append(dict(name=source["name"], page=page["number"], line=n,
                                      ocr=page["method"] == "ocr", url=source["url"], source_id=source["id"]))
                continue
            deadline_continuation = after_deadline
            after_deadline = False
            # Layout PDF tables put a field or heading in the first column.
            if page["number"] is not None:
                fields = re.split(r"\s{2,}", value.strip(), maxsplit=1)
                if len(fields) == 2 and key(fields[0].strip("[]")) in HEADINGS:
                    line = fields[0] + ": " + fields[1].strip()
                    after_deadline = source["kind"] == "공고문" and HEADINGS[key(fields[0].strip("[]"))] == "마감"
                elif source["kind"] == "직무기술서":
                    marker = re.match(r"^(?:[□■○•]\s*)?(직무\s*수행\s*내용|주요\s*업무|담당\s*업무)\s+(.+)$", line)
                    if marker:
                        line = "주요업무: " + marker[2]
                    elif JD_CONTEXT.match(line):
                        line = "공고 안내: " + line
                elif source["kind"] == "공고문":
                    label = re.sub(r"^(?:[□■○•]\s*|\d+\.\s+)", "", line).strip()
                    field = re.match(r"^(?:접수기간|마감일)\s*[:：]\s*(.+)$", label)
                    if field:
                        line = "마감: " + field[1]
                        submission = False
                        after_deadline = True
                    elif label in ("제출서류", "제출물", "지원서류"):
                        line = "## 제출물"
                        submission = True
                    elif label == "전형절차":
                        line = "## 채용절차"
                        submission = False
                    elif re.match(r"^[□■]|\d+\.\s", line) or (submission and line.startswith("•")):
                        if key(label) in HEADINGS:
                            line = "## " + HEADINGS[key(label)]
                        else:
                            line = "공고 안내: " + line
                        submission = False
                    elif submission and re.match(r"^[①②③④⑤]", line):
                        line = "제출물: " + line
                    elif deadline_continuation:
                        if re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d(?:\s*까지)?", line):
                            line = "마감: " + line
                            after_deadline = True
                        elif key(label) in HEADINGS:
                            line = "## " + HEADINGS[key(label)]
                        else:
                            line = "공고 안내: " + line
            if n - 1 in duties:
                line = "주요업무: " + duties[n - 1]
            elif duties:
                # Unrelated columns or continuation text must not inherit the duty heading.
                line = "" if value.strip() and n > 1 else line
            raw.append(line)
            positions.append(dict(name=source["name"], page=page["number"], line=n,
                                  ocr=page["method"] == "ocr", url=source["url"], source_id=source["id"]))
    groups = index_sections("\n".join(raw), deduplicate=False)
    found = defaultdict(list)
    roles = {row["quote"] for row in groups.get("모집분야", []) if 1 <= len(row["quote"]) <= 80}
    role_prefixes = sorted(roles, key=len, reverse=True)
    numbered = {int(match[1]): name for name in roles if (match := NUMBERED_NAME.match(name))}
    for section, values in groups.items():
        active_roles = ()
        common = False
        previous_line = 0
        for entry in values:
            if section in GROUPS:
                for marker in raw[previous_line:entry["line"] - 1]:
                    if COMMON.fullmatch(marker):
                        active_roles, common = (), True
                    elif marker.startswith("## ") or (marker and key(marker.strip("[]")) in HEADINGS):
                        active_roles, common = (), False
            previous_line = entry["line"]
            text = entry["quote"]
            if section in GROUPS:
                scoped = SCOPED.match(text)
                if scoped:
                    role = scoped[1].strip()
                    active_roles = (role,)
                    roles.add(role)
                    common = False
                    text = scoped[2].strip()
                elif COMMON.fullmatch(text) or re.fullmatch(r"<[^<>]{1,35}\[공통\]>", text):
                    active_roles, common = (), True
                    continue
                elif re.match(r"^\[\s*\(연번", text) and text.rstrip().endswith("]"):
                    matches = ROLE_NUMBER.findall(text)
                    indices = {n for first, last in matches
                               for n in range(int(first), min(int(last or first), int(first) + 99) + 1)}
                    active_roles = tuple(numbered[n] for n in sorted(indices)) if indices and indices <= numbered.keys() else ()
                    common = False
                    continue
                else:
                    for name in role_prefixes:
                        match = re.match(r"^[•·□■\s]*\[?" + re.escape(name) + r"(?:\]\s*[:：]?|\s*[:：]|$)\s*(.*)$", text)
                        if match:
                            active_roles, common = (name,), False
                            text = match[1].strip()
                            break
                    else:
                        if re.fullmatch(r"(?:\[[^\]]{1,100}\]|<[^<>]{1,50}>)", text):
                            active_roles, common = (), False
                            continue
                        if UNRESOLVED_ROLES.search(text):
                            active_roles, common = (), False
                if not text:
                    continue
                # Notices remain attributable but never become report conditions.
                target = "공고 안내" if is_notice(text) else section
            else:
                target = section
            origin = positions[entry["line"] - 1]
            if match := source.get("ocr_matches", {}).get(str(origin["line"])):
                origin = origin | match | {"ocr": True}
            found[target].extend(dict(quote=text, role=role, common=common, origin=origin)
                                 for role in active_roles or (None,))
    return found, roles, any(key(line) in OMITTED for line in raw)


def clean_identity(value):
    return re.sub(r"[^가-힣a-z0-9]", "", value.casefold())


def identity(source):
    groups, roles, _ = extract_rows(source)
    return {**{name: clean_identity(groups[name][0]["quote"]) for name in IDENTITY if groups[name]},
            "roles": {clean_identity(role) for role in roles}}


def compatibility(baseline, document):
    left, right = identity(baseline), identity(document)
    for name in ("회사", "공고번호"):
        if left.get(name) and right.get(name) and left[name] != right[name]:
            return "different"
    if left["roles"] and right["roles"] and not (left["roles"] & right["roles"]):
        return "different"
    if left.get("공고번호") and left["공고번호"] == right.get("공고번호"):
        return "verified"
    # A standalone job description often lacks the original posting number and dates.
    # A title match alone never authorizes cross-cycle merges.
    dates_left = {d for r in extract_rows(baseline)[0]["마감"] if (d := deadline(r["quote"]))}
    dates_right = {d for r in extract_rows(document)[0]["마감"] if (d := deadline(r["quote"]))}
    if (left.get("회사") and left["회사"] == right.get("회사") and left.get("직무명")
            and left["직무명"] == right.get("직무명") and dates_left & dates_right):
        return "verified"
    return "unverified"


def deadline(value):
    latest = None
    year = None
    text = re.sub(r"년\s*|월\s*", ".", value).replace("일", "")
    for hit in DATE_RE.finditer(text):
        if hit[1]:
            year = int(hit[1]) if len(hit[1]) == 4 else 2000 + int(hit[1])
        if year is None:
            continue
        try:
            latest = date(year, int(hit[2]), int(hit[3])).isoformat()
        except ValueError:
            pass
    if latest:
        return latest
    if re.search(r"채용\s*시\s*마감", value):
        return "채용시마감"
    return "상시채용" if re.search(r"상시\s*채용", value) else None


def condition_conflicts(picked, role, result, correction_urls):
    comparable = defaultdict(list)
    for section in ("필수조건", "우대사항"):
        for row in picked.get(section, []):
            if not row["role"] or row["role"] == role:
                text = key(row["quote"]).rstrip(".。")
                shape = re.sub(r"\d+(?=일|개월|년|점|시간)", "#", text)
                comparable[shape].append((section, text, row))
    excluded = set()
    for values in comparable.values():
        if len({row["origin"]["source_id"] for _, _, row in values}) < 2:
            continue
        if len({(section, text) for section, text, _ in values}) < 2:
            continue
        corrected = [(section, text) for section, text, row in values if row["origin"]["url"] in correction_urls]
        if corrected and len(set(corrected)) == 1:
            excluded.update(id(row) for section, text, row in values if (section, text) != corrected[0])
        else:
            field = "필수조건" if any(section == "필수조건" for section, _, _ in values) else "우대사항"
            result["conflicts"].append({"field": field, "values": [row for _, _, row in values]})
            excluded.update(id(row) for _, _, row in values)
    for section in ("필수조건", "우대사항"):
        picked[section] = [row for row in picked.get(section, []) if id(row) not in excluded]


def assemble(sources, role=None):
    picked, roles, omissions, covered = defaultdict(list), set(), False, set()
    suspected_roles = False
    result = {"origins": {}, "conflicts": [], "roles": [], "role": role}
    for source in sources:
        groups, local_roles, local_omission = extract_rows(source)
        roles.update(local_roles)
        omissions |= local_omission or any(not p["complete"] for p in source["pages"]) or bool(source.get("limit_reason"))
        suspected_roles |= any(UNRESOLVED_ROLES.search(p["text"]) for p in source["pages"])
        for section, rows in groups.items():
            if not rows:
                continue
            if section in (*IDENTITY, "접수상태") and picked[section]:
                continue
            if source["kind"] == "직무기술서" and (section == "필수조건" or
                    section in ("우대사항", "마감", "접수상태") and picked[section]):
                continue
            if section == "주요업무" and source["format"] != "html":
                if any(not p["complete"] for p in source["pages"]):
                    omissions = True
            picked[section].extend(rows)
            if section in DOCUMENT_FIELDS:
                covered.add(source["id"])

    result["roles"] = sorted(roles)
    result["role_required"] = len(roles) > 1 and role not in roles
    result["role"] = role if role in roles else next(iter(roles)) if len(roles) == 1 else None
    result["role_unresolved"] = False
    if len(roles) > 1 or suspected_roles:
        for section in GROUPS:
            original = picked.get(section, [])
            picked[section] = [r for r in original if r["common"] or r["role"] == result["role"] and r["role"] is not None]
            if any(not r["common"] and not r["role"] for r in original):
                result["role_unresolved"] = True
        result["role_unresolved"] |= suspected_roles and not roles
        omissions |= result["role_required"] or result["role_unresolved"]
    correction_urls = {s["url"] for s in sources if s.get("official_correction") and s["url"]}
    condition_conflicts(picked, result["role"], result, correction_urls)
    date_rows = picked.get("마감", [])
    dated = [(deadline(r["quote"]), r) for r in date_rows]
    explicit_times = {m[-1] for d, r in dated if d and (m := re.findall(r"\b\d{1,2}:\d{2}\b", r["quote"]))}
    if len({d for d, _ in dated if d}) > 1 or len(explicit_times) > 1:
        corrections = [(d, r) for d, r in dated if d and r["origin"]["url"] in correction_urls]
        if corrections and len({d for d, _ in corrections}) == 1:
            picked["마감"] = [corrections[0][1]]
        else:
            result["conflicts"].append({"field": "마감", "values": date_rows})
            picked.pop("마감", None)
    elif explicit_times:
        date_rows.sort(key=lambda row: not bool(re.search(r"\b\d{1,2}:\d{2}\b", row["quote"])))

    title = picked.get("직무명", [])
    lines = [title[0]["quote"] if title else next((s["name"] for s in sources if s["format"] != "html"), "채용공고")]
    if title:
        result["origins"]["1"] = [title[0]["origin"]]
    # Keep the rows used for eligibility and matching ahead of general supporting text.
    size = len(lines[0]) + 20
    review_first = ("회사", "공고번호", "접수상태", *GROUPS, "마감", "제출물", "채용절차")
    result["omitted_sections"] = []
    for section in dict.fromkeys([*review_first, *picked]):
        rows = picked.get(section, [])
        if section == "직무명":
            continue
        by_key = {}
        for row in rows:
            if row["role"] and row["role"] != result["role"]:
                continue
            token = re.sub(r"^[•·*－\-–\s]+|[.。]+$", "", row["quote"])
            token = re.sub(r"\s+", "", token.casefold())
            if token in by_key:
                result["origins"][str(by_key[token])].append(row["origin"])
                continue
            cost = len(row["quote"]) + (len(section) + 6 if not by_key or section == "접수상태" else 1)
            if size + cost > 20000:
                if section in GROUPS:
                    raise ValueError("업무·지원자격만으로도 최종 분석 글자 수 한도를 넘습니다.")
                if section not in result["omitted_sections"]:
                    result["omitted_sections"].append(section)
                omissions = True
                continue
            size += cost
            if section == "접수상태":
                lines.append(f"{section}: {row['quote']}")
            else:
                if not by_key:
                    lines.append(f"## {section}")
                lines.append(row["quote"])
            by_key[token] = len(lines)
            result["origins"][str(len(lines))] = [row["origin"]]
    result["unclassified"] = [s["name"] for s in sources if s["format"] != "html" and s["id"] not in covered]
    body = "\n".join(lines)
    if omissions:
        body += "\n본문 일부 생략"
    return body, result
