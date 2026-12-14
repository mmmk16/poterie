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
  /** シークレットなプロジェクトのチャット。記録はコアのメモリにだけあり、削除するかコアを止めると消える。 */
  secret: boolean;
  /** 属するプロジェクトの id。作ったあとは変わらない。 */
  project_id: string;
}

/** プロジェクトの定義。設定画面で編集する形。新しく足したものは、id が空。 */
export interface ProjectSettings {
  id: string;
  name: string;
  /** モデルが触れてよいフォルダ。最初のものが作業の起点になる。 */
  folders: string[];
  /** コンテナから出てよい宛先。 */
  allowed_hosts: string[];
  /** シークレット。このプロジェクトのチャットは、記録に残らない。作るときに決め、あとから変えられない。 */
  secret: boolean;
  /** 真なら、どの宛先にも出られ、Web 検索を使える。allowed_hosts は使わない。 */
  open_web: boolean;
}

/** コアが動かしているプロジェクト。note は、ツールが使えない理由（使えるなら空）。 */
export interface Project extends ProjectSettings {
  note: string;
}

export interface Message {
  /** コアが振る番号。 */
  id?: number;
  role: "user" | "assistant" | "tool";
  content: string;
}

export interface Operation {
  tool: string;
  args: Record<string, unknown>;
  result: string;
  ok: boolean;
  /** PDF を読めた操作にだけ付く。読んだページの範囲（1 から数える）。 */
  pages?: { total: number; first: number; last: number };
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
  /** 省いていなければ null。 */
  trim: Trim | null;
}

/**
 * コンテキストを空けるために、モデルに渡していない範囲。記録は残っている。
 * until の発言までの道具の結果を省いている。notes は、省く前にモデルが書いた引き継ぎ（なければ空）。
 */
export interface Trim {
  until: number;
  notes: string;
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
  projects: ProjectSettings[];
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
  projects: Project[];
  llmNote: string;
}

/** 失敗を例外ではなく値で返す。IPC を越えても理由の文面が崩れない。 */
export type Result<T> = { ok: true; value: T } | { ok: false; error: string };

/** preload がレンダラに見せる関数。 */
export interface PoterieApi {
  getState(): Promise<AppState>;
  onState(listener: (state: AppState) => void): () => void;
  getChat(id: number): Promise<Result<ChatDetail>>;
  /** project のプロジェクトに作る。記録に残すかどうかは、プロジェクトが決める。 */
  createChat(message: string, project: string): Promise<Result<number>>;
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
  /** そのプロジェクトで、コアを起動してから塞がれた宛先。 */
  getBlockedHosts(project: string): Promise<Result<string[]>>;
  /** macOS の選択画面を出す。やめたら null。 */
  pickFolder(): Promise<string | null>;
  pickModel(current: string): Promise<string | null>;
  setOpenChat(id: number | null): void;
  onOpenChat(listener: (id: number) => void): () => void;
  /** 「新規チャット」が選ばれた。project があれば、そのプロジェクトに作る（プロジェクトの行のメニューから）。 */
  onNewChat(listener: (project?: string) => void): () => void;
  /** メニューの「中止」が選ばれた。 */
  onStopRequested(listener: () => void): () => void;
  /** フォルダの選択画面を出し、選ばれたフォルダに触れてよいプロジェクトを足す。 */
  addProject(): void;
  /** プロジェクトが足された。 */
  onProjectAdded(listener: (id: string) => void): () => void;
  /** プロジェクトの行の右クリックメニュー（「新規チャット」「削除…」）を出す。 */
  showProjectMenu(id: string): void;
  /** いまのプロジェクト（新しいチャットを作る先）を伝える。メニューバーの「プロジェクトを削除…」の対象になる。 */
  setCurrentProject(id: string): void;
  /** 一覧の行の右クリックメニュー（「削除…」）を出す。 */
  showChatMenu(id: number): void;
  /** チャットが削除された。 */
  onChatDeleted(listener: (id: number) => void): () => void;
  /** メニューの「サイドバーを隠す／表示」が選ばれた。 */
  onSidebar(listener: (visible: boolean) => void): () => void;
}
