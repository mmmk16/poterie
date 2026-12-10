import { useEffect, useState } from "react";
import type { AppState } from "../../core/types";
import { ChatView } from "./ChatView";
import { Sidebar } from "./Sidebar";
import { StatusBanner } from "./StatusBanner";

/** いま開いているもの。番号ならそのチャット、"new" なら新しいチャットの入力。 */
export type Selection = number | "new";

const EMPTY: AppState = { core: { state: "starting", note: "" }, chats: [], toolboxNote: "", llmNote: "" };

export function App() {
  const [state, setState] = useState<AppState>(EMPTY);
  const [selection, setSelection] = useState<Selection>("new");

  useEffect(() => {
    void window.poterie.getState().then(setState);
    const stopState = window.poterie.onState(setState);
    const stopOpen = window.poterie.onOpenChat(setSelection); // 通知を押したとき
    return () => {
      stopState();
      stopOpen();
    };
  }, []);

  // メインプロセスに、いま見ているチャットを伝える。見えているものは通知しないため。
  useEffect(() => {
    window.poterie.setOpenChat(selection === "new" ? null : selection);
  }, [selection]);

  return (
    <div className="app">
      <Sidebar chats={state.chats} selection={selection} onSelect={setSelection} />
      <main className="main">
        <StatusBanner core={state.core} toolboxNote={state.toolboxNote} llmNote={state.llmNote} />
        <ChatView
          key={selection}
          selection={selection}
          ready={state.core.state === "running"}
          onCreated={setSelection}
        />
      </main>
    </div>
  );
}
