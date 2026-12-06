from __future__ import annotations

import asyncio
import inspect
import logging
import threading
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, runtime_checkable

logger = logging.getLogger(__name__)

EventHandler = Callable[[dict[str, Any]], Any]


@runtime_checkable
class EventBus(Protocol):
    """Lightweight publish/subscribe contract for cross-module domain events."""

    def publish(self, topic: str, payload: dict[str, Any]) -> None: ...

    def subscribe(self, topic: str, handler: EventHandler) -> Callable[[], None]: ...


class InProcessEventBus:
    """In-process EventBus supporting both sync and async handlers with error isolation."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[tuple[object, EventHandler]]] = {}
        self._pending_tasks: set[asyncio.Task[Any]] = set()

    def subscribe(self, topic: str, handler: EventHandler) -> Callable[[], None]:
        token = object()
        with self._lock:
            self._subscribers.setdefault(topic, []).append((token, handler))

        def unsubscribe() -> None:
            with self._lock:
                entries = self._subscribers.get(topic)
                if not entries:
                    return
                remaining = [entry for entry in entries if entry[0] is not token]
                if remaining:
                    self._subscribers[topic] = remaining
                else:
                    self._subscribers.pop(topic, None)

        return unsubscribe

    def publish(self, topic: str, payload: dict[str, Any]) -> None:
        with self._lock:
            entries = list(self._subscribers.get(topic, ()))

        for _token, handler in entries:
            self._dispatch_one(topic, handler, payload)

    async def publish_async(self, topic: str, payload: dict[str, Any]) -> None:
        """Async variant that awaits all async handlers directly with error isolation."""
        with self._lock:
            entries = list(self._subscribers.get(topic, ()))

        for _token, handler in entries:
            try:
                result = handler(payload)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                logger.exception(
                    "EventBus subscriber %r failed for topic %r",
                    handler,
                    topic,
                )

    def _dispatch_one(
        self,
        topic: str,
        handler: EventHandler,
        payload: dict[str, Any],
    ) -> None:
        if inspect.iscoroutinefunction(handler):
            self._schedule_awaitable(topic, handler, handler(payload))
            return

        try:
            result = handler(payload)
        except Exception:
            logger.exception(
                "EventBus subscriber %r failed for topic %r",
                handler,
                topic,
            )
            return

        if inspect.isawaitable(result):
            self._schedule_awaitable(topic, handler, result)

    def _schedule_awaitable(
        self,
        topic: str,
        handler: EventHandler,
        awaitable: Awaitable[Any],
    ) -> None:
        async def _safe_await() -> None:
            try:
                await awaitable
            except Exception:
                logger.exception(
                    "Async EventBus subscriber %r failed for topic %r",
                    handler,
                    topic,
                )

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(_safe_await())
        else:
            task = loop.create_task(_safe_await())
            self._pending_tasks.add(task)
            task.add_done_callback(self._pending_tasks.discard)


_BUS_LOCK = threading.Lock()
_EVENT_BUS: InProcessEventBus | None = None


def get_event_bus() -> InProcessEventBus:
    global _EVENT_BUS
    with _BUS_LOCK:
        if _EVENT_BUS is None:
            _EVENT_BUS = InProcessEventBus()
        return _EVENT_BUS


def reset_event_bus() -> None:
    global _EVENT_BUS
    with _BUS_LOCK:
        _EVENT_BUS = None
