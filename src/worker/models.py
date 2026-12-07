"""Message-log tables. Alembic in this project owns them (version table: alembic_version_backend)."""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Snowflake = mysql.BIGINT(unsigned=True)
Timestamp = mysql.DATETIME(fsp=6)
NOW = sa.text("CURRENT_TIMESTAMP(6)")


class Base(DeclarativeBase):
    metadata = sa.MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class DiscordMessage(Base):
    """One row per guild message (idempotent on the Discord message ID)."""

    __tablename__ = "discord_messages"
    __table_args__ = (
        sa.Index("ix_discord_messages_guild_created", "guild_id", "created_at"),
        sa.Index("ix_discord_messages_channel_created", "channel_id", "created_at"),
        sa.Index("ix_discord_messages_author_created", "author_id", "created_at"),
        {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    message_id: Mapped[int] = mapped_column(Snowflake, primary_key=True, autoincrement=False)
    guild_id: Mapped[int] = mapped_column(Snowflake)
    channel_id: Mapped[int] = mapped_column(Snowflake)
    author_id: Mapped[int] = mapped_column(Snowflake)
    author_name: Mapped[str] = mapped_column(sa.String(100))
    author_is_bot: Mapped[bool] = mapped_column(sa.Boolean)
    content: Mapped[str] = mapped_column(mysql.TEXT)
    reply_to_message_id: Mapped[int | None] = mapped_column(Snowflake)
    attachment_count: Mapped[int] = mapped_column(sa.Integer)
    created_at: Mapped[datetime] = mapped_column(Timestamp)
    logged_at: Mapped[datetime] = mapped_column(Timestamp, server_default=NOW)


class DiscordMessageEdit(Base):
    """Every edited version of a message; the original stays untouched in discord_messages."""

    __tablename__ = "discord_message_edits"
    __table_args__ = (
        sa.UniqueConstraint("message_id", "edited_at", name="uq_discord_message_edits_message_edited"),
        sa.Index("ix_discord_message_edits_guild_edited", "guild_id", "edited_at"),
        sa.Index("ix_discord_message_edits_author_edited", "author_id", "edited_at"),
        {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(Snowflake)
    guild_id: Mapped[int] = mapped_column(Snowflake)
    channel_id: Mapped[int] = mapped_column(Snowflake)
    author_id: Mapped[int] = mapped_column(Snowflake)
    content: Mapped[str] = mapped_column(mysql.TEXT)
    edited_at: Mapped[datetime] = mapped_column(Timestamp)
    logged_at: Mapped[datetime] = mapped_column(Timestamp, server_default=NOW)


class DiscordMessageDeletion(Base):
    """Deleted messages; join with discord_messages/discord_message_edits for the content."""

    __tablename__ = "discord_message_deletions"
    __table_args__ = (
        sa.Index("ix_discord_message_deletions_guild_deleted", "guild_id", "deleted_at"),
        sa.Index("ix_discord_message_deletions_channel_deleted", "channel_id", "deleted_at"),
        {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_ai_ci"},
    )

    message_id: Mapped[int] = mapped_column(Snowflake, primary_key=True, autoincrement=False)
    guild_id: Mapped[int] = mapped_column(Snowflake)
    channel_id: Mapped[int] = mapped_column(Snowflake)
    bulk: Mapped[bool] = mapped_column(sa.Boolean)
    deleted_at: Mapped[datetime] = mapped_column(Timestamp)
    logged_at: Mapped[datetime] = mapped_column(Timestamp, server_default=NOW)


class DiscordMessageEmoji(Base):
    """Emoji used inside a message's text, one row per distinct emoji per message."""

    __tablename__ = "discord_message_emojis"
    __table_args__ = (
        sa.UniqueConstraint("message_id", "emoji_key", name="uq_discord_message_emojis_message_emoji"),
        sa.Index("ix_discord_message_emojis_guild_created", "guild_id", "created_at"),
        sa.Index("ix_discord_message_emojis_author_created", "author_id", "created_at"),
        sa.Index("ix_discord_message_emojis_emoji_key", "emoji_key"),
        # Binary collation: distinct emoji (e.g. skin tones) must never compare equal.
        {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_bin"},
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(Snowflake)
    guild_id: Mapped[int] = mapped_column(Snowflake)
    channel_id: Mapped[int] = mapped_column(Snowflake)
    author_id: Mapped[int] = mapped_column(Snowflake)
    emoji_key: Mapped[str] = mapped_column(sa.String(100))
    emoji_name: Mapped[str] = mapped_column(sa.String(100))
    emoji_id: Mapped[int | None] = mapped_column(Snowflake)
    is_custom: Mapped[bool] = mapped_column(sa.Boolean)
    animated: Mapped[bool] = mapped_column(sa.Boolean)
    count: Mapped[int] = mapped_column(sa.Integer)
    created_at: Mapped[datetime] = mapped_column(Timestamp)


class DiscordReactionEvent(Base):
    """Append-only log of reaction add/remove events."""

    __tablename__ = "discord_reaction_events"
    __table_args__ = (
        sa.Index("ix_discord_reaction_events_guild_occurred", "guild_id", "occurred_at"),
        sa.Index("ix_discord_reaction_events_user_occurred", "user_id", "occurred_at"),
        sa.Index("ix_discord_reaction_events_message_id", "message_id"),
        sa.Index("ix_discord_reaction_events_emoji_key", "emoji_key"),
        {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_bin"},
    )

    id: Mapped[int] = mapped_column(mysql.BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(sa.String(36), unique=True)
    action: Mapped[str] = mapped_column(sa.Enum("added", "removed", name="reaction_action", native_enum=True))
    message_id: Mapped[int] = mapped_column(Snowflake)
    guild_id: Mapped[int] = mapped_column(Snowflake)
    channel_id: Mapped[int] = mapped_column(Snowflake)
    user_id: Mapped[int] = mapped_column(Snowflake)
    emoji_key: Mapped[str] = mapped_column(sa.String(100))
    emoji_name: Mapped[str | None] = mapped_column(sa.String(100))
    emoji_id: Mapped[int | None] = mapped_column(Snowflake)
    is_custom: Mapped[bool] = mapped_column(sa.Boolean)
    animated: Mapped[bool] = mapped_column(sa.Boolean)
    occurred_at: Mapped[datetime] = mapped_column(Timestamp)
    logged_at: Mapped[datetime] = mapped_column(Timestamp, server_default=NOW)
