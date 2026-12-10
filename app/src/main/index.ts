/** メインプロセス。コアを立てて見張り、ウィンドウとメニューバーを用意し、終わったら知らせる。 */

import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { BrowserWindow, Notification, app, shell } from "electron";
import { CHANNELS } from "../core/channels";
import { CoreClient } from "../core/client";
import { connectionPath, readConnection } from "../core/connection";
import { spawnCore } from "../core/process";
import { Supervisor } from "../core/supervisor";
import type { AppState, Chat } from "../core/types";
import { finishedChats, shouldNotify } from "../core/watcher";
import { registerIpc } from "./ipc";
import { createTray } from "./tray";

const POLL_MS = 2000;
const STATE_LABELS: Record<Chat["state"], string> = {
  working: "作業中",
  done: "完了",
  interrupted: "中断",
  failed: "失敗",
};

// 開発中は包まないので、コアはアプリの隣（pyproject.toml のある場所）から起動する。
const projectFolder = process.env.POTERIE_PROJECT_DIR ?? dirname(app.getAppPath());
const connectionFile = connectionPath(process.env, homedir());
const client = new CoreClient(() => readConnection(connectionFile));

let state: AppState = { core: { state: "stopped", note: "" }, chats: [], toolboxNote: "", llmNote: "" };
let seen: Chat[] | null = null; // 前回の一覧。通知するかどうかを決めるのに使う
let openChatId: number | null = null;
let window: BrowserWindow | null = null;
let updateTray: (state: AppState) => void = () => {};
let quitting = false;
const notifications = new Set<Notification>(); // 押される前に片付けられないよう、持っておく

const supervisor = new Supervisor({
  spawn: () => spawnCore(projectFolder, process.env, homedir()),
  isHealthy: () => client.isHealthy(),
  sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  onChange: (core) => {
    publish({ core });
    if (core.state === "running") void refreshToolbox();
  },
});

/** 状態を更新し、画面とメニューバーに伝える。 */
function publish(change: Partial<AppState>): void {
  state = { ...state, ...change };
  if (window !== null && !window.isDestroyed()) window.webContents.send(CHANNELS.state, state);
  updateTray(state);
}

async function refreshToolbox(): Promise<void> {
  try {
    publish({ toolboxNote: (await client.toolbox()).note });
  } catch {
    // 次に稼働中になったときに、また読む
  }
}

/** 一覧を読み直し、作業が終わったチャットを知らせる。 */
async function poll(): Promise<void> {
  if (state.core.state !== "running") return;
  let chats: Chat[];
  let llmNote: string;
  try {
    chats = await client.listChats();
    llmNote = (await client.llm()).note; // あとから止まることもあるので、毎回確かめる
  } catch {
    return; // 起動し直しの途中など。次の回でまた読む
  }
  const focused = window !== null && window.isVisible() && window.isFocused();
  for (const chat of finishedChats(seen, chats)) {
    if (shouldNotify(chat, { focused, openChatId })) notify(chat);
  }
  seen = chats;
  publish({ chats, llmNote });
}

function notify(chat: Chat): void {
  const body = chat.note ? `${STATE_LABELS[chat.state]}：${chat.note}` : STATE_LABELS[chat.state];
  const notification = new Notification({ title: chat.title, body });
  notifications.add(notification);
  notification.on("click", () => {
    showWindow();
    window?.webContents.send(CHANNELS.openChat, chat.id);
  });
  notification.on("close", () => notifications.delete(notification));
  notification.show();
}

function showWindow(): void {
  if (window === null) {
    window = createWindow();
    return;
  }
  window.show();
  window.focus();
}

function createWindow(): BrowserWindow {
  const created = new BrowserWindow({
    width: 1000,
    height: 720,
    minWidth: 640,
    minHeight: 400,
    title: "poterie",
    webPreferences: {
      preload: join(__dirname, "../preload/index.js"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
    },
  });
  // 画面はこのアプリのページだけを映す。リンクは既定のブラウザで開く。
  created.webContents.setWindowOpenHandler(({ url }) => {
    openOutside(url);
    return { action: "deny" };
  });
  created.webContents.on("will-navigate", (event, url) => {
    event.preventDefault();
    openOutside(url);
  });
  // 閉じても終わらせず、隠すだけにする。作業はコアで続いている。
  created.on("close", (event) => {
    if (quitting) return;
    event.preventDefault();
    created.hide();
  });
  void created.loadFile(join(__dirname, "../renderer/index.html"));
  return created;
}

function openOutside(url: string): void {
  if (/^https?:\/\//.test(url)) void shell.openExternal(url);
}

/** コアが片付けを終えてから、アプリを終える。 */
async function quit(): Promise<void> {
  if (quitting) return;
  quitting = true;
  await supervisor.stop();
  app.quit();
}

if (!app.requestSingleInstanceLock()) {
  app.quit(); // もう 1 つ動いている。コアを二重に立てない
} else {
  app.on("second-instance", showWindow);
  app.on("activate", showWindow);
  app.on("window-all-closed", () => {}); // メニューバーに残る
  app.on("before-quit", (event) => {
    if (quitting) return;
    event.preventDefault(); // Cmd+Q でも、先にコアを止める
    void quit();
  });
  void app.whenReady().then(() => {
    registerIpc(
      client,
      () => state,
      (id) => (openChatId = id),
    );
    updateTray = createTray({
      open: showWindow,
      restartCore: () => void supervisor.restart(),
      quit: () => void quit(),
    });
    updateTray(state);
    showWindow();
    setInterval(() => void poll(), POLL_MS);
    void supervisor.start();
  });
}
