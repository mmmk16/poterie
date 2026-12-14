import io

import pytest

from poterie import webpage

PAGE = """<!doctype html><html><head><title>記事の題名</title>
<style>p { color: red }</style><script>var secret = "見えない";</script></head>
<body><nav><a href="/">トップ</a><a href="/news">ニュース</a></nav>
<header>サイトの名前</header>
<article><h1>見出し</h1><p>一つ目の<b>段落</b>です。</p>
<p>二つ目の段落です。<br>改行のあと。</p><ul><li>項目 A</li><li>項目 B</li></ul></article>
<aside>広告</aside><footer>フッター</footer></body></html>"""


def test_extract_returns_the_title_and_the_body_text_without_the_chrome():
    title, text = webpage.extract(PAGE)

    assert title == "記事の題名"
    assert text == "見出し\n\n一つ目の段落です。\n\n二つ目の段落です。\n改行のあと。\n\n項目 A\n項目 B"


def test_extract_keeps_everything_when_the_page_has_no_semantic_parts():
    title, text = webpage.extract("<div>ただの<span>文</span></div><div>次の行</div>")

    assert title == ""
    assert text == "ただの文\n次の行"


class FakeResponse(io.BytesIO):
    def __init__(self, body, content_type):
        super().__init__(body)
        self.headers = {"Content-Type": content_type}


def run(capsys, body, content_type, url="https://example.com/a"):
    opened = []

    def open_url(request, timeout):
        opened.append(request.full_url)
        return FakeResponse(body, content_type)

    code = webpage.main(["webpage", url], open_url=open_url)
    out = capsys.readouterr()
    return code, out.out, out.err, opened


def test_main_prints_the_title_and_the_text(capsys):
    code, out, _, opened = run(capsys, PAGE.encode(), "text/html; charset=utf-8")

    assert code == 0
    assert opened == ["https://example.com/a"]
    assert out.startswith("# 記事の題名\n\n見出し\n\n一つ目の段落です。")


def test_main_decodes_the_charset_the_server_names(capsys):
    body = "<title>題</title><p>シフトJISの文</p>".encode("shift_jis")

    code, out, _, _ = run(capsys, body, "text/html; charset=Shift_JIS")

    assert code == 0 and "シフトJISの文" in out


def test_plain_text_is_printed_as_it_is(capsys):
    code, out, _, _ = run(capsys, "a < b\n".encode(), "text/plain")

    assert code == 0 and out == "a < b\n"


def test_other_kinds_of_content_are_refused(capsys):
    code, _, err, _ = run(capsys, b"%PDF", "application/pdf")

    assert code == 1 and "application/pdf" in err


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/a", "example.com"])
def test_only_http_urls_are_fetched(capsys, url):
    code, _, err, opened = run(capsys, b"", "text/html", url=url)

    assert code == 1 and opened == [] and "http" in err


def test_failure_to_fetch_is_reported(capsys):
    def refuse(request, timeout):
        raise OSError("Tunnel connection failed: 403 Forbidden")

    code = webpage.main(["webpage", "https://blocked.example/"], open_url=refuse)

    assert code == 1
    assert "403" in capsys.readouterr().err
