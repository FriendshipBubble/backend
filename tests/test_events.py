import json
import sys
import unittest
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from worker.events import InvalidEvent, extract_emojis, parse_event  # noqa: E402


def envelope(event_type: str, payload: dict, **overrides) -> bytes:
    event = {
        "event_id": str(uuid.uuid4()),
        "type": event_type,
        "version": 1,
        "published_at": "2026-11-23T10:00:00+00:00",
        "data": payload,
    }
    event.update(overrides)
    return json.dumps(event).encode()


MESSAGE = {
    "message_id": 1300000000000000001,
    "guild_id": 1100000000000000001,
    "channel_id": 1200000000000000001,
    "author_id": 1000000000000000001,
    "author_name": "sven",
    "author_is_bot": False,
    "content": "hoi 👋👋 <:bubble:123456789012345678> <a:dance:223456789012345678> 👍🏽",
    "reply_to_message_id": None,
    "attachment_count": 1,
    "created_at": "2026-11-23T11:30:00.123456+01:00",
}

REACTION = {
    "message_id": 1300000000000000001,
    "guild_id": 1100000000000000001,
    "channel_id": 1200000000000000001,
    "user_id": 1000000000000000002,
    "emoji_name": "🔥",
    "emoji_id": None,
    "emoji_animated": False,
    "occurred_at": "2026-11-23T10:31:00+00:00",
}


class MessageEventTests(unittest.TestCase):
    def test_message_row_converts_timestamp_to_naive_utc(self):
        rows = parse_event(envelope("message.created", MESSAGE))
        self.assertEqual(len(rows.messages), 1)
        message = rows.messages[0]
        self.assertEqual(message["message_id"], MESSAGE["message_id"])
        self.assertEqual(message["created_at"], datetime(2026, 11, 23, 10, 30, 0, 123456))
        self.assertEqual(message["content"], MESSAGE["content"])

    def test_message_emojis_are_counted_and_denormalized(self):
        rows = parse_event(envelope("message.created", MESSAGE))
        by_key = {row["emoji_key"]: row for row in rows.message_emojis}
        self.assertEqual(set(by_key), {"👋", "123456789012345678", "223456789012345678", "👍🏽"})
        self.assertEqual(by_key["👋"]["count"], 2)
        self.assertEqual(by_key["👋"]["emoji_name"], "waving_hand")
        self.assertFalse(by_key["👋"]["is_custom"])
        self.assertEqual(by_key["123456789012345678"]["emoji_name"], "bubble")
        self.assertEqual(by_key["123456789012345678"]["emoji_id"], 123456789012345678)
        self.assertTrue(by_key["223456789012345678"]["animated"])
        self.assertEqual(by_key["👍🏽"]["emoji_name"], "thumbs_up_medium_skin_tone")
        for row in rows.message_emojis:
            self.assertEqual(row["guild_id"], MESSAGE["guild_id"])
            self.assertEqual(row["author_id"], MESSAGE["author_id"])
            self.assertEqual(row["created_at"], rows.messages[0]["created_at"])

    def test_empty_content_is_allowed(self):
        rows = parse_event(envelope("message.created", {**MESSAGE, "content": ""}))
        self.assertEqual(rows.messages[0]["content"], "")
        self.assertEqual(rows.message_emojis, [])

    def test_plain_text_has_no_emojis(self):
        self.assertEqual(extract_emojis("just text 123 #1 <not:an:emoji>"), [])


class ReactionEventTests(unittest.TestCase):
    def test_unicode_reaction(self):
        event_id = str(uuid.uuid4())
        rows = parse_event(envelope("reaction.added", REACTION, event_id=event_id))
        reaction = rows.reactions[0]
        self.assertEqual(reaction["event_id"], event_id)
        self.assertEqual(reaction["action"], "added")
        self.assertEqual(reaction["emoji_key"], "🔥")
        self.assertEqual(reaction["emoji_name"], "fire")
        self.assertFalse(reaction["is_custom"])

    def test_custom_reaction_with_deleted_name(self):
        data = {**REACTION, "emoji_name": None, "emoji_id": 123456789012345678, "emoji_animated": True}
        reaction = parse_event(envelope("reaction.removed", data)).reactions[0]
        self.assertEqual(reaction["action"], "removed")
        self.assertEqual(reaction["emoji_key"], "123456789012345678")
        self.assertIsNone(reaction["emoji_name"])
        self.assertTrue(reaction["is_custom"])
        self.assertTrue(reaction["animated"])


class EditAndDeleteEventTests(unittest.TestCase):
    def test_edit_keeps_new_content_and_edit_time(self):
        data = {
            "message_id": MESSAGE["message_id"],
            "guild_id": MESSAGE["guild_id"],
            "channel_id": MESSAGE["channel_id"],
            "author_id": MESSAGE["author_id"],
            "content": "hoi (edited) 👋",
            "edited_at": "2026-11-23T10:35:00.5+00:00",
        }
        rows = parse_event(envelope("message.edited", data))
        self.assertEqual(rows.messages, [])
        self.assertEqual(rows.message_emojis, [])
        edit = rows.message_edits[0]
        self.assertEqual(edit["content"], "hoi (edited) 👋")
        self.assertEqual(edit["edited_at"], datetime(2026, 11, 23, 10, 35, 0, 500000))

    def test_deletion(self):
        data = {
            "message_id": MESSAGE["message_id"],
            "guild_id": MESSAGE["guild_id"],
            "channel_id": MESSAGE["channel_id"],
            "bulk": True,
            "deleted_at": "2026-11-23T10:40:00+00:00",
        }
        deletion = parse_event(envelope("message.deleted", data)).message_deletions[0]
        self.assertTrue(deletion["bulk"])
        self.assertEqual(deletion["deleted_at"], datetime(2026, 11, 23, 10, 40))

    def test_invalid_edit_and_deletion(self):
        missing_bulk = {"message_id": 1, "guild_id": 2, "channel_id": 3, "deleted_at": "2026-11-23T10:40:00Z"}
        for event_type, data in (
            ("message.edited", {**MESSAGE, "edited_at": None}),
            ("message.deleted", missing_bulk),
        ):
            with self.subTest(event_type), self.assertRaises(InvalidEvent):
                parse_event(envelope(event_type, data))


class InvalidEventTests(unittest.TestCase):
    def test_rejects_malformed_events(self):
        cases = {
            "not json": b"{nope",
            "not an object": b"[]",
            "unknown version": envelope("message.created", MESSAGE, version=2),
            "unknown type": envelope("message.pinned", MESSAGE),
            "missing data": envelope("message.created", MESSAGE, data=None),
            "bad snowflake": envelope("message.created", {**MESSAGE, "guild_id": "123"}),
            "bool as snowflake": envelope("message.created", {**MESSAGE, "author_id": True}),
            "naive timestamp": envelope("message.created", {**MESSAGE, "created_at": "2026-11-23T10:00:00"}),
            "content too long": envelope("message.created", {**MESSAGE, "content": "x" * 16001}),
            "bad event id": envelope("reaction.added", REACTION, event_id="not-a-uuid"),
            "reaction without emoji": envelope("reaction.added", {**REACTION, "emoji_name": None}),
        }
        for name, body in cases.items():
            with self.subTest(name), self.assertRaises(InvalidEvent):
                parse_event(body)


if __name__ == "__main__":
    unittest.main()
