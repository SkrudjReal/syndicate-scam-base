<div align="center">

# ✦ SYNDICATE Scam Base

**A Telegram bot built with Go and GTG for checking accounts, reviewing scam reports and moderating groups.**

[![Issues](https://img.shields.io/github/issues/SkrudjReal/syndicate-scam-base?style=for-the-badge&color=f0abfc&labelColor=19152e)](https://github.com/SkrudjReal/syndicate-scam-base/issues)
[![Pull requests](https://img.shields.io/github/issues-pr/SkrudjReal/syndicate-scam-base?style=for-the-badge&label=Pull%20requests&color=a5b4fc&labelColor=19152e)](https://github.com/SkrudjReal/syndicate-scam-base/pulls)
[![Stars](https://img.shields.io/github/stars/SkrudjReal/syndicate-scam-base?style=for-the-badge&color=c4b5fd&labelColor=19152e)](https://github.com/SkrudjReal/syndicate-scam-base/stargazers)
[![Forks](https://img.shields.io/github/forks/SkrudjReal/syndicate-scam-base?style=for-the-badge&color=a5b4fc&labelColor=19152e)](https://github.com/SkrudjReal/syndicate-scam-base/forks)

<img src="media/main.jpg" alt="Hatsune Miku on the SYNDICATE Scam Base cover" width="320">

[Quick start](#quick-start) · [Commands](#commands) · [HTTP API](#http-api) · [Operations](gtg/OPERATIONS.md) · [Report a bug](https://github.com/SkrudjReal/syndicate-scam-base/issues/new)

</div>

## Quick start

The bot uses the [GTG Bot API template](https://github.com/i-execute/GTG-BotAPI-template), Go 1.27.4 and MySQL. Run these commands from the repository root.

```bash
cp -n settings.env.example settings.env
cd gtg
cp -n runtime.env.example runtime.env
export GOWORK=off
go build -o bin/syndicate ./cmd/bot
go test ./...
```

Fill in the private settings and [prepare MySQL](gtg/OPERATIONS.md#mysql). Stop any process using the same Telegram session. To restrict replies to your test account, set `TEST_USER_ID` to its numeric Telegram ID and run this from `gtg/`.

```bash
SETTINGS_FILE=../settings.env PROBE_USER_ID="${TEST_USER_ID:?}" ./bin/syndicate
```

## Commands

The bot accepts these commands in Russian. Replace `@user` with a username or numeric ID, or reply to a message.

| Command | Action |
| --- | --- |
| `скам помощь` | Show available commands |
| `чек @user` | Check an account against the database |
| `.айди @user` | Look up a Telegram ID |
| `скам заявки` | Review pending reports |
| `скам стата 7` | Show the admin leaderboard for seven days |
| `скам среднее 7` | Show daily averages by admin and chat |
| `+скам баны` / `-скам баны` | Enable or disable automatic bans in the current group |

## HTTP API

Set a unique `API_KEY` in `settings.env`. From `gtg/`, run `go run ./cmd/api` to start the standalone MySQL lookup service on port 8000. Restrict access to trusted clients and use TLS when exposing it through a proxy.

```bash
curl -H "X-API-Key: ${API_KEY:?}" 'http://localhost:8000/api/scam/check?link=@example'
```

Export the same key in your client shell. Both `link` and `user_id` accept an ID or username. If you send both, they must match.
