# Memory schema: proposal for phase 1 (not implemented yet)

Spec section 8 asks to show the schema before implementing. Phase 0 created only the
runtime tables (audit_log, agents, runs, conversations, messages, approvals, trust).

```sql
CREATE TABLE sources (            -- one row per connected account
  id TEXT PRIMARY KEY, kind TEXT,  -- 'graph', 'gmail', 'files'
  account_label TEXT, tenant_ref TEXT, delta_state TEXT, last_sync TEXT);

CREATE TABLE items (               -- emails, events, chat messages, files, transcripts
  id TEXT PRIMARY KEY, source_id TEXT REFERENCES sources(id),
  kind TEXT, external_id TEXT, thread_id TEXT, web_link TEXT,
  created_at TEXT, updated_at TEXT, title TEXT, sender TEXT,
  participants TEXT,               -- JSON list of person ids / addresses
  lang TEXT, text TEXT, deleted INTEGER DEFAULT 0,
  UNIQUE(source_id, external_id));

CREATE TABLE chunks (id INTEGER PRIMARY KEY, item_id TEXT REFERENCES items(id)
  ON DELETE CASCADE, ord INTEGER, text TEXT, embedding BLOB);
CREATE VIRTUAL TABLE chunks_fts USING fts5(text, content='chunks', content_rowid='id',
  tokenize='unicode61 remove_diacritics 2');

CREATE TABLE people (id TEXT PRIMARY KEY, display_name TEXT, emails TEXT, aliases TEXT,
  organization TEXT, role TEXT, relationship TEXT, language TEXT, internal INTEGER,
  source_item_id TEXT, confirmed INTEGER DEFAULT 0);

CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT, summary TEXT, status TEXT,
  people TEXT, source_item_ids TEXT);

CREATE TABLE commitments (id TEXT PRIMARY KEY, direction TEXT, -- 'owed_by_user' | 'owed_to_user'
  who TEXT, what TEXT, due TEXT, status TEXT, source_item_id TEXT NOT NULL,
  extracted_by TEXT, confirmed INTEGER DEFAULT 0, created_at TEXT);

CREATE TABLE facts (id TEXT PRIMARY KEY, statement TEXT, source_item_id TEXT,
  origin TEXT,                     -- 'user_said' | 'extracted'
  created_at TEXT, confirmed INTEGER DEFAULT 0);
```

Rules: every commitment, fact and summary points to a source item; extraction is
idempotent (keyed on item id + extractor version); "forget" deletes the item, its chunks and
everything derived from it; re-pointing to a new tenant re-indexes a source.
