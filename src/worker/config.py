import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    rabbitmq_url: str
    database_url: str
    batch_size: int = 200
    flush_interval: float = 1.0
    prefetch_count: int = 400
    retry_delay: float = 5.0
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        rabbitmq_url = os.getenv("RABBITMQ_URL")
        database_url = os.getenv("DATABASE_URL")
        if not rabbitmq_url:
            raise RuntimeError("RABBITMQ_URL is missing. Set it in your environment or .env file.")
        if not database_url:
            raise RuntimeError("DATABASE_URL is missing. Set it in your environment or .env file.")
        batch_size = int(os.getenv("WORKER_BATCH_SIZE", "200"))
        if batch_size < 1:
            raise RuntimeError("WORKER_BATCH_SIZE must be at least 1")
        return cls(
            rabbitmq_url=rabbitmq_url,
            database_url=database_url,
            batch_size=batch_size,
            flush_interval=float(os.getenv("WORKER_FLUSH_INTERVAL", "1.0")),
            # Prefetch must exceed the batch size, otherwise batches can never fill up.
            prefetch_count=max(batch_size, int(os.getenv("WORKER_PREFETCH", str(batch_size * 2)))),
            retry_delay=float(os.getenv("WORKER_RETRY_DELAY", "5.0")),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        )
