import { expect, test } from "vitest";
import type { Chat, ChatState } from "../src/core/types";
import {
  finishedChats,
  notice,
  removedChatIds,
  restartWarning,
  shouldNotify,
  trayTitle,
  waitingCount,
  workingCount,
} from "../src/core/watcher";

const chat = (id: number, state: ChatState, updated_at = "t0"): Chat => ({
  id,
  title: `チャット${id}`,
  state,
  note: "",
  updated_at,
  secret: false,
  project_id: "default",
});
const secret = (id: number, state: ChatState): Chat => ({ ...chat(id, state), secret: true });

test("作業中から別の状態に変わったチャットを返す", () => {
  const before = [chat(1, "working"), chat(2, "working"), chat(3, "done")];
  const after = [chat(1, "done", "t1"), chat(2, "working"), chat(3, "done")];

  expect(finishedChats(before, after).map((c) => c.id)).toEqual([1]);
});

test("同じ秒のうちに終わっても拾う", () => {
  expect(finishedChats([chat(1, "working", "t0")], [chat(1, "done", "t0")])).toHaveLength(1);
});

test("失敗と中断も、人間の番なので返す", () => {
  const before = [chat(1, "working"), chat(2, "working")];
  const after = [chat(1, "failed", "t1"), chat(2, "interrupted", "t1")];

  expect(finishedChats(before, after).map((c) => c.id)).toEqual([1, 2]);
});

test("最初の 1 回は、比べる相手がないので何も返さない", () => {
  expect(finishedChats(null, [chat(1, "done")])).toEqual([]);
});

test("見ていない間に始まって終わったチャットも返す", () => {
  const brandNew = finishedChats([chat(1, "done")], [chat(1, "done"), chat(2, "done", "t1")]);
  const repliedAgain = finishedChats([chat(1, "done", "t0")], [chat(1, "done", "t1")]);

  expect(brandNew.map((c) => c.id)).toEqual([2]);
  expect(repliedAgain.map((c) => c.id)).toEqual([1]);
});

test("前面でそのチャットを開いているときだけ、通知しない", () => {
  expect(shouldNotify(chat(1, "done"), { focused: true, openChatId: 1 })).toBe(false);
  expect(shouldNotify(chat(1, "done"), { focused: true, openChatId: 2 })).toBe(true);
  expect(shouldNotify(chat(1, "done"), { focused: false, openChatId: 1 })).toBe(true);
});

test("自分で中止したチャットは、通知しない", () => {
  const view = { focused: false, openChatId: null, stoppedChatIds: new Set([1]) };

  expect(shouldNotify(chat(1, "interrupted"), view)).toBe(false);
  expect(shouldNotify(chat(2, "interrupted"), view)).toBe(true);
});

test("質問待ちになったチャットは、知らせる対象になる", () => {
  const finished = finishedChats([chat(1, "working")], [chat(1, "waiting")]);

  expect(finished.map((c) => c.id)).toEqual([1]);
});

test("質問待ちの数を数える", () => {
  expect(waitingCount([chat(1, "waiting"), chat(2, "working"), chat(3, "waiting")])).toBe(2);
});

test("メニューバーの文字は、作業中の数と、質問待ちがあればその数", () => {
  expect(trayTitle([], true)).toBe("");
  expect(trayTitle([chat(1, "working"), chat(2, "working")], true)).toBe("2");
  expect(trayTitle([chat(1, "working"), chat(2, "waiting")], true)).toBe("1 ?1");
  expect(trayTitle([chat(2, "waiting")], true)).toBe("?1");
});

test("絵がないときは、名前を文字で出す", () => {
  expect(trayTitle([], false)).toBe("poterie");
  expect(trayTitle([chat(1, "working")], false)).toBe("poterie 1");
});

test("作業中の数を数える", () => {
  expect(workingCount([chat(1, "working"), chat(2, "done"), chat(3, "working")])).toBe(2);
});

test("前の一覧にあって今はないチャットを、消えたものとして返す", () => {
  const before = [chat(1, "done"), chat(2, "done"), chat(3, "done")];

  expect(removedChatIds(before, [chat(2, "done"), chat(4, "done")])).toEqual([1, 3]);
  expect(removedChatIds(null, [chat(2, "done")])).toEqual([]);
});

test("通知は、題名と、状態に続けて一行を載せる", () => {
  const done = { ...chat(1, "done"), title: "調べもの", note: "見つかりました" };

  expect(notice(done, "完了")).toEqual({ title: "調べもの", body: "完了：見つかりました" });
  expect(notice({ ...done, note: "" }, "完了")).toEqual({ title: "調べもの", body: "完了" });
});

test("シークレットの通知には、題名も中身も載せない", () => {
  const done = { ...secret(1, "done"), title: "内緒の依頼", note: "内緒の答え" };

  expect(notice(done, "完了")).toEqual({ title: "シークレットチャット", body: "完了" });
});

test("再起動で失うものがなければ、確かめない", () => {
  expect(restartWarning([chat(1, "done"), chat(2, "waiting")])).toBeNull();
});

test("再起動の確かめは、中断される作業と、消えるシークレットを伝える", () => {
  const working = restartWarning([chat(1, "working"), chat(2, "done")]);
  const secrets = restartWarning([secret(1, "done"), secret(2, "done")]);
  const both = restartWarning([chat(1, "working"), secret(2, "working")]);

  expect(working?.message).toBe("作業中のチャットが 1 件あります");
  expect(working?.detail).not.toContain("シークレット");
  expect(secrets?.message).toBe("シークレットチャットが 2 件あります");
  expect(secrets?.detail).toContain("消えます");
  expect(both?.message).toBe("作業中のチャットが 2 件、シークレットチャットが 1 件あります");
  expect(both?.detail).toContain("中断");
  expect(both?.detail).toContain("消えます");
});
