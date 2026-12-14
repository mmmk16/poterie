import pytest
from sample_pdf import make_pdf

from poterie import pdf


@pytest.fixture
def book(tmp_path):
    """5 ページの PDF。"""
    path = tmp_path / "book.pdf"
    path.write_bytes(make_pdf([f"Page {number} text" for number in range(1, 6)]))
    return str(path)


def test_short_pdf_is_read_whole_with_page_marks(book):
    text = pdf.read(book)

    assert text.startswith("全 5 ページ。\n\n--- 1 ページ ---\nPage 1 text\n\n--- 2 ページ ---\n")
    assert text.endswith("--- 5 ページ ---\nPage 5 text")


@pytest.mark.parametrize(
    ("pages", "first", "last"),
    [("2-3", 2, 3), ("4-", 4, 5), (" 2 - 3 ", 2, 3), ("4-99", 4, 5)],
)
def test_a_range_of_pages_is_read(book, pages, first, last):
    text = pdf.read(book, pages)

    assert text.startswith(f"全 5 ページのうち {first}〜{last} ページ。")
    assert f"Page {first} text" in text and f"Page {last} text" in text
    assert f"Page {first - 1} text" not in text and f"Page {last + 1} text" not in text


def test_a_single_page_is_read_and_tells_how_to_continue(book):
    text = pdf.read(book, "2")

    assert text.startswith("全 5 ページのうち 2 ページ。続きは、pages に「3-」を渡すこと。\n\n--- 2 ページ ---")
    assert "Page 3 text" not in text


def test_long_pdf_stops_at_a_page_break_and_tells_how_to_continue(book):
    text = pdf.read(book, limit=70)  # 1 ページ分は 30 文字ほど

    assert text.startswith("全 5 ページのうち 1〜2 ページ。続きは、pages に「3-」を渡すこと。")
    assert "Page 2 text" in text and "Page 3 text" not in text


def test_a_page_longer_than_the_limit_is_cut_and_says_so(tmp_path):
    path = tmp_path / "long.pdf"
    path.write_bytes(make_pdf(["A" * 80, "second"]))

    text = pdf.read(str(path), limit=40)

    assert "A" * 40 in text and "A" * 41 not in text
    assert "先頭の 40 文字" in text and "pages に「2-」" in text


def test_pdf_without_text_says_it_cannot_be_read(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(make_pdf(["", ""]))

    with pytest.raises(pdf.PdfError, match="文字が入っていない"):
        pdf.read(str(path))


@pytest.mark.parametrize("pages", ["0", "3-2", "abc", "9", "1,3"])
def test_wrong_page_range_is_refused_with_the_number_of_pages(book, pages):
    with pytest.raises(pdf.PdfError, match="全 5 ページ"):
        pdf.read(book, pages)


def test_broken_or_missing_file_is_reported(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_text("PDF ではない")

    for path in (broken, tmp_path / "nowhere.pdf"):
        with pytest.raises(pdf.PdfError, match="PDF を開けなかった"):
            pdf.read(str(path))


def test_main_prints_the_text_and_takes_pages_and_limit_as_arguments(book, capsys):
    assert pdf.main(["pdf", book, "2-", "70"]) == 0

    out = capsys.readouterr().out
    assert out.startswith("全 5 ページのうち 2〜3 ページ。") and "Page 4 text" not in out


def test_main_reports_failure_on_stderr(tmp_path, capsys):
    assert pdf.main(["pdf", str(tmp_path / "nowhere.pdf")]) == 1

    captured = capsys.readouterr()
    assert captured.out == "" and "PDF を開けなかった" in captured.err


def test_password_protected_pdf_says_so(tmp_path, monkeypatch):
    import pypdfium2

    def refuse(path):
        raise pypdfium2.PdfiumError("Failed to load document (PDFium: Incorrect password error).")

    monkeypatch.setattr(pypdfium2, "PdfDocument", refuse)

    with pytest.raises(pdf.PdfError, match="パスワード"):
        pdf.read(str(tmp_path / "locked.pdf"))


@pytest.mark.parametrize(
    ("text", "pages"),
    [
        ("全 5 ページ。", {"total": 5, "first": 1, "last": 5}),
        ("全 161 ページのうち 2 ページ。続きは、pages に「3-」を渡すこと。", {"total": 161, "first": 2, "last": 2}),
        ("/w/a.pdf を読んだ（PDF、全 161 ページのうち 9〜20 ページ。続きは…）", {"total": 161, "first": 9, "last": 20}),
        ("/w/a.pdf を読んだ。", None),
        ("", None),
    ],
)
def test_pages_are_read_back_from_the_header(text, pages):
    assert pdf.pages_of(text) == pages


def test_pages_are_read_back_from_what_read_wrote(book):
    assert pdf.pages_of(pdf.read(book, "2-3")) == {"total": 5, "first": 2, "last": 3}
    assert pdf.pages_of(pdf.read(book)) == {"total": 5, "first": 1, "last": 5}
