/** コアの起動・見張り・停止。プロセスと時計は外から受け取り、偽物でテストできるようにする。 */

import type { CoreStatus } from "./types";

export const START_TIMEOUT_MS = 300_000; // コアはモデルの読み込み（最大 3 分）とコンテナの起動を待つ
export const STOP_TIMEOUT_MS = 15_000;
const POLL_MS = 500;

/** 立ち上げたコアのプロセス。 */
export interface CoreProcess {
  /** 標準入力を閉じる。コアはこれを合図に片付けて終わる。 */
  closeStdin(): void;
  kill(): void;
  /** プロセスが終わったら解決する。 */
  exited: Promise<void>;
  /** 最後に出した数行。落ちた理由を人間に見せるのに使う。 */
  lastOutput(): string;
}

export interface SupervisorDeps {
  spawn(): CoreProcess;
  isHealthy(): Promise<boolean>;
  sleep(ms: number): Promise<void>;
  onChange(status: CoreStatus): void;
}

export class Supervisor {
  status: CoreStatus = { state: "stopped", note: "" };
  /** 自分で立てたコア。既にあったコアに繋いだだけなら null。 */
  private process: CoreProcess | null = null;
  private revived = false;
  private queue: Promise<void> = Promise.resolve();
  /** 人間が頼んだ起動と停止の回数。起こし直しが古くなっていないかを見分ける。 */
  private requests = 0;
  /** 列に並んでいて、まだ始まっていない「止める」依頼の数。モデルの読み込みで起動は長く待つ。 */
  private stopsWaiting = 0;

  constructor(private readonly deps: SupervisorDeps) {}

  /** 稼働中だが、自分で立てたコアではない（端末で動いていたコアに繋いだだけ）。 */
  get attached(): boolean {
    return this.status.state === "running" && this.process === null;
  }

  /** コアを使える状態にする。既に動いていればそれに繋ぎ、なければ立てる。 */
  start(): Promise<void> {
    return this.enqueue(() => this.startNow());
  }

  /** 自分で立てたコアを止める。繋いだだけのコアには触らない。 */
  stop(): Promise<void> {
    this.stopsWaiting++;
    return this.enqueue(() => this.stopNow());
  }

  restart(): Promise<void> {
    this.stopsWaiting++;
    return this.enqueue(async () => {
      await this.stopNow();
      await this.startNow();
    });
  }

  /**
   * 操作を 1 つずつ順に行う。
   *
   * 止めている途中に次の起動が始まると、コアが 2 つ立ち、互いのコンテナを消し合う。
   */
  private enqueue(operation: () => Promise<void>): Promise<void> {
    const done = this.queue.then(operation);
    this.queue = done.catch(() => {});
    return done;
  }

  private async startNow(): Promise<void> {
    this.requests++;
    this.revived = false;
    await this.launch();
  }

  private async stopNow(): Promise<void> {
    this.stopsWaiting--;
    this.requests++;
    const process = this.process;
    this.process = null;
    if (process !== null) {
      process.closeStdin();
      const finished = await Promise.race([
        process.exited.then(() => true),
        this.deps.sleep(STOP_TIMEOUT_MS).then(() => false),
      ]);
      if (!finished) process.kill();
    }
    this.set("stopped");
  }

  private async launch(): Promise<void> {
    this.set("starting");
    if (this.stopsWaiting > 0) return;
    if (await this.deps.isHealthy()) {
      this.set("running");
      return;
    }
    const process = this.deps.spawn();
    this.process = process;
    void process.exited.then(() => this.onExit(process));
    for (let waited = 0; waited < START_TIMEOUT_MS; waited += POLL_MS) {
      if (this.process !== process) return; // 待つ間に落ちた
      // 止める依頼が並んだら、待つのをやめて順番を譲る。立てたコアは、その依頼が止める。
      if (this.stopsWaiting > 0) return;
      if (await this.deps.isHealthy()) {
        this.set("running");
        return;
      }
      await this.deps.sleep(POLL_MS);
    }
    if (this.process !== process) return;
    this.process = null;
    process.kill();
    this.set("failed", "コアが時間内に起動しなかった。");
  }

  /** 頼んでいないのに終わったときの扱い。1 回だけ起こし直す。 */
  private onExit(process: CoreProcess): void {
    if (this.process !== process) return; // 自分で止めた
    this.process = null;
    if (this.revived) {
      this.set("failed", process.lastOutput() || "コアが続けて終了した。");
      return;
    }
    this.revived = true;
    // 起こし直しも列に並べる。順番が来るまでに人間が止めるか起動し直していたら、何もしない。
    const requests = this.requests;
    void this.enqueue(async () => {
      if (this.requests === requests) await this.launch();
    });
  }

  private set(state: CoreStatus["state"], note = ""): void {
    this.status = { state, note };
    this.deps.onChange(this.status);
  }
}
