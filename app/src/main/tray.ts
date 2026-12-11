/** メニューバーの常駐部分。ウィンドウを閉じても残り、作業中の数を見せる。 */

import { Menu, Tray, nativeImage } from "electron";
import type { AppState, CoreStatus } from "../core/types";
import { trayTitle, waitingCount, workingCount } from "../core/watcher";

const CORE_LABELS: Record<CoreStatus["state"], string> = {
  starting: "コア：起動中",
  running: "コア：稼働中",
  stopped: "コア：停止",
  failed: "コア：失敗",
};

export interface TrayActions {
  open(): void;
  openSettings(): void;
  restartCore(): void;
  quit(): void;
}

/** メニューバーに置く。返り値に状態を渡すと、表示を更新する。 */
export function createTray(actions: TrayActions, imagePath: string): (state: AppState) => void {
  // 名前が Template で終わる絵は、macOS がメニューバーの明暗に合わせて塗る。絵がなければ文字で出す。
  const image = nativeImage.createFromPath(imagePath);
  const tray = new Tray(image);
  return (state) => {
    const working = workingCount(state.chats);
    tray.setTitle(trayTitle(state.chats, !image.isEmpty()));
    tray.setContextMenu(
      Menu.buildFromTemplate([
        { label: "ウィンドウを開く", click: actions.open },
        { type: "separator" },
        { label: CORE_LABELS[state.core.state], enabled: false },
        { label: `作業中のチャット：${working}`, enabled: false },
        { label: `質問待ちのチャット：${waitingCount(state.chats)}`, enabled: false },
        { label: "コアを再起動", click: actions.restartCore },
        { type: "separator" },
        { label: "設定…", click: actions.openSettings },
        { label: "終了", click: actions.quit },
      ]),
    );
  };
}
