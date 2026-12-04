ALTER TABLE postings ADD COLUMN platform text NOT NULL DEFAULT '기타'
  CHECK (platform IN ('원티드', '사람인', '기타'));

UPDATE postings SET platform = CASE
  WHEN source_url ~* '^https://([a-z0-9-]+\.)*wanted\.co\.kr([:/?]|$)' THEN '원티드'
  WHEN source_url ~* '^https://([a-z0-9-]+\.)*saramin\.co\.kr([:/?]|$)' THEN '사람인'
  ELSE '기타'
END WHERE source_url IS NOT NULL;
