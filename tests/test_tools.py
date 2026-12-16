from __future__ import annotations

import json
import platform
import shutil
import sys
import tarfile
import warnings
from pathlib import Path
from typing import Any

import pytest
import sh

from fasthep_toolbench import install, pixi
from fasthep_toolbench.cms import das
from fasthep_toolbench.command import CommandResult, run_command
from fasthep_toolbench.graph import d2
from fasthep_toolbench.install import install_plan_text, install_tool
from fasthep_toolbench.model import ToolAvailability
from fasthep_toolbench.tools import (
    ToolSpec,
    default_tool_registry_config,
    list_registered_tools,
    load_tool_binding,
    parse_tool_args,
    run_registered_tool,
    tool_availability,
    tool_info,
    tool_info_text,
    tool_run_text,
    tools_list_text,
)


def test_run_command_captures_success() -> None:
    result = run_command(
        [
            sys.executable,
            "-c",
            "print('hello')",
        ]
    )

    assert result.ok
    assert result.exit_code == 0
    assert result.stdout == "hello\n"
    assert result.stderr == ""


def test_run_command_reports_nonzero_exit() -> None:
    result = run_command(
        [
            sys.executable,
            "-c",
            "import sys; sys.stderr.write('bad'); sys.exit(7)",
        ]
    )

    assert not result.ok
    assert result.exit_code == 7
    assert result.stdout == ""
    assert result.stderr == "bad"


def test_run_command_reports_timeout() -> None:
    result = run_command(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(2)",
        ],
        timeout=0.1,
    )

    assert not result.ok
    assert result.exit_code == 124
    assert result.timed_out


def test_run_command_reports_missing_executable() -> None:
    result = run_command(["definitely-not-a-fasthep-command"])

    assert not result.ok
    assert result.exit_code == 127
    assert result.stderr == "Command not found: definitely-not-a-fasthep-command"


def test_run_command_survives_fork_multithreaded_deprecation_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `sh` forks to exec the external command; CPython warns when fork() runs in a
    # multi-threaded process, even for the safe fork-then-immediately-exec pattern `sh`
    # uses here. Callers like fasthep-render's D2 compile hook run with other threads
    # already alive, and strict `filterwarnings = ["error"]` suites must not fail on it.
    class _FakeCompletedCommand:
        exit_code = 0

    class _FakeShCommand:
        def __init__(self, executable: str) -> None:
            self.executable = executable

        def __call__(self, *args: object, **kwargs: object) -> _FakeCompletedCommand:  # noqa: ARG002
            warnings.warn(
                "This process (pid=123) is multi-threaded, use of fork() may lead "
                "to deadlocks in the child.",
                DeprecationWarning,
                stacklevel=1,
            )
            return _FakeCompletedCommand()

    monkeypatch.setattr(sh, "Command", _FakeShCommand)

    result = run_command(["echo", "hi"])

    assert result.ok


def test_default_registry_contains_builtin_tools() -> None:
    registry = default_tool_registry_config()

    assert registry["tools"]["cms.dasgoclient"] == {
        "spec": "fasthep_toolbench.cms.das:DASGOCLIENT_SPEC",
        "impl": "fasthep_toolbench.cms.das:run_dasgoclient",
    }
    assert registry["tools"]["d2"] == {
        "spec": "fasthep_toolbench.graph.d2:D2_SPEC",
        "impl": "fasthep_toolbench.graph.d2:run_d2",
    }


def test_list_registered_tools_includes_builtin() -> None:
    assert list_registered_tools(include_entry_points=False) == [
        "cms.dasgoclient",
        "d2",
        "pixi",
    ]
    assert "cms.dasgoclient" in tools_list_text(include_entry_points=False)
    assert "d2" in tools_list_text(include_entry_points=False)


def test_load_tool_binding_loads_dasgoclient_spec_and_impl() -> None:
    binding = load_tool_binding("cms.dasgoclient", include_entry_points=False)

    assert binding.spec.name == "cms.dasgoclient"
    assert binding.spec.kind == "external_tool"
    assert binding.spec.params["query"].required
    assert binding.impl.__name__ == "run_dasgoclient"


def test_load_tool_binding_loads_d2_spec_and_impl() -> None:
    binding = load_tool_binding("d2", include_entry_points=False)

    assert binding.spec.name == "d2"
    assert binding.spec.kind == "external_tool"
    assert binding.spec.params["input"].required
    assert not binding.spec.params["output"].required
    assert binding.spec.params["format"].default == "svg"
    assert binding.impl.__name__ == "run_d2"


def test_registry_lists_pixi_with_spec_and_impl() -> None:
    binding = load_tool_binding("pixi", include_entry_points=False)

    assert binding.spec.name == "pixi"
    assert binding.spec.availability["executable"] == "pixi"
    assert binding.spec.install["repo"] == "prefix-dev/pixi"
    assert binding.impl.__name__ == "run_pixi"


def test_run_pixi_runs_the_found_executable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    def fake_run_command(command: list[str]) -> CommandResult:
        seen.append(command)
        return CommandResult(command=command, exit_code=0, stdout="", stderr="")

    monkeypatch.setattr(pixi, "run_command", fake_run_command)
    availability = ToolAvailability(
        available=True, method="path", executable="pixi", path="/x/pixi"
    )

    pixi.run_pixi(args=["--version"], availability=availability)

    assert seen == [["/x/pixi", "--version"]]


def test_install_tool_installs_pixi_with_a_fake_downloader(tmp_path: Path) -> None:
    archive = tmp_path / "pixi.tar.gz"
    source = tmp_path / "source" / "pixi"
    source.parent.mkdir()
    source.write_text("#!/bin/sh\n", encoding="utf-8")
    source.chmod(0o755)
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(source, arcname="pixi")
    bin_dir = tmp_path / "bin"

    def fake_downloader(
        spec: ToolSpec, destination: Path, version: str | None
    ) -> tuple[Path, str]:
        assert spec.name == "pixi"
        assert destination == bin_dir
        assert version is None
        return archive, "0.60.0"

    result = install_tool("pixi", install_dir=bin_dir, downloader=fake_downloader)

    assert result.installed is True
    assert result.link == bin_dir / "pixi"
    assert result.link.is_symlink()
    assert result.link.readlink() == Path("pixi-0.60.0")


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("Linux", "x86_64", "pixi-x86_64-unknown-linux-musl.tar.gz"),
        ("Darwin", "arm64", "pixi-aarch64-apple-darwin.tar.gz"),
    ],
)
def test_release_asset_selection_matches_pixi_names(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, expected: str
) -> None:
    release = {
        "assets": [
            {"name": name, "browser_download_url": f"https://x/{name}"}
            for name in (
                "pixi-x86_64-unknown-linux-musl.tar.gz.sha256",
                "pixi-x86_64-unknown-linux-musl.tar.gz",
                "pixi-aarch64-apple-darwin.tar.gz",
            )
        ]
    }
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)

    assert install.select_release_asset(release, "pixi")["name"] == expected


def test_tool_spec_from_obj_normalises_raw_spec() -> None:
    spec = ToolSpec.from_obj(
        {
            "name": "example.tool",
            "kind": "external_tool",
            "params": {
                "query": {"type": "string", "required": True},
                "format": {"type": "string", "default": "json"},
            },
        }
    )

    assert spec.name == "example.tool"
    assert spec.version == "1.0"
    assert spec.params["query"].required
    assert spec.params["format"].default == "json"
    assert spec.to_dict()["params"]["format"] == {
        "type": "string",
        "default": "json",
    }


def test_das_discovery_reads_lists_and_writes_json(tmp_path: Path) -> None:
    list_dir = tmp_path / "list"
    list_dir.mkdir()
    (list_dir / "DATA.txt").write_text(
        "##### JetMET #####\n/JetMET0/Run2024C-MINIv6NANOv15-v1/NANOAOD\n",
        encoding="utf-8",
    )
    (list_dir / "MC.txt").write_text(
        "##### Hto2Zto4Nu #####\n"
        "/TTH-Hto2Zto4Nu/RunIII2024Summer24NanoAODv15-v1/NANOAODSIM\n",
        encoding="utf-8",
    )

    def fake_runner(
        *,
        query: str,
        format: str | None,
        timeout: float,
        x509_proxy: str | None,
    ) -> CommandResult:
        assert timeout == 5
        assert x509_proxy == str(tmp_path / "proxy")
        payload: Any
        if query.startswith("file dataset="):
            assert format is None
            return CommandResult(
                command=["dasgoclient", "--query", query],
                exit_code=0,
                stdout="\n/store/example.root\n\n",
                stderr="",
            )
        assert format == "json"
        if query.startswith("parent dataset="):
            payload = [{"parent": [{"name": "/Parent/Dataset/RAW"}]}]
        else:
            payload = [
                {
                    "dataset": [
                        {
                            "name": query.removeprefix("dataset dataset="),
                            "nevents": 10,
                            "num_file": 1,
                            "num_lumi": 2,
                            "size": 100,
                        }
                    ]
                }
            ]
        return CommandResult(
            command=["dasgoclient", "--query", query, "--format", "json"],
            exit_code=0,
            stdout=json.dumps(payload),
            stderr="",
        )

    paths = das.discover_das_datasets(
        list_dir=list_dir,
        output_dir=tmp_path,
        era="RunIII2024Summer24",
        version="v15",
        x509_proxy=tmp_path / "proxy",
        timeout=5,
        runner=fake_runner,
    )

    datasets = json.loads(paths["datasets"].read_text(encoding="utf-8"))
    files = json.loads(paths["files"].read_text(encoding="utf-8"))
    cross_sections = json.loads(paths["cross_sections"].read_text(encoding="utf-8"))
    combined = json.loads(paths["combined"].read_text(encoding="utf-8"))

    assert datasets["datasets"][0]["group"] == "JetMET"
    assert datasets["datasets"][0]["kind"] == "data"
    assert datasets["datasets"][0]["tier"] == "NANOAOD"
    assert datasets["datasets"][0]["parent"] == "/Parent/Dataset/RAW"
    assert datasets["datasets"][0]["das"][0]["dataset"][0]["num_file"] == 1
    assert files[0] == {
        "dataset": "/JetMET0/Run2024C-MINIv6NANOv15-v1/NANOAOD",
        "files": ["/store/example.root"],
    }
    assert cross_sections["cross_sections"][0]["status"] == "not_applicable"
    assert cross_sections["cross_sections"][1]["status"] == "missing"
    assert combined["samples"][0]["files"] == [
        {
            "path": "/store/example.root",
            "uris": {
                "global_xrootd": ("root://cms-xrd-global.cern.ch///store/example.root"),
            },
        }
    ]
    assert combined["samples"][1]["status"]["cross_section"] == "missing"


def test_parse_tool_args_accepts_positional_and_options() -> None:
    spec = ToolSpec.from_obj(
        {
            "name": "example.tool",
            "kind": "external_tool",
            "version": "1.0",
            "params": {
                "query": {"type": "string", "required": True},
                "format": {"type": "string", "default": "json"},
            },
        }
    )

    assert parse_tool_args(spec, ["/Dataset/Run/TIER", "--format", "plain"]) == {
        "query": "/Dataset/Run/TIER",
        "format": "plain",
    }


def test_parse_tool_args_requires_required_params() -> None:
    spec = ToolSpec.from_obj(
        {
            "name": "example.tool",
            "kind": "external_tool",
            "params": {
                "query": {"type": "string", "required": True},
            },
        }
    )

    with pytest.raises(ValueError, match="Missing required parameter 'query'"):
        parse_tool_args(spec, [])


def test_tool_info_reports_metadata() -> None:
    info = tool_info("cms.dasgoclient", include_entry_points=False)

    assert info["spec"].install["method"] == "github_release"
    assert info["availability"]["executable"] == "dasgoclient"
    text = tool_info_text("cms.dasgoclient", include_entry_points=False)
    assert "Tool: cms.dasgoclient" in text
    assert "Install method: github_release" in text


def test_d2_tool_info_reports_metadata() -> None:
    info = tool_info("d2", include_entry_points=False)

    assert info["spec"].install["method"] == "github_release"
    assert info["spec"].install["repo"] == "terrastruct/d2"
    assert info["spec"].install["docs"] == "https://d2lang.com/tour/install/"
    assert info["availability"]["executable"] == "d2"
    text = tool_info_text("d2", include_entry_points=False)
    assert "Tool: d2" in text
    assert "Install method: github_release" in text


def test_tool_availability_finds_project_local_binary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _: None)
    binary = tmp_path / ".fasthep" / "bin" / "d2"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    binding = load_tool_binding("d2", include_entry_points=False)

    availability = tool_availability(binding.spec, project_dir=tmp_path)

    assert availability.available
    assert availability.method == "install_dir"
    assert availability.source == "project"
    assert availability.path == str(binary)


def test_tool_availability_finds_parent_project_binary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _: None)
    binary = tmp_path / ".fasthep" / "bin" / "d2"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    nested_project_dir = tmp_path / "workshop" / "tutorials"
    nested_project_dir.mkdir(parents=True)
    binding = load_tool_binding("d2", include_entry_points=False)

    availability = tool_availability(binding.spec, project_dir=nested_project_dir)

    assert availability.available
    assert availability.method == "install_dir"
    assert availability.source == "project"
    assert availability.path == str(binary)


def test_install_tool_writes_versioned_binary_and_link(tmp_path: Path) -> None:
    archive = tmp_path / "d2.tar.gz"
    source = tmp_path / "source" / "d2"
    source.parent.mkdir()
    source.write_text("#!/bin/sh\n", encoding="utf-8")
    source.chmod(0o755)
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(source, arcname="d2")

    def fake_downloader(
        spec: ToolSpec, destination: Path, version: str | None
    ) -> tuple[Path, str]:
        assert spec.name == "d2"
        assert destination == tmp_path / ".fasthep" / "bin"
        assert version is None
        return archive, "0.7.0"

    result = install_tool("d2", project_dir=tmp_path, downloader=fake_downloader)

    assert result.binary == tmp_path / ".fasthep" / "bin" / "d2-0.7.0"
    assert result.binary.exists()
    assert result.binary.stat().st_mode & 0o111
    assert result.link == tmp_path / ".fasthep" / "bin" / "d2"
    assert result.link.is_symlink()
    assert result.link.readlink() == Path("d2-0.7.0")
    assert result.message == f"Installed d2 0.7.0 to {result.link}"


def test_install_plan_text_reports_d2_source_and_path(tmp_path: Path) -> None:
    text = install_plan_text("d2", install_dir=tmp_path / ".fasthep" / "bin")

    assert "Tool: d2" in text
    assert "Source: GitHub releases, terrastruct/d2" in text
    assert f"Install path: {tmp_path / '.fasthep' / 'bin' / 'd2'}" in text


def test_run_registered_tool_uses_dasgoclient_executor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run_command(
        command: list[str],
        *,
        timeout: float | None = None,  # noqa: ARG001
    ) -> CommandResult:
        return CommandResult(
            command=command,
            exit_code=0,
            stdout='[{"dataset": "example"}]\n',
            stderr="",
        )

    monkeypatch.setattr(das, "run_command", fake_run_command)

    result = run_registered_tool(
        "cms.dasgoclient",
        ["/Dataset/Run/TIER"],
        include_entry_points=False,
    )

    assert isinstance(result, CommandResult)
    assert result.exit_code == 0
    assert result.stdout == '[{"dataset": "example"}]\n'
    assert result.command[-4:] == [
        "--query",
        "/Dataset/Run/TIER",
        "--format",
        "json",
    ]


def test_tool_run_text_formats_structured_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run_command(
        command: list[str],
        *,
        timeout: float | None = None,  # noqa: ARG001
    ) -> CommandResult:
        return CommandResult(command=command, exit_code=0, stdout="[]\n", stderr="")

    monkeypatch.setattr(das, "run_command", fake_run_command)

    text = tool_run_text(
        "cms.dasgoclient",
        ["/Dataset/Run/TIER"],
        include_entry_points=False,
    )

    assert '"tool": "cms.dasgoclient"' in text
    assert '"exit_code":' in text


def test_registry_cfg_can_add_external_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = {
        "tools": {
            "example.dasgoclient": {
                "spec": "fasthep_toolbench.cms.das:DASGOCLIENT_SPEC",
                "impl": "fasthep_toolbench.cms.das:run_dasgoclient",
            }
        }
    }

    assert "example.dasgoclient" in list_registered_tools(
        registry,
        include_entry_points=False,
    )
    monkeypatch.setattr(
        das,
        "run_command",
        lambda command, *, timeout=None: CommandResult(  # noqa: ARG005
            command=command,
            exit_code=0,
            stdout="",
            stderr="",
        ),
    )
    result = run_registered_tool(
        "example.dasgoclient",
        ["hello"],
        registry,
        include_entry_points=False,
    )
    assert isinstance(result, CommandResult)
    assert result.command[-4:] == ["--query", "hello", "--format", "json"]


def test_dasgoclient_runs_through_command_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[list[str], int | float | None]] = []

    def fake_run_command(
        command: list[str],
        *,
        timeout: float | None = None,
    ) -> CommandResult:
        calls.append((command, timeout))
        return CommandResult(
            command=command,
            exit_code=2,
            stdout="",
            stderr="das error",
        )

    monkeypatch.setattr(das, "run_command", fake_run_command)

    result = das.run_dasgoclient(
        query="/Dataset/Run/TIER",
        format="json",
        timeout=5,
        availability=ToolAvailability(
            available=True,
            method="path",
            executable="dasgoclient",
            path="/tmp/dasgoclient",
        ),
    )

    assert calls == [
        (
            ["/tmp/dasgoclient", "--query", "/Dataset/Run/TIER", "--format", "json"],
            5.0,
        )
    ]
    assert result.exit_code == 2
    assert result.stderr == "das error"


def test_d2_runs_through_command_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run_command(command: list[str]) -> CommandResult:
        calls.append(command)
        return CommandResult(command=command, exit_code=0, stdout="", stderr="")

    monkeypatch.setattr(d2, "run_command", fake_run_command)

    result = d2.run_d2(
        input="input.d2",
        output="output.svg",
        format="svg",
        layout="elk",
        theme="300",
        availability=ToolAvailability(
            available=True,
            method="path",
            executable="d2",
            path="/tmp/d2",
        ),
    )

    assert calls == [
        [
            "/tmp/d2",
            "input.d2",
            "output.svg",
            "--layout",
            "elk",
            "--theme",
            "300",
        ]
    ]
    assert result.ok


def test_registered_d2_accepts_positional_input_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def fake_run_command(command: list[str]) -> CommandResult:
        calls.append(command)
        return CommandResult(command=command, exit_code=0, stdout="rendered", stderr="")

    monkeypatch.setattr(d2, "run_command", fake_run_command)

    result = run_registered_tool(
        "d2",
        ["input.d2", "output.svg"],
        include_entry_points=False,
    )

    assert isinstance(result, CommandResult)
    assert Path(calls[0][0]).name == "d2"
    assert calls[0][1:] == ["input.d2", "output.svg"]
    assert result.stdout == "rendered"


def test_d2_tool_run_text_formats_structured_command_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        d2,
        "run_command",
        lambda command: CommandResult(  # noqa: ARG005
            command=["d2", "input.d2", "output.svg"],
            exit_code=0,
            stdout="",
            stderr="",
        ),
    )

    text = tool_run_text(
        "d2",
        ["input.d2", "output.svg"],
        include_entry_points=False,
    )

    assert '"tool": "d2"' in text
    assert '"command": [' in text
