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
