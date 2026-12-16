<div align="center">

# ✦ SYNDICATE Scam Base

**Telegram-бот для проверки пользователей, разбора жалоб и модерации групп.**

[![Issues](https://img.shields.io/github/issues/SkrudjReal/syndicate-scam-base?style=for-the-badge&color=f0abfc&labelColor=19152e)](https://github.com/SkrudjReal/syndicate-scam-base/issues)
[![Pull requests](https://img.shields.io/github/issues-pr/SkrudjReal/syndicate-scam-base?style=for-the-badge&label=Pull%20requests&color=a5b4fc&labelColor=19152e)](https://github.com/SkrudjReal/syndicate-scam-base/pulls)
[![Stars](https://img.shields.io/github/stars/SkrudjReal/syndicate-scam-base?style=for-the-badge&color=c4b5fd&labelColor=19152e)](https://github.com/SkrudjReal/syndicate-scam-base/stargazers)
[![Forks](https://img.shields.io/github/forks/SkrudjReal/syndicate-scam-base?style=for-the-badge&color=a5b4fc&labelColor=19152e)](https://github.com/SkrudjReal/syndicate-scam-base/forks)

<img src="media/main.jpg" alt="Мику Хатсуне на обложке SYNDICATE Scam Base" width="100%">

[Быстрый старт](#быстрый-старт) · [Команды](#команды) · [Документация](#документация) · [Сообщить об ошибке](https://github.com/SkrudjReal/syndicate-scam-base/issues/new)

</div>

Ответьте на сообщение командой `чек`, чтобы проверить автора по базе SYNDICATE. Если запись есть, бот покажет причину и доступные доказательства. Отсутствие записи не гарантирует безопасность сделки.

## Команды

| Команда | Что делает бот |
| --- | --- |
| `чек @username` или `чек @777000` | Проверяет пользователя по имени или Telegram ID. |
| `скам заявки` | Открывает очередь жалоб с пагинацией для администраторов базы. |
| `+скам баны` и `-скам баны` | Включает и выключает автобан в текущей группе по команде её администратора. |
| `скам стата` | Показывает тот же отчёт за день, который бот отправляет в 21:00 МСК. |
| `скам среднее 7` | Показывает средние показатели за сутки и таблицу активности по чатам. |
| `скам помощь` | Открывает справку с командами по ролям. |

> [!IMPORTANT]
> Автобан включён по умолчанию во всех группах, кроме чата базы [@syndibase](https://t.me/syndibase). Бот проверяет ID отправителя каждого нового сообщения. Для блокировки ему нужно право ограничивать участников.

## Быстрый старт

Основная версия находится в [`gtg/`](gtg/). Она использует Go 1.27.4, [GTG](https://github.com/i-execute/GTG), MTProto и Telegram Bot API. Для сборки достаточно Go.

```bash
git clone https://github.com/SkrudjReal/syndicate-scam-base.git
cd syndicate-scam-base/gtg
export GOWORK=off
go build -o ./bin/syndicate ./cmd/bot
go test ./...
```

Для запуска нужны токен бота, Telegram API ID и API hash, а также MySQL с готовыми таблицами. Бот не создаёт схему автоматически.

```bash
cp -n ../settings.env.example ../settings.env
cp -n runtime.env.example runtime.env
```

Заполните оба файла и начните с [ограниченного запуска](gtg/MIGRATION.md#ограниченный-запуск). В этом режиме бот отвечает только тестировщику в личных сообщениях. Перед запуском остановите другие экземпляры с тем же токеном.

## Документация

- [Настройка рабочего окружения](gtg/MIGRATION.md#рабочее-окружение) — сессия помощника, Redis, медиа и внешние API.
- [Рейтинг администраторов](gtg/MIGRATION.md#рейтинг-администраторов) — начисление очков и статистика по чатам.
- [Сравнение с версией на Python](gtg/PARITY.md) — перенесённые функции и известные различия.
