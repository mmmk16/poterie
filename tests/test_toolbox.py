import os
import time

import pytest
from fastapi.testclient import TestClient

from poterie.toolbox import create_app

TOKEN = "toolbox-token"


@pytest.fixture
def client():
    return TestClient(create_app(TOKEN), headers={"Authorization": f"Bearer {TOKEN}"})


def run(client, argv, **options):
    response = client.post("/exec", json={"argv": argv} | options)
    assert response.status_code == 200
    return response.json()


def test_success_returns_stdout_and_zero(client):
    result = run(client, ["sh", "-c", "echo hi; echo oops >&2"])

    assert result == {"stdout": "hi\n", "stderr": "oops\n", "exit_code": 0, "timed_out": False}


def test_exit_code_is_reported(client):
    assert run(client, ["sh", "-c", "exit 3"])["exit_code"] == 3


def test_stdin_is_passed(client):
    assert run(client, ["cat"], stdin="中身")["stdout"] == "中身"


def test_cwd_is_used(client, tmp_path):
    result = run(client, ["pwd", "-P"], cwd=str(tmp_path))

    assert result["stdout"].strip() == str(tmp_path.resolve())


def test_arguments_are_not_interpreted_by_a_shell(client):
    assert run(client, ["echo", "$HOME; rm -rf x"])["stdout"] == "$HOME; rm -rf x\n"


def test_timeout_stops_the_whole_process_group(client, tmp_path):
    pid_file = tmp_path / "pid"
    started = time.monotonic()

    result = run(client, ["sh", "-c", f"sleep 30 & echo $! > {pid_file}; wait"], timeout=0.5)

    assert result["timed_out"] is True
    assert time.monotonic() - started < 5
    grandchild = int(pid_file.read_text())
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(grandchild, 0)


def test_missing_command_is_a_failed_result_not_an_error(client):
    result = run(client, ["no-such-command-poterie"])

    assert result["exit_code"] == 127
    assert "no-such-command-poterie" in result["stderr"]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_wrong_token_is_rejected():
    client = TestClient(create_app(TOKEN), headers={"Authorization": "Bearer wrong"})

    assert client.post("/exec", json={"argv": ["true"]}).status_code == 401
    assert client.get("/health").status_code == 401


def test_endless_output_is_capped(client):
    started = time.monotonic()

    result = run(client, ["yes"], timeout=0.5)

    assert result["timed_out"] is True
    assert time.monotonic() - started < 5
    assert len(result["stdout"]) < 1_100_000
    assert "省いた" in result["stdout"]


def test_process_that_escaped_the_group_cannot_hang_the_server(client):
    escape = "python3 -c 'import os, time; os.setsid(); time.sleep(8)' & sleep 30"
    started = time.monotonic()

    result = run(client, ["sh", "-c", escape], timeout=0.5)

    assert result["timed_out"] is True
    assert time.monotonic() - started < 4


def test_background_job_does_not_delay_the_result(client):
    started = time.monotonic()

    result = run(client, ["sh", "-c", "sleep 5 & echo started"])

    assert time.monotonic() - started < 3
    assert (result["stdout"], result["exit_code"], result["timed_out"]) == ("started\n", 0, False)


def test_large_stdin_to_a_command_that_ignores_it_does_not_hang(client):
    result = run(client, ["true"], stdin="x" * 5_000_000)

    assert result["exit_code"] == 0


def test_unusable_argument_is_a_failed_result(client):
    result = run(client, ["echo", "a\x00b"])

    assert result["exit_code"] == 127
