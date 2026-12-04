import unittest
from unittest.mock import AsyncMock, patch

import alio
from posting_fetch import FetchError, fetch_posting
from sections import describe, index_sections


BOHUN = "https://www.bohun.or.kr/main/na/ntt/selectNttInfo.do?mi=37029&bbsId=1158&bbsSysId=main&nttSn=187675"
ALIO = alio.canonical("302970")
MARKUP = f"""
<div id="contentRV">
  <div class="topInfo"><h2>테스트 기관</h2><span class="end"><img class="recruitvEnd"></span>
  <p class="titleH2">전산 채용</p><p class="infoLink"><a href="{BOHUN}">기관 원문</a></p></div>
  <div class="detailTxt"><table><tbody><tr><th>근무지</th><td>강원</td>
  <th>채용기간</th><td>26.07.22 ~ 26.08.05</td></tr></tbody></table></div>
  <div id="tab-1"><h4>응시자격</h4><p>지원 조건 A<br>지원 조건 B</p>
  <h4>결격사유</h4><p>참고 규정</p><h4>우대내용</h4><p>관련 프로젝트 수행 경험<br>※ 기타 자세한 사항은 공고문 참조</p>
  <h4>전형절차/방법</h4><p>서류 및 면접</p></div>
  <div id="tab-3"><a href="/job.pdf">직무기술서</a></div>
</div>
"""


class AlioTests(unittest.IsolatedAsyncioTestCase):
    def test_public_fields_do_not_turn_attachments_into_evidence(self):
        body = alio.parse(MARKUP.encode(), "utf-8")
        doc = index_sections(body)
        self.assertEqual([entry["quote"] for entry in doc["필수조건"]], ["지원 조건 A", "지원 조건 B"])
        self.assertEqual(doc["접수상태"][0]["quote"], "마감")
        self.assertEqual(doc["기관 공고 URL"][0]["quote"], BOHUN)
        self.assertEqual([entry["quote"] for entry in doc["우대사항"]], ["관련 프로젝트 수행 경험"])
        self.assertEqual(describe(body)["missing"], ["주요업무"])
        self.assertNotIn("직무기술서", body)

    async def test_original_and_alio_urls_resolve_to_the_same_notice(self):
        body = alio.parse(MARKUP.encode(), "utf-8")
        mobile = f"https://{alio.HOST}/mobile2021/recruit/recruitView.do?idx=302970"
        with patch("posting_fetch.get_page", new=AsyncMock(return_value=(None, body))) as transport:
            for value in (BOHUN, ALIO, mobile):
                result = await fetch_posting(value, approved_only=True)
                self.assertEqual(result["source_url"], ALIO)
                self.assertTrue(result["document"]["partial"])
            for request in transport.call_args_list:
                self.assertEqual(str(request.args[0]), ALIO)

    async def test_no_guess_on_unmapped_urls_or_incorrect_original(self):
        body = alio.parse(MARKUP.replace("187675", "187676").encode(), "utf-8")
        with patch("posting_fetch.get_page", new=AsyncMock(return_value=(None, body))) as transport:
            self.assertTrue((await fetch_posting(BOHUN.replace("187675", "187676"), approved_only=True))["manual"])
            self.assertTrue((await fetch_posting(ALIO + "&idx=302971", approved_only=True))["manual"])
            self.assertTrue((await fetch_posting("https://www.bohun.or.kr/main/", approved_only=True))["manual"])
            transport.assert_not_called()
            with self.assertRaisesRegex(FetchError, "일치하지 않습니다"):
                await fetch_posting(BOHUN, approved_only=True)
