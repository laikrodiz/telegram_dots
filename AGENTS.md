# Codex setup instructions

Use `install.json` for the order and `docs/SETUP.md` for exact steps. The default is **owner-only ChatGPT Sites + one dedicated VPS relay**. Do not start a different model, add public access, request an OpenAI API key, or change another bot or service.

1. Locate the requested existing Dot, private Sites workspace, and user-authorized VPS. Run the file checks and offline tests. Pick Docker if available or native Python in a dedicated service. Don't replace host runtimes or ask the owner to run checks Codex can do.
2. Build the connector from `connector/`. Create or reuse only the designated owner-only Site, configure isolated storage and relay credentials, deploy the exact build, and confirm the connector advertises the event and the three tools. Documented authenticated Site access is required. Never paste secrets into chat or put them in Git. Ask the owner only for an approval the UI reserves for them, bot creation/private token entry, or a pairing step; tell them immediately in their active conversation if a separate ChatGPT approval is waiting.
3. On the VPS, configure a dedicated bot and run only one polling process per token. For a live update, keep the current service, handle, state, and credentials; test first, stage code separately, and take a rollback copy. Never replace an unrelated agent. Refuse an unexpected webhook or identity instead of removing it.
4. Subscribe the user's intended Dot through the private connector. Verify authenticated callback registration, one fresh Telegram reply, and no duplicate on restart. A successful build, app discovery, or queue receipt is not a live reply. Check `python3 relay/doctor.py` for redacted readiness and failure counts.
5. Produce a concise status report: installed or blocked, what was verified, and the precise one step the owner needs if blocked. No external publication, data-sharing change, or avatar change without separate authorization.

If pairing or permissions fail, stop the candidate and leave a working installation alone. Never weaken private Site access or callback verification to force an install.
