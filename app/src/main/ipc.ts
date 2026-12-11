/** レンダラからの依頼を受け、コアへ渡す。トークンはここから先へ出さない。 */

import { homedir } from "node:os";
import { dirname } from "node:path";
import { app, dialog, ipcMain, type OpenDialogOptions } from "electron";
import { CHANNELS } from "../core/channels";
import type { CoreClient } from "../core/client";
import { loginItem, setOpenAtLogin } from "../core/login";
import type { AppState, ApplyOutcome, Result, Settings } from "../core/types";

/** 失敗を値に直す。IPC は例外の文面に前置きを付けるので、そのままでは人間に見せにくい。 */
async function settle<T>(work: Promise<T>): Promise<Result<T>> {
  try {
    return { ok: true, value: await work };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : String(error) };
  }
}

/** macOS の選択画面を出し、選ばれたパスを返す。やめたら null。 */
async function pick(options: OpenDialogOptions): Promise<string | null> {
  const chosen = await dialog.showOpenDialog(options);
  return chosen.canceled ? null : (chosen.filePaths[0] ?? null);
}

export interface IpcActions {
  getState(): AppState;
  setOpenChat(id: number | null): void;
  /** 人間が中止を選んだことを覚える（stopped が偽なら忘れる）。終わったときに通知しないため。 */
  noteStopped(id: number, stopped: boolean): void;
  /** 設定を保存してコアを起動し直す。値が誤っていれば、理由を持つ例外。 */
  applySettings(settings: Settings): Promise<ApplyOutcome>;
  /** フォルダを選んでもらい、プロジェクトを足す。 */
  addProject(): void;
  /** プロジェクトの行の右クリックメニューを出す。 */
  showProjectMenu(id: string): void;
  setCurrentProject(id: string): void;
  /** 一覧の行の右クリックメニューを出す。 */
  showChatMenu(id: number): void;
}

export function registerIpc(client: CoreClient, actions: IpcActions): void {
  ipcMain.handle(CHANNELS.getState, () => actions.getState());
  ipcMain.handle(CHANNELS.getLoginItem, () => loginItem(app));
  ipcMain.handle(CHANNELS.setOpenAtLogin, (_event, value: boolean) =>
    setOpenAtLogin(app, value === true),
  );
  ipcMain.handle(CHANNELS.getChat, (_event, id: number) => settle(client.getChat(Number(id))));
  ipcMain.handle(
    CHANNELS.createChat,
    (_event, message: string, project: string) =>
      settle(client.createChat(String(message), String(project))),
  );
  ipcMain.handle(CHANNELS.sendMessage, (_event, id: number, message: string) =>
    settle(client.sendMessage(Number(id), String(message))),
  );
  ipcMain.handle(CHANNELS.stopChat, async (_event, id: number) => {
    actions.noteStopped(Number(id), true);
    const result = await settle(client.stopChat(Number(id)));
    if (!result.ok) actions.noteStopped(Number(id), false); // 断られたら、通知は今までどおり出す
    return result;
  });
  ipcMain.on(CHANNELS.setOpenChat, (_event, id: number | null) =>
    actions.setOpenChat(id === null ? null : Number(id)),
  );
  ipcMain.on(CHANNELS.addProject, () => actions.addProject());
  ipcMain.on(CHANNELS.showProjectMenu, (_event, id: string) => actions.showProjectMenu(String(id)));
  ipcMain.on(CHANNELS.setCurrentProject, (_event, id: string) =>
    actions.setCurrentProject(String(id)),
  );
  ipcMain.on(CHANNELS.showChatMenu, (_event, id: number) => actions.showChatMenu(Number(id)));

  // 設定。値の検証はコアが行うので、ここでは受けたものをそのまま渡す。
  ipcMain.handle(CHANNELS.getSettings, () => settle(client.getSettings()));
  ipcMain.handle(CHANNELS.applySettings, (_event, settings: Settings) =>
    settle(actions.applySettings(settings)),
  );
  ipcMain.handle(CHANNELS.getBlockedHosts, (_event, project: string) =>
    settle(client.blockedHosts(String(project))),
  );
  ipcMain.handle(CHANNELS.pickFolder, () =>
    pick({ title: "触れてよいフォルダを選ぶ", properties: ["openDirectory", "createDirectory"] }),
  );
  // モデルは ~/.lmstudio のような隠しフォルダにあることが多いので、隠しファイルも見せる。
  ipcMain.handle(CHANNELS.pickModel, (_event, current: string) =>
    pick({
      title: "モデルファイル（GGUF）を選ぶ",
      // 手で書いた設定は「~/…」のことがある。選択画面は ~ を解さないので、ホームに直す。
      defaultPath: current ? dirname(String(current).replace(/^~(?=\/)/, homedir())) : undefined,
      properties: ["openFile", "showHiddenFiles"],
      filters: [{ name: "GGUF", extensions: ["gguf"] }],
    }),
  );
}
