import { expect, test } from "vitest";
import { menuTemplate, type MenuActions } from "../src/main/menu";

const actions: MenuActions = {
  openSettings() {},
  newChat() {},
  stopChat() {},
  deleteChat() {},
  toggleSidebar() {},
};

const build = (sidebarVisible = true, fullScreen = false) =>
  menuTemplate("poterie", actions, { sidebarVisible, fullScreen });
const items = (menu: ReturnType<typeof build>[number]) =>
  (menu.submenu as { label?: string; accelerator?: string; type?: string }[]) ?? [];

test("メニューは、アプリ・ファイル・編集・表示・ウインドウの順に並ぶ", () => {
  expect(build().map((menu) => menu.label)).toEqual([
    "poterie",
    "ファイル",
    "編集",
    "表示",
    "ウインドウ",
  ]);
});

test("「設定…」は「poterie について」の次の組にあり、近道は ⌘,", () => {
  const app = items(build()[0]);

  expect(app.slice(0, 3).map((item) => item.label ?? item.type)).toEqual([
    "poterie について",
    "separator",
    "設定…",
  ]);
  expect(app[2].accelerator).toBe("Command+,");
});

test("「新規チャット」は ⌘N", () => {
  const file = items(build()[1]);

  expect(file[0]).toMatchObject({ label: "新規チャット", accelerator: "Command+N" });
});

test("「中止」は ⌘.（取り消しの近道）", () => {
  const file = items(build()[1]);

  expect(file[1]).toMatchObject({ label: "中止", accelerator: "Command+." });
});

test("サイドバーの項目名は、今の状態を映す", () => {
  const label = (visible: boolean) => items(build(visible)[3])[0].label;

  expect(label(true)).toBe("サイドバーを隠す");
  expect(label(false)).toBe("サイドバーを表示");
});

test("フルスクリーンの項目名も、今の状態を映す", () => {
  const label = (fullScreen: boolean) => items(build(true, fullScreen)[3])[2].label;

  expect(label(false)).toBe("フルスクリーンにする");
  expect(label(true)).toBe("フルスクリーンを解除");
});

test("「チャットを削除…」はファイルメニューにあり、近道は付けない", () => {
  const remove = items(build()[1]).find((item) => item.label === "チャットを削除…");

  // ⌘⌫ は入力欄で「行頭まで消す」に使うので、近道にしない。
  expect(remove).toBeDefined();
  expect(remove?.accelerator).toBeUndefined();
});
