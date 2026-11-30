CREATE TABLE dots_relay_test (
 id TEXT PRIMARY KEY NOT NULL,
 hostname TEXT NOT NULL,
 sealed TEXT NOT NULL,
 expires_ms INTEGER NOT NULL,
 state TEXT NOT NULL
);
--> statement-breakpoint
ALTER TABLE dots_relay_test ADD COLUMN kind TEXT NOT NULL DEFAULT 'jane.probe.ready';
--> statement-breakpoint
CREATE TABLE dots_telegram_queue (
 id TEXT PRIMARY KEY NOT NULL,
 content TEXT NOT NULL,
 expires_ms INTEGER NOT NULL,
 state TEXT NOT NULL DEFAULT 'received',
 response TEXT
);
--> statement-breakpoint
ALTER TABLE dots_telegram_queue ADD COLUMN media_kind TEXT;
--> statement-breakpoint
ALTER TABLE dots_telegram_queue ADD COLUMN media_sealed TEXT;
--> statement-breakpoint
CREATE TABLE dots_telegram_media_part (
 id TEXT NOT NULL,
 chunk_index INTEGER NOT NULL,
 sealed TEXT NOT NULL,
 expires_ms INTEGER NOT NULL,
 PRIMARY KEY (id,chunk_index)
);
--> statement-breakpoint
CREATE TABLE dots_telegram_media_ticket (
 key_hash TEXT PRIMARY KEY NOT NULL,
 message_key TEXT NOT NULL,
 expires_ms INTEGER NOT NULL
);
