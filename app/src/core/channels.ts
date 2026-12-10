/** メインプロセスとレンダラの間の、IPC の通り道の名前。 */

export const CHANNELS = {
  getState: "state:get",
  state: "state:changed",
  getChat: "chat:get",
  createChat: "chat:create",
  sendMessage: "chat:send",
  setOpenChat: "view:open-chat",
  openChat: "chat:open",
} as const;
