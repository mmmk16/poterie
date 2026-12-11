import { useEffect, useState } from "react";
import type { ContextUsage } from "../../core/types";
import { ChatView } from "./ChatView";
import { ContextMeter } from "./ContextMeter";
import { Sidebar } from "./Sidebar";
import { StatusBanner } from "./StatusBanner";
import { useAppState } from "./useAppState";

/** いま開いているもの。番号ならそのチャット、"new" なら新しいチャットの入力。 */
export type Selection = number | "new";

/** メインウィンドウ。左にチャットの一覧、右に会話。 */
export function App() {
  const state = useAppState();
  const [selection, setSelection] = useState<Selection>("new");
  const [sidebarVisible, setSidebarVisible] = useState(true);
  const [context, setContext] = useState<ContextUsage | null>(null); // 開いているチャットの使用量

  useEffect(() => {
    const stops = [
      window.poterie.onOpenChat(setSelection), // 通知を押したとき
      window.poterie.onNewChat(() => setSelection("new")), // メニューの「新規チャット」
      // 開いていたチャットが削除されたら、新しいチャットの入力に戻す。
      window.poterie.onChatDeleted((id) =>
        setSelection((current) => (current === id ? "new" : current)),
      ),
      window.poterie.onSidebar(setSidebarVisible), // メニューの「サイドバーを隠す／表示」
    ];
    return () => stops.forEach((stop) => stop());
  }, []);

  // メインプロセスに、いま見ているチャットを伝える。見えているものは通知しないため。
  useEffect(() => {
    window.poterie.setOpenChat(selection === "new" ? null : selection);
  }, [selection]);

  const title =
    selection === "new"
      ? "新規チャット"
      : (state.chats.find((chat) => chat.id === selection)?.title ?? "");

  return (
    <div className={sidebarVisible ? "app" : "app sidebar-hidden"}>
      {sidebarVisible && (
        <Sidebar chats={state.chats} selection={selection} onSelect={setSelection} />
      )}
      <main className="main">
        <header className="titlebar">
          <span className="titlebar-title">{title}</span>
          {context !== null && <ContextMeter context={context} />}
        </header>
        <StatusBanner core={state.core} toolboxNote={state.toolboxNote} llmNote={state.llmNote} />
        <ChatView
          key={selection}
          selection={selection}
          ready={state.core.state === "running"}
          onCreated={setSelection}
          onContext={setContext}
        />
      </main>
    </div>
  );
}
