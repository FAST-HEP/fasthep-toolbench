"""Strict JSON text and atomic file writes for products that must read back unchanged.

``strict_json_text`` refuses what JSON would change on the way (tuples, non-string keys,
NaN and infinity) or cannot store, so a value that is written is the value that is read.
The module imports only the standard library and knows no Flow concept: the caller says in
``who`` what is being stored (for example the kind and producer of a product), and that
text leads every error.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

__all__ = [
    "StrictJsonError",
    "atomic_write_bytes",
    "read_json",
    "strict_json_text",
    "write_json_atomic",
]

_MAX_DETAIL = 200


class StrictJsonError(ValueError):
    """A value is not plain JSON data, or a JSON file cannot be read."""


def strict_json_text(
    value: Any, *, who: str = "value", indent: int | None = None
) -> str:
    """The JSON text of ``value``, if reading it back gives ``value`` again.

    Compact unless ``indent`` is given; keys keep their order and no newline is added.
    Raises ``StrictJsonError`` (a ``ValueError``) naming ``who``.
    """
    try:
        text = json.dumps(value, allow_nan=False, indent=indent)
    except (TypeError, ValueError, RecursionError) as exc:
        message = f"{who}: not plain JSON data: {_bounded(str(exc))}"
        raise StrictJsonError(message) from exc
    if json.loads(text) != value:
        message = (
            f"{who}: JSON would change this value (tuples and non-string keys are "
            f"refused rather than converted): {_bounded(repr(value))}"
        )
        raise StrictJsonError(message)
    return text


def atomic_write_bytes(path: str | Path, data: bytes, *, replace: bool = True) -> bool:
    """Write ``data`` to ``path`` so a reader never sees a partial file.

    The content goes to a temporary file in the same directory, is flushed to disk and then
    renamed over ``path`` (``replace=True``) or hard-linked to it (``replace=False``, which
    never overwrites: ``os.link`` fails when the target exists, so concurrent writers cannot
    replace each other). Returns False only when ``replace`` is false and ``path`` exists.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            # mkstemp creates 0600 and a rename or link keeps it; readers on other uids
            # need what a plain write would give.
            os.fchmod(handle.fileno(), 0o666 & ~_umask())
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            temp.replace(target)
            return True
        try:
            os.link(temp, target)
        except FileExistsError:
            return False
        return True
    finally:
        temp.unlink(missing_ok=True)


def write_json_atomic(
    path: str | Path, value: Any, *, who: str = "value", indent: int | None = None
) -> None:
    """Write ``value`` as strict JSON, atomically; nothing is touched if it is refused."""
    text = strict_json_text(value, who=who, indent=indent)
    atomic_write_bytes(path, text.encode("utf-8"))


def read_json(path: str | Path, *, what: str = "JSON file") -> Any:
    """The value in the JSON file at ``path``; an invalid file raises ``StrictJsonError``."""
    file = Path(path)
    text = file.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        message = f"{what} ({file}) is not valid JSON: {exc}"
        raise StrictJsonError(message) from exc


def _umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


def _bounded(text: str) -> str:
    if len(text) <= _MAX_DETAIL:
        return text
    return f"{text[:_MAX_DETAIL]}... ({len(text) - _MAX_DETAIL} more characters)"
