"""In-process typed publish/subscribe Event Bus with subscriber isolation."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable
import threading


@dataclass(frozen=True)
class Event:
    topic: str
    payload: dict[str, Any]
    data_source: str = "SIMULATED"
    timestamp_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[Event], None]]] = defaultdict(list)
        self._lock = threading.Lock()
        self.published_count: int = 0
        self.error_count: int = 0
        self.last_error: str = ""
        self.last_topic: str = ""

    def subscribe(self, topic: str, handler: Callable[[Event], None]) -> None:
        with self._lock:
            self._subscribers[topic].append(handler)

    def publish(self, event: Event) -> int:
        with self._lock:
            handlers = list(self._subscribers.get(event.topic, []))
            handlers.extend(self._subscribers.get("*", []))
            self.published_count += 1
            self.last_topic = event.topic

        delivered = 0
        for handler in handlers:
            try:
                handler(event)
                delivered += 1
            except Exception as exc:  # Isolate faulty subscribers from the bus.
                with self._lock:
                    self.error_count += 1
                    self.last_error = f"{event.topic}: {type(exc).__name__}: {exc}"
        return delivered

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "topics": sorted(self._subscribers.keys()),
                "subscriber_count": sum(len(v) for v in self._subscribers.values()),
                "published_count": self.published_count,
                "error_count": self.error_count,
                "last_topic": self.last_topic,
                "last_error": self.last_error,
            }


event_bus = EventBus()
