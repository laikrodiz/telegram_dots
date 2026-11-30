# Security and privacy

One private Telegram bot, one verified owner, one owner-only Sites instance, one intended Dot. Do not offer this release to multiple users or deploy the Worker on an unauthenticated public host. Keep ChatGPT account controls enabled. Initiate pairing from a verified operator terminal and send the challenge only to the intended bot.

Messages and files pass through Telegram, your relay and private Site, and your selected Dot. This is not end-to-end encryption. Pairing is your opt-in for content you submit directly. The release rejects forwarded and quoted messages, group traffic and other senders. Use only material you are entitled to provide and avoid regulated or sensitive information. Do not log bodies, access tokens, webhook URLs, or user identifiers. Hosts and backups are your responsibility.

The Site encrypts transient content with a separate key. Message records expire after one hour; staged outbound files expire after 15 minutes; raw download tickets expire after 90 seconds and can be used once. Cleanup happens on access, with body and file cleanup after a recorded delivery outcome. Protect persistent volumes and backups with disk encryption. For immediate removal, stop the relay, unsubscribe, revoke credentials, and delete Site storage and local state. Managed platform retention is separate.

Report a security issue privately to the repository maintainer through GitHub’s private vulnerability reporting if enabled. Keep credentials, chat IDs, and real messages out of issues and repro cases. Before any hosted or multi-user deployment, obtain applicable platform and privacy review.
