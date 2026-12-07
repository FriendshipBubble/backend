"""RabbitMQ topology. Contract shared with mira_2_0/src/event_publisher.py; keep both in sync."""

import aio_pika

EXCHANGE_NAME = "bubble.events"
QUEUE_NAME = "discord.events"
ROUTING_PATTERN = "discord.#"
DEAD_LETTER_EXCHANGE_NAME = "bubble.events.dlx"
DEAD_LETTER_QUEUE_NAME = "discord.events.dead"


async def declare_topology(channel: aio_pika.abc.AbstractChannel) -> aio_pika.abc.AbstractQueue:
    dead_letter_exchange = await channel.declare_exchange(
        DEAD_LETTER_EXCHANGE_NAME, aio_pika.ExchangeType.FANOUT, durable=True
    )
    dead_letter_queue = await channel.declare_queue(DEAD_LETTER_QUEUE_NAME, durable=True)
    await dead_letter_queue.bind(dead_letter_exchange)

    exchange = await channel.declare_exchange(EXCHANGE_NAME, aio_pika.ExchangeType.TOPIC, durable=True)
    queue = await channel.declare_queue(
        QUEUE_NAME, durable=True, arguments={"x-dead-letter-exchange": DEAD_LETTER_EXCHANGE_NAME}
    )
    await queue.bind(exchange, routing_key=ROUTING_PATTERN)
    return queue
