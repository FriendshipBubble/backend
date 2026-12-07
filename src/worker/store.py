"""Bulk, idempotent MySQL writes. RabbitMQ delivers at least once, so duplicates are ignored."""

import sqlalchemy as sa
from sqlalchemy import Engine
from sqlalchemy.dialects.mysql import insert

from worker.events import EventRows
from worker.models import (
    DiscordMessage,
    DiscordMessageDeletion,
    DiscordMessageEdit,
    DiscordMessageEmoji,
    DiscordReactionEvent,
)

TABLES = (
    DiscordMessage.__table__,
    DiscordMessageEmoji.__table__,
    DiscordMessageEdit.__table__,
    DiscordMessageDeletion.__table__,
    DiscordReactionEvent.__table__,
)


def _insert_ignoring_duplicates(table: sa.Table, key: str):
    # A no-op update instead of INSERT IGNORE, which would also hide data errors.
    # Never use an AUTO_INCREMENT column as key: MySQL raises error 1869 for in-batch duplicates.
    return insert(table).on_duplicate_key_update({key: table.c[key]})


MESSAGE_INSERT = _insert_ignoring_duplicates(DiscordMessage.__table__, "message_id")
EMOJI_INSERT = _insert_ignoring_duplicates(DiscordMessageEmoji.__table__, "message_id")
EDIT_INSERT = _insert_ignoring_duplicates(DiscordMessageEdit.__table__, "message_id")
DELETION_INSERT = _insert_ignoring_duplicates(DiscordMessageDeletion.__table__, "message_id")
REACTION_INSERT = _insert_ignoring_duplicates(DiscordReactionEvent.__table__, "event_id")


class EventStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    def check_schema(self) -> None:
        missing = [table.name for table in TABLES if not sa.inspect(self.engine).has_table(table.name)]
        if missing:
            raise RuntimeError(f"Missing tables {missing}; run `alembic upgrade head` in backend_2_0 first")

    def write(self, rows: EventRows) -> None:
        with self.engine.begin() as connection:
            if rows.messages:
                connection.execute(MESSAGE_INSERT, rows.messages)
            if rows.message_emojis:
                connection.execute(EMOJI_INSERT, rows.message_emojis)
            if rows.message_edits:
                connection.execute(EDIT_INSERT, rows.message_edits)
            if rows.message_deletions:
                connection.execute(DELETION_INSERT, rows.message_deletions)
            if rows.reactions:
                connection.execute(REACTION_INSERT, rows.reactions)
