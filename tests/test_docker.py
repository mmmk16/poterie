"""実物の Docker を使う通しのテスト。既定では飛ばす。

    uv run poterie toolbox build
    uv run pytest -m docker
"""

import secrets
import shutil
import time
from pathlib import Path

import pytest
from sample_pdf import make_pdf

from poterie.memory import Memory
from poterie.sandbox import Sandbox
from poterie.search import WebSearch
from poterie.searxng import Searxng
from poterie.tools import Tools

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


@pytest.fixture
def box_with_proxy(folder):
    box = Sandbox(
        [folder], secrets.token_urlsafe(16), ["example.com"], folder / "squid.conf"
    )
    try:
        yield box, box.start()
    finally:
        box.stop()


FETCH = "import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=10)"


def test_allowed_host_is_reachable_and_others_are_blocked_and_listed(box_with_proxy):
    box, executor = box_with_proxy

    allowed = executor.run(["python", "-c", FETCH, "https://example.com"], timeout=20)
    denied = executor.run(["python", "-c", FETCH, "https://www.python.org"], timeout=20)

    assert allowed.exit_code == 0, allowed.stderr
    assert denied.exit_code != 0
    deadline = time.monotonic() + 10  # 記録が docker logs に出るまで、少し遅れることがある
    while box.blocked() != ["www.python.org"] and time.monotonic() < deadline:
        time.sleep(0.5)
    assert box.blocked() == ["www.python.org"]


def test_direct_connection_is_still_impossible_with_a_proxy(box_with_proxy):
    _, executor = box_with_proxy
    direct = (
        "import urllib.request; "
        "urllib.request.build_opener(urllib.request.ProxyHandler({}))"
        ".open('https://example.com', timeout=5)"
    )

    result = executor.run(["python", "-c", direct], timeout=20)

    assert result.exit_code != 0


@pytest.fixture
def open_box(folder):
    box = Sandbox([folder], secrets.token_urlsafe(16), (), folder / "squid.conf", open_web=True)
    try:
        yield box.start()
    finally:
        box.stop()


# 繋がれば「ok」、中継に断られれば HTTP の番号を出す。
STATUS = """
import sys, urllib.request, urllib.error
try:
    urllib.request.urlopen(sys.argv[1], timeout=10)
    print("ok")
except urllib.error.HTTPError as error:
    print(error.code)
"""


def test_open_web_reaches_any_host_but_not_the_host_machine(open_box):
    outside = open_box.run(["python", "-c", STATUS, "https://www.python.org"], timeout=20)
    # 80 番で試す。ほかの番号は、宛先を見る前に断られるので、確かめにならない。
    inside = open_box.run(["python", "-c", STATUS, "http://host.docker.internal/"], timeout=20)

    assert outside.stdout.strip() == "ok", outside.stderr
    assert inside.stdout.strip() == "403", inside.stdout + inside.stderr


def test_web_fetch_reads_a_page_as_text_through_the_proxy(open_box, folder):
    tools = Tools(Memory(folder / "memory.md", 100), open_box, cwd=str(folder), web=True)

    result = tools.call("web_fetch", {"url": "https://www.python.org"})

    assert result.ok, result.output
    assert result.output.startswith("# Welcome to Python.org") and "<div" not in result.output


def test_read_file_reads_a_pdf_as_text(executor, folder):
    (folder / "book.pdf").write_bytes(make_pdf(["First page", "Second page"]))
    tools = Tools(Memory(folder / "memory.md", 100), executor, cwd=str(folder))

    result = tools.call("read_file", {"path": "book.pdf", "pages": "2"})

    assert result.ok, result.output
    assert result.output.startswith("全 2 ページのうち 2 ページ。") and "Second page" in result.output


def test_search_server_starts_and_answers(folder):
    search = WebSearch(Searxng(folder / "searxng.yml"))
    try:
        found = search.search("python asyncio")
    finally:
        search.stop()

    assert found and found[0].url.startswith("http")
