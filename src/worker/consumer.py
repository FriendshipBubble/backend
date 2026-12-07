"""Consume Discord events from RabbitMQ and store them in MySQL in batches."""

import asyncio
import logging
from collections.abc import Awaitable

import aio_pika
from aio_pika.abc import AbstractIncomingMessage
from sqlalchemy.exc import InterfaceError, OperationalError, ProgrammingError, SQLAlchemyError

from worker.config import Settings
from worker.events import EventRows, InvalidEvent, parse_event
from worker.store import EventStore
from worker.topology import QUEUE_NAME, declare_topology

logger = logging.getLogger(__name__)

# Connection loss, deadlocks, missing tables: keep events queued and retry later.
RETRYABLE_DB_ERRORS = (OperationalError, InterfaceError, ProgrammingError)

Parsed = tuple[AbstractIncomingMessage, EventRows]


class Worker:
    def __init__(self, settings: Settings, store: EventStore):
        self.settings = settings
        self.store = store

    async def run(self) -> None:
        await asyncio.to_thread(self.store.check_schema)
        connection = await self._connect()
        async with connection:
            channel = await connection.channel()
            await channel.set_qos(prefetch_count=self.settings.prefetch_count)
            queue = await declare_topology(channel)
            inbox: asyncio.Queue[AbstractIncomingMessage] = asyncio.Queue()
            await queue.consume(inbox.put)
            logger.info(
                "Consuming %s (batch_size=%d, flush_interval=%ss, prefetch=%d)",
                QUEUE_NAME,
                self.settings.batch_size,
                self.settings.flush_interval,
                self.settings.prefetch_count,
            )
            while True:
                await self.process_batch(await self.next_batch(inbox))

    async def _connect(self) -> aio_pika.abc.AbstractRobustConnection:
        # The robust connection reconnects and restores the consumer after the first success.
        attempt = 0
        while True:
            try:
                return await aio_pika.connect_robust(self.settings.rabbitmq_url)
            except (aio_pika.exceptions.AMQPError, OSError) as exc:
                attempt += 1
                delay = min(30, 2 ** min(attempt, 5))
                logger.warning("RabbitMQ unavailable (%s); retrying in %ss", type(exc).__name__, delay)
                await asyncio.sleep(delay)

    async def next_batch(self, inbox: asyncio.Queue) -> list[AbstractIncomingMessage]:
        batch = [await inbox.get()]
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.flush_interval
        while len(batch) < self.settings.batch_size:
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                batch.append(await asyncio.wait_for(inbox.get(), remaining))
            except TimeoutError:
                break
        return batch

    async def process_batch(self, batch: list[AbstractIncomingMessage]) -> None:
        parsed: list[Parsed] = []
        for message in batch:
            try:
                parsed.append((message, parse_event(message.body)))
            except InvalidEvent as exc:
                logger.warning("Dead-lettering invalid event (routing_key=%s): %s", message.routing_key, exc)
                await _settle(message.reject(requeue=False))
        if parsed:
            await self.store_events(parsed)

    async def store_events(self, parsed: list[Parsed]) -> None:
        rows = EventRows()
        for _, event_rows in parsed:
            rows.extend(event_rows)
        try:
            await asyncio.to_thread(self.store.write, rows)
        except RETRYABLE_DB_ERRORS as exc:
            logger.warning(
                "Database write failed (%s); requeueing %d event(s) in %ss",
                type(exc).__name__,
                len(parsed),
                self.settings.retry_delay,
            )
            # Hold the deliveries during the delay so a broken database doesn't cause a hot redelivery loop.
            await asyncio.sleep(self.settings.retry_delay)
            for message, _ in parsed:
                await _settle(message.nack(requeue=True))
            return
        except SQLAlchemyError:
            if len(parsed) == 1:
                logger.exception("Event rejected by MySQL; moving it to the dead-letter queue")
                await _settle(parsed[0][0].reject(requeue=False))
                return
            logger.warning("Batch of %d rejected by MySQL; retrying events individually", len(parsed))
            for item in parsed:
                await self.store_events([item])
            return
        for message, _ in parsed:
            await _settle(message.ack())
        logger.debug("Stored %d event(s) (%d row(s))", len(parsed), len(rows))


async def _settle(action: Awaitable) -> None:
    try:
        await action
    except Exception as exc:
        # The channel was replaced after a reconnect; RabbitMQ redelivers and inserts are idempotent.
        logger.warning("Could not acknowledge delivery (%s); it will be redelivered", type(exc).__name__)
