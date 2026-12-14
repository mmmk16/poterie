from pathlib import Path

import pytest

from poterie import sandbox
from poterie.egress import InvalidHost
from poterie.executor import ExecResult
from poterie.sandbox import DockerError, Sandbox
from poterie.toolbox import TOKEN_VARIABLE

FOLDERS = (Path("/work/a"), Path("/work/b"))


class FakeDocker:
    """docker の呼び出しを覚える。fail_on に当たる呼び出しは失敗させる。"""

    def __init__(self, fail_on=()):
        self.calls = []
        self.envs = []
        self._fail_on = fail_on

    def __call__(self, args, env=None, merge=False):
        self.calls.append(args)
        self.envs.append(env)
        if any(args[: len(prefix)] == list(prefix) for prefix in self._fail_on):
            raise DockerError(f"失敗: {' '.join(args)}")
        if args[0] == "logs":
            return "0 0 c TCP_DENIED/403 1 CONNECT blocked.example:443 - HIER_NONE/- -\n"
        return "127.0.0.1:55001\n" if args[0] == "port" else ""

    def find(self, *prefix):
        """指定の語で始まる呼び出しを返す。"""
        return [call for call in self.calls if call[: len(prefix)] == list(prefix)]


class ConnectedExecutor:
    """繋がったことにする実行先。中から出口の中継に届くかの問い合わせには、届くと答える。"""

    def __init__(self, url):
        self.url = url
        self.calls = []

    def run(self, argv, stdin=None, cwd=None, timeout=60):
        self.calls.append(argv)
        return ExecResult("", "", 0, False)


def make(docker, allowed_hosts=(), proxy_config=None, open_web=False):
    connected = []

    def connect(url, token):
        connected.append((url, token))
        return ConnectedExecutor(url)

    box = Sandbox(
        FOLDERS, "tok", allowed_hosts, proxy_config, open_web=open_web, runner=docker, connect=connect
    )
    return box, connected


def option(call, name):
    """呼び出しの中で、指定のオプションに続く値をすべて返す。"""
    return [call[i + 1] for i, word in enumerate(call) if word == name]


def test_start_returns_an_executor_connected_to_the_published_port():
    docker = FakeDocker()
    box, connected = make(docker)

    executor = box.start()

    assert executor.url == "http://127.0.0.1:55001"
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
        def __call__(self, args, env=None, merge=False):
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
    assert option(relay, "--network") == ["poterie-outer"]
    assert docker.find("network", "connect") == [
        ["network", "connect", "poterie-inner", "poterie-relay"]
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
        ["rm", "-f", "poterie-toolbox", "poterie-relay", "poterie-proxy"],
        ["network", "rm", "poterie-inner", "poterie-outer"],
    ]


def test_build_runs_docker_build_on_the_project(tmp_path):
    docker = FakeDocker()

    sandbox.build(tmp_path, runner=docker)

    assert docker.calls == [["build", "-t", sandbox.IMAGE, str(tmp_path)]]


def test_without_allowed_hosts_no_proxy_is_started():
    docker = FakeDocker()
    make(docker)[0].start()

    assert not [c for c in docker.find("run") if sandbox.PROXY_IMAGE in c]
    tool = next(c for c in docker.find("run") if sandbox.IMAGE in c)
    assert not [e for e in option(tool, "-e") if "proxy" in e.lower()]


def test_with_allowed_hosts_proxy_joins_both_networks_with_the_written_config(tmp_path):
    docker = FakeDocker()
    config_path = tmp_path / "squid.conf"
    make(docker, ["pypi.org"], config_path)[0].start()

    proxy = next(c for c in docker.find("run") if sandbox.PROXY_IMAGE in c)
    assert "acl allowed dstdomain pypi.org" in config_path.read_text()
    assert option(proxy, "-v") == [f"{config_path}:/etc/squid/squid.conf:ro"]
    assert option(proxy, "--network") == ["poterie-outer"]
    assert option(proxy, "-p") == []
    assert ["network", "connect", "poterie-inner", "poterie-proxy"] in docker.calls


def test_tool_container_is_told_to_use_the_proxy(tmp_path):
    docker = FakeDocker()
    make(docker, ["pypi.org"], tmp_path / "squid.conf")[0].start()

    tool = next(c for c in docker.find("run") if sandbox.IMAGE in c)
    address = "http://poterie-proxy:3128"
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        assert f"{name}={address}" in option(tool, "-e")
    assert option(tool, "--network") == ["poterie-inner"]


def test_start_waits_until_the_proxy_is_reachable_from_inside(tmp_path):
    docker = FakeDocker()

    executor = make(docker, ["pypi.org"], tmp_path / "squid.conf")[0].start()

    assert len(executor.calls) == 1


def test_invalid_host_stops_before_creating_anything(tmp_path):
    docker = FakeDocker()

    with pytest.raises(InvalidHost):
        make(docker, ["bad host"], tmp_path / "squid.conf")[0].start()

    assert not docker.find("run") and not docker.find("network", "create")


def test_blocked_reads_the_proxy_log(tmp_path):
    docker = FakeDocker()
    box = make(docker, ["pypi.org"], tmp_path / "squid.conf")[0]

    assert box.blocked() == ["blocked.example"]
    assert docker.calls == [["logs", "poterie-proxy"]]


def test_blocked_is_empty_without_a_proxy():
    docker = FakeDocker()

    assert make(docker)[0].blocked() == []
    assert docker.calls == []


def test_named_sandbox_keeps_its_containers_and_networks_apart():
    docker = FakeDocker()
    box = Sandbox(FOLDERS, "tok", ("pypi.org",), Path("/tmp/squid.conf"), name="poterie-resume",
                  runner=docker, connect=lambda url, token: ConnectedExecutor(url))

    box.stop()

    assert docker.calls == [
        ["rm", "-f", "poterie-resume-toolbox", "poterie-resume-relay", "poterie-resume-proxy"],
        ["network", "rm", "poterie-resume-inner", "poterie-resume-outer"],
    ]


def test_without_folders_the_tool_container_mounts_nothing_and_works_in_its_home():
    docker = FakeDocker()
    box = Sandbox((), "tok", ("pypi.org",), Path("/tmp/squid.conf"), runner=docker,
                  connect=lambda url, token: ConnectedExecutor(url))

    box.start()

    tool = next(c for c in docker.find("run") if sandbox.IMAGE in c)
    assert option(tool, "-v") == []
    assert option(tool, "-w") == [sandbox.SCRATCH]


def test_open_web_starts_the_proxy_with_the_open_settings(tmp_path):
    docker = FakeDocker()
    config = tmp_path / "squid.conf"
    box, _ = make(docker, proxy_config=config, open_web=True)

    box.start()

    assert config.read_text() == sandbox.egress.open_config()
    tool = next(c for c in docker.find("run") if sandbox.IMAGE in c)
    assert any(word.startswith("HTTPS_PROXY=") for word in option(tool, "-e"))
    assert box.blocked() == ["blocked.example"]
