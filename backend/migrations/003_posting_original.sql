ALTER TABLE postings ADD COLUMN original_body text CHECK (length(original_body) <= 20000);
