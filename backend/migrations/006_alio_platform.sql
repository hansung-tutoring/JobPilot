ALTER TABLE postings DROP CONSTRAINT postings_platform_check;
ALTER TABLE postings ADD CONSTRAINT postings_platform_check
  CHECK (platform IN ('원티드', '사람인', '잡코리아', '잡알리오', '기타'));

UPDATE postings SET platform = '잡알리오'
  WHERE source_url ~* '^https://job\.alio\.go\.kr([:/?]|$)';
