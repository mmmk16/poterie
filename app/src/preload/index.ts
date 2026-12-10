/** レンダラに見せる関数。ここに並べたものだけが、画面からメインプロセスに届く。 */

import { contextBridge, ipcRenderer } from "electron";
import { CHANNELS } from "../core/channels";
import type { PoterieApi } from "../core/types";

/** メインプロセスからの知らせを聞く。返り値を呼ぶと聞くのをやめる。 */
function listen<T>(channel: string, listener: (value: T) => void): () => void {
  const handler = (_event: unknown, value: T) => listener(value);
  ipcRenderer.on(channel, handler);
  return () => ipcRenderer.removeListener(channel, handler);
}

const api: PoterieApi = {
  getState: () => ipcRenderer.invoke(CHANNELS.getState),
  onState: (listener) => listen(CHANNELS.state, listener),
  getChat: (id) => ipcRenderer.invoke(CHANNELS.getChat, id),
  createChat: (message) => ipcRenderer.invoke(CHANNELS.createChat, message),
  sendMessage: (id, message) => ipcRenderer.invoke(CHANNELS.sendMessage, id, message),
  setOpenChat: (id) => ipcRenderer.send(CHANNELS.setOpenChat, id),
  onOpenChat: (listener) => listen(CHANNELS.openChat, listener),
};

contextBridge.exposeInMainWorld("poterie", api);
