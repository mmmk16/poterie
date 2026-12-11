import { expect, test } from "vitest";
import { menuTemplate, type MenuActions } from "../src/main/menu";

const actions: MenuActions = {
  openSettings() {},
  newChat() {},
  newProject() {},
  stopChat() {},
  deleteChat() {},
  deleteProject() {},
  toggleSidebar() {},
};

const build = (sidebarVisible = true, fullScreen = false, canDeleteProject = true) =>
  menuTemplate("poterie", actions, { sidebarVisible, fullScreen, canDeleteProject });
const items = (menu: ReturnType<typeof build>[number]) =>
  (menu.submenu as { label?: string; accelerator?: string; type?: string; enabled?: boolean }[]) ?? [];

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
  const stop = items(build()[1]).find((item) => item.label === "中止");

  expect(stop?.accelerator).toBe("Command+.");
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

test("シークレットはプロジェクトの性質なので、「新規シークレットチャット」はない", () => {
  expect(items(build()[1]).some((item) => item.label?.includes("シークレット"))).toBe(false);
});

test("「新規プロジェクト…」はファイルメニューにある。フォルダの選択画面を開くので「…」で終える", () => {
  expect(items(build()[1]).some((item) => item.label === "新規プロジェクト…")).toBe(true);
});

test("「プロジェクトを削除…」はファイルメニューにあり、最後の 1 つのときは押せない", () => {
  const find = (menu: ReturnType<typeof build>) =>
    items(menu[1]).find((item) => item.label === "プロジェクトを削除…");

  expect(find(build())?.enabled).toBe(true);
  expect(find(build(true, false, false))?.enabled).toBe(false);
  expect(find(build())?.accelerator).toBeUndefined(); // 取り消せない操作に、近道は付けない
});
