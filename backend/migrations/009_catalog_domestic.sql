ALTER TABLE catalog_postings ADD COLUMN domestic boolean NOT NULL DEFAULT false;

-- Only backfill locations we can identify unambiguously in the existing feed.
UPDATE catalog_postings SET domestic=true
WHERE platform='Lever' AND lower(btrim(location)) IN ('seoul', 'seoul, south korea', 'south korea', '서울', '서울특별시', '대한민국');
