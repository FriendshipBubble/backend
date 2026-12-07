"""Create Discord message, message-emoji and reaction log tables.

Revision ID: 20261123_0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "20261123_0001"
down_revision = None
branch_labels = None
depends_on = None

SNOWFLAKE = mysql.BIGINT(unsigned=True)
TIMESTAMP = mysql.DATETIME(fsp=6)
NOW = sa.text("CURRENT_TIMESTAMP(6)")


def upgrade() -> None:
    op.create_table(
        "discord_messages",
        sa.Column("message_id", SNOWFLAKE, autoincrement=False, nullable=False),
        sa.Column("guild_id", SNOWFLAKE, nullable=False),
        sa.Column("channel_id", SNOWFLAKE, nullable=False),
        sa.Column("author_id", SNOWFLAKE, nullable=False),
        sa.Column("author_name", sa.String(100), nullable=False),
        sa.Column("author_is_bot", sa.Boolean(), nullable=False),
        sa.Column("content", mysql.TEXT(), nullable=False),
        sa.Column("reply_to_message_id", SNOWFLAKE, nullable=True),
        sa.Column("attachment_count", sa.Integer(), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("logged_at", TIMESTAMP, server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("message_id", name=op.f("pk_discord_messages")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_discord_messages_guild_created", "discord_messages", ["guild_id", "created_at"])
    op.create_index("ix_discord_messages_channel_created", "discord_messages", ["channel_id", "created_at"])
    op.create_index("ix_discord_messages_author_created", "discord_messages", ["author_id", "created_at"])

    op.create_table(
        "discord_message_emojis",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("message_id", SNOWFLAKE, nullable=False),
        sa.Column("guild_id", SNOWFLAKE, nullable=False),
        sa.Column("channel_id", SNOWFLAKE, nullable=False),
        sa.Column("author_id", SNOWFLAKE, nullable=False),
        sa.Column("emoji_key", sa.String(100), nullable=False),
        sa.Column("emoji_name", sa.String(100), nullable=False),
        sa.Column("emoji_id", SNOWFLAKE, nullable=True),
        sa.Column("is_custom", sa.Boolean(), nullable=False),
        sa.Column("animated", sa.Boolean(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discord_message_emojis")),
        sa.UniqueConstraint("message_id", "emoji_key", name="uq_discord_message_emojis_message_emoji"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_bin",
    )
    op.create_index("ix_discord_message_emojis_guild_created", "discord_message_emojis", ["guild_id", "created_at"])
    op.create_index("ix_discord_message_emojis_author_created", "discord_message_emojis", ["author_id", "created_at"])
    op.create_index("ix_discord_message_emojis_emoji_key", "discord_message_emojis", ["emoji_key"])

    op.create_table(
        "discord_reaction_events",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("action", sa.Enum("added", "removed", name="reaction_action"), nullable=False),
        sa.Column("message_id", SNOWFLAKE, nullable=False),
        sa.Column("guild_id", SNOWFLAKE, nullable=False),
        sa.Column("channel_id", SNOWFLAKE, nullable=False),
        sa.Column("user_id", SNOWFLAKE, nullable=False),
        sa.Column("emoji_key", sa.String(100), nullable=False),
        sa.Column("emoji_name", sa.String(100), nullable=True),
        sa.Column("emoji_id", SNOWFLAKE, nullable=True),
        sa.Column("is_custom", sa.Boolean(), nullable=False),
        sa.Column("animated", sa.Boolean(), nullable=False),
        sa.Column("occurred_at", TIMESTAMP, nullable=False),
        sa.Column("logged_at", TIMESTAMP, server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discord_reaction_events")),
        sa.UniqueConstraint("event_id", name=op.f("uq_discord_reaction_events_event_id")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_bin",
    )
    op.create_index("ix_discord_reaction_events_guild_occurred", "discord_reaction_events", ["guild_id", "occurred_at"])
    op.create_index("ix_discord_reaction_events_user_occurred", "discord_reaction_events", ["user_id", "occurred_at"])
    op.create_index("ix_discord_reaction_events_message_id", "discord_reaction_events", ["message_id"])
    op.create_index("ix_discord_reaction_events_emoji_key", "discord_reaction_events", ["emoji_key"])


def downgrade() -> None:
    op.drop_table("discord_reaction_events")
    op.drop_table("discord_message_emojis")
    op.drop_table("discord_messages")
