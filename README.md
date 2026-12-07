# backend_2_0 — message log worker

Background worker that stores every Discord guild message and emoji in MySQL.

Mira (`mira_2_0`) does **not** write to MySQL for each message. It puts a small
JSON event in an in-memory buffer, and a background task publishes it to
RabbitMQ. This worker reads events in batches and writes each batch to MySQL
in one transaction. Slow databases and traffic spikes are absorbed by the queue,
not by the Discord bot.

```mermaid
flowchart LR
    D[Discord gateway] -->|on_message / on_raw_message_edit / on_raw_*_delete / on_raw_reaction_*| M[mira_2_0<br/>cogs/message_logger.py]
    M -->|non-blocking buffer| P[EventPublisher task]
    P -->|persistent JSON<br/>exchange bubble.events| Q[(RabbitMQ<br/>queue discord.events)]
    Q -->|prefetch + batches| W[backend_2_0 worker]
    W -->|bulk idempotent INSERT| DB[(MySQL)]
    Q -.->|invalid events| DLQ[(discord.events.dead)]
```

## What gets logged

| Discord event | Table | Notes |
| --- | --- | --- |
| Message sent in a guild | `discord_messages` | One row per message, keyed by the Discord message ID. Holds the **original** content and is never updated |
| Message edited | `discord_message_edits` | One row per edit with the **new** content and Discord's `edited_at`; unique on `(message_id, edited_at)` |
| Message deleted (single or bulk/purge) | `discord_message_deletions` | One row per deleted message with `deleted_at` and `bulk`; content stays in the tables above |
| Emoji inside a message | `discord_message_emojis` | One row per distinct emoji per message, with `count`; both unicode (👋) and custom (`<:name:id>`). Counted from the original content only |
| Reaction added/removed | `discord_reaction_events` | Append-only; `action` is `added` or `removed` |

Direct messages aren't logged. Bot messages are logged with `author_is_bot = 1`.
Link-preview (embed) updates aren't edits and are skipped. Edits and deletes are
also recorded for messages sent before logging started. Those messages have no
row in `discord_messages`, so their original content is unknown. Discord doesn't
say who deleted a message; that information is only in the server audit log.
Every table is append-only, so the order in which events are processed doesn't
matter.

`emoji_key` is the emoji itself for unicode emoji, or the emoji ID for custom
emoji. Group by `emoji_key` when you count emoji. `emoji_name` is a readable
name: `waving_hand`, `thumbs_up_medium_skin_tone`, or the custom emoji's name.
Timestamps are UTC `DATETIME(6)`. `created_at`/`occurred_at` is the Discord
time. `logged_at` is the time the row was inserted.

### Example queries

```sql
-- Messages per day for a server
SELECT DATE(created_at) AS day, COUNT(*) FROM discord_messages
WHERE guild_id = 123 GROUP BY day ORDER BY day;

-- Most active members in the last 7 days
SELECT author_id, author_name, COUNT(*) AS messages FROM discord_messages
WHERE guild_id = 123 AND created_at >= UTC_TIMESTAMP() - INTERVAL 7 DAY
GROUP BY author_id, author_name ORDER BY messages DESC LIMIT 10;

-- Most used emoji in messages
SELECT emoji_key, emoji_name, SUM(count) AS uses FROM discord_message_emojis
WHERE guild_id = 123 GROUP BY emoji_key, emoji_name ORDER BY uses DESC LIMIT 20;

-- Most used reaction emoji (adds only)
SELECT emoji_key, emoji_name, COUNT(*) AS uses FROM discord_reaction_events
WHERE guild_id = 123 AND action = 'added' GROUP BY emoji_key, emoji_name ORDER BY uses DESC LIMIT 20;

-- Full history of one message: original, every edit, and deletion
SELECT 'original' AS version, content, created_at AS at FROM discord_messages WHERE message_id = 456
UNION ALL
SELECT 'edit', content, edited_at FROM discord_message_edits WHERE message_id = 456
UNION ALL
SELECT 'deleted', NULL, deleted_at FROM discord_message_deletions WHERE message_id = 456
ORDER BY at;

-- Current (latest) content of every message, plus whether it was deleted
SELECT m.message_id, m.content AS original,
       COALESCE(latest.content, m.content) AS current_content,
       d.deleted_at
FROM discord_messages m
LEFT JOIN (
    SELECT e.message_id, e.content FROM discord_message_edits e
    WHERE e.edited_at = (SELECT MAX(edited_at) FROM discord_message_edits WHERE message_id = e.message_id)
) latest ON latest.message_id = m.message_id
LEFT JOIN discord_message_deletions d ON d.message_id = m.message_id
WHERE m.guild_id = 123;

-- Deleted messages with their original content (e.g. for moderation)
SELECT d.deleted_at, d.bulk, m.author_name, m.content
FROM discord_message_deletions d JOIN discord_messages m USING (message_id)
WHERE d.guild_id = 123 ORDER BY d.deleted_at DESC LIMIT 50;
```

## Project layout

```text
backend_2_0/
├── src/worker/
│   ├── __main__.py   # entry point: python -m worker (SIGTERM/SIGINT = graceful stop)
│   ├── config.py     # environment settings
│   ├── consumer.py   # RabbitMQ consumer, batching, ack/nack/dead-letter logic
│   ├── database.py   # MySQL engine (UTC, utf8mb4, parameters hidden in logs)
│   ├── events.py     # event validation + emoji extraction -> table rows
│   ├── models.py     # SQLAlchemy models (owned by this project's Alembic)
│   ├── store.py      # bulk idempotent inserts
│   └── topology.py   # exchange/queue declarations (shared contract with Mira)
├── migrations/       # Alembic, version table `alembic_version_backend`
├── tests/
├── docker-compose.yml       # local: worker only, joins mira_2_0's bubble_local network
└── docker-compose.prod.yml  # production: worker + RabbitMQ on infra_external
```

## Local development

Local infrastructure (MySQL and RabbitMQ) is defined in
`mira_2_0/docker-compose.yml`. That file names its network `bubble_local`, so
this project's Compose file can join the same network.

### 1. Configure both projects

```bash
cp ../mira_2_0/.env.example ../mira_2_0/.env   # if you don't have it yet
cp .env.example .env
```

In `mira_2_0/.env`, set `RABBITMQ_PASSWORD` (new and required by the local
Compose file) and `RABBITMQ_URL`. In `backend_2_0/.env`, use the **same**
MySQL and RabbitMQ credentials. Choose hostnames for where the code runs:

| Code runs… | `RABBITMQ_URL` host | `DATABASE_URL` host |
| --- | --- | --- |
| in Docker (Compose) | `rabbitmq:5672` | `mysql:3306` |
| on your machine (`python …`) | `127.0.0.1:5672` | `127.0.0.1:3306` |

### 2. Start MySQL and RabbitMQ

```bash
cd ../mira_2_0
docker compose up -d mysql rabbitmq
```

The RabbitMQ management UI is at <http://127.0.0.1:15672>. Log in with
`RABBITMQ_USER` / `RABBITMQ_PASSWORD`. Check the queues `discord.events` and
`discord.events.dead` there.

> If your MySQL container was created before this change, `docker compose up`
> recreates it on the new `bubble_local` network. The `mysql_data` volume and
> its data are kept.

### 3a. Run the worker on your machine (fastest edit/run loop)

```bash
cd backend_2_0
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt ruff
.venv/bin/alembic upgrade head              # creates the log tables (once / after new migrations)
PYTHONPATH=src .venv/bin/python -m worker   # Ctrl+C stops gracefully
```

### 3b. …or run the worker in Docker

```bash
cd backend_2_0
docker compose build
docker compose run --rm worker alembic -c /app/alembic.ini upgrade head
docker compose up -d worker
docker compose logs -f worker
```

### 4. Run Mira

Start Mira as usual (see `mira_2_0/README.md`). When `RABBITMQ_URL` is set, its
log shows `Connected to RabbitMQ; publishing Discord events to bubble.events`.
Send a message in your test server. With `LOG_LEVEL=DEBUG`, the worker logs
`Stored N event(s)`, and the row appears in `discord_messages`.

The order you start them in doesn't matter. Both sides declare the same durable
queue, so events wait in RabbitMQ until the worker runs. If RabbitMQ itself is
down, Mira buffers up to `MESSAGE_LOG_BUFFER_SIZE` events in memory and retries.

### Tests and lint

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/ruff check src tests migrations && .venv/bin/ruff format --check src tests migrations
```

The tests don't need MySQL or RabbitMQ. They cover event validation and emoji
extraction, batch ack/requeue/dead-letter behaviour, and offline compilation of
the migration.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `RABBITMQ_URL` | required | `amqp://user:pass@host:5672/` |
| `DATABASE_URL` | required | `mysql+pymysql://user:pass@host:3306/db` (URL-encode special characters) |
| `WORKER_BATCH_SIZE` | `200` | Max events per MySQL transaction |
| `WORKER_FLUSH_INTERVAL` | `1.0` | Seconds to wait for a batch to fill before writing anyway |
| `WORKER_PREFETCH` | `2 × batch size` | Unacknowledged deliveries in flight (never below batch size) |
| `WORKER_RETRY_DELAY` | `5.0` | Pause before requeueing after a database outage |
| `LOG_LEVEL` | `INFO` | `DEBUG` logs every stored batch |

## Reliability model

- **At-least-once delivery.** An event is acknowledged only after its MySQL
  transaction commits. Redelivered duplicates are ignored. Messages are unique on
  `message_id`, message emoji on `(message_id, emoji_key)`, and reactions on the
  publisher's `event_id`. Edits are unique on `(message_id, edited_at)` and
  deletions on `message_id`.
- **Database unavailable** (connection lost, deadlock, missing table): the batch
  is held for `WORKER_RETRY_DELAY` and then requeued. Nothing is lost.
- **Invalid event** (bad JSON, unknown type or version, invalid fields): the event
  is rejected to the `discord.events.dead` queue and the rest of the batch is
  stored. If MySQL rejects a whole batch (for example, a data error), the events
  are retried one by one so only the bad one gets dead-lettered. Inspect the
  dead-letter queue in the management UI. After fixing the cause, move its
  messages back with the UI's *Move messages* (shovel plugin) or by
  republishing them to `bubble.events`.
- **Startup** fails with a clear error if the tables don't exist. Run
  `alembic upgrade head` first.
- **Scaling:** you can run several workers on the same queue; inserts are
  idempotent. Ordering between messages isn't guaranteed and isn't needed.
- **Loss window:** Mira's in-memory buffer is lost if Mira crashes while RabbitMQ
  is unreachable. During a normal shutdown, Mira tries to drain the buffer for up
  to 5 seconds.

## Event contract (shared with Mira)

Topology is declared identically in `src/worker/topology.py` and
`mira_2_0/src/event_publisher.py`. **Change both together.** RabbitMQ refuses
to redeclare an existing queue with different arguments.

| Object | Name | Type |
| --- | --- | --- |
| Exchange | `bubble.events` | topic, durable |
| Queue | `discord.events` | durable, bound with `discord.#`, dead-letters to `bubble.events.dlx` |
| Dead-letter exchange / queue | `bubble.events.dlx` / `discord.events.dead` | fanout / durable |

Messages are persistent JSON. The routing key is `discord.<type>`:

```jsonc
{
  "event_id": "4f0c…uuid4",
  "type": "message.created",          // or reaction.added / reaction.removed
  "version": 1,
  "published_at": "2026-11-23T10:00:00.123456+00:00",
  "data": {
    "message_id": 1, "guild_id": 2, "channel_id": 3, "author_id": 4,
    "author_name": "sven", "author_is_bot": false, "content": "hoi 👋",
    "reply_to_message_id": null, "attachment_count": 0,
    "created_at": "2026-11-23T10:00:00+00:00"
  }
}
```

Reaction `data`: `message_id`, `guild_id`, `channel_id`, `user_id`,
`emoji_name` (unicode character, custom name, or `null`), `emoji_id` (custom
only), `emoji_animated`, and `occurred_at`.

`message.edited` `data`: `message_id`, `guild_id`, `channel_id`, `author_id`,
`content` (the new content), and `edited_at` (Discord's edit timestamp).

`message.deleted` `data`: `message_id`, `guild_id`, `channel_id`, `bulk`
(`true` for purges), and `deleted_at`. Mira publishes one event per message in a
bulk delete.

For an incompatible payload change, bump `version` and teach the worker the new
version **before** deploying the new Mira. Old events still in the queue must
keep working.

## Database migrations

The log tables live in the same MySQL database as Mira's tables, but this project
has its own Alembic history:

- Version table `alembic_version_backend`, so it doesn't clash with Mira's `alembic_version`.
- Both `env.py` files only compare their own tables, so `alembic revision --autogenerate`
  in one project never tries to drop the other project's tables.

```bash
.venv/bin/alembic upgrade head
.venv/bin/alembic revision --autogenerate -m "describe change"   # after editing models.py
.venv/bin/alembic check
```

To keep logs in a separate database, point `DATABASE_URL` at it. Nothing else
changes.

## Production

`docker-compose.prod.yml` runs the worker **and RabbitMQ** on the shared
`infra_external` network, where the production MySQL is reachable. RabbitMQ
publishes no host ports. `.github/workflows/deploy.yml` works like Mira's: PRs
deploy the `dev` tag, and merges to `main` deploy `prod`. The workflow bakes the
image into the worker service, runs `alembic upgrade head`, and then runs
`docker compose up -d`.

Host `.env` in the deploy directory (`vars.DEPLOY_PATH`):

```dotenv
RABBITMQ_USER=bubble
RABBITMQ_PASSWORD=<strong password>
RABBITMQ_ALIAS=bubble-rabbitmq-prod           # bubble-rabbitmq-dev for the dev stack
RABBITMQ_URL=amqp://bubble:<password>@bubble-rabbitmq-prod:5672/
DATABASE_URL=mysql+pymysql://…@<mysql host>:3306/<db>?charset=utf8mb4
```

The dev and prod stacks share `infra_external`, so every hostname must be unique
on that network. Always use `RABBITMQ_ALIAS` in URLs, never plain `rabbitmq`.
Set Mira's `RABBITMQ_URL` (in Mira's host `.env`) to the same alias.

Deploy this backend **before** you enable `RABBITMQ_URL` in Mira. RabbitMQ data
(queued events) persists in the `rabbitmq_data` volume.

## Privacy

This stores the full text of every message. Make sure your server's rules or
privacy notice say so, restrict who can read these tables, and consider a
retention job, for example:

```sql
DELETE FROM discord_messages WHERE created_at < UTC_TIMESTAMP() - INTERVAL 180 DAY;
```

Delete in batches on large tables, and clean up the related emoji, reaction,
edit and deletion rows the same way. Keeping deleted messages and earlier edit
versions means content that users deliberately removed is still stored. Mention
this explicitly.
