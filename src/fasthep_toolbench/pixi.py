"""Pixi external-tool adapter: availability, installation and a thin runner."""

from __future__ import annotations

from collections.abc import Sequence

from fasthep_toolbench.command import CommandResult, run_command
from fasthep_toolbench.model import ToolAvailability

PIXI_SPEC = {
    "name": "pixi",
    "kind": "external_tool",
    "version": "1.0",
    "availability": {
        "executable": "pixi",
    },
    "install": {
        "method": "github_release",
        "repo": "prefix-dev/pixi",
        "docs": "https://pixi.sh/latest/installation/",
        "releases": "https://github.com/prefix-dev/pixi/releases",
    },
    "params": {
        "args": {"type": "list", "required": False},
    },
    "result": {
        "kind": "command",
    },
}


def run_pixi(
    *,
    args: Sequence[str] = (),
    availability: ToolAvailability | None = None,
) -> CommandResult:
    executable = (
        availability.path
        if availability is not None and availability.path is not None
        else "pixi"
    )
    return run_command([executable, *args])
