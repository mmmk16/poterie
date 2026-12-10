/** 接続情報ファイル。コアが決めたポートとトークンを読む。 */

import { readFileSync } from "node:fs";
import { join } from "node:path";

export interface Connection {
  port: number;
  token: string;
}

/** 接続情報ファイルの場所。コア（config.py）と同じ決め方をする。 */
export function connectionPath(env: Record<string, string | undefined>, home: string): string {
  return join(env.POTERIE_HOME || join(home, ".poterie"), "connection.json");
}

/** 接続情報を読む。ファイルがない、または読めない形なら null。 */
export function readConnection(path: string): Connection | null {
  try {
    const { port, token } = JSON.parse(readFileSync(path, "utf8"));
    return typeof port === "number" && typeof token === "string" ? { port, token } : null;
  } catch {
    return null;
  }
}
