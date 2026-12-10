/** レンダラからの依頼を受け、コアへ渡す。トークンはここから先へ出さない。 */

import { ipcMain } from "electron";
import { CHANNELS } from "../core/channels";
import type { CoreClient } from "../core/client";
import type { AppState, Result } from "../core/types";

/** 失敗を値に直す。IPC は例外の文面に前置きを付けるので、そのままでは人間に見せにくい。 */
async function settle<T>(work: Promise<T>): Promise<Result<T>> {
  try {
    return { ok: true, value: await work };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : String(error) };
  }
}

export function registerIpc(
  client: CoreClient,
  getState: () => AppState,
  setOpenChat: (id: number | null) => void,
): void {
  ipcMain.handle(CHANNELS.getState, () => getState());
  ipcMain.handle(CHANNELS.getChat, (_event, id: number) => settle(client.getChat(Number(id))));
  ipcMain.handle(CHANNELS.createChat, (_event, message: string) =>
    settle(client.createChat(String(message))),
  );
  ipcMain.handle(CHANNELS.sendMessage, (_event, id: number, message: string) =>
    settle(client.sendMessage(Number(id), String(message))),
  );
  ipcMain.on(CHANNELS.setOpenChat, (_event, id: number | null) =>
    setOpenChat(id === null ? null : Number(id)),
  );
}
