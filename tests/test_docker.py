"""実物の Docker を使う通しのテスト。既定では飛ばす。

    uv run poterie toolbox build
    uv run pytest -m docker
"""

import secrets
import shutil
from pathlib import Path

import pytest

from poterie.sandbox import Sandbox

pytestmark = pytest.mark.docker


@pytest.fixture
def folder():
    """Docker Desktop が共有できるよう、ホームの下に作る。"""
    path = Path.home() / f"poterie-test-{secrets.token_hex(4)}"
    path.mkdir()
    yield path
    shutil.rmtree(path)


@pytest.fixture
def executor(folder):
    box = Sandbox([folder], secrets.token_urlsafe(16))
    try:
        yield box.start()
    finally:
        box.stop()


def test_command_runs_in_the_mounted_folder(executor, folder):
    (folder / "from-host.txt").write_text("ホストから")

    result = executor.run(["sh", "-c", "pwd; cat from-host.txt"], cwd=str(folder), timeout=10)

    assert result.exit_code == 0
    assert result.stdout == f"{folder}\nホストから"


def test_file_written_in_container_can_be_edited_and_removed_on_host(executor, folder):
    target = folder / "from-container.txt"

    result = executor.run(["sh", "-c", 'cat > "$1"', "sh", str(target)], stdin="中から", timeout=10)

    assert result.exit_code == 0
    assert target.read_text() == "中から"
    target.write_text("ホストで編集")
    target.unlink()


def test_container_cannot_reach_the_internet(executor):
    probe = "import urllib.request; urllib.request.urlopen('https://example.com', timeout=5)"

    result = executor.run(["python", "-c", probe], timeout=20)

    assert result.exit_code != 0


def test_container_cannot_see_outside_the_mounted_folders(executor, folder):
    """同じパスにマウントするので親フォルダは道筋として現れるが、中身は渡したフォルダだけ。"""
    result = executor.run(["ls", "-A", str(Path.home())], timeout=10)

    assert result.stdout.split() == [folder.name]


def test_timeout_is_enforced(executor):
    result = executor.run(["sleep", "30"], timeout=1)

    assert result.timed_out
