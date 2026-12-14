import { MarkdownText } from "./MarkdownText";
import { useEffect, useRef, useState, type UIEvent } from "react";
import { timeline, type TimelineItem } from "../../core/timeline";
import type { ChatDetail, ContextUsage } from "../../core/types";
import type { Selection } from "./App";
import { Composer } from "./Composer";
import { STATE_LABELS } from "./labels";

const POLL_MS = 1000;
const NEAR_BOTTOM_PX = 40;
const WORKING_POLL_MS = 250; // 作業中は、答えが伸びるのが見えるように短くする

interface Props {
  /** 番号ならそのチャット、"new" なら新しいチャットの入力。 */
  selection: Selection;
  /** 新しいチャットを作るプロジェクト。 */
  projectId: string;
  /** シークレットなプロジェクトか。新しいチャットの入力に、残らない旨を出す。 */
  secret: boolean;
  /** コアが稼働中か。 */
  ready: boolean;
  onCreated(id: number): void;
  /** コンテキストの使用量が分かった・変わった。題名の帯に出す。 */
  onContext(context: ContextUsage | null): void;
}

/** 開いているチャットの中身と入力欄。中身は 1 秒ごとに読み直す。 */
export function ChatView({ selection, projectId, secret, ready, onCreated, onContext }: Props) {
  const [chat, setChat] = useState<ChatDetail | null>(null);
  const [error, setError] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const following = useRef(true); // いちばん下を見ているか。上を読み返している間は、引き戻さない

  useEffect(() => {
    if (typeof selection !== "number") return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      const result = await window.poterie.getChat(Number(selection));
      if (!active) return;
      if (result.ok) setChat(result.value);
      setError(result.ok ? "" : result.error);
      const working = result.ok && result.value.state === "working";
      timer = setTimeout(() => void load(), working ? WORKING_POLL_MS : POLL_MS);
    }
    void load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [selection]);

  const items = chat === null ? [] : timeline(chat);
  const working = chat?.state === "working";

  const progress = chat?.progress ?? null;
  const context = chat?.context ?? null;

  useEffect(() => {
    onContext(context === null ? null : { used: context.used, limit: context.limit });
  }, [context?.used, context?.limit]);

  // 新しい発言や操作が増えたら、また途中の答えが伸びたら、いちばん下まで送る。
  useEffect(() => {
    if (following.current) bottom.current?.scrollIntoView({ block: "end" });
  }, [items.length, working, progress?.text.length, progress?.activity]);

  function onScroll(event: UIEvent<HTMLElement>) {
    const view = event.currentTarget;
    following.current = view.scrollHeight - view.scrollTop - view.clientHeight < NEAR_BOTTOM_PX;
  }

  async function send(text: string): Promise<string | null> {
    following.current = true; // 送ったら、答えが出るところを見せる
    if (typeof selection !== "number") {
      const result = await window.poterie.createChat(text, projectId);
      if (result.ok) onCreated(result.value);
      return result.ok ? null : result.error;
    }
    const result = await window.poterie.sendMessage(selection, text);
    if (result.ok && chat !== null) setChat({ ...chat, state: "working", note: "" });
    return result.ok ? null : result.error;
  }

  async function stop() {
    if (typeof selection !== "number" || !working) return;
    const result = await window.poterie.stopChat(selection);
    setError(result.ok ? "" : result.error);
  }

  // メニューの「中止」（⌘.）。いつも最新の stop を呼ぶ。
  const stopRef = useRef(stop);
  stopRef.current = stop;
  useEffect(() => window.poterie.onStopRequested(() => void stopRef.current()), []);

  return (
    <>
      <section className="timeline" onScroll={onScroll}>
        {selection === "new" && <p className="hint">頼みたいことを書いてください。</p>}
        {selection === "new" && secret && (
          <p className="hint">
            シークレットなプロジェクト：会話は記録に残りません。削除するか、アプリを終了すると消えます。
            <br />
            ツールが作ったファイルは残ります。このプロジェクトには、覚え書き（memory.md）がありません。
          </p>
        )}
        {items.map((item, index) => (
          <Item key={index} item={item} />
        ))}
        {working && <p className="working">{progress?.activity || "作業中…"}</p>}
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
        onStop={working ? stop : undefined}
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
  if (item.kind === "trim") {
    const text = "ここより前の道具の結果は、モデルに渡していません（コンテキストを空けるため）";
    if (!item.notes) return <p className="trim">{text}</p>;
    return (
      <details className="trim">
        <summary>{text}。モデルが書いた引き継ぎを見る</summary>
        <MarkdownText text={item.notes} />
      </details>
    );
  }
  if (item.kind === "reading") {
    return (
      <>
        {item.files.map((file) => (
          <p key={file.text} className={file.complete ? "reading" : "reading partial"}>
            📄 {file.text}
          </p>
        ))}
      </>
    );
  }
  if (item.kind === "user") return <div className="message user">{item.text}</div>;
  return (
    <div className="message assistant">
      <MarkdownText text={item.text} />
    </div>
  );
}
