"""Log message edits (every version) and deletions.

Revision ID: 20261123_0002
Revises: 20261123_0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "20261123_0002"
down_revision = "20261123_0001"
branch_labels = None
depends_on = None

SNOWFLAKE = mysql.BIGINT(unsigned=True)
TIMESTAMP = mysql.DATETIME(fsp=6)
NOW = sa.text("CURRENT_TIMESTAMP(6)")


def upgrade() -> None:
    op.create_table(
        "discord_message_edits",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("message_id", SNOWFLAKE, nullable=False),
        sa.Column("guild_id", SNOWFLAKE, nullable=False),
        sa.Column("channel_id", SNOWFLAKE, nullable=False),
        sa.Column("author_id", SNOWFLAKE, nullable=False),
        sa.Column("content", mysql.TEXT(), nullable=False),
        sa.Column("edited_at", TIMESTAMP, nullable=False),
        sa.Column("logged_at", TIMESTAMP, server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discord_message_edits")),
        sa.UniqueConstraint("message_id", "edited_at", name="uq_discord_message_edits_message_edited"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_discord_message_edits_guild_edited", "discord_message_edits", ["guild_id", "edited_at"])
    op.create_index("ix_discord_message_edits_author_edited", "discord_message_edits", ["author_id", "edited_at"])

    op.create_table(
        "discord_message_deletions",
        sa.Column("message_id", SNOWFLAKE, autoincrement=False, nullable=False),
        sa.Column("guild_id", SNOWFLAKE, nullable=False),
        sa.Column("channel_id", SNOWFLAKE, nullable=False),
        sa.Column("bulk", sa.Boolean(), nullable=False),
        sa.Column("deleted_at", TIMESTAMP, nullable=False),
        sa.Column("logged_at", TIMESTAMP, server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("message_id", name=op.f("pk_discord_message_deletions")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index(
        "ix_discord_message_deletions_guild_deleted", "discord_message_deletions", ["guild_id", "deleted_at"]
    )
    op.create_index(
        "ix_discord_message_deletions_channel_deleted", "discord_message_deletions", ["channel_id", "deleted_at"]
    )


def downgrade() -> None:
    op.drop_table("discord_message_deletions")
    op.drop_table("discord_message_edits")
