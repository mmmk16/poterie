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
  createChat: (message, project) => ipcRenderer.invoke(CHANNELS.createChat, message, project),
  sendMessage: (id, message) => ipcRenderer.invoke(CHANNELS.sendMessage, id, message),
  stopChat: (id) => ipcRenderer.invoke(CHANNELS.stopChat, id),
  getSettings: () => ipcRenderer.invoke(CHANNELS.getSettings),
  applySettings: (settings) => ipcRenderer.invoke(CHANNELS.applySettings, settings),
  getLoginItem: () => ipcRenderer.invoke(CHANNELS.getLoginItem),
  setOpenAtLogin: (value) => ipcRenderer.invoke(CHANNELS.setOpenAtLogin, value),
  getBlockedHosts: (project) => ipcRenderer.invoke(CHANNELS.getBlockedHosts, project),
  pickFolder: () => ipcRenderer.invoke(CHANNELS.pickFolder),
  pickModel: (current) => ipcRenderer.invoke(CHANNELS.pickModel, current),
  setOpenChat: (id) => ipcRenderer.send(CHANNELS.setOpenChat, id),
  onOpenChat: (listener) => listen(CHANNELS.openChat, listener),
  onNewChat: (listener) => listen(CHANNELS.newChat, listener),
  onStopRequested: (listener) => listen(CHANNELS.stopRequested, listener),
  addProject: () => ipcRenderer.send(CHANNELS.addProject),
  onProjectAdded: (listener) => listen(CHANNELS.projectAdded, listener),
  showProjectMenu: (id) => ipcRenderer.send(CHANNELS.showProjectMenu, id),
  setCurrentProject: (id) => ipcRenderer.send(CHANNELS.setCurrentProject, id),
  showChatMenu: (id) => ipcRenderer.send(CHANNELS.showChatMenu, id),
  onChatDeleted: (listener) => listen(CHANNELS.chatDeleted, listener),
  onSidebar: (listener) => listen(CHANNELS.sidebar, listener),
};

contextBridge.exposeInMainWorld("poterie", api);
