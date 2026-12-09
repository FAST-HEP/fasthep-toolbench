from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fasthep_toolbench.jsonio import (
    StrictJsonError,
    atomic_write_bytes,
    read_json,
    strict_json_text,
    write_json_atomic,
)

PLAIN = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(),
    lambda inner: (
        st.lists(inner, max_size=4) | st.dictionaries(st.text(), inner, max_size=4)
    ),
    max_leaves=12,
)

# Values JSON would change or cannot store, one level deep.
NOT_PLAIN = st.one_of(
    st.tuples(st.integers()),
    st.dictionaries(st.integers(), st.integers(), min_size=1, max_size=3),
    st.dictionaries(st.booleans() | st.none(), st.integers(), min_size=1, max_size=2),
    st.sampled_from([float("nan"), float("inf"), float("-inf")]),
    st.sets(st.integers(), min_size=1, max_size=3),
    st.just(object()),
    st.just(b"bytes"),
)


@given(PLAIN)
def test_plain_values_round_trip(value: Any) -> None:
    text = strict_json_text(value)

    assert json.loads(text) == value


@given(PLAIN, NOT_PLAIN)
def test_what_json_would_change_is_refused_anywhere_in_the_value(
    plain: Any, bad: Any
) -> None:
    for value in (bad, [plain, bad], {"k": {"j": bad}}):
        with pytest.raises(StrictJsonError, match="histogram of Zmumu"):
            strict_json_text(value, who="histogram of Zmumu")


def test_text_is_compact_with_no_trailing_newline_unless_indented() -> None:
    assert strict_json_text({"b": 1, "a": [1, 2]}) == '{"b": 1, "a": [1, 2]}'
    assert strict_json_text({"a": 1}, indent=2) == '{\n  "a": 1\n}'


def test_key_order_is_kept() -> None:
    assert list(json.loads(strict_json_text({"b": 1, "a": 2}))) == ["b", "a"]


def test_error_names_the_problem_and_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="tuple") as caught:
        strict_json_text({"cuts": (1, 2)}, who="cutflow of dy")

    assert isinstance(caught.value, StrictJsonError)
    assert "cutflow of dy" in str(caught.value)


def test_error_text_is_bounded_for_a_huge_value() -> None:
    huge = {"x": tuple(range(100_000))}

    with pytest.raises(StrictJsonError) as caught:
        strict_json_text(huge, who="w")

    assert len(str(caught.value)) < 600


def test_equal_after_loading_is_accepted() -> None:
    assert json.loads(strict_json_text([1.0, 2, True])) == [1.0, 2, True]


def test_atomic_write_creates_parents_and_leaves_no_temp_file(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "x.bin"

    assert atomic_write_bytes(target, b"abc") is True

    assert target.read_bytes() == b"abc"
    assert [p.name for p in target.parent.iterdir()] == ["x.bin"]


def test_atomic_write_replaces_by_default(tmp_path: Path) -> None:
    target = tmp_path / "x.bin"
    target.write_bytes(b"old")

    assert atomic_write_bytes(target, b"new") is True

    assert target.read_bytes() == b"new"


def test_atomic_write_without_replace_never_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "x.bin"
    target.write_bytes(b"first")

    assert atomic_write_bytes(target, b"second", replace=False) is False

    assert target.read_bytes() == b"first"
    assert [p.name for p in tmp_path.iterdir()] == ["x.bin"]
    assert atomic_write_bytes(tmp_path / "y.bin", b"1", replace=False) is True


def test_failed_rename_leaves_the_old_file_and_no_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "x.bin"
    target.write_bytes(b"old")

    def boom(self: Path, other: Path) -> Path:  # noqa: ARG001
        message = "disk full"
        raise OSError(message)

    monkeypatch.setattr(Path, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        atomic_write_bytes(target, b"new")

    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["x.bin"]


def test_file_mode_follows_the_umask_not_the_temp_file_default(
    tmp_path: Path,
) -> None:
    mask = os.umask(0o022)
    try:
        atomic_write_bytes(tmp_path / "x.bin", b"1")
    finally:
        os.umask(mask)

    assert (tmp_path / "x.bin").stat().st_mode & 0o777 == 0o644


def test_write_json_atomic_checks_before_it_touches_the_file(tmp_path: Path) -> None:
    target = tmp_path / "x.json"
    target.write_text('{"keep": 1}', encoding="utf-8")

    with pytest.raises(StrictJsonError, match="my product"):
        write_json_atomic(target, {"a": (1,)}, who="my product")

    assert target.read_text(encoding="utf-8") == '{"keep": 1}'


@given(PLAIN)
def test_write_then_read_round_trips(value: Any) -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "v.json"
        write_json_atomic(path, value)

        assert read_json(path) == value


def test_read_json_names_the_path_for_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match=r"nope\.json"):
        read_json(tmp_path / "nope.json", what="schema product")


def test_read_json_names_the_path_and_what_for_invalid_json(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(StrictJsonError, match=r"schema product .*bad\.json"):
        read_json(path, what="schema product")
