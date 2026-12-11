/** コンテキストの使用量から、画面に出す割合と段階を決める。 */

import type { ContextUsage } from "./types";

/** 段階。caution で色を変えて知らせ、danger はあふれる手前。 */
export type ContextLevel = "normal" | "caution" | "danger";

// ツールの結果は 1 回で 1〜2 万トークンになりうるので、早めに知らせる。
const CAUTION = 0.7;
const DANGER = 0.9;

export function contextUsage(context: ContextUsage): { percent: number; level: ContextLevel } {
  const ratio = Math.min(context.used / context.limit, 1);
  const level = ratio >= DANGER ? "danger" : ratio >= CAUTION ? "caution" : "normal";
  return { percent: Math.round(ratio * 100), level };
}
