import { useEffect, useRef, useState } from "react";
import { currentProject, toggleCollapsed } from "../../core/projects";
import type { ContextUsage } from "../../core/types";
import { ChatView } from "./ChatView";
import { ContextMeter } from "./ContextMeter";
import { SecretIcon } from "./SecretIcon";
import { Sidebar } from "./Sidebar";
import { StatusBanner } from "./StatusBanner";
import { useAppState } from "./useAppState";

/** いま開いているもの。番号ならそのチャット、"new" なら新しいチャットの入力。 */
export type Selection = number | "new";

const PROJECT_KEY = "project";
const COLLAPSED_KEY = "collapsed-projects";

function remembered(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function remember(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // 覚えられなくても、次は最初の状態で開くだけ
  }
}

/** 閉じていたプロジェクトの id。HIG：開け閉めの状態は、次に開いたときも保つ。 */
function rememberedCollapsed(): string[] {
  try {
    const value: unknown = JSON.parse(remembered(COLLAPSED_KEY) ?? "[]");
    return Array.isArray(value) ? value.map(String) : [];
  } catch {
    return [];
  }
}

/** メインウィンドウ。左にプロジェクトとそのチャットの一覧、右に会話。 */
export function App() {
  const state = useAppState();
  const [selection, setSelection] = useState<Selection>("new");
  // 新しいチャットを作る先のプロジェクト。開いているチャットがあれば、そのプロジェクト。
  const [wantedProject, setWantedProject] = useState<string | null>(() => remembered(PROJECT_KEY));
  const [collapsed, setCollapsed] = useState<string[]>(rememberedCollapsed);
  const openProject = state.chats.find((chat) => chat.id === selection)?.project_id ?? null;
  const projectId = currentProject(state.projects, openProject ?? wantedProject);
  const chatsRef = useRef(state.chats); // 通知から開くとき、そのチャットのプロジェクトを調べる
  chatsRef.current = state.chats;
  const [sidebarVisible, setSidebarVisible] = useState(true);
  const [context, setContext] = useState<ContextUsage | null>(null); // 開いているチャットの使用量

  useEffect(() => {
    const stops = [
      // 通知を押したとき。そのチャットのプロジェクトに切り替えて開く。
      window.poterie.onOpenChat((id) => {
        const chat = chatsRef.current.find((candidate) => candidate.id === id);
        if (chat !== undefined) expand(chat.project_id); // 閉じていても、開いたチャットが一覧に見えるようにする
        setSelection(id);
      }),
      // 足したプロジェクトで、すぐに書き始められるようにする。
      window.poterie.onProjectAdded((id) => {
        expand(id);
        newChatIn(id);
      }),
      // メニューの「新規チャット」
      window.poterie.onNewChat((project) => {
        if (project === undefined) setSelection("new");
        else newChatIn(project); // プロジェクトの行のメニューから
      }),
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
    window.poterie.setOpenChat(typeof selection === "number" ? selection : null);
  }, [selection]);

  // メニューバーの「プロジェクトを削除…」が、いまのプロジェクトを対象にできるようにする。
  useEffect(() => {
    window.poterie.setCurrentProject(projectId);
  }, [projectId]);

  function newChatIn(id: string) {
    setWantedProject(id);
    setSelection("new");
    remember(PROJECT_KEY, id);
  }

  function saveCollapsed(next: string[]) {
    setCollapsed(next);
    remember(COLLAPSED_KEY, JSON.stringify(next));
  }

  function expand(id: string) {
    setCollapsed((current) => {
      const next = current.filter((other) => other !== id);
      remember(COLLAPSED_KEY, JSON.stringify(next));
      return next;
    });
  }

  function toggle(id: string, all: boolean) {
    const ids = state.projects.map((candidate) => candidate.id);
    saveCollapsed(toggleCollapsed(collapsed, id, all, ids));
  }

  // 開いたチャットのプロジェクトを覚える。⌘N は、最後に使ったプロジェクトに作る。
  useEffect(() => {
    if (openProject !== null) {
      setWantedProject(openProject);
      remember(PROJECT_KEY, openProject);
    }
  }, [openProject]);

  const project = state.projects.find((candidate) => candidate.id === projectId);
  const open = state.chats.find((chat) => chat.id === selection);
  // 新しいチャットと、作った直後でまだ一覧にないチャットは、作る先のプロジェクトで決まる。
  // 一覧の読み直し（2 秒おき）を待たずに、印を出し続ける。
  const secret = (open?.secret ?? project?.secret) === true;
  const title = selection === "new" ? "新規チャット" : (open?.title ?? "");

  return (
    <div className={sidebarVisible ? "app" : "app sidebar-hidden"}>
      {sidebarVisible && (
        <Sidebar
          projects={state.projects}
          chats={state.chats}
          collapsed={collapsed}
          projectId={projectId}
          selection={selection}
          onSelect={setSelection}
          onNewChat={newChatIn}
          onToggle={toggle}
        />
      )}
      <main className="main">
        <header className="titlebar">
          <span className="titlebar-title">
            {title}
            {/* 新しいチャットは、どのプロジェクトに作るかを見せる。 */}
            {typeof selection !== "number" && project !== undefined && (
              <span className="titlebar-project">{project.name}</span>
            )}
          </span>
          {secret && (
            <span className="secret-mark" title="記録に残りません。削除するか、アプリを終了すると消えます。">
              <SecretIcon size={14} />
              シークレット
            </span>
          )}
          {context !== null && <ContextMeter context={context} />}
        </header>
        <StatusBanner core={state.core} toolboxNote={project?.note ?? ""} llmNote={state.llmNote} />
        <ChatView
          key={selection}
          selection={selection}
          projectId={projectId}
          secret={secret}
          ready={state.core.state === "running"}
          onCreated={setSelection}
          onContext={setContext}
        />
      </main>
    </div>
  );
}
