"""Batch acknowledgement behaviour with a mocked store and mocked RabbitMQ deliveries."""

import asyncio
import json
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.exc import DataError, OperationalError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from worker.config import Settings  # noqa: E402
from worker.consumer import Worker  # noqa: E402


def delivery(message_id: int = 1300000000000000001, body: bytes | None = None) -> MagicMock:
    if body is None:
        body = json.dumps(
            {
                "event_id": str(uuid.uuid4()),
                "type": "message.created",
                "version": 1,
                "data": {
                    "message_id": message_id,
                    "guild_id": 1100000000000000001,
                    "channel_id": 1200000000000000001,
                    "author_id": 1000000000000000001,
                    "author_name": "sven",
                    "author_is_bot": False,
                    "content": "hi 👋",
                    "reply_to_message_id": None,
                    "attachment_count": 0,
                    "created_at": "2026-11-23T10:00:00+00:00",
                },
            }
        ).encode()
    message = MagicMock()
    message.body = body
    message.routing_key = "discord.message.created"
    message.ack = AsyncMock()
    message.nack = AsyncMock()
    message.reject = AsyncMock()
    return message


class WorkerBatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = MagicMock()
        settings = Settings(rabbitmq_url="amqp://unused", database_url="mysql+pymysql://u@h/db", retry_delay=0)
        self.worker = Worker(settings, self.store)

    async def test_batch_written_in_one_transaction_and_acked(self):
        messages = [delivery(1300000000000000001 + i) for i in range(3)]
        await self.worker.process_batch(messages)
        self.store.write.assert_called_once()
        rows = self.store.write.call_args.args[0]
        self.assertEqual(len(rows.messages), 3)
        self.assertEqual(len(rows.message_emojis), 3)
        for message in messages:
            message.ack.assert_awaited_once()

    async def test_invalid_event_is_dead_lettered_without_blocking_batch(self):
        bad, good = delivery(body=b"garbage"), delivery()
        await self.worker.process_batch([bad, good])
        bad.reject.assert_awaited_once_with(requeue=False)
        good.ack.assert_awaited_once()

    async def test_database_outage_requeues_everything(self):
        self.store.write.side_effect = OperationalError("INSERT", {}, Exception("gone away"))
        messages = [delivery(), delivery(1300000000000000002)]
        await self.worker.process_batch(messages)
        for message in messages:
            message.nack.assert_awaited_once_with(requeue=True)
            message.ack.assert_not_awaited()

    async def test_data_error_isolates_the_bad_event(self):
        good, bad = delivery(1300000000000000001), delivery(1300000000000000002)

        def write(rows):
            if len(rows.messages) > 1 or rows.messages[0]["message_id"] == 1300000000000000002:
                raise DataError("INSERT", {}, Exception("data too long"))

        self.store.write.side_effect = write
        await self.worker.process_batch([good, bad])
        good.ack.assert_awaited_once()
        bad.reject.assert_awaited_once_with(requeue=False)
        bad.ack.assert_not_awaited()

    async def test_ack_failure_after_reconnect_is_tolerated(self):
        message = delivery()
        message.ack.side_effect = RuntimeError("channel closed")
        await self.worker.process_batch([message])

    async def test_next_batch_respects_size_and_flush_interval(self):
        settings = Settings(rabbitmq_url="x", database_url="y", batch_size=2, flush_interval=0.05)
        worker = Worker(settings, self.store)
        inbox = asyncio.Queue()
        for item in "abc":
            inbox.put_nowait(item)
        self.assertEqual(await worker.next_batch(inbox), ["a", "b"])
        self.assertEqual(await worker.next_batch(inbox), ["c"])


if __name__ == "__main__":
    unittest.main()
