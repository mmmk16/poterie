import { useEffect, useRef, useState, type ReactNode } from "react";
import type { LlmSettings, Settings } from "../../core/types";
import { GeneralPane } from "./GeneralPane";
import { ListEditor } from "./ListEditor";
import { useAppState } from "./useAppState";

const BLOCKED_POLL_MS = 3000;
const PANE_KEY = "settings-pane";

type Pane = "general" | "permissions" | "llm";
const PANES: { id: Pane; label: string }[] = [
  { id: "general", label: "一般" },
  { id: "permissions", label: "許可" },
  { id: "llm", label: "推論サーバ" },
];

/** 数で書く項目。step は入力欄の刻み。 */
const NUMBER_FIELDS: { key: keyof LlmSettings; label: string; step: number; hint: string }[] = [
  { key: "context", label: "コンテキスト", step: 1024, hint: "トークン数。大きいほどメモリを使います" },
  { key: "temperature", label: "temperature", step: 0.1, hint: "0〜2" },
  { key: "top_p", label: "top_p", step: 0.05, hint: "0 より大きく 1 以下" },
  { key: "top_k", label: "top_k", step: 1, hint: "0 で無効" },
  { key: "presence_penalty", label: "presence_penalty", step: 0.1, hint: "-2〜2" },
];

/** 最後に開いていたペイン。HIG：設定ウィンドウは、最後に見たペインで開く。 */
function rememberedPane(): Pane {
  try {
    const remembered = localStorage.getItem(PANE_KEY);
    return PANES.find((pane) => pane.id === remembered)?.id ?? "general";
  } catch {
    return "general";
  }
}

/** 設定ウィンドウ。許可（フォルダと宛先）と推論サーバの設定を見て、変える。反映はコアの再起動で行う。 */
export function SettingsWindow() {
  const { core } = useAppState();
  const [pane, setPane] = useState<Pane>(rememberedPane);
  const [saved, setSaved] = useState<Settings | null>(null); // config.toml にある値
  const [draft, setDraft] = useState<Settings | null>(null); // 画面で編集中の値
  const [blocked, setBlocked] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const restarting = useRef(false);
  const running = core.state === "running";

  // HIG：ウィンドウの題名は、開いているペインの名前にする。
  useEffect(() => {
    document.title = PANES.find((item) => item.id === pane)!.label;
    try {
      localStorage.setItem(PANE_KEY, pane);
    } catch {
      // 覚えられなくても、次は最初のペインで開くだけ
    }
  }, [pane]);

  // 稼働中になるたびに読み直す。再起動のあとは、ここで新しい値に揃う。
  useEffect(() => {
    if (!running) return;
    let active = true;
    void (async () => {
      const settings = await window.poterie.getSettings();
      if (!active) return;
      if (settings.ok) {
        setSaved(settings.value);
        setDraft(settings.value);
      } else {
        setError(settings.error);
      }
      if (restarting.current) {
        restarting.current = false;
        setMessage("反映しました。");
      }
    })();
    return () => {
      active = false;
    };
  }, [running]);

  // 塞がれた宛先は、拒否の記録に出るまで数秒遅れる。開いている間は読み直す。
  // 設定の値は読み直さない。編集中の内容が消えてしまう。
  useEffect(() => {
    if (!running) return;
    let active = true;
    async function load() {
      const hosts = await window.poterie.getBlockedHosts();
      if (active && hosts.ok) setBlocked(hosts.value);
    }
    void load();
    const timer = setInterval(() => void load(), BLOCKED_POLL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [running]);

  const toolbar = (
    <header className="pane-bar">
      {PANES.map((item) => (
        <button
          key={item.id}
          className={item.id === pane ? "pane-button selected" : "pane-button"}
          aria-pressed={item.id === pane}
          onClick={() => setPane(item.id)}
        >
          {PANE_ICONS[item.id]}
          {item.label}
        </button>
      ))}
    </header>
  );

  // 「一般」はコアの設定を使わないので、コアが止まっていても出す。
  if (pane === "general") {
    return (
      <div className="settings">
        {toolbar}
        <section className="pane">
          <GeneralPane />
        </section>
      </div>
    );
  }

  if (draft === null || saved === null) {
    return (
      <div className="settings">
        {toolbar}
        <section className="pane">
          <p className={error ? "error" : "secondary"}>
            {error || "コアが稼働中になると、設定を読み込みます。"}
          </p>
        </section>
      </div>
    );
  }

  const changed = JSON.stringify(draft) !== JSON.stringify(saved);
  const update = (change: Partial<Settings>) => setDraft({ ...draft, ...change });
  const updateLlm = (change: Partial<LlmSettings>) => update({ llm: { ...draft.llm, ...change } });
  const notAllowedYet = blocked.filter((host) => !draft.allowed_hosts.includes(host));

  async function apply() {
    if (draft === null) return;
    setMessage("");
    setError("");
    const result = await window.poterie.applySettings(draft);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    if (result.value === "cancelled") return;
    setSaved(draft);
    if (result.value === "restarting") {
      restarting.current = true;
      setMessage("コアを起動し直しています…");
    } else {
      setMessage("保存しました。端末で動かしているコアを、手で起動し直してください。");
    }
  }

  return (
    <div className="settings">
      {toolbar}
      <section className="pane">
        {pane === "permissions" ? (
          <>
            <h2>触れてよいフォルダ</h2>
            <ListEditor
              items={draft.folders}
              onChange={(folders) => update({ folders })}
              empty="フォルダがありません"
              addTip="フォルダを追加"
              removeTip="選択したフォルダを削除"
              pick={window.poterie.pickFolder}
            />
            <p className="secondary">
              ここにあるフォルダだけを、ツールが読み書きできます。最初のフォルダが作業の起点になります。
            </p>

            <h2>出てよい宛先</h2>
            <ListEditor
              items={draft.allowed_hosts}
              onChange={(allowed_hosts) => update({ allowed_hosts })}
              empty="宛先がありません"
              addTip="宛先を追加"
              removeTip="選択した宛先を削除"
              placeholder="pypi.org"
            />
            <p className="secondary">
              ここにある宛先にだけ、コンテナから HTTP と HTTPS で接続できます。「.github.com」のように先頭に「.」を付けると、サブドメインも含みます。
            </p>

            {notAllowedYet.length > 0 && (
              <>
                <h2>塞がれた宛先</h2>
                <div className="table">
                  <ul>
                    {notAllowedYet.map((host) => (
                      <li key={host} className="row with-action">
                        <span>{host}</span>
                        <button
                          className="push"
                          onClick={() => update({ allowed_hosts: [...draft.allowed_hosts, host] })}
                        >
                          許可
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
                <p className="secondary">コアを起動してから、接続を拒まれた宛先です。</p>
              </>
            )}
          </>
        ) : (
          <>
            <div className="form">
              <label>モデル:</label>
              <div className="model">
                <span className={draft.llm.model ? "path" : "secondary"} title={draft.llm.model}>
                  {draft.llm.model ? `\u200e${draft.llm.model}` : "未設定"}
                </span>
                <button
                  className="push"
                  onClick={async () => {
                    const model = await window.poterie.pickModel(draft.llm.model);
                    if (model !== null) updateLlm({ model });
                  }}
                >
                  選択…
                </button>
              </div>
              {NUMBER_FIELDS.map(({ key, label, step, hint }) => (
                <NumberField
                  key={key}
                  label={label}
                  step={step}
                  hint={hint}
                  value={draft.llm[key] as number}
                  onChange={(value) => updateLlm({ [key]: value })}
                />
              ))}
              <label>思考:</label>
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={draft.llm.reasoning}
                  onChange={(event) => updateLlm({ reasoning: event.target.checked })}
                />
                答える前に考えさせる
              </label>
            </div>
            <p className="secondary">
              llama-server を起動するときの設定です。既に動いている llama-server には反映されません。
            </p>
          </>
        )}

        <div className="apply">
          <span className={error ? "error" : "secondary"}>
            {error || (changed ? "適用していない変更があります。" : message)}
          </span>
          <button className="push default" onClick={() => void apply()} disabled={!changed || !running}>
            適用して再起動
          </button>
        </div>
      </section>
    </div>
  );
}

interface NumberFieldProps {
  label: string;
  step: number;
  hint: string;
  value: number;
  onChange(value: number | null): void;
}

/** 数の入力欄。空にしたら null を渡す。誤りはコアが適用のときに理由を返す。 */
function NumberField({ label, step, hint, value, onChange }: NumberFieldProps) {
  return (
    <>
      <label>{label}:</label>
      <div>
        <input
          type="number"
          step={step}
          value={value ?? ""}
          onChange={(event) => onChange(event.target.value === "" ? null : Number(event.target.value))}
        />
        <span className="secondary hint">{hint}</span>
      </div>
    </>
  );
}

const ICON = {
  width: 24,
  height: 24,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.5,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
} as const;

/** 「一般」を表す記号（調整のつまみ）。 */
function SlidersIcon() {
  return (
    <svg {...ICON}>
      <path d="M4 8h9M17 8h3M4 16h3M11 16h9" />
      <circle cx="15" cy="8" r="2" />
      <circle cx="9" cy="16" r="2" />
    </svg>
  );
}

/** 「許可」を表す記号（盾）。 */
function ShieldIcon() {
  return (
    <svg {...ICON}>
      <path d="M12 3l7 2.5v5.6c0 4.3-2.9 8-7 9.4-4.1-1.4-7-5.1-7-9.4V5.5z" />
      <path d="M9 12l2.2 2.2L15.2 10" />
    </svg>
  );
}

/** 「推論サーバ」を表す記号（演算の部品）。 */
function ChipIcon() {
  return (
    <svg {...ICON}>
      <rect x="6" y="6" width="12" height="12" rx="2" />
      <rect x="9.5" y="9.5" width="5" height="5" rx="0.5" />
      <path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3" />
    </svg>
  );
}

const PANE_ICONS: Record<Pane, ReactNode> = {
  general: <SlidersIcon />,
  permissions: <ShieldIcon />,
  llm: <ChipIcon />,
};
