"""Tiny singleton container — stands in for TypeDI's `Container.get(Cls)`.

    from buddy.container import Container
    orchestrator = Container.get(OrchestratorService)

Services are constructed lazily with no arguments, once per process. Tests can
swap an implementation with `Container.set(Cls, fake)` and undo with
`Container.reset()`.
"""
from __future__ import annotations

import threading
from typing import Any, TypeVar

T = TypeVar("T")


class _Container:
    def __init__(self) -> None:
        self._instances: dict[Any, Any] = {}
        self._lock = threading.RLock()

    def get(self, cls: type[T]) -> T:
        inst = self._instances.get(cls)
        if inst is not None:
            return inst
        with self._lock:
            inst = self._instances.get(cls)
            if inst is None:
                inst = cls()
                self._instances[cls] = inst
            return inst

    def set(self, cls: Any, instance: Any) -> None:
        with self._lock:
            self._instances[cls] = instance

    def reset(self) -> None:
        with self._lock:
            self._instances.clear()


Container = _Container()
