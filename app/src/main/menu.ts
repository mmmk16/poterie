/** メニューバーの中身。HIG の既定の並び（アプリ・ファイル・編集・表示・ウインドウ）に従う。 */

import type { MenuItemConstructorOptions } from "electron";

export interface MenuActions {
  openSettings(): void;
  newChat(): void;
  /** フォルダを選んでもらい、プロジェクトを足す。 */
  newProject(): void;
  /** 開いているチャットの作業を中止する。 */
  stopChat(): void;
  /** 開いているチャットを、確かめてから削除する。 */
  deleteChat(): void;
  /** いまのプロジェクトを、確かめてから削除する。 */
  deleteProject(): void;
  toggleSidebar(): void;
}

/** 項目名に映す、いまの画面の状態。 */
export interface MenuState {
  sidebarVisible: boolean;
  fullScreen: boolean;
  /** プロジェクトが 2 つ以上ある。最後の 1 つは削除できない。 */
  canDeleteProject: boolean;
}

/** メニューの雛形を返す。Electron を動かさずに並びを確かめられるよう、組み立てだけを行う。 */
export function menuTemplate(
  appName: string,
  actions: MenuActions,
  state: MenuState,
): MenuItemConstructorOptions[] {
  return [
    {
      label: appName,
      submenu: [
        { label: `${appName} について`, role: "about" },
        { type: "separator" },
        { label: "設定…", accelerator: "Command+,", click: actions.openSettings },
        { type: "separator" },
        { label: "サービス", role: "services" },
        { type: "separator" },
        { label: `${appName} を隠す`, role: "hide" },
        { label: "ほかを隠す", role: "hideOthers" },
        { label: "すべてを表示", role: "unhide" },
        { type: "separator" },
        { label: `${appName} を終了`, role: "quit" },
      ],
    },
    {
      label: "ファイル",
      submenu: [
        { label: "新規チャット", accelerator: "Command+N", click: actions.newChat },
        // HIG：別の画面（フォルダの選択）を開く命令は、「…」で終える。
        { label: "新規プロジェクト…", click: actions.newProject },
        { type: "separator" },
        // ⌘. は、macOS で「取り消し」に使う近道。
        { label: "中止", accelerator: "Command+.", click: actions.stopChat },
        // ⌘⌫ は入力欄で「行頭まで消す」に使うので、近道は付けない。
        { label: "チャットを削除…", click: actions.deleteChat },
        // HIG：右クリックメニューの命令は、メニューバーにも置く。
        {
          label: "プロジェクトを削除…",
          enabled: state.canDeleteProject,
          click: actions.deleteProject,
        },
        { type: "separator" },
        { label: "ウインドウを閉じる", role: "close" },
      ],
    },
    {
      label: "編集",
      submenu: [
        { label: "取り消す", role: "undo" },
        { label: "やり直す", role: "redo" },
        { type: "separator" },
        { label: "カット", role: "cut" },
        { label: "コピー", role: "copy" },
        { label: "ペースト", role: "paste" },
        { label: "すべてを選択", role: "selectAll" },
      ],
    },
    {
      label: "表示",
      submenu: [
        {
          label: state.sidebarVisible ? "サイドバーを隠す" : "サイドバーを表示",
          accelerator: "Control+Command+S",
          click: actions.toggleSidebar,
        },
        { type: "separator" },
        {
          label: state.fullScreen ? "フルスクリーンを解除" : "フルスクリーンにする",
          role: "togglefullscreen",
        },
      ],
    },
    {
      label: "ウインドウ",
      role: "windowMenu",
      submenu: [
        { label: "しまう", role: "minimize" },
        { label: "拡大／縮小", role: "zoom" },
        { type: "separator" },
        { label: "すべてを手前に移動", role: "front" },
      ],
    },
  ];
}
