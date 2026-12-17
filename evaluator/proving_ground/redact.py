"""Keep key values out of output, logs and exceptions.

A key value lives only inside a :class:`Secret`. ``str`` and ``repr`` never show it,
and every value that has been resolved in this process is registered with a
scrubber that removes it from log records and from any text the CLI prints.
"""

from __future__ import annotations

import logging
import threading

_MASK = "[redacted]"
_lock = threading.Lock()
_live_values: set[str] = set()


class Secret:
    """A key value. Use :meth:`reveal` only at the point of an outgoing request."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not isinstance(value, str) or not value:
            raise ValueError("a key value must be a non-empty string")
        self._value = value
        register(value)

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Secret([redacted])"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return repr(self)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and other._value == self._value

    def __hash__(self) -> int:
        return hash(("Secret", self._value))

    def __reduce__(self):  # never pickle a value
        raise TypeError("Secret values cannot be serialised")


def register(value: str) -> None:
    """Remember a value so :func:`scrub` removes it wherever it appears."""
    if value and len(value) >= 4:
        with _lock:
            _live_values.add(value)


def forget_all() -> None:
    with _lock:
        _live_values.clear()


def scrub(text: str) -> str:
    """Remove every registered value from ``text``."""
    if not text:
        return text
    with _lock:
        values = sorted(_live_values, key=len, reverse=True)
    for value in values:
        if value in text:
            text = text.replace(value, _MASK)
    return text


class ScrubFilter(logging.Filter):
    """Logging filter that removes registered values from every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - a broken format string must not leak args
            message = str(record.msg)
        record.msg = scrub(message)
        record.args = None
        if record.exc_info:
            # Format the traceback now, so the exception message can be scrubbed too.
            record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_info = None
        if record.exc_text:
            record.exc_text = scrub(record.exc_text)
        if record.stack_info:
            record.stack_info = scrub(record.stack_info)
        return True


def install_log_filter(logger: logging.Logger | None = None) -> None:
    """Attach the scrubber to the root logger and its handlers (idempotent)."""
    target = logger or logging.getLogger()
    if not any(isinstance(f, ScrubFilter) for f in target.filters):
        target.addFilter(ScrubFilter())
    for handler in target.handlers:
        if not any(isinstance(f, ScrubFilter) for f in handler.filters):
            handler.addFilter(ScrubFilter())
