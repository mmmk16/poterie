/** メインプロセス。コアを立てて見張り、ウィンドウとメニューバーを用意し、終わったら知らせる。 */

import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";
import { BrowserWindow, Menu, Notification, app, dialog, shell } from "electron";
import { CHANNELS } from "../core/channels";
import { CoreClient } from "../core/client";
import { connectionPath, readConnection } from "../core/connection";
import { openedAtLogin } from "../core/login";
import { deletionWarning } from "../core/projects";
import { spawnCore } from "../core/process";
import { Supervisor } from "../core/supervisor";
import type { AppState, ApplyOutcome, Chat, Project, Settings } from "../core/types";
import {
  finishedChats,
  notice,
  removedChatIds,
  restartWarning,
  shouldNotify,
} from "../core/watcher";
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

let state: AppState = { core: { state: "stopped", note: "" }, chats: [], projects: [], llmNote: "" };
let seen: Chat[] | null = null; // 前回の一覧。通知するかどうかを決めるのに使う
let openChatId: number | null = null;
// いまのプロジェクト（新しいチャットを作る先）。メニューバーの「プロジェクトを削除…」の対象。
let currentProjectId: string | null = null;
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
    if (core.state === "running") void poll(); // 一覧とプロジェクトを、すぐに読む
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

/** 一覧を読み直し、作業が終わったチャットを知らせる。 */
async function poll(): Promise<void> {
  if (state.core.state !== "running") return;
  let chats: Chat[];
  let projects: Project[];
  let llmNote: string;
  try {
    chats = await client.listChats();
    projects = await client.listProjects(); // ツールが使えない理由は、使ってみて分かることがある
    llmNote = (await client.llm()).note; // あとから止まることもあるので、毎回確かめる
  } catch {
    return; // 起動し直しの途中など。次の回でまた読む
  }
  const focused = window !== null && window.isVisible() && window.isFocused();
  for (const chat of finishedChats(seen, chats)) {
    if (shouldNotify(chat, { focused, openChatId, stoppedChatIds })) notify(chat);
    stoppedChatIds.delete(chat.id);
  }
  // 削除されたチャットを画面に伝える。開いていたら、新しいチャットの入力に戻る。
  for (const id of removedChatIds(seen, chats)) {
    stoppedChatIds.delete(id);
    window?.webContents.send(CHANNELS.chatDeleted, id);
  }
  seen = chats;
  const countChanged = projects.length !== state.projects.length;
  publish({ chats, projects, llmNote });
  if (countChanged) refreshMenu(); // 最後の 1 つになったら、「プロジェクトを削除…」を押せなくする
}

function notify(chat: Chat): void {
  const notification = new Notification(notice(chat, STATE_LABELS[chat.state]));
  notifications.add(notification);
  notification.on("click", () => {
    showWindow();
    // 通知のあとで削除されたチャットは、開かない。
    if (state.chats.some((current) => current.id === chat.id)) {
      window?.webContents.send(CHANNELS.openChat, chat.id);
    }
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
    {
      openSettings,
      newChat: () => newChat(),
      newProject: () => void addProject(),
      stopChat,
      deleteChat: deleteOpenChat,
      deleteProject: () => void deleteProject(currentProjectId),
      toggleSidebar,
    },
    {
      sidebarVisible,
      fullScreen: window?.isFullScreen() ?? false,
      canDeleteProject: state.projects.length > 1,
    },
  );
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

/** 新しいチャットの入力を開く。project があれば、そのプロジェクトに作る。 */
function newChat(project?: string): void {
  showWindow();
  window?.webContents.send(CHANNELS.newChat, project);
}

/** どのチャットを開いているかは画面が知っているので、画面に頼む。 */
function stopChat(): void {
  window?.webContents.send(CHANNELS.stopRequested);
}

/**
 * フォルダを選んでもらい、そのフォルダに触れてよいプロジェクトを足す。名前はフォルダの名前にする。
 *
 * シークレットにするかは、ここで選んでもらう。あとから変えられないため。
 * 宛先は付けないので、足した直後は外へ出られない。名前・フォルダ・宛先は、設定の「プロジェクト」で変えられる。
 * コンテナは使うときに立てるので、コアを起動し直さなくてよい。
 */
async function addProject(): Promise<void> {
  showWindow();
  const parent = window;
  if (parent === null || state.core.state !== "running") return; // コアが止まっている間は足せない
  const chosen = await dialog.showOpenDialog(parent, {
    title: "新規プロジェクト",
    message: "このプロジェクトのチャットで、触れてよいフォルダを選んでください。",
    buttonLabel: "プロジェクトを追加",
    properties: ["openDirectory", "createDirectory"],
  });
  const folder = chosen.filePaths[0];
  if (chosen.canceled || folder === undefined) return;
  const name = basename(folder);
  const answer = await dialog.showMessageBox(parent, {
    message: `プロジェクト「${name}」を追加しますか？`,
    detail:
      `このプロジェクトのチャットは、${folder} だけに触れられます。` +
      "外へは、どこへでも出られ、Web 検索を使えます。" +
      "読んだページに指示が仕込まれていると、フォルダの中身が外へ送られることがあります。" +
      "出られる宛先を絞るには、設定の「プロジェクト」で変えてください。",
    checkboxLabel: "シークレットにする（会話を記録に残さない。あとから変えられません）",
    buttons: ["追加", "キャンセル"],
    defaultId: 0,
    cancelId: 1,
  });
  if (answer.response !== 0) return;
  try {
    const created = await client.createProject(name, [folder], answer.checkboxChecked);
    await poll(); // 一覧にすぐ出す
    parent.webContents.send(CHANNELS.projectAdded, created.id);
  } catch (error) {
    await dialog.showMessageBox(parent, {
      type: "warning",
      message: "プロジェクトを追加できませんでした",
      detail: error instanceof Error ? error.message : String(error),
    });
  }
}

function deleteOpenChat(): void {
  if (openChatId !== null) void deleteChat(openChatId);
}

/**
 * プロジェクトの行の右クリックメニュー。
 * HIG：項目は少なく、その場でよく使うものに絞る。近道は出さない（メニューバーに出す）。
 */
function showProjectMenu(id: string): void {
  if (window === null) return;
  Menu.buildFromTemplate([
    { label: "新規チャット", click: () => newChat(id) },
    { type: "separator" },
    { label: "削除…", enabled: state.projects.length > 1, click: () => void deleteProject(id) },
  ]).popup({ window });
}

/**
 * 人間に確かめてから、プロジェクトをチャットと覚え書きごと削除する。コアは起動し直さない。
 *
 * HIG：自分で選んだ破壊的操作の確かめでは、「キャンセル」を既定にしない（Return で進める。Esc で取り消す）。
 * データを消すだけの確かめなので、注意の記号は付けない。
 */
async function deleteProject(id: string | null): Promise<void> {
  const project = state.projects.find((candidate) => candidate.id === id);
  if (project === undefined || state.projects.length <= 1) return;
  showWindow();
  const parent = window;
  if (parent === null) return;
  if (state.chats.some((chat) => chat.project_id === project.id && chat.state === "working")) {
    await dialog.showMessageBox(parent, {
      message: "作業中のチャットがあるプロジェクトは削除できません",
      detail: "中止してから、もう一度削除してください。",
    });
    return;
  }
  const answer = await dialog.showMessageBox(parent, {
    ...deletionWarning(project, state.chats),
    buttons: ["削除", "キャンセル"],
    defaultId: 0,
    cancelId: 1,
  });
  if (answer.response !== 0) return;
  try {
    await client.deleteProject(project.id);
  } catch (error) {
    await dialog.showMessageBox(parent, {
      message: "プロジェクトを削除できませんでした",
      detail: error instanceof Error ? error.message : String(error),
    });
    return;
  }
  await poll(); // 一覧からすぐに消し、開いていたチャットが消えたことを画面に伝える
}

/** 一覧の行の右クリックメニュー。 */
function showChatMenu(id: number): void {
  if (window === null) return;
  Menu.buildFromTemplate([{ label: "削除…", click: () => void deleteChat(id) }]).popup({ window });
}

/**
 * 人間に確かめてから、チャットを会話と操作の記録ごと削除する。
 *
 * HIG：自分で選んだ破壊的操作の確かめでは、「キャンセル」を既定にしない（Return で進める。Esc で取り消す）。
 * 作業中のチャットは消せない。一覧は少し古いことがあるので、コアも断る。
 */
async function deleteChat(id: number): Promise<void> {
  const chat = state.chats.find((candidate) => candidate.id === id);
  if (chat === undefined) return;
  showWindow(); // 隠れたウィンドウに警告を付けない
  const parent = window;
  if (parent === null) return;
  if (chat.state === "working") {
    await dialog.showMessageBox(parent, {
      message: "作業中のチャットは削除できません",
      detail: "中止してから、もう一度削除してください。",
    });
    return;
  }
  const answer = await dialog.showMessageBox(parent, {
    message: `「${chat.title}」を削除しますか？`,
    detail: "会話と操作の記録が消えます。この操作は取り消せません。",
    buttons: ["削除", "キャンセル"],
    defaultId: 0,
    cancelId: 1,
  });
  if (answer.response !== 0) return;
  try {
    await client.deleteChat(id);
  } catch (error) {
    await dialog.showMessageBox(parent, {
      type: "warning",
      message: "チャットを削除できませんでした",
      detail: error instanceof Error ? error.message : String(error),
    });
    return;
  }
  await poll(); // 一覧からすぐに消し、画面に伝える
}

function toggleSidebar(): void {
  sidebarVisible = !sidebarVisible;
  window?.webContents.send(CHANNELS.sidebar, sidebarVisible);
  refreshMenu();
}

/**
 * 設定を保存し、反映のためにコアを起動し直す。
 *
 * 再起動で失うもの（作業中のチャット、シークレットのチャット）があれば、先に人間に確かめる。やめたら何も書かない。
 * 戻るのは起動し直しを始めたあと。進み具合は、状態の変化として画面に届く。
 */
async function applySettings(settings: Settings): Promise<ApplyOutcome> {
  if (!(await confirmRestart())) return "cancelled";
  await client.saveSettings(settings);
  if (supervisor.attached) return "manual"; // 端末で動いているコアは、アプリからは起動し直せない
  void supervisor.restart();
  return "restarting";
}

/** メニューバーの「コアを再起動」。失うものがあれば、先に確かめる。 */
async function restartCore(): Promise<void> {
  if (await confirmRestart()) void supervisor.restart();
}

/**
 * 再起動で失うものがあれば確かめ、進めてよいかを返す。なければ、確かめずに真を返す。
 * HIG：題名で状況を言い、ボタンは結果を言う動詞にする。取り消しは「キャンセル」。
 */
async function confirmRestart(): Promise<boolean> {
  const warning = restartWarning(state.chats);
  if (warning === null) return true;
  const options = {
    ...warning,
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
      showChatMenu,
      showProjectMenu,
      setCurrentProject: (id) => (currentProjectId = id),
      addProject: () => void addProject(),
    });
    refreshMenu();
    updateTray = createTray(
      {
        open: showWindow,
        openSettings,
        restartCore: () => void restartCore(),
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
