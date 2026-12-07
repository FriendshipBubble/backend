import asyncio
import logging
import signal

from worker.config import Settings
from worker.consumer import Worker
from worker.database import create_database_engine
from worker.store import EventStore

logger = logging.getLogger("worker")


async def run(worker: Worker) -> None:
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, task.cancel)
    try:
        await worker.run()
    except asyncio.CancelledError:
        # Unacknowledged deliveries return to the queue when the connection closes.
        logger.info("Shutting down")


def main() -> None:
    settings = Settings.from_env()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    logging.getLogger("aio_pika").setLevel(logging.WARNING)
    logging.getLogger("aiormq").setLevel(logging.WARNING)
    engine = create_database_engine(settings.database_url)
    try:
        asyncio.run(run(Worker(settings, EventStore(engine))))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
