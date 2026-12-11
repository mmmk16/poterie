/** コアを実際のプロセスとして立てる。包まれていれば中の Python で、開発中は uv run で起動する。 */

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { delimiter, join } from "node:path";
import type { CoreProcess } from "./supervisor";

const KEPT_LINES = 20;
const SERVE = ["core", "serve", "--stop-on-stdin-close"];

/** コアの置き場。resources は包まれたアプリの資材の場所で、開発中は null。 */
export interface CoreLocation {
  resources: string | null;
  /** 開発中に使う、pyproject.toml のある場所。 */
  projectFolder: string;
}

/** コアの立て方。 */
export interface Launch {
  command: string;
  args: string[];
  cwd: string;
  env: Record<string, string | undefined>;
}

/** アプリとして起動されると PATH が通っていないことがあるので、よくある置き場所も見る。 */
export function usualFolders(home: string): string[] {
  return ["/opt/homebrew/bin", "/usr/local/bin", join(home, ".local", "bin")];
}

/** 実行ファイルを、PATH、決まった場所の順に探す。なければ null。 */
export function findExecutable(
  name: string,
  pathVariable: string | undefined,
  extraFolders: string[],
  exists: (path: string) => boolean = existsSync,
): string | null {
  const folders = [...(pathVariable ?? "").split(delimiter).filter(Boolean), ...extraFolders];
  return folders.map((folder) => join(folder, name)).find(exists) ?? null;
}

/** 子に渡す PATH。コアが呼ぶ docker と、docker が呼ぶ補助の道具が見つかるようにする。 */
export function searchPath(pathVariable: string | undefined, extraFolders: string[]): string {
  const folders = (pathVariable ?? "").split(delimiter).filter(Boolean);
  return [...new Set([...folders, ...extraFolders])].join(delimiter);
}

/** 最後の数行だけを返す。 */
export function tail(text: string, lines: number): string {
  return text.trimEnd().split("\n").slice(-lines).join("\n");
}

/** すぐ終わったことにするプロセス。起動すらできなかったときに使う。 */
function failed(reason: string): CoreProcess {
  return { closeStdin() {}, kill() {}, exited: Promise.resolve(), lastOutput: () => reason };
}

/** コアをどう立てるかを決める。立てられなければ、理由を返す。 */
export function coreLaunch(
  where: CoreLocation,
  env: Record<string, string | undefined>,
  home: string,
  exists: (path: string) => boolean = existsSync,
): Launch | { error: string } {
  const extra = usualFolders(home);
  const base = { ...env, PATH: searchPath(env.PATH, extra) };
  if (where.resources !== null) {
    return {
      command: join(where.resources, "python", "bin", "python3"),
      args: ["-m", "poterie", ...SERVE],
      cwd: home,
      env: {
        ...base,
        PYTHONPATH: join(where.resources, "core"),
        POTERIE_RESOURCES: where.resources,
        PYTHONDONTWRITEBYTECODE: "1",
      },
    };
  }
  const uv = findExecutable("uv", env.PATH, extra, exists);
  if (uv === null) return { error: "uv が見つからない。" };
  return { command: uv, args: ["run", "poterie", ...SERVE], cwd: where.projectFolder, env: base };
}

/** コアを立てる。 */
export function spawnCore(
  where: CoreLocation,
  env: Record<string, string | undefined>,
  home: string,
): CoreProcess {
  const launch = coreLaunch(where, env, home);
  if ("error" in launch) return failed(launch.error);

  // detached で自分の組を持たせ、強制終了のときに uv とコアをまとめて止められるようにする。
  const child = spawn(launch.command, launch.args, {
    cwd: launch.cwd,
    env: launch.env,
    stdio: ["pipe", "pipe", "pipe"],
    detached: true,
  });
  let output = "";
  const keep = (chunk: Buffer) => {
    output = tail(output + chunk.toString(), KEPT_LINES) + "\n";
  };
  child.stdout.on("data", keep);
  child.stderr.on("data", keep);
  child.stdin.on("error", () => {}); // 相手が先に終わっていても、閉じるときに落ちない
  const exited = new Promise<void>((resolve) => {
    child.once("exit", () => resolve());
    child.once("error", (error) => {
      output += `${error.message}\n`;
      resolve();
    });
  });
  return {
    closeStdin: () => child.stdin.end(),
    kill: () => {
      try {
        if (child.pid !== undefined) process.kill(-child.pid, "SIGKILL");
      } catch {
        // もう終わっている
      }
    },
    exited,
    lastOutput: () => output.trim(),
  };
}
