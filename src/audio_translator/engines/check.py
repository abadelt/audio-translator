"""Start check of cloud engines (PROJ-6, AK-15 to AK-17, AK-20).

Every engine that can check its service does one small real request, all at the same
time and at most ``CHECK_TIMEOUT_S`` long. Nothing is written and no Session is created.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from audio_translator.engines.base import CheckableEngine
from audio_translator.engines.mistral.common import SERVICE_NAMES
from audio_translator.errors import ServiceProblem

CHECK_TIMEOUT_S = 10.0


@dataclass
class CheckResult:
    problems: list[tuple[str, ServiceProblem]] = field(default_factory=list)
    """(stage, problem) of every service that is not ready."""

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def setup(self) -> bool:
        """A wrong setup (key, credit, model, voice): no start at all (AK-16)."""
        return any(p.kind == "setup" for _s, p in self.problems)

    @property
    def unreachable(self) -> bool:
        """Only missing connections: "Try again" or "Start with original audio" (AK-17)."""
        return bool(self.problems) and not self.setup

    def first(self) -> tuple[str, ServiceProblem]:
        return self.problems[0]

    def as_list(self) -> list[dict[str, Any]]:
        return [{"stage": s, **p.as_dict()} for s, p in self.problems]

    def message(self) -> str:
        if self.setup:
            return "The Session did not start: a Mistral service is not set up correctly."
        return "Mistral cannot be reached: the Session has not started yet."


def checkable(stages: dict[str, object]) -> list[tuple[str, CheckableEngine]]:
    out: list[tuple[str, CheckableEngine]] = []
    seen: set[int] = set()
    for stage, engine in stages.items():
        if isinstance(engine, CheckableEngine) and id(engine) not in seen:
            seen.add(id(engine))
            out.append((stage, engine))
    return out


async def check_engines(
    stages: dict[str, object], timeout_s: float = CHECK_TIMEOUT_S
) -> CheckResult:
    """Check all services at once; a service without an answer in time is 'unreachable'."""
    engines = checkable(stages)
    result = CheckResult()
    if not engines:
        return result
    tasks = {stage: asyncio.create_task(engine.check()) for stage, engine in engines}
    _done, pending = await asyncio.wait(tasks.values(), timeout=timeout_s)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    for stage, task in tasks.items():
        if task in pending:
            result.problems.append(
                (
                    stage,
                    ServiceProblem(
                        SERVICE_NAMES.get(stage, stage),
                        f"no answer within {timeout_s:g} s",
                        "Check the internet connection of this machine, then try again.",
                        "unreachable",
                    ),
                )
            )
            continue
        exc = task.exception()
        if isinstance(exc, ServiceProblem):
            result.problems.append((stage, exc))
        elif isinstance(exc, TimeoutError):
            # A service that does not answer is not reachable, not set up wrongly (AK-17).
            result.problems.append(
                (
                    stage,
                    ServiceProblem(
                        SERVICE_NAMES.get(stage, stage),
                        "no answer in time",
                        "Check the internet connection of this machine, then try again.",
                        "unreachable",
                    ),
                )
            )
        elif isinstance(exc, aiohttp.ClientError | OSError):
            result.problems.append(
                (
                    stage,
                    ServiceProblem(
                        SERVICE_NAMES.get(stage, stage),
                        "no connection",
                        "Check the internet connection of this machine, then try again.",
                        "unreachable",
                    ),
                )
            )
        elif exc is not None:
            result.problems.append(
                (
                    stage,
                    ServiceProblem(
                        SERVICE_NAMES.get(stage, stage),
                        f"check failed: {type(exc).__name__}",
                        "Check the setup of this engine.",
                        "setup",
                    ),
                )
            )
    order = {s: i for i, s in enumerate(("recognition", "translation", "synthesis"))}
    result.problems.sort(key=lambda item: order.get(item[0], 9))
    return result
