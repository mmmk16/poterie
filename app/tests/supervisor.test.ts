import { expect, test } from "vitest";
import { STOP_TIMEOUT_MS, Supervisor, type CoreProcess } from "../src/core/supervisor";
import type { CoreStatus } from "../src/core/types";

/** 偽のコア。closeStdin で素直に終わるかどうかを選べる。 */
class FakeProcess implements CoreProcess {
  stdinClosed = false;
  killed = false;
  finished = false;
  exited: Promise<void>;
  private resolve!: () => void;

  constructor(
    private readonly obedient = true,
    private readonly output = "",
  ) {
    this.exited = new Promise((resolve) => (this.resolve = resolve));
  }

  private finish() {
    this.finished = true;
    this.resolve();
  }

  closeStdin() {
    this.stdinClosed = true;
    if (this.obedient) this.finish();
  }

  kill() {
    this.killed = true;
    this.finish();
  }

  crash() {
    this.finish();
  }

  lastOutput() {
    return this.output;
  }
}

/** 偽の環境。立てたコアは、生きている間だけ応える。external は、よそで動いているコア。 */
function world(processes: FakeProcess[] = []) {
  const state = {
    external: false,
    healthyAfterSpawn: true,
    mostAlive: 0,
    spawned: [] as FakeProcess[],
    statuses: [] as CoreStatus[],
    longWaitsExpire: false,
  };
  const alive = () => state.spawned.filter((process) => !process.finished);
  const supervisor = new Supervisor({
    spawn: () => {
      const process = processes.shift() ?? new FakeProcess();
      state.spawned.push(process);
      state.mostAlive = Math.max(state.mostAlive, alive().length);
      return process;
    },
    // 片付けを始めたコアは、もう応えない。
    isHealthy: async () =>
      state.external ||
      (state.healthyAfterSpawn && alive().some((process) => !process.stdinClosed)),
    // 短い待ちはすぐ明ける。停止を待つ長い待ちは、明けるかどうかを選ぶ。
    sleep: (ms) =>
      ms < STOP_TIMEOUT_MS || state.longWaitsExpire ? Promise.resolve() : new Promise(() => {}),
    onChange: (status) => state.statuses.push(status),
  });
  return { state, supervisor };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const states = (statuses: CoreStatus[]) => statuses.map((status) => status.state);

test("コアを立て、応えるようになったら稼働中", async () => {
  const { state, supervisor } = world();

  await supervisor.start();

  expect(state.spawned).toHaveLength(1);
  expect(states(state.statuses)).toEqual(["starting", "running"]);
});

test("既に動いているコアがあれば、立てずに繋ぐ。止めもしない", async () => {
  const { state, supervisor } = world();
  state.external = true;

  await supervisor.start();
  await supervisor.stop();

  expect(state.spawned).toHaveLength(0);
  expect(supervisor.status.state).toBe("stopped");
});

test("時間内に応えなければ、止めて失敗にする", async () => {
  const { state, supervisor } = world();
  state.healthyAfterSpawn = false;

  await supervisor.start();

  expect(state.spawned[0].killed).toBe(true);
  expect(supervisor.status.state).toBe("failed");
});

test("止めるときは標準入力を閉じ、終わるのを待つ", async () => {
  const { state, supervisor } = world();
  await supervisor.start();

  await supervisor.stop();

  expect(state.spawned[0].stdinClosed).toBe(true);
  expect(state.spawned[0].killed).toBe(false);
  expect(supervisor.status.state).toBe("stopped");
});

test("待っても終わらなければ強制終了する", async () => {
  const { state, supervisor } = world([new FakeProcess(false)]);
  state.longWaitsExpire = true;
  await supervisor.start();

  await supervisor.stop();

  expect(state.spawned[0].killed).toBe(true);
});

test("落ちたら 1 回だけ起こし直す", async () => {
  const { state, supervisor } = world();
  await supervisor.start();

  state.spawned[0].crash();
  await settle();

  expect(state.spawned).toHaveLength(2);
  expect(supervisor.status.state).toBe("running");
});

test("続けて落ちたら起こし直さず、最後の出力を理由にして失敗にする", async () => {
  const { state, supervisor } = world([new FakeProcess(), new FakeProcess(true, "docker がない")]);
  await supervisor.start();

  state.spawned[0].crash();
  await settle();
  state.spawned[1].crash();
  await settle();

  expect(state.spawned).toHaveLength(2);
  expect(supervisor.status).toEqual({ state: "failed", note: "docker がない" });
});

test("自分で止めたときは、起こし直さない", async () => {
  const { state, supervisor } = world();
  await supervisor.start();

  await supervisor.stop();
  await settle();

  expect(state.spawned).toHaveLength(1);
  expect(supervisor.status.state).toBe("stopped");
});

test("再起動は、止めてから立て直す。起こし直しの回数も戻る", async () => {
  const { state, supervisor } = world();
  await supervisor.start();
  state.spawned[0].crash();
  await settle();

  await supervisor.restart();
  state.spawned[2].crash();
  await settle();

  expect(state.spawned[1].stdinClosed).toBe(true);
  expect(state.spawned).toHaveLength(4);
  expect(supervisor.status.state).toBe("running");
});

test("操作が重なっても、コアを同時に 2 つ立てない", async () => {
  const { state, supervisor } = world([new FakeProcess(false)]);
  await supervisor.start();

  const first = supervisor.restart();
  const second = supervisor.restart();
  await settle();
  expect(state.spawned).toHaveLength(1); // 最初のコアが終わるのを待っている
  state.spawned[0].crash();
  await Promise.all([first, second]);

  expect(state.mostAlive).toBe(1);
  expect(supervisor.status.state).toBe("running");
});

test("落ちたあとに止めたら、起こし直さない", async () => {
  const { state, supervisor } = world();
  await supervisor.start();

  state.spawned[0].crash();
  await supervisor.stop();
  await settle();

  expect(state.spawned).toHaveLength(1);
  expect(supervisor.status.state).toBe("stopped");
});

test("立てた直後に落ちても、起こし直して稼働中になる", async () => {
  const dead = new FakeProcess();
  dead.crash();
  const { state, supervisor } = world([dead]);

  await supervisor.start();
  await settle();

  expect(state.spawned).toHaveLength(2);
  expect(supervisor.status.state).toBe("running");
});

test("起動を待っている途中でも、止める依頼はすぐ効く", async () => {
  const { state, supervisor } = world();
  state.healthyAfterSpawn = false;

  const starting = supervisor.start();
  const stopping = supervisor.stop();
  await Promise.all([starting, stopping]);

  expect(state.spawned.every((process) => !process.killed)).toBe(true);
  expect(supervisor.status.state).toBe("stopped");
});

test("繋いだだけのコアと、自分で立てたコアを見分けられる", async () => {
  const own = world();
  await own.supervisor.start();
  const borrowed = world();
  borrowed.state.external = true;
  await borrowed.supervisor.start();

  expect(own.supervisor.attached).toBe(false);
  expect(borrowed.supervisor.attached).toBe(true);
});
