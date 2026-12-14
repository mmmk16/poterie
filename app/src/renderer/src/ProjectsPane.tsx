import { useEffect, useState } from "react";
import { isRisky } from "../../core/projects";
import type { ProjectSettings } from "../../core/types";
import { ListEditor } from "./ListEditor";

const BLOCKED_POLL_MS = 3000;

interface Props {
  projects: ProjectSettings[];
  onChange(projects: ProjectSettings[]): void;
  /** コアが稼働中か。塞がれた宛先を読むのに使う。 */
  running: boolean;
}

/**
 * 設定の「プロジェクト」ペイン。左でプロジェクトを選び、右でその名前と許可（フォルダと宛先）を変える。
 * プロジェクトは「チャットの集まり」と「そこで許すこと」をまとめたもの。
 */
export function ProjectsPane({ projects, onChange, running }: Props) {
  const [index, setIndex] = useState(0);
  const selected = projects[Math.min(index, projects.length - 1)];
  const blocked = useBlockedHosts(selected.id, running);
  // どこへでも出られるプロジェクトでは、塞がれるのはホストの中の番地だけ。許可を勧めない。
  const notAllowedYet = selected.open_web
    ? []
    : blocked.filter((host) => !selected.allowed_hosts.includes(host));

  function update(change: Partial<ProjectSettings>) {
    onChange(projects.map((project) => (project === selected ? { ...project, ...change } : project)));
  }

  function add() {
    // id は、適用のときにコアが振る。
    onChange([
      ...projects,
      { id: "", name: "新規プロジェクト", folders: [], allowed_hosts: [], secret: false, open_web: true },
    ]);
    setIndex(projects.length);
  }

  function remove() {
    onChange(projects.filter((project) => project !== selected));
    setIndex(Math.max(0, projects.indexOf(selected) - 1));
  }

  return (
    <div className="projects">
      <div className="table project-list">
        <ul role="listbox">
          {projects.map((project, position) => (
            <li
              key={position}
              role="option"
              aria-selected={project === selected}
              tabIndex={0}
              className={project === selected ? "row selected" : "row"}
              onClick={() => setIndex(position)}
              onFocus={() => setIndex(position)}
            >
              {project.name || "（名前なし）"}
            </li>
          ))}
        </ul>
        <div className="table-buttons">
          <button title="プロジェクトを追加" aria-label="プロジェクトを追加" onClick={add}>
            ＋
          </button>
          <button
            title={
              selected.id === ""
                ? "追加をやめる"
                : "プロジェクトの削除は、メイン画面のサイドバーで、行を右クリックして行います"
            }
            aria-label="追加をやめる"
            disabled={selected.id !== ""} // 消せるのは、まだ適用していない行だけ
            onClick={remove}
          >
            −
          </button>
        </div>
      </div>

      <div className="project-detail">
        <div className="form">
          <label>名前:</label>
          <input
            type="text"
            value={selected.name}
            onChange={(event) => update({ name: event.target.value })}
          />
          <label>記録:</label>
          <div>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={selected.secret}
                disabled={selected.id !== ""} // 作るときにだけ決められる
                onChange={(event) => update({ secret: event.target.checked })}
              />
              シークレット（チャットを記録に残さない）
            </label>
            <p className="secondary">
              {selected.id === ""
                ? "適用したあとは、変えられません。"
                : "作ったあとは、変えられません。"}
            </p>
          </div>
        </div>

        <h2>触れてよいフォルダ</h2>
        {/* key：プロジェクトを切り替えたら、一覧の選択を持ち越さない。 */}
        <ListEditor
          key={`folders-${projects.indexOf(selected)}`}
          items={selected.folders}
          onChange={(folders) => update({ folders })}
          empty="フォルダがありません"
          addTip="フォルダを追加"
          removeTip="選択したフォルダを削除"
          pick={window.poterie.pickFolder}
        />
        <p className="secondary">
          このプロジェクトのチャットでは、ここにあるフォルダだけを、ツールが読み書きできます。
        </p>

        <h2>外への通信</h2>
        <div className="choices" role="radiogroup" aria-label="外への通信">
          <label className="checkbox">
            <input
              type="radio"
              name="open-web"
              checked={selected.open_web}
              onChange={() => update({ open_web: true })}
            />
            すべての宛先（Web 検索を使える）
          </label>
          <label className="checkbox">
            <input
              type="radio"
              name="open-web"
              checked={!selected.open_web}
              onChange={() => update({ open_web: false })}
            />
            許可した宛先だけ
          </label>
        </div>
        {selected.open_web ? (
          <p className="secondary">
            どの宛先にも、HTTP と HTTPS で接続できます。モデルは、Web を検索して、見つけたページを読めます。
          </p>
        ) : (
          <>
            <ListEditor
              key={`hosts-${projects.indexOf(selected)}`}
              items={selected.allowed_hosts}
              onChange={(allowed_hosts) => update({ allowed_hosts })}
              empty="宛先がありません"
              addTip="宛先を追加"
              removeTip="選択した宛先を削除"
              placeholder="pypi.org"
            />
            <p className="secondary">
              ここにある宛先にだけ、HTTP と HTTPS で接続できます。空なら、外へは出られません。「.github.com」のように先頭に「.」を付けると、サブドメインも含みます。Web 検索は使えません。
            </p>
          </>
        )}

        {isRisky(selected) && (
          <p className="caution">
            フォルダに触れられて、外へも出られます。モデルが読んだページに指示が仕込まれていると、フォルダの中身が外へ送られることがあります。大事なファイルを扱うプロジェクトでは、「許可した宛先だけ」にして、宛先を空にしてください。
          </p>
        )}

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
                      onClick={() => update({ allowed_hosts: [...selected.allowed_hosts, host] })}
                    >
                      許可
                    </button>
                  </li>
                ))}
              </ul>
            </div>
            <p className="secondary">コアを起動してから、このプロジェクトで接続を拒まれた宛先です。</p>
          </>
        )}
      </div>
    </div>
  );
}

/**
 * そのプロジェクトで塞がれた宛先。拒否の記録に出るまで数秒遅れるので、開いている間は読み直す。
 * まだ適用していないプロジェクト（id が空）には、ない。
 */
function useBlockedHosts(projectId: string, running: boolean): string[] {
  const [blocked, setBlocked] = useState<string[]>([]);
  useEffect(() => {
    setBlocked([]);
    if (!running || !projectId) return;
    let active = true;
    async function load() {
      const hosts = await window.poterie.getBlockedHosts(projectId);
      if (active && hosts.ok) setBlocked(hosts.value);
    }
    void load();
    const timer = setInterval(() => void load(), BLOCKED_POLL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [projectId, running]);
  return blocked;
}
