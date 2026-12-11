import { useEffect, useState } from "react";
import type { AppState } from "../../core/types";

const EMPTY: AppState = {
  core: { state: "starting", note: "" },
  chats: [],
  toolboxNote: "",
  llmNote: "",
};

/** メインプロセスが持つ状態を受け取り続ける。どちらのウィンドウでも使う。 */
export function useAppState(): AppState {
  const [state, setState] = useState<AppState>(EMPTY);
  useEffect(() => {
    void window.poterie.getState().then(setState);
    return window.poterie.onState(setState);
  }, []);
  return state;
}
