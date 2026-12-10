/** チャットの一覧の変化から、人間に知らせるべきものを決める。 */

import type { Chat } from "./types";

/** いま人間が見ているもの。 */
export interface View {
  focused: boolean;
  openChatId: number | null;
}

/**
 * 前回の一覧と比べて、作業が終わったチャットを返す。
 *
 * 見ていない間に始まって終わったものも拾うので、状態だけでなく更新時刻も比べる。
 * previous が null（起動直後）なら、比べる相手がないので何も返さない。
 */
export function finishedChats(previous: Chat[] | null, current: Chat[]): Chat[] {
  if (previous === null) return [];
  const before = new Map(previous.map((chat) => [chat.id, chat]));
  return current.filter((chat) => {
    const old = before.get(chat.id);
    if (chat.state === "working") return false;
    return old === undefined || old.state === "working" || old.updated_at !== chat.updated_at;
  });
}

/** 前面でそのチャットを開いていれば、もう見えているので知らせない。 */
export function shouldNotify(chat: Chat, view: View): boolean {
  return !(view.focused && view.openChatId === chat.id);
}

export function workingCount(chats: Chat[]): number {
  return chats.filter((chat) => chat.state === "working").length;
}
