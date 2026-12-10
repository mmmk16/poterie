/** コアの API と、メインプロセスとレンダラの間でやり取りする型。 */

export type ChatState = "working" | "done" | "interrupted" | "failed";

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

export interface ChatDetail extends Chat {
  messages: Message[];
  operations: Operation[];
}

/** 部品（コンテナのツール、推論サーバ）が使えるか。note は使えない理由。 */
export interface Availability {
  available: boolean;
  note: string;
}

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
  setOpenChat(id: number | null): void;
  onOpenChat(listener: (id: number) => void): () => void;
}
