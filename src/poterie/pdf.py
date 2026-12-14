"""PDF から文章を取り出す。ツール用コンテナの中で動く。

is_pdf と pages_of だけは、ホストのコアも使う（pypdfium2 は要らない）。

使い方: python -m poterie.pdf <パス> [ページ] [文字数の上限]
ページは「5」「11-20」「11-」。省くか空文字なら、先頭から。
"""

import re
import sys

DEFAULT_LIMIT = 24000
_PAGES = re.compile(r"(\d+)\s*(-\s*(\d*))?")
_HEADER = re.compile(r"全 (\d+) ページ(?:のうち (\d+)(?:〜(\d+))? ページ)?。")


class PdfError(Exception):
    """PDF を読めなかった。文面は、モデルと人間に見せる理由。"""


def read(path: str, pages: str = "", limit: int = DEFAULT_LIMIT) -> str:
    """文章をページごとに並べて返す。先頭の行に、読んだ範囲と、続きの読み方を書く。

    limit 文字を超える手前の、ページの切れ目で止める。
    """
    document = _open(path)
    try:
        total = len(document)
        wanted = _parse_pages(pages, total)
        blocks, last, used = [], wanted[0], 0
        for number in wanted:
            text = _text(document, number)
            if len(text) > limit:
                text = f"{text[:limit]}\n（このページは長いので、先頭の {limit} 文字まで）"
            block = f"--- {number} ページ ---\n{text}"
            if blocks and used + len(block) > limit:
                break
            blocks.append(block)
            last, used = number, used + len(block) + 2
    finally:
        document.close()
    span = _span(wanted[0], last)
    if not any(block.partition("\n")[2] for block in blocks):
        raise PdfError(
            f"全 {total} ページのうち {span}には、文字が入っていない。画像だけの PDF（スキャン）は読めない。"
        )
    return f"{_header(total, wanted[0], last)}\n\n" + "\n\n".join(blocks)


def is_pdf(path: str) -> bool:
    """PDF かどうかは、拡張子だけで決める。"""
    return path.lower().endswith(".pdf")


def pages_of(text: str) -> dict | None:
    """read が先頭の行に書いた範囲を、読み戻す。文の途中にあってもよい。なければ None。"""
    found = _HEADER.search(text)
    if not found:
        return None
    total = int(found[1])
    first = int(found[2]) if found[2] else 1
    last = int(found[3]) if found[3] else first if found[2] else total
    return {"total": total, "first": first, "last": last}


def main(argv: list[str]) -> int:
    """文章を出す。読めなければ、理由を標準エラーに出して 1 を返す。"""
    path = argv[1] if len(argv) > 1 else ""
    pages = argv[2] if len(argv) > 2 else ""
    limit = int(argv[3]) if len(argv) > 3 else DEFAULT_LIMIT
    try:
        print(read(path, pages, limit))
    except PdfError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def _open(path: str):
    import pypdfium2  # ツール用コンテナにだけ入っている

    try:
        return pypdfium2.PdfDocument(path)
    except (pypdfium2.PdfiumError, OSError) as error:
        locked = "パスワード付きの PDF は読めない。" if "password" in str(error).lower() else ""
        raise PdfError(f"PDF を開けなかった：{locked}{error}") from None


def _text(document, number: int) -> str:
    """1 ページ分の文章。number は 1 から数える。"""
    page = document[number - 1]
    text = page.get_textpage().get_text_range()
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _parse_pages(spec: str, total: int) -> range:
    """読むページの並び（1 から数える）。終わりは、最後のページまでに収める。"""
    if not spec.strip():
        return range(1, total + 1)
    found = _PAGES.fullmatch(spec.strip())
    if not found:
        raise PdfError(f"pages の書き方が誤っている：{spec}（全 {total} ページ。例：5、11-20、11-）")
    first = int(found[1])
    last = first if not found[2] else int(found[3]) if found[3] else total
    if not 1 <= first <= min(last, total):
        raise PdfError(f"そのページはない：{spec}（全 {total} ページ）")
    return range(first, min(last, total) + 1)


def _span(first: int, last: int) -> str:
    return f"{first} ページ" if first == last else f"{first}〜{last} ページ"


def _header(total: int, first: int, last: int) -> str:
    if (first, last) == (1, total):
        return f"全 {total} ページ。"
    more = f"続きは、pages に「{last + 1}-」を渡すこと。" if last < total else ""
    return f"全 {total} ページのうち {_span(first, last)}。{more}"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
