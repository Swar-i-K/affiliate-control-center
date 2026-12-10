# Telegram bot setup

1. In Telegram, message `@BotFather`, run `/newbot`, and copy the bot token.
2. Start a private chat with your bot and send `/start`.
3. Obtain your numeric chat ID from a trusted Telegram getUpdates viewer or the Bot API response after messaging the bot. Do not share it publicly.
4. Add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` as Actions secrets.
5. Create a fine-grained GitHub PAT restricted to this central repository with Actions: Read and write, Contents: Read and write. Store as `GH_PAT`.
6. Manually run **Telegram Approval Poller** once to test. Scheduled polling runs every 5 minutes.

Security: never put bot tokens or PATs in repository files, issues, or chat messages. Restrict the bot to your own chat ID before using it for production. This starter uses a single configured chat ID.
