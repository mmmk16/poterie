import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { MarkdownText } from "../src/renderer/src/MarkdownText";

/** Markdown を描いた結果の HTML を返す。 */
function html(text: string): string {
  return renderToStaticMarkup(createElement(MarkdownText, { text }));
}

describe("MarkdownText", () => {
  it("かっこで始まり、かっこで終わる強調を、日本語の文の中でも太字にする", () => {
    expect(html("これは**「大事な点」**です。")).toBe(
      "<p>これは<strong>「大事な点」</strong>です。</p>",
    );
  });

  it("句読点で終わる強調のあとに文字が続いても、太字にする", () => {
    expect(html("**注意：**必ず確かめる。")).toBe("<p><strong>注意：</strong>必ず確かめる。</p>");
  });

  it("ふつうの強調は、これまでどおり太字にする", () => {
    expect(html("ここは**大事**です。")).toBe("<p>ここは<strong>大事</strong>です。</p>");
  });
});
