import asyncio
import json
import threading

from budgetcommon.events import InMemoryBus, KafkaBus, new_event


class FakeProducer:
    def __init__(self):
        self.sent = []

    async def send(self, topic, value, key=None):
        self.sent.append((topic, json.loads(value), key))


def test_kafka_publish_from_worker_thread():
    """Sync FastAPI endpoints run in a threadpool with no event loop; publishing from
    there must hand off to the app's loop instead of raising."""
    async def scenario():
        bus = KafkaBus("unused:9092")
        bus._loop = asyncio.get_running_loop()
        bus._producer = FakeProducer()
        errors = []

        def worker():
            try:
                bus.publish("transactions", new_event("created", user_id=7))
            except Exception as exc:  # pragma: no cover - this is the regression
                errors.append(exc)

        t = threading.Thread(target=worker)
        t.start()
        t.join()
        bus.publish("transactions", new_event("created", user_id=8))  # from the loop itself
        await asyncio.sleep(0.05)
        return errors, bus._producer.sent

    errors, sent = asyncio.run(scenario())
    assert errors == []
    assert sorted(e["user_id"] for _, e, _ in sent) == [7, 8]
    assert {k for _, _, k in sent} == {b"7", b"8"}  # keyed by user -> per-user ordering


def test_publish_before_connect_is_dropped_not_raised():
    bus = KafkaBus("unused:9092")
    bus.publish("transactions", new_event("created", user_id=1))
    assert bus.dropped == 1


def test_in_memory_bus_isolates_handler_errors():
    bus = InMemoryBus()
    seen = []
    bus.subscribe("t", "g", lambda e: (_ for _ in ()).throw(ValueError("boom")))
    bus.subscribe("t", "g", seen.append)
    bus.publish("t", {"x": 1})
    assert seen == [{"x": 1}]
