import pytest

from poterie import searxng
from poterie.sandbox import DockerError
from poterie.searxng import Searxng


class FakeDocker:
    def __init__(self, port="127.0.0.1:55002\n"):
        self.calls = []
        self._port = port

    def __call__(self, args, env=None, merge=False):
        self.calls.append(args)
        return self._port if args[0] == "port" else ""


def make(tmp_path, docker, ready=lambda url: True):
    return Searxng(tmp_path / "searxng.yml", runner=docker, is_ready=ready, wait_seconds=0)


def test_start_runs_the_container_published_on_localhost_only_and_returns_its_address(tmp_path):
    docker = FakeDocker()

    url = make(tmp_path, docker).start()

    run = next(call for call in docker.calls if call[0] == "run")
    assert url == "http://127.0.0.1:55002"
    assert run[run.index("-p") + 1] == "127.0.0.1::8080"
    assert run[run.index("--name") + 1] == searxng.NAME
    assert run[-1] == searxng.IMAGE
    assert docker.calls[0] == ["rm", "-f", searxng.NAME]  # 前回の残りを先に消す


def test_container_keeps_nothing_only_the_settings_are_mounted_read_only(tmp_path):
    docker = FakeDocker()

    make(tmp_path, docker).start()

    run = next(call for call in docker.calls if call[0] == "run")
    mounts = [run[i + 1] for i, word in enumerate(run) if word == "-v"]
    assert mounts == [f"{tmp_path / 'searxng.yml'}:/etc/searxng/settings.yml:ro"]


def test_settings_enable_json_and_get_a_fresh_key_each_time(tmp_path):
    box = make(tmp_path, FakeDocker())

    box.start()
    first = (tmp_path / "searxng.yml").read_text()
    box.start()
    second = (tmp_path / "searxng.yml").read_text()

    assert "    - json" in first and "limiter: false" in first and "secret_key:" in first
    assert first != second


def test_server_that_never_answers_is_removed_and_reported(tmp_path):
    docker = FakeDocker()

    with pytest.raises(DockerError, match="応答しなかった"):
        make(tmp_path, docker, ready=lambda url: False).start()

    assert docker.calls[-1] == ["rm", "-f", searxng.NAME]


def test_stop_removes_the_container_and_the_settings(tmp_path):
    docker = FakeDocker()
    box = make(tmp_path, docker)
    box.start()

    box.stop()

    assert docker.calls[-1] == ["rm", "-f", searxng.NAME]
    assert not (tmp_path / "searxng.yml").exists()
