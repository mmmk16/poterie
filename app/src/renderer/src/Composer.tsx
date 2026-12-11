import { useState, type KeyboardEvent } from "react";

interface Props {
  disabled: boolean;
  placeholder: string;
  /** 送る。失敗したら理由を返し、成功したら null。 */
  onSend(text: string): Promise<string | null>;
  /** 渡すと、「送信」の場所に「中止」を出す。作業中に渡す。 */
  onStop?: () => void;
}

/** 入力欄。Enter で送り、Shift+Enter で改行する。 */
export function Composer({ disabled, placeholder, onSend, onStop }: Props) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  async function send() {
    const message = text.trim();
    if (!message || disabled || sending) return;
    setSending(true);
    const failure = await onSend(message);
    setSending(false);
    setError(failure ?? "");
    if (failure === null) setText("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // 日本語の変換を確定する Enter では送らない。
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    void send();
  }

  return (
    <div className="composer">
      {error && <div className="error">{error}</div>}
      <div className="composer-row">
        <textarea
          value={text}
          placeholder={placeholder}
          rows={3}
          autoFocus
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
        />
        {onStop ? (
          <button className="stop" onClick={onStop}>
            中止
          </button>
        ) : (
          <button onClick={() => void send()} disabled={disabled || sending || !text.trim()}>
            送信
          </button>
        )}
      </div>
    </div>
  );
}
