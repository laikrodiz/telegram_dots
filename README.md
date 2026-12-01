# Telegram Dots

Message the Dot you already use in ChatGPT from a private Telegram bot. Send a question or a photo, and get one reply back in the same chat. Ask for a generated file and the bot can return it as an attachment.

## Install with Codex

Open this repo in Codex and say:

> Install Telegram Dots for my existing Dot. Use my private ChatGPT Sites and a dedicated VPS service. Follow AGENTS.md and install.json, do the setup yourself, and pause only if I need to authorize something. Verify one real reply in Telegram.

You need a **VPS**, a **ChatGPT Dot with MCP Events and private Sites**, and a dedicated Telegram bot from [BotFather](https://t.me/BotFather). Give Codex access to the target VPS and your ChatGPT workspace. Create or authorize the bot when asked. Enter secrets only through the private setup prompts. No OpenAI model API key is used by this setup.

### How it works

The VPS runs the Telegram relay. A private ChatGPT Site stores the encrypted queue and connects messages to your existing Dot. The VPS needs no new public listener. There’s no second assistant.

- **Private chat:** send text, photos, stickers, voice notes, and PDFs. Voice notes are transcribed locally; the bot can extract PDF text and return generated files as attachments.
- **Stickers and reactions:** static stickers are read as images. Animated and video stickers use a still preview if Telegram provides one. The bot can react to an original private message with one emoji instead of sending a text reply.
- **Proactive updates:** opt in with `/updates on` to get short, worthwhile scheduled or triggered job updates in the paired private bot chat. Keep ordinary replies where the conversation started. See the [automation setup](docs/SETUP.md#proactive-updates).
- **Groups:** once enabled, an owner-added bot responds only to direct mentions or replies. It explains where the message goes the first time someone addresses it; they can address the bot again to proceed. A direct reply needs no mention. Ordinary group chatter stays out of the bridge; settings and machine work stay in the verified private chat.
- **Forwards:** once enabled, forward material you have permission to share with ChatGPT. Handle that permission yourself at setup, or choose the built-in per-item author confirmation.

Prefer setting it up yourself? See the [manual setup](docs/SETUP.md). For privacy, deletion, and what crosses the bridge, see [SECURITY.md](SECURITY.md).

**v0.5.0 · experimental · one owner per installation.** The underlying bridge works on an existing Dot. The public package passed local installer, routing, media, reaction and permission tests; verify it on your own account before relying on it. Independent project, not an official OpenAI or Telegram product.
