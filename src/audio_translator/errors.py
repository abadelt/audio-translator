"""Error types shared by config loading, engines and the Session."""

from __future__ import annotations


class ConfigError(Exception):
    """Invalid Session config. Each issue names the field (dotted path) and the reason."""

    def __init__(self, field: str, reason: str) -> None:
        self.issues: list[tuple[str, str]] = [(field, reason)]
        super().__init__(f"{field}: {reason}")

    @classmethod
    def many(cls, issues: list[tuple[str, str]]) -> ConfigError:
        err = cls(*issues[0])
        err.issues = list(issues)
        err.args = ("; ".join(f"{f}: {r}" for f, r in issues),)
        return err

    def prefixed(self, prefix: str) -> ConfigError:
        return ConfigError.many([(f"{prefix}.{f}" if f else prefix, r) for f, r in self.issues])


class EngineError(Exception):
    """An engine call failed (simulated or real). The Segment is skipped."""


class StageError(Exception):
    """A pipeline stage failed for a Segment: stage name and reason end up in the Lag record."""

    def __init__(self, stage: str, reason: str) -> None:
        self.stage = stage
        self.reason = reason
        super().__init__(f"{stage}: {reason}")


class InputLostError(Exception):
    """The audio input disappeared during the Session (e.g. device unplugged)."""
