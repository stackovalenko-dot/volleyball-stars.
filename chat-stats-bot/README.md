# Telegram daily group statistics

This bot counts ordinary messages in the first Telegram group/supergroup where it receives messages, then posts a daily summary at 22:00 Europe/Kyiv time.

## One-time setup

1. Add the bot to the group and make it an administrator.
2. In @BotFather, open Bot Settings → Group Privacy → Turn off. This is required so Telegram sends ordinary group messages to the bot.
3. In GitHub, open Settings → Secrets and variables → Actions → New repository secret.
4. Create a secret named TELEGRAM_BOT_TOKEN and paste the bot token from @BotFather. Never put the token in source files or public chat.
5. In the repository, open Actions and enable workflows if GitHub asks.

The bot starts counting from the moment it is added and configured; it cannot count earlier messages. Tell group members that the bot counts messages and posts a daily summary.

GitHub Actions checks for new messages every five minutes. Daily reports use the Europe/Kyiv time zone, including daylight-saving changes.
