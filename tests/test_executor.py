import json

import httpx
import pytest

from poterie.executor import ExecResult, ExecutorUnavailable, HTTPExecutor, Unavailable

RESULT = {"stdout": "hi\n", "stderr": "", "exit_code": 0, "timed_out": False}


def make_executor(handler) -> HTTPExecutor:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HTTPExecutor("http://toolbox.test", "tok", client=client)


def test_run_posts_the_request_and_reads_the_result():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=RESULT)

    result = make_executor(handler).run(["echo", "hi"], stdin="in", cwd="/work", timeout=7)

    assert result == ExecResult(stdout="hi\n", stderr="", exit_code=0, timed_out=False)
    (request,) = seen
    assert request.url == "http://toolbox.test/exec"
    assert request.headers["Authorization"] == "Bearer tok"
    assert json.loads(request.content) == {
        "argv": ["echo", "hi"],
        "stdin": "in",
        "cwd": "/work",
        "timeout": 7,
    }


def test_http_wait_is_longer_than_the_exec_timeout():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=RESULT)

    make_executor(handler).run(["true"], timeout=7)

    assert seen[0].extensions["timeout"]["read"] > 7


def test_connection_failure_becomes_unavailable():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(ExecutorUnavailable):
        make_executor(handler).run(["true"], timeout=1)


def test_bad_gateway_from_relay_becomes_unavailable():
    executor = make_executor(lambda request: httpx.Response(502))

    with pytest.raises(ExecutorUnavailable):
        executor.run(["true"], timeout=1)


def test_wait_until_ready_returns_once_health_answers():
    answers = iter([httpx.Response(502), httpx.Response(200, json={"status": "ok"})])
    executor = make_executor(lambda request: next(answers))

    executor.wait_until_ready(seconds=5, interval=0)


def test_wait_until_ready_gives_up():
    executor = make_executor(lambda request: httpx.Response(502))

    with pytest.raises(ExecutorUnavailable):
        executor.wait_until_ready(seconds=0.05, interval=0.01)


def test_unavailable_executor_always_fails_with_its_reason():
    with pytest.raises(ExecutorUnavailable, match="フォルダが未設定"):
        Unavailable("フォルダが未設定").run(["true"], timeout=1)
