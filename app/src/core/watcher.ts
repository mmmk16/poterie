/** チャットの一覧の変化から、人間に知らせるべきものを決める。 */

import type { Chat } from "./types";

/** いま人間が見ているもの。 */
export interface View {
  focused: boolean;
  openChatId: number | null;
  /** 人間が自分で中止したチャット。結果を知っているので、知らせない。 */
  stoppedChatIds?: ReadonlySet<number>;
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

/** 前回の一覧にあって今はないチャットの番号。アプリからでも CLI からでも、削除されたもの。 */
export function removedChatIds(previous: Chat[] | null, current: Chat[]): number[] {
  const now = new Set(current.map((chat) => chat.id));
  return (previous ?? []).filter((chat) => !now.has(chat.id)).map((chat) => chat.id);
}

/** 前面でそのチャットを開いているか、自分で中止したのなら、知らせない。 */
export function shouldNotify(chat: Chat, view: View): boolean {
  if (view.stoppedChatIds?.has(chat.id)) return false;
  return !(view.focused && view.openChatId === chat.id);
}

export function workingCount(chats: Chat[]): number {
  return chats.filter((chat) => chat.state === "working").length;
}

/** 人間の答えを待っているチャットの数。 */
export function waitingCount(chats: Chat[]): number {
  return chats.filter((chat) => chat.state === "waiting").length;
}

/** メニューバーに出す文字。作業中の数と、質問待ちがあれば「?」に続けてその数。絵がなければ、名前も出す。 */
export function trayTitle(chats: Chat[], hasImage: boolean): string {
  const working = workingCount(chats);
  const waiting = waitingCount(chats);
  return [hasImage ? "" : "poterie", working > 0 ? `${working}` : "", waiting > 0 ? `?${waiting}` : ""]
    .filter(Boolean)
    .join(" ");
}
