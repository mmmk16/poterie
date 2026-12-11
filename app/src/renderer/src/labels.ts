import type { ChatState, CoreStatus } from "../../core/types";

export const STATE_LABELS: Record<ChatState, string> = {
  working: "作業中",
  waiting: "質問待ち",
  done: "完了",
  interrupted: "中断",
  failed: "失敗",
};

export const CORE_LABELS: Record<CoreStatus["state"], string> = {
  starting: "コアを起動しています…（モデルの読み込みに時間がかかることがあります）",
  running: "稼働中",
  stopped: "コアは止まっています。",
  failed: "コアを起動できませんでした。",
};
