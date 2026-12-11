/** コアの API と、メインプロセスとレンダラの間でやり取りする型。 */

import type { LoginItem } from "./login";

/** waiting は、モデルが人間に尋ねて答えを待っている状態。 */
export type ChatState = "working" | "waiting" | "done" | "interrupted" | "failed";

export interface Chat {
  id: number;
  title: string;
  state: ChatState;
  note: string;
  updated_at: string;
}

export interface Message {
  role: "user" | "assistant" | "tool";
  content: string;
}

export interface Operation {
  tool: string;
  args: Record<string, unknown>;
  result: string;
  ok: boolean;
}

/** 作業中の途中経過。text はできているところまでの答え、activity はいましていること。 */
export interface Progress {
  text: string;
  activity: string;
}

/** コンテキストの使用量（トークン数）。used は直前のモデル呼び出しで使った量、limit は上限。 */
export interface ContextUsage {
  used: number;
  limit: number;
}

export interface ChatDetail extends Chat {
  messages: Message[];
  operations: Operation[];
  /** 作業中でなければ null。 */
  progress: Progress | null;
  /** まだモデルを呼んでいないか、上限が分からなければ null。 */
  context: ContextUsage | null;
}

/** 部品（コンテナのツール、推論サーバ）が使えるか。note は使えない理由。 */
export interface Availability {
  available: boolean;
  note: string;
}

/** 設定画面で扱う推論サーバの項目。model が空文字なら未設定。 */
export interface LlmSettings {
  model: string;
  context: number;
  temperature: number;
  top_p: number;
  top_k: number;
  presence_penalty: number;
  reasoning: boolean;
}

/** 設定画面で扱う項目。config.toml の一部。 */
export interface Settings {
  folders: string[];
  allowed_hosts: string[];
  llm: LlmSettings;
}

/**
 * 設定を適用した結果。
 * cancelled は人間がやめた。restarting は保存して起動し直している。
 * manual は保存したが、端末で動いているコアなので手で起動し直してもらう。
 */
export type ApplyOutcome = "cancelled" | "restarting" | "manual";

/** コアの様子。note は、失敗の理由など人間に見せる説明。 */
export interface CoreStatus {
  state: "starting" | "running" | "stopped" | "failed";
  note: string;
}

/** 画面全体が映すもの。メインプロセスが持ち、変わるたびにレンダラへ送る。 */
export interface AppState {
  core: CoreStatus;
  chats: Chat[];
  toolboxNote: string;
  llmNote: string;
}

/** 失敗を例外ではなく値で返す。IPC を越えても理由の文面が崩れない。 */
export type Result<T> = { ok: true; value: T } | { ok: false; error: string };

/** preload がレンダラに見せる関数。 */
export interface PoterieApi {
  getState(): Promise<AppState>;
  onState(listener: (state: AppState) => void): () => void;
  getChat(id: number): Promise<Result<ChatDetail>>;
  createChat(message: string): Promise<Result<number>>;
  sendMessage(id: number, message: string): Promise<Result<number>>;
  /** 作業を中止する。止まるまでに少しかかることがある。 */
  stopChat(id: number): Promise<Result<number>>;
  getSettings(): Promise<Result<Settings>>;
  /** 検証して保存し、コアを起動し直す。作業中のチャットがあれば、先に人間に確かめる。 */
  applySettings(settings: Settings): Promise<Result<ApplyOutcome>>;
  /** 「ログイン時に開く」の今の設定。 */
  getLoginItem(): Promise<LoginItem>;
  /** 「ログイン時に開く」を変え、変わったあとの設定を返す。 */
  setOpenAtLogin(value: boolean): Promise<LoginItem>;
  getBlockedHosts(): Promise<Result<string[]>>;
  /** macOS の選択画面を出す。やめたら null。 */
  pickFolder(): Promise<string | null>;
  pickModel(current: string): Promise<string | null>;
  setOpenChat(id: number | null): void;
  onOpenChat(listener: (id: number) => void): () => void;
  /** メニューの「新規チャット」が選ばれた。 */
  onNewChat(listener: () => void): () => void;
  /** メニューの「中止」が選ばれた。 */
  onStopRequested(listener: () => void): () => void;
  /** 一覧の行の右クリックメニュー（「削除…」）を出す。 */
  showChatMenu(id: number): void;
  /** チャットが削除された。 */
  onChatDeleted(listener: (id: number) => void): () => void;
  /** メニューの「サイドバーを隠す／表示」が選ばれた。 */
  onSidebar(listener: (visible: boolean) => void): () => void;
}
