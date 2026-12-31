"""Session time: the real clock or a simulated clock for the accelerated mode.

All pipeline code reads time from the asyncio event loop (``loop.time()``) and waits with
``asyncio.sleep``. The accelerated mode swaps in :class:`VirtualTimeEventLoop`, whose clock
jumps straight to the next scheduled timer instead of waiting. The pipeline, its timeouts
and the simulated engine delays run unchanged, only faster than real time.
"""

from __future__ import annotations

import asyncio
import selectors
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from _typeshed import FileDescriptorLike as _FileObject


class _VirtualSelector(selectors.BaseSelector):
    """Selector that never sleeps: an idle wait advances the virtual clock instead."""

    def __init__(self, advance: Callable[[float], None]) -> None:
        self._inner = selectors.DefaultSelector()
        self._advance = advance

    def register(
        self, fileobj: _FileObject, events: int, data: Any = None
    ) -> selectors.SelectorKey:
        return self._inner.register(fileobj, events, data)

    def unregister(self, fileobj: _FileObject) -> selectors.SelectorKey:
        return self._inner.unregister(fileobj)

    def modify(self, fileobj: _FileObject, events: int, data: Any = None) -> selectors.SelectorKey:
        return self._inner.modify(fileobj, events, data)

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        if timeout is None:
            # nothing scheduled at all: only real I/O (e.g. a signal) can wake the loop
            return self._inner.select(None)
        ready = self._inner.select(0)
        if not ready and timeout > 0:
            self._advance(timeout)
        return ready

    def close(self) -> None:
        self._inner.close()

    def get_map(self) -> Mapping[_FileObject, selectors.SelectorKey]:
        return self._inner.get_map()


class VirtualTimeEventLoop(asyncio.SelectorEventLoop):
    """Event loop with a simulated clock. Do not use threads with it: they do not advance time."""

    def __init__(self) -> None:
        self._virtual_now = 0.0
        super().__init__(_VirtualSelector(self._advance))

    def time(self) -> float:
        return self._virtual_now

    def _advance(self, seconds: float) -> None:
        self._virtual_now += seconds


def loop_factory(simulated: bool) -> Callable[[], asyncio.AbstractEventLoop]:
    return VirtualTimeEventLoop if simulated else asyncio.new_event_loop


class SessionClock:
    """Seconds since the Session started; equals the position on the input time axis."""

    def __init__(self) -> None:
        self._t0: float | None = None

    def start(self) -> None:
        self._t0 = asyncio.get_running_loop().time()

    def now(self) -> float:
        if self._t0 is None:
            return 0.0
        return asyncio.get_running_loop().time() - self._t0

    def at(self, loop_time: float) -> float:
        """Session time of an event-loop timestamp (e.g. taken in an audio callback thread)."""
        if self._t0 is None:
            return 0.0
        return loop_time - self._t0

    async def sleep_until(self, session_time: float) -> None:
        delay = session_time - self.now()
        await asyncio.sleep(max(delay, 0.0))
