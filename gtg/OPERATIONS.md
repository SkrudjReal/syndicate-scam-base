# Running SYNDICATE

Run all commands from this directory. Keep both environment files, session data and backups private.

## MySQL

Use an existing SYNDICATE database or initialize an **empty** database with the commands below. Set `MYSQL_DATABASE` to the new database name and configure your MySQL client credentials first. The first command converts the test schema into persistent tables.

```bash
sed 's/CREATE TEMPORARY TABLE/CREATE TABLE/g' internal/bot/testdata/schema.sql | mysql "${MYSQL_DATABASE:?}"
for table in moderation chat_messages chat_coverage; do
  mysql "$MYSQL_DATABASE" < "internal/bot/assets/$table.sql"
done
```

## Live mode

Configure Telegram credentials, admin IDs and database access in [settings.env](../settings.env.example). Set chat IDs and reporting destinations in [runtime.env](runtime.env.example). Keep the media directory next to settings.env. To use the helper account, set `HELPER_SESSION` to its private SQLite session path. The default is `core/sessions/ses.session` relative to the settings directory.

Stop the probe and any other process using the session. Unset `PROBE_USER_ID` and `CHECK_ACCOUNT` before starting the bot.

```bash
SETTINGS_FILE=../settings.env SYNDICATE_MODE=live ./bin/syndicate
```

Live mode enables group moderation and daily reports at 21:00 Moscow time. Verify permissions in a test group first. Automatic bans are enabled by default except in @syndibase.

## Tests

Use a disposable MySQL server with an empty `syndicate_test` database and root access through a local socket. Without `SYNDICATE_TEST_SOCKET`, database tests are skipped.

```bash
export GOWORK=off
SYNDICATE_TEST_SOCKET="${TEST_SOCKET:?}" go test -race -count=1 ./...
go vet ./...
go mod verify
```
