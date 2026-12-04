ALTER TABLE catalog_postings ADD COLUMN capture_text text;
ALTER TABLE catalog_postings ADD COLUMN captured_documents jsonb NOT NULL DEFAULT '[]';
