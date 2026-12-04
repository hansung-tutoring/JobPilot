"""Conservative example comparisons. Only demonstrated work can be a direct match."""
import re

from domain import Citation, Finding, Relevance, Verdict

WORK_FIELDS = {"역할과 기여", "성과", "담당 업무와 성과", "숙련도·경험 설명"}
# Each signature describes the deliverable and any extra context required by the posting.
SIGNATURES = [
    ("가이드", r"가이드|스타일\s*가이드", "가이드", "가이드의 적용 채널과 직접 제작·운영한 부분"),
    ("캠페인", r"캠페인|campaign", "캠페인", "캠페인 산출물과 본인이 맡은 디자인"),
    ("API", r"\bAPI\b", "API", "개발한 API와 담당한 구현 범위"),
    ("협업", r"협업|협력", "협업", "함께 일한 팀, 조율한 내용과 결과"),
    ("비주얼 전략", r"비주얼\s*전략", "비주얼 전략", "직접 수립하고 적용한 비주얼 전략"),
    ("이벤트", r"이벤트|행사", "이벤트", "행사 아이덴티티 산출물과 파트너 역할"),
    ("워크숍", r"워크숍|워크샵|키트", "키트", "워크숍이나 키트 디자인에 기여한 내용"),
    ("브랜드 디자인", r"브랜드\s*디자인", "브랜드 디자인", "브랜드 디자인 산출물과 적용 채널"),
    ("앱 개발", r"(?:Android|안드로이드|iOS|모바일|네이티브)\s*(?:앱|어플리케이션|애플리케이션)(?:을|를|의)?(?:\s*(?:및|과)\s*[^.!?\n]{1,24}SDK)?\s*(?:개발|구현)", "앱 개발", "앱에서 직접 구현한 기능과 출시 여부"),
    ("SDK 연동", r"SDK\s*(?:연동|통합)", "SDK 연동", "연동한 인터페이스와 검증한 동작"),
    ("포팅", r"포팅|porting", "포팅", "이전 대상 플랫폼과 직접 수정한 코드"),
]
ACTION = re.compile(r"(제작|개발|설계|구현|운영|배포|디자인|기획|수립|조율|협업|적용|담당|연동|포팅|수행|디자인을 진행)\s*(했|하였|함|했다|하여|해|하고)|built|implemented|designed", re.I)
WORK_RECORD = re.compile(r"(?:^|[.\n])\s*(?:(?:Android|안드로이드)\s*)?(?:앱\s*및\s*)?.{0,70}(?:개발(?:과| 및) 운영|개발\s*주도)(?=[.\n]|$)", re.I)
NEGATIVE = re.compile(r"없|않|못했|예정|계획 중|관심|학습 중|미경험|미참여")
WORK_SCOPE = (r"Android|안드로이드", r"\biOS\b", r"백엔드|backend", r"프론트엔드|frontend",
              r"브랜드\s*디자인", r"데이터\s*분석", r"QA|품질\s*보증")
DEGREES = {"고졸": 0, "전문학사": 1, "학사": 2, "석사": 3, "박사": 4}


def education(text, items):
    text = re.sub(r"^(?:학력\s*[:：]?\s*)?(?:대졸\s*이상\s*\(4년(?:제)?\)|4년제\s*대졸\s*이상)$", "학사 이상", text)
    rule = re.fullmatch(r"(?:학력\s*[:：]?\s*)?(?:4년제\s*)?(고졸|전문학사|학사|석사|박사)(?:\s*학위)?\s*(이상|졸업|취득)?\s*(?:\(\s*전공\s*[:：]\s*(이공계)\s*\))?[.。]?", text)
    if not rule:
        return Verdict.UNKNOWN, [], "학위 외에도 전공·졸업 시점 또는 예외 조건을 원문에서 확인해야 합니다.", "해당 학위와 전공, 졸업 상태가 요구 범위에 드는지 확인하세요."
    required = DEGREES[rule[1]]
    complete, available = [], []
    for item in items:
        if item["category"] != "학력":
            continue
        f = item["fields"]
        refs = [cite(item, key) for key in ("학위", "상태", "전공") if f.get(key) and (key != "전공" or rule[3])]
        available.extend(refs)
        degree = re.sub(r"^4년제\s*(?=학사$)", "", f.get("학위", ""))
        if degree in DEGREES and f.get("상태") == "졸업":
            complete.append((DEGREES[degree], degree, refs))
    eligible = [item for item in complete if (item[0] >= required if rule[2] == "이상" else item[0] == required)]
    if eligible:
        def stem(refs):
            return next((ref.quote for ref in refs if ref.field == "전공" and re.fullmatch(
                r"(?:이공계|공학계열|자연과학계열|컴퓨터공학|전산학|소프트웨어공학|전자공학|전기공학|기계공학|산업공학|수학|물리학|화학|통계학)(?:과|부|전공)?",
                re.sub(r"\s+", "", ref.quote))), "")
        for _, degree, refs in sorted(eligible, key=lambda item: -item[0]):
            major = stem(refs) if rule[3] else ""
            if not rule[3] or major:
                suffix = f" 이공계 전공으로 {major}이(가) 등록되어 있습니다." if major else ""
                return Verdict.MET, refs, f"졸업으로 등록된 {degree} 학위를 공고의 {rule[1]} 조건과 대조했습니다." + suffix, ""
        return Verdict.UNKNOWN, available, "학위는 확인되지만 공고가 요구하는 이공계 전공 여부는 확인되지 않습니다.", "졸업한 학위의 정확한 전공명을 추가하고, 경계 전공은 인정 범위를 확인하세요."
    resolved = len(complete) + sum(i["category"] == "학력" and i["fields"].get("상태") in {"재학", "휴학", "수료", "중퇴", "졸업예정"} for i in items)
    if complete and resolved == sum(i["category"] == "학력" for i in items) and all(n < required for n, _, _ in complete):
        _, degree, _ = max(complete, key=lambda item: item[0])
        refs = available
        return Verdict.NO, refs, f"등록된 완료 학위 중 가장 높은 {degree}는 요구한 {rule[1]}보다 낮습니다.", "추가 취득 학위가 있다면 등록하고, 동등 학력 인정 여부는 채용 담당자에게 확인하세요."
    return Verdict.UNKNOWN, available, "요구 학위를 취득했는지 저장된 학위와 학적 상태로 확인할 수 없습니다.", f"{rule[1]} 취득 여부를 판단할 수 있게 학위와 졸업 상태를 각각 등록하세요."


def cite(item, field):
    return Citation(item_id=item["id"], field=field, quote=item["fields"][field])


def work_evidence(text, items):
    def normalize(value):
        return re.sub(r"온[·/ㆍ・-]?오프라인", "온라인 오프라인", value)
    text = normalize(text)
    subjects = [pattern for _, pattern, _, _ in SIGNATURES if re.search(pattern, text, re.I | re.ASCII)]
    facets = list(subjects)
    for pattern in [r"온라인", r"오프라인", r"외부\s*파트너", r"필름", r"공간", r"팀", r"\bJava\b",
                    r"Android|안드로이드", r"\biOS\b", r"디버깅"]:
        if re.search(pattern, text, re.I | re.ASCII):
            facets.append(pattern)
    direct, partial = [], []
    for item in items:
        for field, value in item["fields"].items():
            if field not in WORK_FIELDS:
                continue
            named_tool = item["fields"].get("기술·도구명","") if field == "숙련도·경험 설명" else ""
            candidates = [line for line in re.split(r"[.!?\n]+", value) if not NEGATIVE.search(line)
                          and any(re.search(p, normalize(line), re.I | re.ASCII) for p in subjects)]
            if any((ACTION.search(line) or WORK_RECORD.search(line)) and all(re.search(p, normalize(named_tool + " " + line), re.I | re.ASCII)
                                               for p in facets) for line in candidates):
                direct.append(cite(item,field))
                if named_tool:
                    direct.append(cite(item,"기술·도구명"))
            elif candidates:
                partial.append(cite(item,field))
    return direct, partial


def suggestion(text):
    for _, pattern, _, task in SIGNATURES:
        if re.search(pattern, text, re.I):
            return f"프로젝트에 {task}을 기록하세요."
    return "이 업무를 수행한 프로젝트의 본인 역할과 산출물을 기록하세요."


def duty(row, items):
    text = row["quote"]
    direct, partial = work_evidence(text, items)
    if direct:
        level, reason = "연결 경험", "프로필의 수행 기록에 공고 업무와 연결되는 활동이 명시되어 있습니다."
    elif partial:
        level, reason = "부분 연결", "관련 활동이 있으나 업무 범위 또는 본인 기여를 더 확인해야 합니다."
    else:
        denied = [cite(i, k) for i in items for k, v in i["fields"].items() if k in WORK_FIELDS
                  if re.fullmatch(re.escape(text.strip("ㆍ•·-* .")) + r"\s*(?:수행\s*)?경험(?:이)?\s*없(?:음|습니다)[.]?", v, re.I)]
        if denied:
            return Relevance(**row, kind="명시적 경험 없음", description="이 업무 경험이 없다고 프로필에 직접 기재했습니다.", evidence=denied)
        level, reason = "확인할 역량", "이 업무에 연결할 수행 기록이 아직 확인되지 않았습니다."
    return Relevance(**row, kind=level, description=reason, evidence=direct or partial)


def career_requirement(quote):
    text = quote.lstrip("ㆍ•·*- ").strip()
    rule = re.fullmatch(r"(?:(경력)\s*[:：]\s*)?(?:(유관(?:\s*업무)?)\s*)?(경력(?:자)?)?\s*\(?\s*(\d+)\s*년\s*(이상|↑)?\s*\)?[.!]?", text)
    if not rule or not (rule[1] or rule[3]):
        return None
    return (int(rule[4]), "관련 업무" if rule[2] else "공고 직무", "최소" if rule[5] else "기준 불명확")


def criterion(row, kind, items, as_of, periods, job_context=""):
    q = row["quote"]
    text = q.lstrip("ㆍ•·*- ").strip()
    verdict, refs = Verdict.UNKNOWN, []
    reason, follow = "입력된 근거로 조건 전체를 확정하기 어렵습니다.", suggestion(text)
    career = re.search(r"(\d+)\s*(?:[~～–-]\s*(\d+))?\s*년", text)
    skill = re.fullmatch(r"(Java|Python|SQL) (사용 경험|숙련도 상급)", text)
    compound = re.fullmatch(r"(Java|Python|SQL)(?: 사용 경험)? (또는|및) (Java|Python|SQL) 사용 경험",text)
    alternatives = re.search("또는|혹은|준하는| 및 | 그리고 |모두", text)
    if re.search(r"결격사유|장애인|취업지원대상자|국가유공자|정년\(", text):
        reason, follow = "프로필에서 개인의 상태나 결격 여부를 추정하지 않습니다.", "공식 공고의 적용 범위를 직접 확인하세요."
    elif compound:
        parts = [criterion(dict(line=row["line"],quote=tool+" 사용 경험"),kind,items,as_of,periods)
                 for tool in (compound[1],compound[3])]
        tests = [p.verdict == Verdict.MET for p in parts]
        sufficient = any(tests) if compound[2] == "또는" else all(tests)
        refs = [ref for part in parts for ref in part.evidence]
        verdict = Verdict.MET if sufficient else Verdict.UNKNOWN
        reason = f"{compound[2]} 조건에 따라 두 기술의 수행 근거를 대조했습니다. " + ", ".join(
            f"{tool} {p.verdict.value}" for tool,p in zip((compound[1],compound[3]),parts))
        follow = "" if sufficient else "확인되지 않은 기술의 실제 사용 사례를 기술스택에 추가하세요."
    elif re.search(r"학력|대졸|고졸|학사|석사|박사|학위", text):
        verdict, refs, reason, follow = education(text, items)
    elif career and "경력" in text:
        scope = [p for p in WORK_SCOPE if re.search(p, text, re.I)] or [p for p in WORK_SCOPE if re.search(p, job_context, re.I)]
        def relevant(value):
            return any(all(re.search(p, sentence, re.I) for p in scope) and (ACTION.search(sentence) or WORK_RECORD.search(sentence))
                       for sentence in re.split(r"[.!?\n]+", value) if scope and not NEGATIVE.search(sentence))
        jobs = [i for i in items if i["category"] == "경력"]
        related = [i for i in jobs if relevant(i["fields"].get("담당 업무와 성과", ""))]
        info = periods(related, as_of)
        months = info["distinct_calendar_months"]
        for i in related:
            refs.extend(cite(i,k) for k in ("담당 업무와 성과","입사 연월","퇴사 연월","재직 여부") if i["fields"].get(k))
        if related:
            reason = f"공고와 관련된 실제 수행 기록을 찾았습니다. 기간이 확인된 경력은 겹치는 달을 빼고 {months}개월입니다."
        elif jobs:
            total = periods(jobs, as_of)["distinct_calendar_months"]
            reason = f"전체 등록 경력은 {total}개월이지만 담당 업무에서 이 직무와의 유관성을 확정하지 못했습니다." if total else "경력 항목은 있으나 입·퇴사 연월과 실제 담당 업무를 확인해야 합니다."
            refs = [cite(i,k) for i in jobs for k in ("입사 연월","퇴사 연월","재직 여부","담당 업무와 성과") if i["fields"].get(k)]
        else:
            reason = "비교할 경력이 등록되지 않았습니다."
        follow = "경력 항목에 수행 업무와 입·퇴사 연월을 기입하세요."
        if alternatives:
            projects = [cite(i,k) for i in items if i["category"]=="프로젝트" for k,v in i["fields"].items()
                        if k in WORK_FIELDS and relevant(v)]
            refs.extend(projects)
            if related:
                follow = f"기재한 {months}개월 외에 인정될 산출물을 정리하고 동등 경험 인정 범위를 채용 담당자에게 확인하세요."
            elif projects:
                follow = "관련 프로젝트의 기간과 본인 기여를 경력 기준에 준하는 경험으로 인정받을 수 있는지 확인하세요."
            else:
                follow = "유관 경력의 입·퇴사 연월 또는 동등 경험으로 제시할 프로젝트를 추가하세요."
        # Month-level dates cannot certify a borderline anniversary.
        simple_range = re.fullmatch(r"브랜드 디자인 경력\s*\d+\s*[~～–-]\s*\d+년(?:\s*또는 (?:그에 준하는|동등한) 경험(?:이 있는 분)?)?[.!]?",text)
        standard = career_requirement(text)
        simple_min = standard and standard[2] == "최소"
        if (related and not info["unknown_ids"] and info["minimum_full_months"] >= int(career[1])*12 and
            (simple_min or (simple_range and career[2] and months <= int(career[2])*12))):
            verdict, follow = Verdict.MET, ""
        elif standard and standard[2] == "기준 불명확":
            reason += f" 이 조건은 {standard[0]}년을 언급하지만 ‘이상’ 등의 기간 기준이나 별도의 인정 범위를 명시하지 않습니다."
            follow = f"채용 담당자에게 {standard[0]}년이 최소 기준인지, 필수 경력과 같은 담당 업무를 인정하는지 확인하세요."
        elif related and info["unknown_ids"]:
            follow = "유관 업무가 확인된 경력의 누락된 입·퇴사 연월을 확인하세요."
        elif jobs and not related:
            follow = "이미 등록한 근무 기간은 유지하고, 공고 직무에 해당하는 실제 담당 업무를 추가하세요."
    elif skill:
        values = set()
        for item in items:
            f = item["fields"]
            if item["category"] != "기술스택" or f.get("기술·도구명","").casefold() != skill[1].casefold():
                continue
            field = "숙련도" if skill[2] == "숙련도 상급" and f.get("숙련도") else "숙련도·경험 설명"
            value = f.get(field,"")
            if (skill[2] == "사용 경험" and ACTION.search(value) and not NEGATIVE.search(value)) or (skill[2] == "숙련도 상급" and value in {"초급","중급","상급"}):
                refs.extend([cite(item,"기술·도구명"), cite(item,field)])
                values.add(value)
        if refs and (skill[2] == "사용 경험" or len(values)==1):
            verdict = Verdict.MET if skill[2]=="사용 경험" or values=={"상급"} else Verdict.NO
            reason = "등록한 사용 사례가 확인됩니다." if skill[2]=="사용 경험" else f"기재 숙련도 {next(iter(values))}을 요구 수준 상급과 대조했습니다."
            follow = "" if verdict == Verdict.MET else f"{skill[1]} 상급을 요구하는 업무 범위를 확인하고 부족한 부분을 연습하세요."
    elif re.search(r"Figma|Adobe|툴|도구",text,re.I):
        for i in items:
            name = i["fields"].get("기술·도구명","")
            if name and name.casefold() in text.casefold():
                refs.append(cite(i,"기술·도구명"))
        reason = "도구명은 기재되어 있으나 숙련도와 실제 제작 범위는 확인이 필요합니다." if refs else "요구 도구의 사용 사례를 확인할 수 없습니다."
        follow = "기술스택에 각 도구로 제작한 산출물과 직접 수행한 작업을 추가하세요."
    elif not alternatives:
        direct, partial = work_evidence(text, items)
        refs = direct or partial
        if direct and re.fullmatch(r"(온·?오프라인|온라인과 오프라인)(?: 다양한 접점에서| 접점의|에서)? 브랜드 디자인(?: 경험|을 해본 경험이 있는 분)[.!]?",text):
            verdict, reason, follow = Verdict.MET, "두 채널의 브랜드 디자인 수행 근거가 있습니다.", ""
        elif refs:
            reason = "관련 활동은 확인되지만 조건 전체를 충족하는지 추가 확인이 필요합니다."
    return Finding(**row,kind=kind,description=text,verdict=verdict,evidence=refs,reason=reason,follow_up=follow)
