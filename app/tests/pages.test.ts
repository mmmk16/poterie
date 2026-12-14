import { expect, test } from "vitest";
import { describe, merge, unread } from "../src/core/pages";

test("隣り合う範囲と重なる範囲は、つなげる", () => {
  expect(merge([[9, 20], [1, 8], [15, 30], [40, 41]])).toEqual([[1, 30], [40, 41]]);
  expect(merge([])).toEqual([]);
});

test("読んでいない範囲を返す", () => {
  expect(unread([[1, 134]], 161)).toEqual([[135, 161]]);
  expect(unread([[9, 20], [30, 30]], 40)).toEqual([[1, 8], [21, 29], [31, 40]]);
  expect(unread([[1, 5]], 5)).toEqual([]);
});

test("途中までなら、読んだ範囲と未読の範囲を書く", () => {
  expect(describe("a.pdf", 161, [[1, 8], [9, 134]])).toEqual({
    text: "a.pdf：全 161 ページのうち 1〜134 ページを読んだ。135〜161 ページは未読。",
    complete: false,
  });
});

test("飛び飛びの範囲は「・」でつなぎ、1 ページだけなら番号だけを書く", () => {
  expect(describe("a.pdf", 10, [[5, 5], [8, 9]]).text).toBe(
    "a.pdf：全 10 ページのうち 5・8〜9 ページを読んだ。1〜4・6〜7・10 ページは未読。",
  );
});

test("全部読んだら、そう書く", () => {
  expect(describe("a.pdf", 12, [[7, 12], [1, 6]])).toEqual({
    text: "a.pdf：全 12 ページを読んだ。",
    complete: true,
  });
});
