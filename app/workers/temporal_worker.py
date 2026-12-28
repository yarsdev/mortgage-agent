import asyncio

from temporalio.client import Client
from temporalio.worker import Worker

from app.core.config import get_settings
from app.core.logging import get_logger, setup_logging
from app.repositories.pool import Database
from app.temporal.activities import PaymentDayActivities
from app.temporal.workflows import PaymentDayChangeWorkflow

log = get_logger(__name__)


async def main() -> None:
    setup_logging()
    settings = get_settings()
    database = Database(settings)
    await database.open()
    try:
        client = await Client.connect(settings.temporal_host, namespace="default")
        activities = PaymentDayActivities(database)
        worker = Worker(
            client,
            task_queue=settings.temporal_task_queue,
            workflows=[PaymentDayChangeWorkflow],
            activities=[activities.apply_decision],
        )
        log.info("temporal_worker_started", task_queue=settings.temporal_task_queue)
        await worker.run()
    finally:
        await database.close()


if __name__ == "__main__":
    asyncio.run(main())
