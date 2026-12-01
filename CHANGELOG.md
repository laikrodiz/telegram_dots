# Changelog

## 0.3.0 (experimental)

Local voice transcription, PDF text/OCR, opt-in group replies with per-sender consent, and item-scoped forwarding with verified authorship.

## 0.2.0 (experimental)

Codex-guided install, redacted doctor, and a durable callback outbox for incoming DMs. A temporary callback failure no longer holds the Telegram intake loop; retries retain the original event ID and stop after eight attempts. Sites + VPS is the supported path.

## 0.1.0 (experimental)

Owner-only Telegram-to-Dot event transport, bounded draft bundles, private media retrieval, and one artifact per authorized reply. Includes Docker Compose, a pairing wizard, and offline verification tests. This distribution has no group access, alert delivery, forwarded-message processing, or separate AI backend.
