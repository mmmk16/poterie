import type { Chat } from "../../core/types";
import type { Selection } from "./App";
import { STATE_LABELS } from "./labels";

interface Props {
  chats: Chat[];
  selection: Selection;
  onSelect(selection: Selection): void;
}

/** チャットの一覧。題名と状態を並べる。 */
export function Sidebar({ chats, selection, onSelect }: Props) {
  return (
    <nav className="sidebar">
      <div className="sidebar-top">
        <button
          className="icon-button"
          title="新規チャット（⌘N）"
          aria-label="新規チャット"
          onClick={() => onSelect("new")}
        >
          <ComposeIcon />
        </button>
      </div>
      <ul>
        {chats.map((chat) => (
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
    </nav>
  );
}

/** 「書き始める」を表す記号（紙と鉛筆）。 */
function ComposeIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 17 17" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M8 3H4.5A1.5 1.5 0 0 0 3 4.5v8A1.5 1.5 0 0 0 4.5 14h8a1.5 1.5 0 0 0 1.5-1.5V9" />
      <path d="M12.6 2.4a1.4 1.4 0 0 1 2 2L9 10l-2.6.6L7 8z" />
    </svg>
  );
}
