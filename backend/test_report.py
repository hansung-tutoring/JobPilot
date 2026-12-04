import json
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from analysis import analyze
from domain import SAMPLE_PROFILE
from posting_fetch import extract, fetch_posting
from sections import describe, entries, index_sections

CASE = json.loads((Path(__file__).parent/"fixtures/brand_review.json").read_text())
BODY = "\n".join(CASE["lines"])


async def run(body, profile):
    return await analyze(dict(mode="example",body=body,profile=profile,as_of=date(2026,11,21)))


class ReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_bonus_exhibit_is_evidence_not_independent_preference_rows(self):
        text = "공고\n## 우대사항\n□ 우대 A\n- 5% 가산\n□ 우대 B\n※ 증빙 확인\n구 분 가 점 제출서류\n붙여 읽힌 표의 첫 줄\n붙여 읽힌 표의 둘째 줄\n## 주요업무\nAPI 개발"
        groups = index_sections(text)
        self.assertEqual([r["quote"] for r in entries(groups, "우대사항")], ["□ 우대 A", "□ 우대 B"])
        self.assertEqual(len(groups["우대사항"]),7)
        self.assertEqual(len((await run(text,[]))["conditions"]),2)

    async def test_equivalent_minima_stay_consistent_and_bare_year_is_explained(self):
        body = ("## 직무명\nAndroid 개발자\n## 주요업무\nAndroid 앱 개발\n## 필수조건\nㆍ경력 : 경력 3년↑\n"
                "## 우대사항\n경력 3년 이상\n유관업무 경력자 (3년)\n경력 6년 이상")
        job = {"id":"x", "category":"경력", "fields":{"입사 연월":"2020-01","퇴사 연월":"2024-06",
               "담당 업무와 성과":"Android 앱을 개발했습니다."}}
        report = await run(body, [job])
        required = [c for c in report["conditions"] if c["kind"] == "필수조건"]
        preferred = [c for c in report["conditions"] if c["kind"] == "우대사항"]
        self.assertEqual(required[0]["verdict"], "충족")
        self.assertEqual([c["verdict"] for c in preferred], ["충족", "확인 필요", "확인 필요"])
        self.assertIn("기간 기준이나 별도의 인정 범위", preferred[1]["reason"])

    async def test_profile_degree_and_career_are_read_separately(self):
        body = ("## 직무명\nAndroid 개발자\n## 주요업무\n안드로이드 앱 개발\n오픈소스 포팅 및 디버깅"
                "\n## 필수조건\nㆍ학력 : 4년제 학사이상(전공: 이공계)\nㆍ경력 : 경력3년↑")
        def education(degree, status="졸업", major="컴퓨터공학"):
            return {"id": "edu", "category": "학력", "fields": {"학위": degree, "상태": status, "전공": major}}
        career = {"id":"career", "category":"경력", "fields":{
            "직무·담당 역할":"Android 개발자", "입사 연월":"2020-01", "퇴사 연월":"2024-06"}}
        def verdicts(report):
            return [row["verdict"] for row in report["conditions"]]
        first = await run(body, [education("전문학사"), career])
        self.assertEqual(verdicts(first), ["미충족", "확인 필요"])
        self.assertIn("54개월", first["conditions"][1]["reason"])
        self.assertNotIn("프로젝트", first["conditions"][0]["follow_up"])
        self.assertEqual(verdicts(await run(body, [education("졸업"), career])), ["확인 필요", "확인 필요"])
        self.assertEqual(verdicts(await run(body, [education("학사", "재학"), career])), ["확인 필요", "확인 필요"])
        self.assertEqual(verdicts(await run(body, [education("학사", major=""), career])), ["확인 필요", "확인 필요"])
        career["fields"]["담당 업무와 성과"] = "안드로이드 앱을 개발했습니다. 외부 SDK 연동을 구현했습니다."
        second = await run(body, [education("학사"), career])
        self.assertEqual(verdicts(second), ["충족", "충족"])
        self.assertEqual([row["kind"] for row in second["relevance"]], ["연결 경험", "확인할 역량"])
        self.assertTrue(any(ref["field"] == "담당 업무와 성과" for ref in second["conditions"][1]["evidence"]))

    async def test_explicit_no_experience_with_citation(self):
        body = "개발자\n주요업무\n라이브러리 포팅\n필수조건\nJava 사용 경험"
        item = {"id":"p", "category":"프로젝트", "fields":{"역할과 기여":"라이브러리 포팅 경험 없음"}}
        report = await run(body, [item])
        self.assertEqual(report["relevance"][0]["kind"], "명시적 경험 없음")
        self.assertEqual(report["relevance"][0]["evidence"][0]["quote"], item["fields"]["역할과 기여"])

    async def test_three_profiles_same_opening(self):
        reports = [await run(BODY,items) for items in CASE["profiles"]]
        self.assertEqual([r["match"]["total"] for r in reports],[6]*3)
        self.assertEqual([r["match"]["direct"] for r in reports],[0,2,0])
        self.assertEqual([r["match"]["percent"] for r in reports],[0,33,0])
        self.assertEqual(reports[1]["distribution"]["필수조건"]["충족"],1)
        self.assertTrue(any(t["kind"]=="부분 연결" for t in reports[2]["relevance"]))
        self.assertIn("18개월",reports[2]["conditions"][0]["reason"])
        self.assertEqual(reports[2]["conditions"][0]["verdict"],"확인 필요")
        self.assertEqual(len(set(r["conditions"][0]["follow_up"] for r in reports)),3)
        for r in reports:
            self.assertEqual(len(r["conditions"]),5)
            self.assertEqual(sum(r["distribution"]["필수조건"].values()),5)

    async def test_partial_dedup_and_independent_eligibility(self):
        for body in ["공고\n주요업무\nAPI 개발", "공고\n필수조건\n조건 A 또는 B"]:
            self.assertIsNone((await run(body,[]))["match"]["percent"])
        r=await run("공고\n주요업무\nAPI 개발\n• API 개발\n필수조건\nPython 숙련도 상급\nPython 숙련도 상급\n복리후생\n식사 지원", SAMPLE_PROFILE)
        self.assertEqual(r["match"]["percent"],100)
        self.assertEqual(len(r["conditions"]),1)
        self.assertEqual(r["summary"],"필수조건 중 미충족 존재")
        self.assertTrue(any(a["group"]=="추가 경험·학습이 필요한 부분" for a in r["actions"]))

    async def test_policy_fallback_and_section_states(self):
        with patch("posting_fetch.get_page", side_effect=AssertionError("unexpected request")):
            self.assertTrue((await fetch_posting(CASE["source_url"]))["manual"])
        doc=describe("공고\n주요업무\n업무 A\n필수조건\n요건 B\n우대사항\n원문 미기재","공고\n주요업무\n업무 A","url_edited")
        states={s["name"]:s["state"] for s in doc["sections"]}
        self.assertEqual([states[k] for k in ["주요업무","필수조건","우대사항","마감"]],["수집됨","사용자 입력","원문 미기재","미확보"])

    async def test_and_or_and_multiple_sources(self):
        r=await run("개발자\n필수조건\nJava 또는 SQL 사용 경험\nJava 및 SQL 사용 경험",SAMPLE_PROFILE)
        self.assertEqual([c["verdict"] for c in r["conditions"]],["충족","확인 필요"])
        items=[*CASE["profiles"][1],*CASE["profiles"][2]]
        r=await run("디자이너\n주요업무\n가이드 제작\n필수조건\n요건 A",items)
        self.assertEqual(len({c["item_id"] for c in r["relevance"][0]["evidence"]}),2)

    def test_partial_jsonld_and_full_visible_page(self):
        duties,requirements = CASE["lines"][4:10],CASE["lines"][11:16]
        job={"@type":"JobPosting","title":CASE["lines"][0],"description":"<br>".join(duties),"hiringOrganization":{"name":"원티드랩"}}
        html=('<script type="application/ld+json">'+json.dumps(job)+'</script><article><h2>주요업무</h2><ul>'
              + "".join(f"<li>{v}</li>" for v in duties) + '</ul><h2>자격요건</h2><ul>'
              + "".join(f"<li>{v}</li>" for v in requirements) + '</ul><table><tr><th>근무지역</th><td>서울</td></tr></table>'
              + '<h3>마감일</h3><p>상시채용</p></article>')
        body=extract(html.encode(), "utf-8")
        groups=index_sections(body)
        self.assertEqual(len(entries(groups,"주요업무")),6)
        self.assertEqual(len(entries(groups,"필수조건")),5)
        self.assertIn("상시채용",body)
        with_omission = extract(html.replace("</article>", "<p>상세 정보 더 보기</p></article>").encode(), "utf-8")
        self.assertTrue(describe(with_omission, method="url")["partial"])
        self.assertEqual(len(entries(index_sections(with_omission), "필수조건")), 5)
