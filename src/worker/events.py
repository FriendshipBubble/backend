"""Validate event JSON published by mira_2_0 and convert it into table rows.

Event envelope (version 1)::

    {"event_id": "<uuid4>", "type": "message.created" | "message.edited" | "message.deleted"
                                  | "reaction.added" | "reaction.removed",
     "version": 1, "published_at": "<ISO-8601>", "data": {...}}
"""

import json
import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

import emoji

SUPPORTED_VERSION = 1
MAX_CONTENT_LENGTH = 16000  # Fits MySQL TEXT (65,535 bytes) at 4 bytes per character.
MAX_NAME_LENGTH = 100
CUSTOM_EMOJI = re.compile(r"<(a?):([A-Za-z0-9_~]{1,32}):(\d{15,21})>")
REACTION_ACTIONS = {"reaction.added": "added", "reaction.removed": "removed"}


class InvalidEvent(ValueError):
    """The event can never be stored and should go to the dead-letter queue."""


@dataclass
class EventRows:
    messages: list[dict] = field(default_factory=list)
    message_emojis: list[dict] = field(default_factory=list)
    message_edits: list[dict] = field(default_factory=list)
    message_deletions: list[dict] = field(default_factory=list)
    reactions: list[dict] = field(default_factory=list)

    def extend(self, other: "EventRows") -> None:
        self.messages.extend(other.messages)
        self.message_emojis.extend(other.message_emojis)
        self.message_edits.extend(other.message_edits)
        self.message_deletions.extend(other.message_deletions)
        self.reactions.extend(other.reactions)

    def __len__(self) -> int:
        return (
            len(self.messages)
            + len(self.message_emojis)
            + len(self.message_edits)
            + len(self.message_deletions)
            + len(self.reactions)
        )


def parse_event(body: bytes) -> EventRows:
    try:
        event = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidEvent("body is not valid JSON") from exc
    if not isinstance(event, dict):
        raise InvalidEvent("event must be a JSON object")
    if event.get("version") != SUPPORTED_VERSION:
        raise InvalidEvent(f"unsupported event version {event.get('version')!r}")
    data = event.get("data")
    if not isinstance(data, dict):
        raise InvalidEvent("event data must be a JSON object")

    event_type = event.get("type")
    if event_type == "message.created":
        return message_rows(data)
    if event_type == "message.edited":
        return edit_rows(data)
    if event_type == "message.deleted":
        return deletion_rows(data)
    if event_type in REACTION_ACTIONS:
        return reaction_rows(_event_id(event), REACTION_ACTIONS[event_type], data)
    raise InvalidEvent(f"unknown event type {event_type!r}")


def message_rows(data: dict) -> EventRows:
    content = _string(data, "content", MAX_CONTENT_LENGTH, allow_empty=True)
    message = {
        "message_id": _snowflake(data, "message_id"),
        "guild_id": _snowflake(data, "guild_id"),
        "channel_id": _snowflake(data, "channel_id"),
        "author_id": _snowflake(data, "author_id"),
        "author_name": _string(data, "author_name", MAX_NAME_LENGTH),
        "author_is_bot": _bool(data, "author_is_bot"),
        "content": content,
        "reply_to_message_id": _snowflake(data, "reply_to_message_id", optional=True),
        "attachment_count": _count(data, "attachment_count"),
        "created_at": _timestamp(data, "created_at"),
    }
    shared = {key: message[key] for key in ("message_id", "guild_id", "channel_id", "author_id", "created_at")}
    emojis = [{**shared, **found} for found in extract_emojis(content)]
    return EventRows(messages=[message], message_emojis=emojis)


def edit_rows(data: dict) -> EventRows:
    edit = {
        "message_id": _snowflake(data, "message_id"),
        "guild_id": _snowflake(data, "guild_id"),
        "channel_id": _snowflake(data, "channel_id"),
        "author_id": _snowflake(data, "author_id"),
        "content": _string(data, "content", MAX_CONTENT_LENGTH, allow_empty=True),
        "edited_at": _timestamp(data, "edited_at"),
    }
    return EventRows(message_edits=[edit])


def deletion_rows(data: dict) -> EventRows:
    deletion = {
        "message_id": _snowflake(data, "message_id"),
        "guild_id": _snowflake(data, "guild_id"),
        "channel_id": _snowflake(data, "channel_id"),
        "bulk": _bool(data, "bulk"),
        "deleted_at": _timestamp(data, "deleted_at"),
    }
    return EventRows(message_deletions=[deletion])


def reaction_rows(event_id: str, action: str, data: dict) -> EventRows:
    emoji_id = _snowflake(data, "emoji_id", optional=True)
    emoji_name = data.get("emoji_name")
    if emoji_name is not None and (not isinstance(emoji_name, str) or len(emoji_name) > MAX_NAME_LENGTH):
        raise InvalidEvent("emoji_name must be a string of at most 100 characters")
    if emoji_id is None and not emoji_name:
        raise InvalidEvent("unicode reactions require emoji_name")
    is_custom = emoji_id is not None
    return EventRows(
        reactions=[
            {
                "event_id": event_id,
                "action": action,
                "message_id": _snowflake(data, "message_id"),
                "guild_id": _snowflake(data, "guild_id"),
                "channel_id": _snowflake(data, "channel_id"),
                "user_id": _snowflake(data, "user_id"),
                "emoji_key": str(emoji_id) if is_custom else emoji_name,
                # Custom emoji may lose their name when deleted; unicode gets a readable alias.
                "emoji_name": emoji_name if is_custom else _unicode_name(emoji_name),
                "emoji_id": emoji_id,
                "is_custom": is_custom,
                "animated": bool(data.get("emoji_animated", False)),
                "occurred_at": _timestamp(data, "occurred_at"),
            }
        ]
    )


def extract_emojis(content: str) -> list[dict]:
    """Return one entry per distinct custom (<:name:id>) or unicode emoji with its occurrence count."""
    counts: Counter[str] = Counter()
    details: dict[str, dict] = {}
    for match in CUSTOM_EMOJI.finditer(content):
        key = match[3]
        counts[key] += 1
        details[key] = {"emoji_name": match[2], "emoji_id": int(key), "is_custom": True, "animated": bool(match[1])}
    for found in emoji.emoji_list(CUSTOM_EMOJI.sub(" ", content)):
        key = found["emoji"]
        if len(key) > MAX_NAME_LENGTH:
            continue
        counts[key] += 1
        details[key] = {"emoji_name": _unicode_name(key), "emoji_id": None, "is_custom": False, "animated": False}
    return [{"emoji_key": key, "count": count, **details[key]} for key, count in counts.items()]


def _unicode_name(value: str) -> str:
    return emoji.demojize(value, delimiters=("", ""))[:MAX_NAME_LENGTH]


def _event_id(event: dict) -> str:
    value = event.get("event_id")
    try:
        return str(uuid.UUID(value))
    except (TypeError, ValueError, AttributeError):
        raise InvalidEvent("event_id must be a UUID") from None


def _snowflake(data: dict, key: str, *, optional: bool = False) -> int | None:
    value = data.get(key)
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2**64:
        raise InvalidEvent(f"{key} must be a Discord snowflake")
    return value


def _string(data: dict, key: str, max_length: int, *, allow_empty: bool = False) -> str:
    value = data.get(key)
    if not isinstance(value, str) or len(value) > max_length or (not value and not allow_empty):
        raise InvalidEvent(f"{key} must be a string of at most {max_length} characters")
    return value


def _bool(data: dict, key: str) -> bool:
    value = data.get(key)
    if not isinstance(value, bool):
        raise InvalidEvent(f"{key} must be a boolean")
    return value


def _count(data: dict, key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**31:
        raise InvalidEvent(f"{key} must be a non-negative integer")
    return value


def _timestamp(data: dict, key: str) -> datetime:
    value = data.get(key)
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise InvalidEvent(f"{key} must be an ISO-8601 timestamp") from None
    if parsed.tzinfo is None:
        raise InvalidEvent(f"{key} must include a timezone")
    # Stored as naive UTC, matching the UTC session time zone.
    return parsed.astimezone(UTC).replace(tzinfo=None)
