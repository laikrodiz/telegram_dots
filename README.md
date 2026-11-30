# Telegram Dots

Message the Dot you already use in ChatGPT from a private Telegram bot. Send a question or a photo, and get one reply back in the same chat. Ask for a generated file and the bot can return it as an attachment.

## Install with Codex

Open this repo in Codex and say:

> Install Telegram Dots for my existing Dot. Use my private ChatGPT Sites and a dedicated VPS service. Follow AGENTS.md and install.json, do the setup yourself, and pause only if I need to authorize something. Verify one real reply in Telegram.

You need a **VPS**, a **ChatGPT Dot with MCP Events and private Sites**, and a dedicated Telegram bot from [BotFather](https://t.me/BotFather). Give Codex access to the target VPS and your ChatGPT workspace. Create or authorize the bot when asked. Enter secrets only through the private setup prompts. No OpenAI model API key is used by this setup.

### How it works

The VPS runs the Telegram relay. A private ChatGPT Site stores the encrypted queue and connects messages to your existing Dot. The VPS needs no new public listener. There’s no second assistant.

- **Included:** owner-only private DMs, message bursts combined into one reply, photos and supported file transport, and generated files returned as Telegram attachments.
- **Not in this release:** groups, forwarding other people’s messages, automatic voice transcription and PDF extraction. PDF files can still be transferred. The public release keeps those privacy boundaries deliberately narrow.

Prefer setting it up yourself? See the [manual setup](docs/SETUP.md). For privacy, deletion, and what crosses the bridge, see [SECURITY.md](SECURITY.md).

**v0.2.0 · experimental · one owner per installation.** The underlying bridge works on an existing Dot. The public package is tested offline; verify it on your own account before relying on it. Independent project, not an official OpenAI or Telegram product.
