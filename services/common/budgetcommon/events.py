"""Event bus abstraction: Kafka in deployed environments, in-memory for dev/tests.

Handlers are plain synchronous callables taking the event dict. Kafka consumers run
them in a worker thread so blocking DB work doesn't stall the event loop.
"""
import asyncio
import json
import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from . import settings

log = logging.getLogger("budgetcommon.events")
Handler = Callable[[dict], None]

TOPIC_TRANSACTIONS = "transactions"
TOPIC_USAGE = "usage-events"


def new_event(type_: str, **fields) -> dict:
    return {
        "event_id": uuid.uuid4().hex,
        "type": type_,
        "ts": datetime.now(timezone.utc).isoformat(),
        **fields,
    }


class EventBus:
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    def publish(self, topic: str, event: dict) -> None: ...
    def subscribe(self, topic: str, group: str, handler: Handler) -> None: ...


class InMemoryBus(EventBus):
    """Delivers events synchronously to subscribers in the same process."""

    def __init__(self) -> None:
        self.published: list[tuple[str, dict]] = []
        self._handlers: dict[str, list[Handler]] = {}

    def publish(self, topic: str, event: dict) -> None:
        self.published.append((topic, event))
        for handler in self._handlers.get(topic, []):
            try:
                handler(event)
            except Exception:
                log.exception("in-memory handler failed for %s", topic)

    def subscribe(self, topic: str, group: str, handler: Handler) -> None:
        self._handlers.setdefault(topic, []).append(handler)


class KafkaBus(EventBus):
    """aiokafka producer/consumers. Connects in the background with retries so a
    service still starts (and serves requests) while Kafka is unavailable."""

    def __init__(self, bootstrap: str) -> None:
        self.bootstrap = bootstrap
        self._producer = None
        self._subs: list[tuple[str, str, Handler]] = []
        self._tasks: set[asyncio.Task] = set()
        self._stopping = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self.dropped = 0

    def subscribe(self, topic: str, group: str, handler: Handler) -> None:
        self._subs.append((topic, group, handler))

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._spawn(self._connect_producer())
        for topic, group, handler in self._subs:
            self._spawn(self._consume(topic, group, handler))

    async def stop(self) -> None:
        self._stopping = True
        for task in list(self._tasks):
            task.cancel()
        if self._producer is not None:
            await self._producer.stop()

    def publish(self, topic: str, event: dict) -> None:
        """Safe to call from the event loop (async endpoints, middleware) and from the
        worker threads FastAPI runs sync endpoints in."""
        if self._producer is None or self._loop is None:
            self.dropped += 1  # not connected yet; never block or fail the request
            return
        try:
            on_loop = asyncio.get_running_loop() is self._loop
        except RuntimeError:
            on_loop = False
        if on_loop:
            self._spawn(self._send(topic, event))
        else:
            asyncio.run_coroutine_threadsafe(self._send(topic, event), self._loop)

    def _spawn(self, coro) -> None:
        task = self._loop.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send(self, topic: str, event: dict) -> None:
        try:
            key = str(event.get("user_id", "")).encode() or None
            await self._producer.send(topic, json.dumps(event).encode(), key=key)
        except Exception:
            self.dropped += 1
            log.warning("failed to publish to %s", topic, exc_info=True)

    async def _connect_producer(self) -> None:
        from aiokafka import AIOKafkaProducer

        delay = 1.0
        while not self._stopping:
            producer = AIOKafkaProducer(bootstrap_servers=self.bootstrap, linger_ms=5)
            try:
                await producer.start()
                self._producer = producer
                log.info("kafka producer connected to %s", self.bootstrap)
                return
            except Exception:
                await producer.stop()
                log.warning("kafka producer connect failed; retrying in %.0fs", delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    async def _consume(self, topic: str, group: str, handler: Handler) -> None:
        from aiokafka import AIOKafkaConsumer

        delay = 1.0
        while not self._stopping:
            consumer = AIOKafkaConsumer(
                topic,
                bootstrap_servers=self.bootstrap,
                group_id=group,
                enable_auto_commit=False,
                auto_offset_reset="earliest",
            )
            try:
                await consumer.start()
                log.info("consuming %s as group %s", topic, group)
                delay = 1.0
                async for msg in consumer:
                    try:
                        await asyncio.to_thread(handler, json.loads(msg.value))
                    except Exception:
                        log.exception("handler failed for %s offset %s", topic, msg.offset)
                    await consumer.commit()  # at-least-once; handlers are idempotent
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("consumer for %s failed; retrying in %.0fs", topic, delay, exc_info=True)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
            finally:
                await consumer.stop()


def bus_from_env() -> EventBus:
    bootstrap = settings.kafka_bootstrap()
    return KafkaBus(bootstrap) if bootstrap else InMemoryBus()
