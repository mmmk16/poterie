/** メインプロセス。コアを立てて見張り、ウィンドウとメニューバーを用意し、終わったら知らせる。 */

import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { BrowserWindow, Menu, Notification, app, dialog, shell } from "electron";
import { CHANNELS } from "../core/channels";
import { CoreClient } from "../core/client";
import { connectionPath, readConnection } from "../core/connection";
import { openedAtLogin } from "../core/login";
import { spawnCore } from "../core/process";
import { Supervisor } from "../core/supervisor";
import type { AppState, ApplyOutcome, Chat, Settings } from "../core/types";
import { finishedChats, shouldNotify, workingCount } from "../core/watcher";
import { registerIpc } from "./ipc";
import { menuTemplate } from "./menu";
import { createTray } from "./tray";

const APP_NAME = "poterie";
const POLL_MS = 2000;
const STATE_LABELS: Record<Chat["state"], string> = {
  working: "作業中",
  waiting: "質問待ち",
  done: "完了",
  interrupted: "中断",
  failed: "失敗",
};

// 包まれていれば、コアは資材の中にある。開発中は、アプリの隣（pyproject.toml のある場所）から起動する。
const coreLocation = {
  resources: app.isPackaged ? process.resourcesPath : null,
  projectFolder: process.env.POTERIE_PROJECT_DIR ?? dirname(app.getAppPath()),
};
// 絵の置き場。包まれていれば資材の中、開発中は scripts/make-icons.sh が作る build/。
const resourceFolder = app.isPackaged ? process.resourcesPath : join(app.getAppPath(), "build");
const connectionFile = connectionPath(process.env, homedir());
const client = new CoreClient(() => readConnection(connectionFile));

let state: AppState = { core: { state: "stopped", note: "" }, chats: [], toolboxNote: "", llmNote: "" };
let seen: Chat[] | null = null; // 前回の一覧。通知するかどうかを決めるのに使う
let openChatId: number | null = null;
const stoppedChatIds = new Set<number>(); // 人間が自分で中止したチャット。終わっても通知しない
let window: BrowserWindow | null = null;
let settingsWindow: BrowserWindow | null = null;
let sidebarVisible = true;
let updateTray: (state: AppState) => void = () => {};
let quitting = false;
const notifications = new Set<Notification>(); // 押される前に片付けられないよう、持っておく

const supervisor = new Supervisor({
  spawn: () => spawnCore(coreLocation, process.env, homedir()),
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
  for (const target of [window, settingsWindow]) {
    if (target !== null && !target.isDestroyed()) target.webContents.send(CHANNELS.state, state);
  }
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
    if (shouldNotify(chat, { focused, openChatId, stoppedChatIds })) notify(chat);
    stoppedChatIds.delete(chat.id);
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

const WEB_PREFERENCES = {
  preload: join(__dirname, "../preload/index.js"),
  contextIsolation: true,
  sandbox: true,
  nodeIntegration: false,
};
const PAGE = join(__dirname, "../renderer/index.html");

/** 画面はこのアプリのページだけを映す。リンクは既定のブラウザで開く。 */
function keepInside(target: BrowserWindow): void {
  target.webContents.setWindowOpenHandler(({ url }) => {
    openOutside(url);
    return { action: "deny" };
  });
  target.webContents.on("will-navigate", (event, url) => {
    event.preventDefault();
    openOutside(url);
  });
}

function createWindow(): BrowserWindow {
  const created = new BrowserWindow({
    width: 1000,
    height: 720,
    minWidth: 640,
    minHeight: 400,
    title: "poterie",
    // Mac の標準的な 2 列の形。題名の帯を本文に溶かし、サイドバーを半透明にする。
    titleBarStyle: "hiddenInset",
    vibrancy: "sidebar",
    visualEffectState: "followWindow",
    webPreferences: WEB_PREFERENCES,
  });
  keepInside(created);
  // 閉じても終わらせず、隠すだけにする。作業はコアで続いている。
  created.on("close", (event) => {
    if (quitting) return;
    event.preventDefault();
    created.hide();
  });
  created.on("enter-full-screen", refreshMenu);
  created.on("leave-full-screen", refreshMenu);
  created.webContents.on("did-finish-load", () =>
    created.webContents.send(CHANNELS.sidebar, sidebarVisible),
  );
  void created.loadFile(PAGE);
  return created;
}

/** 設定ウィンドウを開く。既に開いていれば、手前に出す。 */
function openSettings(): void {
  if (settingsWindow !== null) {
    settingsWindow.show();
    settingsWindow.focus();
    return;
  }
  // HIG：設定ウィンドウは大きさを変えず、最小化と拡大のボタンは無効にする。
  const created = new BrowserWindow({
    width: 640,
    height: 600,
    resizable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    title: "設定",
    webPreferences: WEB_PREFERENCES,
  });
  keepInside(created);
  created.on("closed", () => (settingsWindow = null));
  void created.loadFile(PAGE, { hash: "settings" });
  settingsWindow = created;
}

function openOutside(url: string): void {
  if (/^https?:\/\//.test(url)) void shell.openExternal(url);
}

/** メニューバーを作り直す。項目名が今の状態を映すようにする。 */
function refreshMenu(): void {
  const template = menuTemplate(
    APP_NAME,
    { openSettings, newChat, stopChat, toggleSidebar },
    { sidebarVisible, fullScreen: window?.isFullScreen() ?? false },
  );
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function newChat(): void {
  showWindow();
  window?.webContents.send(CHANNELS.newChat);
}

/** どのチャットを開いているかは画面が知っているので、画面に頼む。 */
function stopChat(): void {
  window?.webContents.send(CHANNELS.stopRequested);
}

function toggleSidebar(): void {
  sidebarVisible = !sidebarVisible;
  window?.webContents.send(CHANNELS.sidebar, sidebarVisible);
  refreshMenu();
}

/**
 * 設定を保存し、反映のためにコアを起動し直す。
 *
 * 作業中のチャットは再起動で中断されるので、先に人間に確かめる。やめたら何も書かない。
 * 戻るのは起動し直しを始めたあと。進み具合は、状態の変化として画面に届く。
 */
async function applySettings(settings: Settings): Promise<ApplyOutcome> {
  const working = workingCount(state.chats);
  if (working > 0 && !(await confirmRestart(working))) return "cancelled";
  await client.saveSettings(settings);
  if (supervisor.attached) return "manual"; // 端末で動いているコアは、アプリからは起動し直せない
  void supervisor.restart();
  return "restarting";
}

/** HIG：題名で状況を言い、ボタンは結果を言う動詞にする。取り消しは「キャンセル」。 */
async function confirmRestart(working: number): Promise<boolean> {
  const options = {
    message: `作業中のチャットが ${working} 件あります`,
    detail: "コアを再起動すると、作業は中断されます。中断したチャットは、次の発言で続きから再開できます。",
    buttons: ["再起動", "キャンセル"],
    defaultId: 0,
    cancelId: 1,
  };
  const answer =
    settingsWindow === null
      ? await dialog.showMessageBox(options)
      : await dialog.showMessageBox(settingsWindow, options);
  return answer.response === 0;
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
    registerIpc(client, {
      getState: () => state,
      setOpenChat: (id) => (openChatId = id),
      noteStopped: (id, stopped) =>
        stopped ? stoppedChatIds.add(id) : stoppedChatIds.delete(id),
      applySettings,
    });
    refreshMenu();
    updateTray = createTray(
      {
        open: showWindow,
        openSettings,
        restartCore: () => void supervisor.restart(),
        quit: () => void quit(),
      },
      join(resourceFolder, "trayTemplate.png"),
    );
    updateTray(state);
    // ログインで自動的に開かれたときは、ウィンドウを出さない。メニューバーにだけ現れる。
    if (!openedAtLogin(app)) showWindow();
    setInterval(() => void poll(), POLL_MS);
    void supervisor.start();
  });
}
