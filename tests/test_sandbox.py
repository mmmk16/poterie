from pathlib import Path

import pytest

from poterie import sandbox
from poterie.sandbox import DockerError, Sandbox
from poterie.toolbox import TOKEN_VARIABLE

FOLDERS = (Path("/work/a"), Path("/work/b"))


class FakeDocker:
    """docker の呼び出しを覚える。fail_on に当たる呼び出しは失敗させる。"""

    def __init__(self, fail_on=()):
        self.calls = []
        self.envs = []
        self._fail_on = fail_on

    def __call__(self, args, env=None):
        self.calls.append(args)
        self.envs.append(env)
        if any(args[: len(prefix)] == list(prefix) for prefix in self._fail_on):
            raise DockerError(f"失敗: {' '.join(args)}")
        return "127.0.0.1:55001\n" if args[0] == "port" else ""

    def find(self, *prefix):
        """指定の語で始まる呼び出しを返す。"""
        return [call for call in self.calls if call[: len(prefix)] == list(prefix)]


def make(docker):
    connected = []

    def connect(url, token):
        connected.append((url, token))
        return f"executor for {url}"

    return Sandbox(FOLDERS, "tok", runner=docker, connect=connect), connected


def option(call, name):
    """呼び出しの中で、指定のオプションに続く値をすべて返す。"""
    return [call[i + 1] for i, word in enumerate(call) if word == name]


def test_start_returns_an_executor_connected_to_the_published_port():
    docker = FakeDocker()
    box, connected = make(docker)

    executor = box.start()

    assert executor == "executor for http://127.0.0.1:55001"
    assert connected == [("http://127.0.0.1:55001", "tok")]


def test_start_cleans_leftovers_before_creating_anything():
    docker = FakeDocker()
    make(docker)[0].start()

    verbs = [call[:2] for call in docker.calls]
    assert verbs.index(["rm", "-f"]) < verbs.index(["network", "create"])
    assert verbs.index(["network", "rm"]) < verbs.index(["network", "create"])


def test_tool_container_is_internal_only_and_sees_only_the_folders():
    docker = FakeDocker()
    make(docker)[0].start()

    (inner,) = [c for c in docker.find("network", "create") if "--internal" in c]
    tool = next(c for c in docker.find("run") if sandbox.IMAGE in c)
    assert option(tool, "--network") == [inner[-1]]
    assert option(tool, "-p") == []
    assert option(tool, "-v") == ["/work/a:/work/a", "/work/b:/work/b"]
    assert option(tool, "-w") == ["/work/a"]
    assert option(tool, "--cap-drop") == ["ALL"]


def test_tool_container_has_resource_limits_and_reaps_orphans():
    docker = FakeDocker()
    make(docker)[0].start()

    tool = next(c for c in docker.find("run") if sandbox.IMAGE in c)
    assert option(tool, "--memory") and option(tool, "--pids-limit")
    assert "--init" in tool


def test_unreadable_port_output_cleans_up_and_is_a_docker_error():
    class NoPort(FakeDocker):
        def __call__(self, args, env=None):
            super().__call__(args, env)
            return ""

    docker = NoPort()

    with pytest.raises(DockerError):
        make(docker)[0].start()

    assert docker.calls[-1][:2] == ["network", "rm"]


def test_token_is_passed_through_the_environment_not_the_command_line():
    docker = FakeDocker()
    make(docker)[0].start()

    tool_index = next(i for i, c in enumerate(docker.calls) if c[0] == "run" and sandbox.IMAGE in c)
    assert option(docker.calls[tool_index], "-e") == [TOKEN_VARIABLE]
    assert docker.envs[tool_index][TOKEN_VARIABLE] == "tok"
    assert not any("tok" in call for call in docker.calls)


def test_relay_publishes_only_on_loopback_and_joins_both_networks():
    docker = FakeDocker()
    make(docker)[0].start()

    relay = next(c for c in docker.find("run") if sandbox.RELAY_IMAGE in c)
    assert option(relay, "-p") == ["127.0.0.1::8000"]
    assert option(relay, "--network") == [sandbox.OUTER]
    assert docker.find("network", "connect") == [
        ["network", "connect", sandbox.INNER, sandbox.RELAY]
    ]


def test_leftover_cleanup_failures_are_ignored():
    docker = FakeDocker(fail_on=[("rm",), ("network", "rm")])

    make(docker)[0].start()

    assert docker.find("run")


def test_missing_image_tells_how_to_build_and_creates_nothing():
    docker = FakeDocker(fail_on=[("image", "inspect")])

    with pytest.raises(DockerError, match="poterie toolbox build"):
        make(docker)[0].start()

    assert not docker.find("run") and not docker.find("network", "create")


def test_failure_midway_cleans_up_and_reports():
    docker = FakeDocker(fail_on=[("network", "connect")])

    with pytest.raises(DockerError):
        make(docker)[0].start()

    assert docker.calls[-1][:2] == ["network", "rm"]


def test_stop_removes_containers_and_networks():
    docker = FakeDocker()

    make(docker)[0].stop()

    assert docker.calls == [
        ["rm", "-f", sandbox.TOOL, sandbox.RELAY],
        ["network", "rm", sandbox.INNER, sandbox.OUTER],
    ]


def test_build_runs_docker_build_on_the_project(tmp_path):
    docker = FakeDocker()

    sandbox.build(tmp_path, runner=docker)

    assert docker.calls == [["build", "-t", sandbox.IMAGE, str(tmp_path)]]
