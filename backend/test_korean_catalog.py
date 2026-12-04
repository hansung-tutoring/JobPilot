import unittest
from unittest.mock import AsyncMock, patch

from catalog import material_state
from korean_catalog import SARAMIN, catalog_row, collect_saramin, saramin_detail, saramin_ids
from posting_fetch import FetchError, public_url
from sections import entries, index_sections


class KoreanCatalogTests(unittest.TestCase):
    def test_saramin_only_discovers_same_host_detail_links_once(self):
        raw = b'''<a href="/zf_user/jobs/relay/view?view_type=list&rec_idx=123">title</a>
                  <a href="/zf_user/jobs/view?rec_idx=123">duplicate</a>
                  <a href="/zf_user/jobs/view?rec_idx=9&rec_idx=8">ambiguous</a>
                  <a href="/zf_user/auth?rec_idx=321">login</a>
                  <a href="https://other.example/zf_user/jobs/view?rec_idx=999">external</a>'''
        self.assertEqual(saramin_ids(raw, 'utf-8', public_url(SARAMIN)), ['123'])

    def test_saramin_body_ignores_login_widget_and_benefits_are_not_requirements(self):
        raw = '''<form><input type="password"></form>
        <div class="jv_header"><h1 class="tit_job">개발자</h1><a class="company">기업</a></div>
        <div class="jv_summary"><dl><dt>근무지역</dt><dd>서울 중구 <button>지도보기</button></dd></dl></div>
        <div class="jv_howto"><dl><dt class="end">마감일</dt><dd>2026.12.30 23:59</dd></dl></div>
        <div class="job-content">
          <div><p class="info-block__title">📋 주요업무</p><ul><li>검색 서비스 개발</li><li>검색 서비스 개발</li></ul></div>
          <div><p class="info-block__title">📋 자격요건</p><p>검색 운영 경험</p></div>
          <div><p class="info-block__title">🎁 복지 및 혜택</p><p>교육비</p></div>
        </div>'''.encode()
        row = catalog_row('사람인', '123', saramin_detail(raw, 'utf-8'))
        self.assertEqual(row[7:9], ('서울 중구', '2026.12.30 23:59'))
        self.assertEqual(material_state(row[11]), 'body_ready')
        groups = index_sections(row[11])
        self.assertEqual([r['quote'] for r in entries(groups, '필수조건')], ['검색 운영 경험'])
        self.assertEqual(len(entries(groups, '주요업무')), 1)
        self.assertEqual(len(entries(groups, '복리후생')), 1)

    def test_saramin_image_or_iframe_is_not_text_success(self):
        for node in ('<img>', '<iframe></iframe>'):
            with self.subTest(node=node), self.assertRaises(FetchError) as ctx:
                saramin_detail(f'<div class="job-content">{node}</div>'.encode(), 'utf-8')
            self.assertEqual(ctx.exception.code, 'document_required')

    def test_jobkorea_section_labels_and_domestic_check(self):
        data = {'title': '개발자', 'company': '기업', 'location': '경기 남양주시', 'sections': [
            ['이런 업무를 해요', ['앱 개발']], ['자격요건', ['ㆍ경력 : 경력3년↑']],
            ['우대사항', ['앱 배포 경험']], ['유의사항', ['접수 마감 후 변경 불가']],
        ]}
        row = catalog_row('잡코리아', '123', data)
        self.assertEqual([r['quote'] for r in entries(index_sections(row[11]), '필수조건')], ['ㆍ경력 : 경력3년↑'])
        for patch_data in ({'location': '도쿄'}, {'sections': data['sections'][:1]}):
            with self.assertRaises(FetchError):
                catalog_row('잡코리아', '123', data | patch_data)


class KoreanCatalogAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limit_stops_at_first_detail(self):
        html = b'<a href="/zf_user/jobs/view?rec_idx=1">first</a><a href="/zf_user/jobs/view?rec_idx=2">next</a>'
        with patch('korean_catalog.PAUSE', 0), patch('korean_catalog.saramin_page', new_callable=AsyncMock) as fetch:
            fetch.side_effect = [(html, 'utf-8'), FetchError('too many', 'rate_limited')]
            self.assertEqual([row async for row in collect_saramin(2, '')], [])
            self.assertEqual(fetch.await_count, 2)
