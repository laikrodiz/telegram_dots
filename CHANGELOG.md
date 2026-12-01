# Changelog

## 0.5.0 (experimental)

Add opt-in proactive private Telegram summaries for scheduled or triggered Dot jobs, without duplicating ordinary conversations. The encrypted queue uses an event digest to suppress replays, checks revocation before delivery, and never retries ambiguous Telegram sends. Includes an additive Site database migration and an updated relay.

## 0.4.1 (experimental)

Carry verified Telegram routing metadata through the group reply pipeline, including replies with no mention in the text. Verify the paired owner without exposing IDs. Group messages cannot authorize settings changes, access to private data, or computer work.

## 0.4.0 (experimental)

Add single-emoji private replies, static sticker previews, and thumbnail-only previews for animated and video stickers. Allow a directed group message after disclosure without a separate command, and offer owner-managed forwarding permission alongside verified per-item author codes. Optional sharing stays off for fresh installs; existing configurations keep their settings.

## 0.3.0 (experimental)

Local voice transcription, PDF text/OCR, opt-in group replies with per-sender consent, and item-scoped forwarding with verified authorship.

## 0.2.0 (experimental)

Codex-guided install, redacted doctor, and a durable callback outbox for incoming DMs. A temporary callback failure no longer holds the Telegram intake loop; retries retain the original event ID and stop after eight attempts. Sites + VPS is the supported path.

## 0.1.0 (experimental)

Owner-only Telegram-to-Dot event transport, bounded draft bundles, private media retrieval, and one artifact per authorized reply. Includes Docker Compose, a pairing wizard, and offline verification tests. This distribution has no group access, alert delivery, forwarded-message processing, or separate AI backend.
