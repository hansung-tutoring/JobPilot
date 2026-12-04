import re
import logging

from analysis_diagnostics import ValidationIssue
from comparison import WORK_FIELDS, career_requirement, suggestion
from sections import describe, entries, index_sections


def validate_insights(result, items, analysis_id=None):
    insights = result.get("insights")
    if insights is None:
        return
    groups = {"work_notes": 5, "highlights": 3, "priorities": 4, "interview": 3, "employer": 2}
    by_line = {r["line"]: r for r in result["conditions"] + result["relevance"]}
    by_item = {str(i["id"]): i["fields"] for i in items}
    work = {r["line"] for r in result["relevance"]}
    for group, limit in groups.items():
        notes = insights[group]
        accepted, seen = [], set()
        for i, note in enumerate(notes):
            line = note["line"]
            row = by_line.get(line)
            linked = {(ref["item_id"], ref["field"], ref["quote"]) for ref in row["evidence"]} if row else set()
            refs = note.get("evidence", [])
            issue = None
            if not row or group in {"work_notes", "highlights", "interview"} and line not in work:
                issue = ("line", "unsupported_note_line")
            elif any((ref["item_id"], ref["field"], ref["quote"]) not in linked or not ref["quote"].strip() or
                     ref["quote"] not in by_item.get(ref["item_id"], {}).get(ref["field"], "") for ref in refs):
                issue = ("evidence", "evidence_not_linked_to_row")
            elif group == "highlights" and (
                row["kind"] not in ("연결 경험", "부분 연결") or
                not any(ref["field"] in WORK_FIELDS for ref in refs)
            ):
                issue = ("evidence", "highlight_without_work_evidence")
            elif group == "priorities":
                valid = {
                    "필수요건 확인": row["kind"] == "필수조건" and row["verdict"] != "충족",
                    "경험 설명 보완": row["kind"] in ("부분 연결", "연결 경험") and bool(refs),
                    "경험 유무 확인": row["kind"] == "확인할 역량",
                    "명시적 경험 없음": row["kind"] == "명시적 경험 없음" and bool(refs),
                }
                if not valid[note["kind"]]:
                    issue = ("kind", "priority_conflicts_with_row")
            if any(not value.strip() or len(value) > 480 for value in note.values() if isinstance(value, str)):
                issue = ("text", "blank_or_oversize_note")
            if not issue and (len(accepted) >= limit or group in {"work_notes", "priorities"} and line in seen):
                issue = ("line", "duplicate_or_over_limit")
            if issue:
                field, code = issue
                logging.getLogger("uvicorn.error").warning(
                    "analysis_id=%s stage=insights path=insights.%s[%s].%s code=%s ref=%s action=omit",
                    analysis_id, group, i, field, code, line)
                continue
            accepted.append(note | {"ref": row["id"]})
            seen.add(line)
        insights[group] = accepted


def build_report(result, row):
    body = row["body"]
    groups = index_sections(body)
    document = describe(body, row.get("original_body"), row.get("method","paste"))
    tasks, conditions = result["relevance"], result["conditions"]
    # An omitted, duplicated, or misclassified row must not distort either denominator.
    for section, actual in [("주요업무", tasks), *[(s, [c for c in conditions if c["kind"] == s])
                                         for s in ("우대사항","필수조건")]]:
        expected = [(r["line"], r["quote"]) for r in entries(groups, section)]
        if sorted(expected) != sorted((r["line"], r["quote"]) for r in actual):
            field = {"주요업무": "relevance", "우대사항": "conditions.preferred", "필수조건": "conditions.required"}[section]
            expected_lines = {line for line, _ in expected}
            actual_lines = [r["line"] for r in actual]
            wrong = next((line for line in actual_lines if line not in expected_lines or actual_lines.count(line) > 1), None)
            if wrong is None:
                wrong = next(iter(sorted(expected_lines - set(actual_lines))), None)
            raise ValidationIssue("report", field, "posting_coverage_mismatch", wrong)
        for r in actual:
            r["section"] = section
    if any(c["kind"] == "분류 확인 필요" for c in conditions):
        raise ValueError("확인되지 않은 조건 섹션")
    comparable = {}
    for condition in conditions:
        if re.search(r"결격사유|장애인|취업지원대상자|국가유공자|정년\(", condition["quote"]):
            condition.update(verdict="확인 필요", evidence=[], reason="개인의 상태나 결격 여부를 추정하지 않습니다.",
                             follow_up="공식 공고의 적용 범위를 직접 확인하세요.")
        elif (condition["verdict"] == "미충족" and "경력" in condition["quote"]
                and re.search(r"준하는|동등|이에 상당", condition["quote"])):
            condition.update(verdict="확인 필요", reason="공고가 동등한 경험을 허용해 기간만으로 판정할 수 없습니다.",
                             follow_up="프로젝트의 기간·본인 기여·산출물을 정리해 동등 경력 인정 여부를 확인하세요.")
        standard = career_requirement(condition["quote"])
        if standard and standard[2] == "최소":
            if standard in comparable and comparable[standard] != condition["verdict"]:
                raise ValidationIssue("report", "conditions.verdict", "equivalent_career_conflict", condition["line"])
            comparable[standard] = condition["verdict"]
        elif standard and row["mode"] == "llm" and condition["verdict"] != "확인 필요":
            # A duration without a comparator cannot establish eligibility.
            condition.update(verdict="확인 필요",
                             reason=f"공고는 {standard[0]}년을 언급하지만 최소 기간인지, 인정하는 유관 업무 범위가 무엇인지는 명시하지 않습니다.",
                             follow_up="채용 담당자에게 해당 기간이 최소 요건인지와 유관 업무의 인정 범위를 확인하세요.")
            logging.getLogger("uvicorn.error").info(
                "analysis_id=%s stage=report path=conditions.verdict code=ambiguous_career_threshold ref=%s action=unknown",
                row.get("id"), condition["line"])
    for n, task in enumerate(tasks, 1):
        if task["kind"] == "연결 경험" and not any(ref["field"] in WORK_FIELDS for ref in task["evidence"]):
            raise ValidationIssue("report", f"relevance[{n-1}].evidence", "direct_work_evidence_missing", task["line"])
        task["id"] = f"T{n:02}"
    validate_insights(result, row["profile"], row.get("id"))
    distribution = {s:{v:sum(c["kind"] == s and c["verdict"] == v for c in conditions)
                            for v in ("충족","미충족","확인 필요")} for s in ("필수조건","우대사항")}
    direct = sum(r["kind"] == "연결 경험" for r in tasks)
    hold = "프로필 근거 없음" if not row["profile"] else "주요업무를 확인할 수 없습니다." if not tasks else (
        "공고의 핵심 섹션이 누락되어 원문 대조가 필요합니다." if document["partial"] else "")
    snapshot = row.get("source_snapshot") or {}
    incomplete = (snapshot.get("coverage") or {}).get("incomplete")
    if snapshot.get("role_required"):
        hold = "모집분야를 선택해야 업무 매칭을 산출할 수 있습니다."
    elif incomplete and not hold:
        hold = "분석 자료 일부가 빠져 전체 업무 매칭을 산출하지 않습니다."
    actions = []
    for c in sorted(conditions, key=lambda x:(x["kind"]!="필수조건",x["verdict"]!="미충족")):
        if c["verdict"] == "충족":
            continue
        education = re.search(r"학력|학사|석사|박사|전공|졸업|학위", c["quote"])
        certificate = re.search(r"자격증|면허|기사", c["quote"])
        if education:
            c["question"] = "학위, 전공 및 졸업 상태가 공고 기준에 해당하나요?"
            c["follow_up"] = c["follow_up"] or "프로필 학력에 학위·전공·졸업 상태를 확인해 기록하세요."
        elif certificate:
            c["question"] = "요구 자격의 정확한 명칭, 취득일 및 유효기간은 무엇인가요?"
            c["follow_up"] = "요구 자격의 취득 여부와 유효기간을 증빙과 대조하세요."
        elif "경력" in c["quote"]:
            equivalent = re.search(r"준하는|동등|이에 상당", c["quote"])
            c["question"] = ("기재된 기간과 프로젝트 중 어느 범위를 동등한 경력으로 인정받을 수 있나요?"
                             if equivalent else "이 직무와 관련된 업무를 언제부터 언제까지 직접 담당했나요?")
        elif any(t in c["quote"].lower() for t in ("도구","툴","figma","숙련도")):
            c["question"] = ("기재한 도구로 직접 제작한 산출물과 담당 범위는 무엇인가요?" if c["evidence"] else
                             "공고에 나온 도구를 실제로 적용한 작업이 있나요?")
        else:
            c["question"] = f"‘{c['description']}’에 대응하는 구체적인 사례나 증빙은 무엇인가요?"
        category = ("학력" if education else "자격증" if certificate else "경력" if "경력" in c["quote"] else "기술스택" if any(t in c["quote"].lower() for t in
                    ("툴","도구","figma","python","java","숙련도")) else "자격증" if "기사" in c["quote"] else "프로젝트")
        action = c["follow_up"] or f"{c['description']}의 요구 수준과 관련 수행 사례를 확인하세요."
        group = "지원 전 반드시 확인" if c["kind"] == "필수조건" else "이미 한 경험의 근거 보강"
        title = (
            "필수조건 불일치 확인" if c["kind"] == "필수조건" and c["verdict"] == "미충족"
            else "동등 경력 인정 범위 확인" if category == "경력" and re.search(r"준하는|동등|이에 상당", c["quote"])
            else "유관 경력 기간 확인" if category == "경력"
            else "도구 사용 근거 추가" if category == "기술스택"
            else "자격 증빙 확인" if category == "자격증"
            else "관련 수행 사례 확인"
        )
        actions.append(dict(group=group, ref=c["id"], category=category, reason=c["reason"], action=action, title=title))
        if c["verdict"] == "확인 필요" and c["kind"] == "필수조건" and c["evidence"] and category == "기술스택":
            actions.append(dict(group="이미 한 경험의 근거 보강", ref=c["id"], category=category,
                                reason=c["reason"], action=action, title=title))
        if c["verdict"] == "미충족" and category in ("기술스택", "프로젝트"):
            actions.append(dict(group="추가 경험·학습이 필요한 부분",ref=c["id"],category=category,
                                reason=c["reason"],action=f"요구사항 ‘{c['description']}’에 해당하는 실습 과제를 정하고 결과를 기록하세요."))
    for task in tasks:
        if task["kind"] != "연결 경험":
            actions.append(dict(group="이미 한 경험의 근거 보강",ref=task["id"],category="프로젝트",
                                reason=task["description"],action=suggestion(task["quote"]),title="관련 프로젝트 근거 추가"))
    required = distribution["필수조건"]
    summary = ("필수조건 중 미충족 존재" if required["미충족"]
               else "필수조건을 충분히 파악하지 못함" if not sum(required.values()) or incomplete or document["partial"]
               else "확인 필요한 필수조건 존재" if required["확인 필요"]
               else "추출된 필수조건 모두 충족")
    result.update(version=3,document=document,distribution=distribution,actions=actions,
                  summary=summary, counts={k: sum(group[k] for group in distribution.values()) for k in required},
                  match=dict(direct=direct,total=len(tasks),percent=None if hold else round(100*direct/len(tasks)),hold=hold))
    return result
