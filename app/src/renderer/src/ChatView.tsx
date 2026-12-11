import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { timeline, type TimelineItem } from "../../core/timeline";
import type { ChatDetail } from "../../core/types";
import { Composer } from "./Composer";
import { STATE_LABELS } from "./labels";

const POLL_MS = 1000;

interface Props {
  /** 番号ならそのチャット、"new" なら新しいチャットの入力。 */
  selection: number | "new";
  /** コアが稼働中か。 */
  ready: boolean;
  onCreated(id: number): void;
}

/** 開いているチャットの中身と入力欄。中身は 1 秒ごとに読み直す。 */
export function ChatView({ selection, ready, onCreated }: Props) {
  const [chat, setChat] = useState<ChatDetail | null>(null);
  const [error, setError] = useState("");
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (selection === "new") return;
    let active = true;
    async function load() {
      const result = await window.poterie.getChat(Number(selection));
      if (!active) return;
      if (result.ok) setChat(result.value);
      setError(result.ok ? "" : result.error);
    }
    void load();
    const timer = setInterval(() => void load(), POLL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [selection]);

  const items = chat === null ? [] : timeline(chat);
  const working = chat?.state === "working";

  // 新しい発言や操作が増えたら、いちばん下まで送る。
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [items.length, working]);

  async function send(text: string): Promise<string | null> {
    if (selection === "new") {
      const result = await window.poterie.createChat(text);
      if (result.ok) onCreated(result.value);
      return result.ok ? null : result.error;
    }
    const result = await window.poterie.sendMessage(selection, text);
    if (result.ok && chat !== null) setChat({ ...chat, state: "working", note: "" });
    return result.ok ? null : result.error;
  }

  return (
    <>
      <section className="timeline">
        {selection === "new" && <p className="hint">頼みたいことを書いてください。</p>}
        {items.map((item, index) => (
          <Item key={index} item={item} />
        ))}
        {working && <p className="working">作業中…</p>}
        {chat !== null && (chat.state === "failed" || chat.state === "interrupted") && (
          <p className={`outcome ${chat.state}`}>
            {STATE_LABELS[chat.state]}
            {chat.note && `：${chat.note}`}
          </p>
        )}
        {error && <p className="error">{error}</p>}
        <div ref={bottom} />
      </section>
      <Composer
        disabled={!ready || working}
        placeholder={working ? "作業が終わるまでお待ちください" : "依頼を書く（Enter で送信、Shift+Enter で改行）"}
        onSend={send}
      />
    </>
  );
}

function Item({ item }: { item: TimelineItem }) {
  if (item.kind === "operation") {
    return (
      <details className={item.ok ? "operation" : "operation failed"}>
        <summary>
          {item.ok ? "✓" : "✗"} {item.summary}
        </summary>
        <pre>{item.detail || "（出力なし）"}</pre>
      </details>
    );
  }
  if (item.kind === "user") return <div className="message user">{item.text}</div>;
  // モデルの出力は信頼しない。react-markdown は生の HTML を描かない。
  return (
    <div className="message assistant">
      <Markdown>{item.text}</Markdown>
    </div>
  );
}
