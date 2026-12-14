import httpx
import pytest

from poterie.search import SearchError, WebSearch


class FakeServer:
    """検索サーバを立てたことにする。"""

    def __init__(self, error=None):
        self.calls = []
        self._error = error

    def start(self):
        self.calls.append("start")
        if self._error:
            raise self._error
        return "http://127.0.0.1:55002"

    def stop(self):
        self.calls.append("stop")


def results(count):
    return {
        "results": [
            {"title": f"題名{i}", "url": f"https://example.com/{i}", "content": f"抜粋{i}", "engine": "x"}
            for i in range(count)
        ]
    }


def make(handler, server=None):
    server = server or FakeServer()
    return WebSearch(server, httpx.Client(transport=httpx.MockTransport(handler))), server


def test_search_asks_the_server_for_json_and_keeps_the_top_results():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=results(8))

    search, _ = make(handler)

    found = search.search("東京 天気")

    assert requests[0].url.host == "127.0.0.1" and requests[0].url.port == 55002
    assert requests[0].url.path == "/search"
    assert dict(requests[0].url.params) == {"q": "東京 天気", "format": "json"}
    assert [(item.title, item.url, item.content) for item in found] == [
        (f"題名{i}", f"https://example.com/{i}", f"抜粋{i}") for i in range(5)
    ]


def test_long_excerpts_are_cut_and_missing_ones_are_empty():
    body = {"results": [{"title": "長い", "url": "https://a.example", "content": "あ" * 1000}, {"url": "https://b.example"}]}
    search, _ = make(lambda request: httpx.Response(200, json=body))

    found = search.search("x")

    assert len(found[0].content) == 300
    assert (found[1].title, found[1].content) == ("", "")


def test_server_is_started_once_and_only_when_first_used():
    search, server = make(lambda request: httpx.Response(200, json=results(1)))
    assert server.calls == []

    search.search("a")
    search.search("b")

    assert server.calls == ["start"]


@pytest.mark.parametrize(
    "handler",
    [
        lambda request: httpx.Response(403),
        lambda request: httpx.Response(200, text="<html>"),
        lambda request: (_ for _ in ()).throw(httpx.ConnectError("refused")),
    ],
)
def test_failures_become_search_errors(handler):
    search, _ = make(handler)

    with pytest.raises(SearchError):
        search.search("x")


def test_server_that_cannot_start_is_reported_and_tried_again_next_time():
    search, server = make(lambda request: httpx.Response(200, json=results(1)), FakeServer(RuntimeError("Docker が動いていない")))

    for _ in range(2):
        with pytest.raises(SearchError, match="Docker が動いていない"):
            search.search("x")

    assert server.calls == ["start", "start"]


def test_stop_removes_the_server_and_refuses_later_searches():
    search, server = make(lambda request: httpx.Response(200, json=results(1)))
    search.search("a")

    search.stop()

    assert server.calls == ["start", "stop"]
    with pytest.raises(SearchError):
        search.search("b")
    assert server.calls == ["start", "stop"]


def test_stop_without_a_started_server_does_nothing():
    search, server = make(lambda request: httpx.Response(200, json=results(1)))

    search.stop()

    assert server.calls == []
