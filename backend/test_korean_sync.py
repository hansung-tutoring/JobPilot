import asyncio
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from psycopg import sql
from psycopg.types.json import Jsonb

import app
import korean_sync as sync
from catalog import material_state
from korean_catalog import catalog_row, saramin_detail
from posting_sources import assemble, url_source


FULL = {"title": "검색 개발자", "company": "테스트 기업", "location": "서울 종로구",
        "deadline": "2099.12.01 18:00", "sections": [["주요업무", ["검색 API 개발"]], ["자격요건", ["서버 운영 경험"]]]}
IMAGE = FULL | {"sections": [], "issue": {"code": "image_only", "reason": "이미지형 공고입니다."}}


class CollectorDataTests(unittest.TestCase):
    def test_full_deadline_only(self):
        self.assertEqual(sync.closing_at("2026.12.09(수) 18:00").hour, 18)
        self.assertIsNone(sync.closing_at("~12/9(수)"))
        self.assertIsNone(sync.closing_at("2026.02.30"))

    def test_saramin_distinguishes_documented_absence_from_missing_template(self):
        metadata = '<div class="jv_header"><h1 class="tit_job">채용</h1></div>'
        content = '''<div class="job-content"><div id="template_recruitment_field">
          <div><p class="info-block__title">주요업무</p><p>서비스 개발</p></div>
          <div><p class="info-block__title">자격요건</p><p>서버 운영</p></div>
        </div></div>'''
        self.assertEqual(saramin_detail((metadata + content).encode(), 'utf-8')["preferred"], "not_listed")
        self.assertEqual(saramin_detail(metadata.encode(), 'utf-8', allow_partial=True)["preferred"], "unknown")

    def test_repeated_role_headings_are_not_counted_as_work_or_combined(self):
        role_sections = [["주요업무", ["• 검색 개발자", "- 검색 엔진 개발", "• 데이터 분석가", "- 지표 데이터 분석"]],
                         ["필수조건", ["• 검색 개발자", "- 검색 운영 경험", "• 데이터 분석가", "- 통계 실무 경험"]]]
        row = catalog_row("사람인", "123", FULL | {"sections": role_sections})
        source = url_source(row[11], row[9])
        self.assertTrue(assemble([source])[1]["role_required"])
        revised, _ = assemble([source], "검색 개발자")
        self.assertIn("검색 운영 경험", revised)
        self.assertNotIn("통계 실무 경험", revised)


class CollectorDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "test_korean_" + uuid4().hex
        with app.db() as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        cls.env = patch.dict(os.environ, {"PGOPTIONS": "-c search_path=" + cls.schema, "APP_ENV": "local"})
        cls.env.start()
        app.migrate()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        with app.db() as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))

    def test_active_guard_counters_and_preserve_completed_rows_on_block(self):
        run = sync.start(app.db, "사람인", "개발", 3)
        self.assertIsNone(sync.start(app.db, "사람인", "다른 검색", 10))
        run = sync.claim(app.db, "사람인")

        async def events(limit, _):
            yield {"type": "found", "count": 5}
            yield {"type": "attempt", "id": "123"}
            yield {"type": "result", "id": "123", "data": FULL}
            yield {"type": "attempt", "id": "124"}
            yield {"type": "result", "id": "124", "data": IMAGE}
            yield {"type": "attempt", "id": "125"}
            yield {"type": "issue", "id": "125", "code": "access_blocked", "reason": "HTTP 403"}

        with patch.object(sync, "saramin_events", events):
            asyncio.run(sync.execute(app.db, run))
        end = sync.latest(app.db, "사람인")
        self.assertEqual(end["status"], "partial")
        self.assertEqual(end["stats"], sync.STATS | dict(found=5, attempted=3, inserted=2,
                                                         body_ready=1, incomplete=1, unsupported=1, failed=1, unattempted=2))
        self.assertEqual(app.catalog_list(platform="사람인", user=app.LOCAL_USER)["total"], 2)
        self.assertEqual(end["errors"][-1]["code"], "access_blocked")

    def test_upsert_stable_identity_and_never_replace_full_body_with_partial(self):
        with app.db() as conn:
            self.assertEqual(sync.stage(conn, "잡코리아", "880", FULL), ("inserted", "body_ready", None))
            before = conn.execute("SELECT * FROM catalog_postings WHERE external_id='880'").fetchone()
        with app.db() as conn:
            self.assertEqual(sync.stage(conn, "잡코리아", "880", FULL), ("unchanged", "body_ready", None))
            self.assertEqual(sync.stage(conn, "잡코리아", "880", IMAGE)[:2], ("unchanged", "metadata_only"))
            unchanged = conn.execute("SELECT * FROM catalog_postings WHERE external_id='880'").fetchone()
            self.assertEqual(unchanged["synced_at"], before["synced_at"])
            self.assertEqual(material_state(unchanged["body"]), "body_ready")
        with app.db() as conn:
            conn.execute("INSERT INTO postings(id,owner,body,digest) VALUES(%s,%s,%s,%s)",
                         (posting := uuid4(), app.LOCAL_USER, before["body"], "initial-880"))
            conn.execute("""INSERT INTO analyses(id,owner,posting_id,body,profile,as_of,mode,model,fingerprint,status,catalog_id,source_snapshot)
                VALUES(%s,%s,%s,%s,%s,current_date,'example','example-v4','initial-880','done',%s,%s)""",
                (analysis := uuid4(), app.LOCAL_USER, posting, before["body"], Jsonb([]), before["id"],
                 Jsonb({"catalog_material_at": before["material_changed_at"].isoformat(), "sources": []})))
        self.assertFalse(app.detail(analysis, app.LOCAL_USER)["reanalysis_needed"])
        with app.db() as conn:
            amended = FULL | {"deadline": (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y.%m.%d")}
            self.assertEqual(sync.stage(conn, "잡코리아", "880", amended)[:2], ("updated", "body_ready"))
        detail = app.catalog_detail(before["id"], app.LOCAL_USER)
        self.assertFalse(detail["accepting"])
        self.assertTrue(detail["reanalysis_needed"])
        self.assertTrue(app.detail(analysis, app.LOCAL_USER)["reanalysis_needed"])
        self.assertEqual(app.detail(analysis, app.LOCAL_USER)["body"], before["body"])
        self.assertEqual(app.catalog_list(platform="잡코리아", user=app.LOCAL_USER)["total"], 0)
        self.assertEqual(app.catalog_list(platform="잡코리아", ongoing=False, user=app.LOCAL_USER)["total"], 1)
