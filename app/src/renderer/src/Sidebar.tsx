import { groupByProject } from "../../core/projects";
import type { Chat, Project } from "../../core/types";
import { waitingCount, workingCount } from "../../core/watcher";
import type { Selection } from "./App";
import { STATE_LABELS } from "./labels";
import { SecretIcon } from "./SecretIcon";

interface Props {
  projects: Project[];
  chats: Chat[];
  /** 閉じているプロジェクトの id。 */
  collapsed: string[];
  /** 新しいチャットを作る先のプロジェクト。 */
  projectId: string;
  selection: Selection;
  onSelect(selection: Selection): void;
  /** そのプロジェクトで、新しいチャットの入力を開く。 */
  onNewChat(projectId: string): void;
  /** プロジェクトを開け閉めする。all が真なら、すべてを同じ向きに。 */
  onToggle(projectId: string, all: boolean): void;
}

/**
 * プロジェクトと、その中のチャットの一覧。
 *
 * HIG：サイドバーの階層は 2 段まで。まとまりは、頭の三角で開け閉めする。
 * 三角は、閉じているときは内向き（右）、開いているときは下を向く。
 */
export function Sidebar(props: Props) {
  const { projects, chats, collapsed, projectId, selection, onSelect, onNewChat, onToggle } = props;
  return (
    <nav className="sidebar">
      {/* HIG：大事な操作は、サイドバーの下端に置かない。上の帯に置く。 */}
      <div className="sidebar-top">
        <button
          className="icon-button"
          title="新規プロジェクト…"
          aria-label="新規プロジェクト"
          onClick={() => window.poterie.addProject()}
        >
          <FolderPlusIcon />
        </button>
        <button
          className="icon-button"
          title="新規チャット（⌘N）"
          aria-label="新規チャット"
          onClick={() => onSelect("new")}
        >
          <ComposeIcon />
        </button>
      </div>
      <ul className="outline">
        {groupByProject(projects, chats).map((group) => {
          const { project } = group;
          const open = !collapsed.includes(project.id);
          // 新しいチャットの入力を開いているときは、どのプロジェクトに作るかを示す。
          const target = typeof selection !== "number" && project.id === projectId;
          return (
            <li key={project.id}>
              <div
                className={target ? "project-row target" : "project-row"}
                onContextMenu={(event) => {
                  event.preventDefault();
                  window.poterie.showProjectMenu(project.id); // 「新規チャット」「削除…」
                }}
              >
                <button
                  className="project-toggle"
                  aria-expanded={open}
                  title={open ? "チャットを隠す" : "チャットを表示"}
                  onClick={(event) => onToggle(project.id, event.altKey)}
                >
                  <Triangle open={open} />
                  <span className="project-name">{project.name}</span>
                  {project.secret && (
                    <span className="secret-row-mark" title="シークレット：チャットは記録に残りません">
                      <SecretIcon size={12} />
                    </span>
                  )}
                </button>
                {!open && <Activity chats={group.chats} />}
                <button
                  className="icon-button add-chat"
                  title={`「${project.name}」に新規チャット`}
                  aria-label={`「${project.name}」に新規チャット`}
                  onClick={() => onNewChat(project.id)}
                >
                  <ComposeIcon size={14} />
                </button>
              </div>
              {open && (
                <ul>
                  {group.chats.length === 0 && <li className="no-chats">チャットはありません</li>}
                  {group.chats.map((chat) => (
                    <li key={chat.id}>
                      <button
                        className={chat.id === selection ? "chat-row selected" : "chat-row"}
                        onClick={() => onSelect(chat.id)}
                        onContextMenu={(event) => {
                          event.preventDefault();
                          window.poterie.showChatMenu(chat.id); // 「削除…」
                        }}
                      >
                        <span className="chat-title">{chat.title}</span>
                        <span className={`badge ${chat.state}`}>{STATE_LABELS[chat.state]}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** 閉じたプロジェクトの中で起きていること。隠れていても、作業中と質問待ちには気づけるようにする。 */
function Activity({ chats }: { chats: Chat[] }) {
  const working = workingCount(chats);
  const waiting = waitingCount(chats);
  if (working === 0 && waiting === 0) return null;
  const parts = [working > 0 ? `作業中 ${working}` : "", waiting > 0 ? `質問待ち ${waiting}` : ""];
  return <span className="badge working">{parts.filter(Boolean).join("・")}</span>;
}

/** 開け閉めの三角。閉じているときは右、開いているときは下を向く。 */
function Triangle({ open }: { open: boolean }) {
  return (
    <svg className={open ? "triangle open" : "triangle"} width="9" height="9" viewBox="0 0 9 9" aria-hidden="true">
      <path d="M2.5 1 7 4.5 2.5 8z" fill="currentColor" />
    </svg>
  );
}

/** 「書き始める」を表す記号（紙と鉛筆）。 */
function ComposeIcon({ size = 17 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 17 17" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M8 3H4.5A1.5 1.5 0 0 0 3 4.5v8A1.5 1.5 0 0 0 4.5 14h8a1.5 1.5 0 0 0 1.5-1.5V9" />
      <path d="M12.6 2.4a1.4 1.4 0 0 1 2 2L9 10l-2.6.6L7 8z" />
    </svg>
  );
}

/** 「プロジェクトを足す」を表す記号（フォルダと＋）。 */
function FolderPlusIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 17 17" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M2 5.2A1.2 1.2 0 0 1 3.2 4h3l1.4 1.6h6.2A1.2 1.2 0 0 1 15 6.8v5.5a1.2 1.2 0 0 1-1.2 1.2H3.2A1.2 1.2 0 0 1 2 12.3z" />
      <path d="M8.5 8v3.4M6.8 9.7h3.4" />
    </svg>
  );
}
