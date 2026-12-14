/** チャットの中身を、画面に並べる順の列に直す。 */

import { describe, type PageRange, type Reading } from "./pages";
import type { ChatDetail, Operation } from "./types";

const SUMMARY_LENGTH = 80;

export type TimelineItem =
  | { kind: "user" | "assistant"; text: string }
  | { kind: "operation"; summary: string; detail: string; ok: boolean }
  | { kind: "trim"; notes: string }
  | { kind: "reading"; files: Reading[] };

/**
 * 発言と操作を、起きた順に並べる。
 *
 * コアはツールを 1 回実行するたびに、操作の記録と tool の発言を 1 つずつ残す。
 * なので n 番目の tool の発言の位置に、n 番目の操作を置けばよい。
 *
 * PDF を読んだあとは、答えの直前に、どこまで読んだかを置く。モデルの申告ではなく、操作の記録から作る。
 */
export function timeline(chat: ChatDetail): TimelineItem[] {
  const items: TimelineItem[] = [];
  const read = new ReadPages();
  let used = 0;
  chat.messages.forEach((message, index) => {
    if (message.role === "tool") {
      const operation = chat.operations[used++];
      if (operation !== undefined) {
        read.add(operation);
        items.push({
          kind: "operation",
          summary: summarize(operation),
          detail: operation.result,
          ok: operation.ok,
        });
      }
    } else {
      // 途中の一言（このあと道具を使う発言）の前には置かない。
      const next = chat.messages[index + 1];
      const midway = next ? next.role === "tool" : chat.progress !== null;
      if (message.role === "user" || !midway) items.push(...read.report());
      if (message.content) items.push({ kind: message.role, text: message.content });
    }
    // ここまでの道具の結果は、モデルに渡していない。
    if (chat.trim && message.id === chat.trim.until) {
      items.push({ kind: "trim", notes: chat.trim.notes });
    }
  });
  items.push(...read.report());
  // 作業中は、できているところまでの答えを末尾に出す。
  if (chat.progress?.text) items.push({ kind: "assistant", text: chat.progress.text });
  return items;
}

/** 「shell：ls -la」のような一行。引数は、最初の文字列の 1 行目だけを出す。 */
function summarize(operation: Operation): string {
  const first = Object.values(operation.args).find((value) => typeof value === "string");
  if (first === undefined) return operation.tool;
  const [line, ...rest] = first.split("\n");
  if (line.length > SUMMARY_LENGTH) return `${operation.tool}：${line.slice(0, SUMMARY_LENGTH)}…`;
  return `${operation.tool}：${line}${rest.length > 0 ? " …" : ""}`;
}

/** PDF ごとに、チャットの始めから読んだページを覚える。 */
class ReadPages {
  private files = new Map<string, { total: number; ranges: PageRange[] }>();
  private fresh = new Set<string>();

  add(operation: Operation): void {
    const path = operation.args.path;
    if (!operation.pages || typeof path !== "string") return;
    const { total, first, last } = operation.pages;
    const known = this.files.get(path);
    // ページ数が変わったら、ファイルが差し替わっている。数え直す。
    const ranges = known?.total === total ? known.ranges : [];
    this.files.set(path, { total, ranges: [...ranges, [first, last]] });
    this.fresh.add(path);
  }

  /** 前に知らせたあとで読んだファイルの行。なければ空。 */
  report(): TimelineItem[] {
    if (this.fresh.size === 0) return [];
    const files = [...this.fresh].map((path) => {
      const { total, ranges } = this.files.get(path)!;
      return describe(path.split("/").at(-1) ?? path, total, ranges);
    });
    this.fresh.clear();
    return [{ kind: "reading", files }];
  }
}
