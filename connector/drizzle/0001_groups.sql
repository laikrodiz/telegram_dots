CREATE TABLE dots_telegram_group_queue (
 id TEXT PRIMARY KEY NOT NULL,
 content TEXT NOT NULL,
 expires_ms INTEGER NOT NULL,
 state TEXT NOT NULL DEFAULT 'received',
 response TEXT
);
--> statement-breakpoint
CREATE INDEX dots_telegram_group_dispatch ON dots_telegram_group_queue(state,expires_ms);
