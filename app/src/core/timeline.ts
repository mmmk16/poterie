/** チャットの中身を、画面に並べる順の列に直す。 */

import type { ChatDetail, Operation } from "./types";

const SUMMARY_LENGTH = 80;

export type TimelineItem =
  | { kind: "user" | "assistant"; text: string }
  | { kind: "operation"; summary: string; detail: string; ok: boolean };

/**
 * 発言と操作を、起きた順に並べる。
 *
 * コアはツールを 1 回実行するたびに、操作の記録と tool の発言を 1 つずつ残す。
 * なので n 番目の tool の発言の位置に、n 番目の操作を置けばよい。
 */
export function timeline(chat: ChatDetail): TimelineItem[] {
  const items: TimelineItem[] = [];
  let used = 0;
  for (const message of chat.messages) {
    if (message.role === "tool") {
      const operation = chat.operations[used++];
      if (operation !== undefined) {
        items.push({
          kind: "operation",
          summary: summarize(operation),
          detail: operation.result,
          ok: operation.ok,
        });
      }
    } else if (message.content) {
      items.push({ kind: message.role, text: message.content });
    }
  }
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
