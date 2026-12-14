"""Web ページを取り、本文の文章だけを出す。ツール用コンテナの中で動く。

使い方: python -m poterie.webpage <URL>
通信は、環境変数で渡された出口の中継を通る。
"""

import re
import sys
import urllib.request
from collections.abc import Callable
from html.parser import HTMLParser

MAX_BYTES = 2_000_000
TIMEOUT_SECONDS = 20
USER_AGENT = "Mozilla/5.0 (compatible; poterie)"
# 中身を本文として扱わない要素。header は、記事の中のものだけ残す（題名が入っていることが多い）。
SKIPPED = {"script", "style", "noscript", "template", "svg", "iframe", "nav", "footer", "aside", "form", "button"}
CONTENT = {"article", "main"}
PARAGRAPHS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "blockquote", "pre", "article", "section"}
LINES = {"br", "li", "div", "tr", "dt", "dd"}
HTML_TYPES = ("text/html", "application/xhtml+xml", "")
TEXT_TYPES = ("text/", "application/json", "application/xml")
_CHARSET = re.compile(rb"""charset\s*=\s*["']?([A-Za-z0-9_-]+)""")


class _Reader(HTMLParser):
    """本文の文字だけを集める。段落と行の切れ目は、次の文字の前に入れる。"""

    def __init__(self):
        super().__init__()
        self.title = ""
        self._parts: list[str] = []
        self._break = 0  # 次の文字の前に入れる改行の数
        self._skipping = 0  # SKIPPED の入れ子の深さ
        self._in_content = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in SKIPPED or (tag == "header" and not self._in_content):
            self._skipping += 1
        if tag in CONTENT:
            self._in_content += 1
        self._mark(tag)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in CONTENT:
            self._in_content = max(self._in_content - 1, 0)
        if tag in SKIPPED or (tag == "header" and not self._in_content):
            self._skipping = max(self._skipping - 1, 0)
        self._mark(tag)

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        text = re.sub(r"\s+", " ", data)
        if self._skipping or not text.strip():
            return
        if self._parts and self._break:
            self._parts.append("\n" * self._break)
            text = text.lstrip()
        self._break = 0
        self._parts.append(text)

    def text(self) -> str:
        lines = [line.strip() for line in "".join(self._parts).split("\n")]
        return "\n".join(lines).strip()

    def _mark(self, tag: str) -> None:
        level = 2 if tag in PARAGRAPHS else 1 if tag in LINES else 0
        self._break = max(self._break, level)


def extract(html: str) -> tuple[str, str]:
    """HTML から、題名と本文の文章を取り出す。メニューや広告にあたる部分は除く。"""
    reader = _Reader()
    reader.feed(html)
    reader.close()
    return reader.title.strip(), reader.text()


def main(argv: list[str], open_url: Callable = urllib.request.urlopen) -> int:
    """ページを取って出す。取れなければ、理由を標準エラーに出して 1 を返す。"""
    url = argv[1] if len(argv) > 1 else ""
    if not re.match(r"https?://", url):
        print(f"http か https の URL を渡すこと：{url}", file=sys.stderr)
        return 1
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with open_url(request, timeout=TIMEOUT_SECONDS) as response:
            content_type = response.headers.get("Content-Type") or ""
            body = response.read(MAX_BYTES)
    except (OSError, ValueError) as error:
        print(f"ページを取れなかった：{error}", file=sys.stderr)
        return 1
    kind = content_type.split(";")[0].strip().lower()
    text = body.decode(_charset(content_type, body), errors="replace")
    if kind in HTML_TYPES:
        title, text = extract(text)
        print(f"# {title}\n\n{text}" if title else text)
    elif kind.startswith(TEXT_TYPES):
        sys.stdout.write(text)
    else:
        print(f"文章として読めない種類のページ：{kind}", file=sys.stderr)
        return 1
    return 0


def _charset(content_type: str, body: bytes) -> str:
    """文字コードの名前。サーバの申告、ページの中の申告の順に探し、なければ UTF-8。"""
    for source in (content_type.encode("ascii", errors="ignore"), body[:4096]):
        if found := _CHARSET.search(source):
            name = found.group(1).decode("ascii")
            try:
                "".encode(name)
                return name
            except LookupError:
                pass
    return "utf-8"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
