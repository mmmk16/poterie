import { useState, type KeyboardEvent } from "react";

interface Props {
  items: string[];
  onChange(items: string[]): void;
  /** 何もないときに出す一言。 */
  empty: string;
  /** 「＋」「−」のツールチップ。HIG に従い、ボタンに文字は書かない。 */
  addTip: string;
  removeTip: string;
  /** 渡すと、「＋」で選択画面を出す。選ばれた値を返し、やめたら null。渡さなければ、入力の行を出す。 */
  pick?: () => Promise<string | null>;
  placeholder?: string;
}

/** 文字列の一覧。行を選び、下の「＋」「−」で足す・除く。macOS の設定にある表と同じ形。 */
export function ListEditor({ items, onChange, empty, addTip, removeTip, pick, placeholder }: Props) {
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState<string | null>(null); // 入力中の行。null なら出していない

  function add(value: string | null) {
    const item = value?.trim();
    if (item && !items.includes(item)) onChange([...items, item]);
  }

  function remove() {
    if (selected === null) return;
    onChange(items.filter((item) => item !== selected));
    setSelected(null);
  }

  function commit() {
    add(draft);
    setDraft(null);
  }

  function onDraftKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter") commit();
    if (event.key === "Escape") setDraft(null);
  }

  function onRowKey(event: KeyboardEvent<HTMLLIElement>) {
    if (event.key === "Delete" || event.key === "Backspace") remove();
  }

  return (
    <div className="table">
      <ul role="listbox">
        {items.length === 0 && draft === null && <li className="empty">{empty}</li>}
        {items.map((item) => (
          <li
            key={item}
            role="option"
            aria-selected={item === selected}
            tabIndex={0}
            className={item === selected ? "row selected" : "row"}
            onClick={() => setSelected(item)}
            onFocus={() => setSelected(item)}
            onKeyDown={onRowKey}
          >
            {item}
          </li>
        ))}
        {draft !== null && (
          <li className="row editing">
            <input
              type="text"
              autoFocus
              value={draft}
              placeholder={placeholder}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onDraftKey}
              onBlur={commit}
            />
          </li>
        )}
      </ul>
      <div className="table-buttons">
        <button
          title={addTip}
          aria-label={addTip}
          onClick={async () => (pick ? add(await pick()) : setDraft(""))}
        >
          ＋
        </button>
        <button title={removeTip} aria-label={removeTip} disabled={selected === null} onClick={remove}>
          −
        </button>
      </div>
    </div>
  );
}
