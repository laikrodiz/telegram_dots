CREATE TABLE telegram_notice_preference (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 generation INTEGER NOT NULL,
 last_message_id INTEGER NOT NULL,
 principal TEXT NOT NULL
);
--> statement-breakpoint
CREATE TABLE telegram_notices (
 id TEXT PRIMARY KEY,
 principal TEXT NOT NULL,
 generation INTEGER NOT NULL,
 ciphertext TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('queued','sending','sent','rejected','cancelled','expired','delivery_unknown')),
 created_ms INTEGER NOT NULL,
 expires_ms INTEGER NOT NULL
);
--> statement-breakpoint
CREATE INDEX telegram_notice_queue ON telegram_notices(state,created_ms);
