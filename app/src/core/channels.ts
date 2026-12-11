/** メインプロセスとレンダラの間の、IPC の通り道の名前。 */

export const CHANNELS = {
  getState: "state:get",
  state: "state:changed",
  getChat: "chat:get",
  createChat: "chat:create",
  sendMessage: "chat:send",
  stopChat: "chat:stop",
  getSettings: "settings:get",
  applySettings: "settings:apply",
  getBlockedHosts: "settings:blocked",
  getLoginItem: "login:get",
  setOpenAtLogin: "login:set",
  pickFolder: "pick:folder",
  pickModel: "pick:model",
  setOpenChat: "view:open-chat",
  openChat: "chat:open",
  newChat: "chat:new",
  stopRequested: "chat:stop-requested",
  showChatMenu: "chat:menu",
  chatDeleted: "chat:deleted",
  sidebar: "view:sidebar",
} as const;
