PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS meetings (
 id INTEGER PRIMARY KEY, date TEXT NOT NULL, description TEXT,
 source_url TEXT NOT NULL, video_url TEXT, minutes_url TEXT, agenda_url TEXT,
 items_status TEXT NOT NULL DEFAULT 'pending', items_error TEXT,
 raw_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
 id INTEGER PRIMARY KEY, meeting_id INTEGER NOT NULL REFERENCES meetings(id),
 sequence INTEGER, agenda_number TEXT, title TEXT NOT NULL,
 agenda_note TEXT, minutes_note TEXT, matter_id INTEGER,
 category TEXT NOT NULL, raw_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL,
 candidate_written_comment INTEGER NOT NULL DEFAULT 0,
 local_path TEXT, extracted_text TEXT, extraction_status TEXT NOT NULL DEFAULT 'pending'
);
CREATE TABLE IF NOT EXISTS item_documents (
 item_id INTEGER NOT NULL REFERENCES items(id),
 document_id INTEGER NOT NULL REFERENCES documents(id),
 PRIMARY KEY(item_id, document_id)
);
CREATE TABLE IF NOT EXISTS document_exclusions (
 document_id INTEGER PRIMARY KEY REFERENCES documents(id),
 rule TEXT NOT NULL, reason TEXT NOT NULL
);
-- One row is one source section, potentially containing several speakers.
-- Minutes are summaries; they must never be presented as verbatim transcripts.
CREATE TABLE IF NOT EXISTS records (
 id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL UNIQUE REFERENCES items(id),
 kind TEXT NOT NULL CHECK(kind IN ('minutes_summary','written_reference')),
 title TEXT NOT NULL, text TEXT NOT NULL, review_status TEXT NOT NULL DEFAULT 'unreviewed'
);
-- Verified individual contributions can later be split from source sections.
CREATE TABLE IF NOT EXISTS comments (
 id INTEGER PRIMARY KEY, meeting_id INTEGER NOT NULL REFERENCES meetings(id),
 item_id INTEGER REFERENCES items(id), document_id INTEGER REFERENCES documents(id),
 speaker_as_recorded TEXT, kind TEXT NOT NULL CHECK(kind IN ('spoken','written')),
 text TEXT NOT NULL, text_basis TEXT NOT NULL CHECK(text_basis IN
 ('verbatim_verified','automatic_transcript','minutes_summary','written_original','ocr')),
 source_url TEXT NOT NULL, source_locator TEXT, start_seconds REAL, end_seconds REAL,
 review_status TEXT NOT NULL DEFAULT 'unreviewed', source_key TEXT UNIQUE,
 CHECK(start_seconds IS NULL OR start_seconds >= 0),
 CHECK(end_seconds IS NULL OR start_seconds IS NULL OR end_seconds >= start_seconds)
);
CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5(title, text, content='records', content_rowid='id');
CREATE VIRTUAL TABLE IF NOT EXISTS comments_fts USING fts5(speaker_as_recorded,text,content='comments',content_rowid='id');
CREATE TABLE IF NOT EXISTS comment_exclusions (
 source_key TEXT PRIMARY KEY, rule TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS included_comments AS
 SELECT c.* FROM comments c WHERE NOT EXISTS
 (SELECT 1 FROM document_exclusions e WHERE e.document_id=c.document_id)
 AND NOT EXISTS (SELECT 1 FROM comment_exclusions e WHERE e.source_key=c.source_key);
CREATE TRIGGER IF NOT EXISTS comments_ai AFTER INSERT ON comments BEGIN
 INSERT INTO comments_fts(rowid,speaker_as_recorded,text) VALUES(new.id,new.speaker_as_recorded,new.text);
END;
CREATE TRIGGER IF NOT EXISTS comments_ad AFTER DELETE ON comments BEGIN
 INSERT INTO comments_fts(comments_fts,rowid,speaker_as_recorded,text) VALUES('delete',old.id,old.speaker_as_recorded,old.text);
END;
CREATE TRIGGER IF NOT EXISTS comments_au AFTER UPDATE ON comments BEGIN
 INSERT INTO comments_fts(comments_fts,rowid,speaker_as_recorded,text) VALUES('delete',old.id,old.speaker_as_recorded,old.text);
 INSERT INTO comments_fts(rowid,speaker_as_recorded,text) VALUES(new.id,new.speaker_as_recorded,new.text);
END;
CREATE TRIGGER IF NOT EXISTS records_ai AFTER INSERT ON records BEGIN
 INSERT INTO records_fts(rowid,title,text) VALUES(new.id,new.title,new.text);
END;
CREATE TABLE IF NOT EXISTS legacy_minutes (
 meeting_id INTEGER PRIMARY KEY REFERENCES meetings(id), matter_id INTEGER NOT NULL,
 text_id INTEGER, version TEXT, text TEXT, status TEXT NOT NULL DEFAULT 'pending', error TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS legacy_fts USING fts5(text);
CREATE TRIGGER IF NOT EXISTS legacy_au AFTER UPDATE OF text ON legacy_minutes BEGIN
 DELETE FROM legacy_fts WHERE rowid=new.meeting_id;
 INSERT INTO legacy_fts(rowid,text) SELECT new.meeting_id,new.text WHERE new.text IS NOT NULL;
END;
CREATE TRIGGER IF NOT EXISTS legacy_ad AFTER DELETE ON legacy_minutes BEGIN
 DELETE FROM legacy_fts WHERE rowid=old.meeting_id;
END;
CREATE TRIGGER IF NOT EXISTS records_ad AFTER DELETE ON records BEGIN
 INSERT INTO records_fts(records_fts,rowid,title,text) VALUES('delete',old.id,old.title,old.text);
END;
CREATE TRIGGER IF NOT EXISTS records_au AFTER UPDATE ON records BEGIN
 INSERT INTO records_fts(records_fts,rowid,title,text) VALUES('delete',old.id,old.title,old.text);
 INSERT INTO records_fts(rowid,title,text) VALUES(new.id,new.title,new.text);
END;
CREATE INDEX IF NOT EXISTS items_meeting ON items(meeting_id);
CREATE INDEX IF NOT EXISTS meetings_date ON meetings(date);
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(name,text);
CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE OF name,extracted_text ON documents BEGIN
 DELETE FROM documents_fts WHERE rowid=new.id;
 INSERT INTO documents_fts(rowid,name,text)
 SELECT new.id,new.name,new.extracted_text WHERE new.extracted_text IS NOT NULL;
END;
CREATE TABLE IF NOT EXISTS archive_meetings (
 id INTEGER PRIMARY KEY, date TEXT NOT NULL, source_url TEXT NOT NULL,
 pdf_url TEXT, local_path TEXT, text TEXT, status TEXT NOT NULL DEFAULT 'pending', error TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS archive_fts USING fts5(text);
CREATE TRIGGER IF NOT EXISTS archive_au AFTER UPDATE OF text ON archive_meetings BEGIN
 DELETE FROM archive_fts WHERE rowid=new.id;
 INSERT INTO archive_fts(rowid,text) SELECT new.id,new.text WHERE new.text IS NOT NULL;
END;
