ALTER TABLE postings DROP CONSTRAINT postings_platform_check;
ALTER TABLE postings ADD CONSTRAINT postings_platform_check
  CHECK (platform IN ('원티드', '사람인', '잡코리아', '기타'));

UPDATE postings SET platform = '잡코리아'
  WHERE source_url ~* '^https://([a-z0-9-]+\.)*jobkorea\.co\.kr([:/?]|$)';
