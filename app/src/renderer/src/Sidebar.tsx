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
      <button className="new-chat" onClick={() => onSelect("new")}>
        ＋ 新しいチャット
      </button>
      <ul>
        {chats.map((chat) => (
          <li key={chat.id}>
            <button
              className={chat.id === selection ? "chat-row selected" : "chat-row"}
              onClick={() => onSelect(chat.id)}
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
