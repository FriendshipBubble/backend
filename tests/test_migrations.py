"""Compile the real Alembic revision offline; no database is needed."""

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def compile_sql(action, revision) -> str:
    output = io.StringIO()
    config = Config(output_buffer=output)
    config.set_main_option("script_location", str(ROOT / "migrations"))
    with (
        patch.dict("os.environ", {"DATABASE_URL": "mysql+pymysql://dummy:private-secret@invalid/scratch"}),
        patch("worker.database.load_dotenv"),
    ):
        action(config, revision, sql=True)
    return output.getvalue()


class OfflineMigrationTests(unittest.TestCase):
    def test_upgrade_creates_tables_in_separate_version_table(self):
        sql = compile_sql(command.upgrade, "head")
        self.assertNotIn("private-secret", sql)
        for fragment in (
            "CREATE TABLE alembic_version_backend",
            "CREATE TABLE discord_messages",
            "message_id BIGINT UNSIGNED NOT NULL",
            "content TEXT NOT NULL",
            "CREATE TABLE discord_message_emojis",
            "CONSTRAINT uq_discord_message_emojis_message_emoji UNIQUE (message_id, emoji_key)",
            "CREATE TABLE discord_reaction_events",
            "action ENUM('added','removed') NOT NULL",
            "CREATE TABLE discord_message_edits",
            "CONSTRAINT uq_discord_message_edits_message_edited UNIQUE (message_id, edited_at)",
            "CREATE TABLE discord_message_deletions",
            "CONSTRAINT pk_discord_message_deletions PRIMARY KEY (message_id)",
            "COLLATE utf8mb4_bin",
            "CREATE INDEX ix_discord_messages_guild_created ON discord_messages (guild_id, created_at)",
            "INSERT INTO alembic_version_backend",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, sql)
        self.assertNotIn("CREATE TABLE alembic_version ", sql)

    def test_downgrade_drops_tables(self):
        sql = compile_sql(command.downgrade, "head:base")
        for table in (
            "discord_messages",
            "discord_message_emojis",
            "discord_reaction_events",
            "discord_message_edits",
            "discord_message_deletions",
        ):
            self.assertIn(f"DROP TABLE {table}", sql)


if __name__ == "__main__":
    unittest.main()
