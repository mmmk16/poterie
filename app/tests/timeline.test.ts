import { expect, test } from "vitest";
import { timeline } from "../src/core/timeline";
import type { ChatDetail } from "../src/core/types";

const detail = (
  partial: Pick<ChatDetail, "messages" | "operations"> & Partial<ChatDetail>,
): ChatDetail => ({
  id: 1,
  title: "",
  state: "done",
  note: "",
  updated_at: "",
  secret: false,
  project_id: "default",
  progress: null,
  context: null,
  trim: null,
  ...partial,
});

test("発言と操作を、起きた順に並べる", () => {
  const items = timeline(
    detail({
      messages: [
        { role: "user", content: "一覧を見て" },
        { role: "assistant", content: "" },
        { role: "tool", content: "a.txt" },
        { role: "assistant", content: "a.txt があります。" },
      ],
      operations: [{ tool: "shell", args: { command: "ls -la" }, result: "a.txt", ok: true }],
    }),
  );

  expect(items).toEqual([
    { kind: "user", text: "一覧を見て" },
    { kind: "operation", summary: "shell：ls -la", detail: "a.txt", ok: true },
    { kind: "assistant", text: "a.txt があります。" },
  ]);
});

test("ツールを呼ぶ前の一言は、発言として残す", () => {
  const items = timeline(
    detail({
      messages: [
        { role: "assistant", content: "調べます。" },
        { role: "tool", content: "" },
      ],
      operations: [{ tool: "read_file", args: { path: "/a/b.txt" }, result: "中身", ok: false }],
    }),
  );

  expect(items.map((item) => item.kind)).toEqual(["assistant", "operation"]);
  expect(items[1]).toMatchObject({ summary: "read_file：/a/b.txt", ok: false });
});

test("操作の一行は、最初の引数の 1 行目だけを短く出す", () => {
  const long = "x".repeat(200);
  const items = timeline(
    detail({
      messages: [
        { role: "tool", content: "" },
        { role: "tool", content: "" },
        { role: "tool", content: "" },
      ],
      operations: [
        { tool: "shell", args: { command: "echo 1\necho 2" }, result: "", ok: true },
        { tool: "shell", args: { command: long }, result: "", ok: true },
        { tool: "memory_update", args: {}, result: "", ok: true },
      ],
    }),
  );

  expect(items.map((item) => (item.kind === "operation" ? item.summary : ""))).toEqual([
    "shell：echo 1 …",
    `shell：${"x".repeat(80)}…`,
    "memory_update",
  ]);
});

test("作業中は、できているところまでの答えを末尾に並べる", () => {
  const items = timeline(
    detail({
      messages: [{ role: "user", content: "説明して" }],
      operations: [],
      progress: { text: "まず、", activity: "" },
    }),
  );

  expect(items).toEqual([
    { kind: "user", text: "説明して" },
    { kind: "assistant", text: "まず、" },
  ]);
});

test("途中の答えがまだなければ、何も足さない", () => {
  const items = timeline(
    detail({ messages: [], operations: [], progress: { text: "", activity: "shell：ls を実行中" } }),
  );

  expect(items).toEqual([]);
});

test("省いた位置に、その知らせを置く。引き継ぎがあれば添える", () => {
  const items = timeline(
    detail({
      messages: [
        { id: 1, role: "user", content: "要約して" },
        { id: 2, role: "assistant", content: "" },
        { id: 3, role: "tool", content: "1 ページ" },
        { id: 4, role: "assistant", content: "" },
        { id: 5, role: "tool", content: "2 ページ" },
        { id: 6, role: "assistant", content: "要約です。" },
      ],
      operations: [
        { tool: "read_file", args: { path: "a.pdf" }, result: "読んだ", ok: true },
        { tool: "read_file", args: { path: "a.pdf" }, result: "読んだ", ok: true },
      ],
      trim: { until: 3, notes: "# 依頼\n要約" },
    }),
  );

  expect(items.map((item) => item.kind)).toEqual(["user", "operation", "trim", "operation", "assistant"]);
  expect(items[2]).toEqual({ kind: "trim", notes: "# 依頼\n要約" });
});

test("省いていなければ、知らせは出さない", () => {
  const items = timeline(
    detail({ messages: [{ id: 1, role: "user", content: "やあ" }], operations: [], trim: null }),
  );

  expect(items).toEqual([{ kind: "user", text: "やあ" }]);
});

const pdfRead = (path: string, total: number, first: number, last: number) => ({
  tool: "read_file",
  args: { path },
  result: "読んだ",
  ok: true,
  pages: { total, first, last },
});

test("PDF を読んだあとの答えの直前に、読んだ範囲を出す", () => {
  const items = timeline(
    detail({
      messages: [
        { role: "user", content: "要約して" },
        { role: "assistant", content: "読んでみます。" },
        { role: "tool", content: "…" },
        { role: "assistant", content: "続きを読みます。" },
        { role: "tool", content: "…" },
        { role: "assistant", content: "要約です。" },
      ],
      operations: [pdfRead("/w/本.pdf", 161, 1, 8), pdfRead("/w/本.pdf", 161, 9, 134)],
    }),
  );

  expect(items.map((item) => item.kind)).toEqual([
    "user", "assistant", "operation", "assistant", "operation", "reading", "assistant",
  ]);
  expect(items[5]).toEqual({
    kind: "reading",
    files: [{ text: "本.pdf：全 161 ページのうち 1〜134 ページを読んだ。135〜161 ページは未読。", complete: false }],
  });
});

test("次の答えには、新しく読んだファイルだけを、始めからの累計で出す", () => {
  const items = timeline(
    detail({
      messages: [
        { role: "user", content: "要約して" },
        { role: "assistant", content: "" },
        { role: "tool", content: "…" },
        { role: "assistant", content: "" },
        { role: "tool", content: "…" },
        { role: "assistant", content: "要約です。" },
        { role: "user", content: "a の続きも" },
        { role: "assistant", content: "" },
        { role: "tool", content: "…" },
        { role: "assistant", content: "読み切りました。" },
        { role: "user", content: "ありがとう" },
        { role: "assistant", content: "どういたしまして。" },
      ],
      operations: [pdfRead("a.pdf", 10, 1, 6), pdfRead("b.pdf", 3, 1, 3), pdfRead("a.pdf", 10, 7, 10)],
    }),
  );

  const readings = items.filter((item) => item.kind === "reading");
  expect(readings).toEqual([
    {
      kind: "reading",
      files: [
        { text: "a.pdf：全 10 ページのうち 1〜6 ページを読んだ。7〜10 ページは未読。", complete: false },
        { text: "b.pdf：全 3 ページを読んだ。", complete: true },
      ],
    },
    { kind: "reading", files: [{ text: "a.pdf：全 10 ページを読んだ。", complete: true }] },
  ]);
  expect(items.at(-2)).toEqual({ kind: "user", text: "ありがとう" });
});

test("作業中は、読んだ範囲を末尾に出す。途中の一言の前には出さない", () => {
  const items = timeline(
    detail({
      messages: [
        { role: "user", content: "要約して" },
        { role: "assistant", content: "読んでみます。" },
        { role: "tool", content: "…" },
        { role: "assistant", content: "続きを読みます。" },
      ],
      operations: [pdfRead("a.pdf", 10, 1, 6)],
      progress: { text: "", activity: "read_file" },
    }),
  );

  expect(items.map((item) => item.kind)).toEqual(["user", "assistant", "operation", "assistant", "reading"]);
});

test("答えを書いている途中なら、その直前に出す", () => {
  const items = timeline(
    detail({
      messages: [
        { role: "user", content: "要約して" },
        { role: "assistant", content: "" },
        { role: "tool", content: "…" },
      ],
      operations: [pdfRead("a.pdf", 10, 1, 6)],
      progress: { text: "要約は", activity: "" },
    }),
  );

  expect(items.map((item) => item.kind)).toEqual(["user", "operation", "reading", "assistant"]);
});

test("答えが出ないまま次の依頼が来たら、その前に出す", () => {
  const items = timeline(
    detail({
      messages: [
        { role: "user", content: "要約して" },
        { role: "assistant", content: "" },
        { role: "tool", content: "…" },
        { role: "user", content: "続けて" },
      ],
      operations: [pdfRead("a.pdf", 10, 1, 6)],
    }),
  );

  expect(items.map((item) => item.kind)).toEqual(["user", "operation", "reading", "user"]);
});

test("ページ数が変わったら、新しいページ数で数え直す", () => {
  const items = timeline(
    detail({
      messages: [
        { role: "tool", content: "…" },
        { role: "tool", content: "…" },
        { role: "assistant", content: "読みました。" },
      ],
      operations: [pdfRead("a.pdf", 10, 1, 6), pdfRead("a.pdf", 4, 3, 4)],
    }),
  );

  expect(items[2]).toEqual({
    kind: "reading",
    files: [{ text: "a.pdf：全 4 ページのうち 3〜4 ページを読んだ。1〜2 ページは未読。", complete: false }],
  });
});
