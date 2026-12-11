/** コアの HTTP API を呼ぶ。トークンを持つので、メインプロセスだけで使う。 */

import type { Connection } from "./connection";
import type { Availability, Chat, ChatDetail, Settings } from "./types";

/** コアに繋げない。動いていないか、起動の途中。 */
export class CoreUnavailable extends Error {
  constructor() {
    super("コアに繋がりません。");
  }
}

/** コアが依頼を断った。文面はコアが返した理由。 */
export class CoreError extends Error {}

const TIMEOUT_MS = 10_000;

type Fetcher = (url: string, init?: RequestInit) => Promise<Response>;

export class CoreClient {
  /** connect は呼び出しのたびに使う。コアが起動し直しても、新しい接続先に繋がる。 */
  constructor(
    private readonly connect: () => Connection | null,
    private readonly fetcher: Fetcher = fetch,
  ) {}

  async isHealthy(): Promise<boolean> {
    try {
      await this.request("GET", "/health");
      return true;
    } catch {
      return false;
    }
  }

  listChats(): Promise<Chat[]> {
    return this.request("GET", "/chats");
  }

  getChat(id: number): Promise<ChatDetail> {
    return this.request("GET", `/chats/${id}`);
  }

  async createChat(message: string): Promise<number> {
    return (await this.request<{ id: number }>("POST", "/chats", { message })).id;
  }

  async sendMessage(id: number, message: string): Promise<number> {
    return (await this.request<{ id: number }>("POST", `/chats/${id}/messages`, { message })).id;
  }

  async stopChat(id: number): Promise<number> {
    return (await this.request<{ id: number }>("POST", `/chats/${id}/stop`)).id;
  }

  /** 会話と操作の記録ごと消す。作業中なら、理由を持つ CoreError。 */
  async deleteChat(id: number): Promise<number> {
    return (await this.request<{ id: number }>("DELETE", `/chats/${id}`)).id;
  }

  toolbox(): Promise<Availability> {
    return this.request("GET", "/toolbox");
  }

  llm(): Promise<Availability> {
    return this.request("GET", "/llm");
  }

  getSettings(): Promise<Settings> {
    return this.request("GET", "/settings");
  }

  /** 検証して保存する。誤りがあれば、理由を持つ CoreError。 */
  saveSettings(settings: Settings): Promise<Settings> {
    return this.request("PUT", "/settings", settings);
  }

  /** コアを起動してから、出口の中継に拒まれた宛先。 */
  async blockedHosts(): Promise<string[]> {
    return (await this.request<{ hosts: string[] }>("GET", "/toolbox/blocked")).hosts;
  }

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const target = this.connect();
    if (target === null) throw new CoreUnavailable();
    let response: Response;
    try {
      response = await this.fetcher(`http://127.0.0.1:${target.port}${path}`, {
        method,
        headers: { Authorization: `Bearer ${target.token}`, "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
    } catch {
      throw new CoreUnavailable();
    }
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new CoreError(payload.detail ?? `コアが ${response.status} を返した。`);
    return payload;
  }
}
