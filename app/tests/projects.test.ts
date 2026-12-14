import { expect, test } from "vitest";
import {
  currentProject,
  groupByProject,
  isRisky,
  deletionWarning,
  followProjects,
  toggleCollapsed,
} from "../src/core/projects";
import type { Chat, Project } from "../src/core/types";

const project = (id: string, name: string, folders: string[] = [], hosts: string[] = []): Project => ({
  id,
  name,
  folders,
  allowed_hosts: hosts,
  secret: false,
  open_web: false,
  note: "",
});
const chat = (id: number, project_id: string): Chat => ({
  id,
  title: `チャット${id}`,
  state: "done",
  note: "",
  updated_at: "t0",
  secret: false,
  project_id,
});
const PROJECTS = [project("default", "既定"), project("resume", "履歴書"), project("research", "調べもの")];

test("選んでいたプロジェクトがまだあれば、それを使う。なければ最初のもの", () => {
  expect(currentProject(PROJECTS, "resume")).toBe("resume");
  expect(currentProject(PROJECTS, "gone")).toBe("default");
  expect(currentProject(PROJECTS, null)).toBe("default");
  expect(currentProject([], "resume")).toBe("default"); // まだ一覧が届いていない
});

test("フォルダがあって外へ出られるプロジェクトは、危ない組み合わせ", () => {
  const risky = (folders: string[], allowed_hosts: string[], open_web = false) =>
    isRisky({ folders, allowed_hosts, open_web });
  expect(risky(["/work"], ["pypi.org"])).toBe(true);
  expect(risky(["/work"], [], true)).toBe(true);
  expect(risky(["/work"], [])).toBe(false);
  expect(risky([], ["pypi.org"])).toBe(false);
  expect(risky([], [], true)).toBe(false);
});

test("削除の確かめは、消えるものと、消えないものを伝える", () => {
  const chats = [chat(1, "default"), chat(2, "resume"), chat(3, "resume")];

  const warning = deletionWarning(PROJECTS[1], chats);

  expect(warning.message).toBe("プロジェクト「履歴書」を削除しますか？");
  expect(warning.detail).toContain("チャット 2 件");
  expect(warning.detail).toContain("覚え書き");
  expect(warning.detail).toContain("フォルダの中のファイルは消えません");
  expect(warning.detail).toContain("取り消せません");
});

test("チャットのないプロジェクトの確かめには、チャットの件数を出さない", () => {
  expect(deletionWarning(PROJECTS[2], [chat(1, "default")]).detail).not.toContain("チャット");
});

const llm = { model: "", context: 32768, temperature: 0.7, top_p: 0.8, top_k: 20, presence_penalty: 1.5, reasoning: false };
const row = ({ note: _note, ...settings }: Project) => settings;

test("メイン画面で足されたプロジェクトは、編集中の設定にも足す", () => {
  const saved = { projects: [row(PROJECTS[0])], llm };
  const draft = { projects: [{ ...row(PROJECTS[0]), name: "編集中" }, { ...row(PROJECTS[0]), id: "", name: "新規" }], llm };

  const followed = followProjects(draft, saved, [PROJECTS[0]], [PROJECTS[0], PROJECTS[1]]);

  expect(followed.projects.map((item) => item.name)).toEqual(["編集中", "新規", "履歴書"]);
});

test("メイン画面で消されたプロジェクトは、編集中の設定からも外す", () => {
  const saved = { projects: PROJECTS.map(row), llm };
  const draft = { projects: [...PROJECTS.map(row), { ...row(PROJECTS[0]), id: "", name: "新規" }], llm };

  const followed = followProjects(draft, saved, PROJECTS, [PROJECTS[0], PROJECTS[2]]);

  expect(followed.projects.map((item) => item.name)).toEqual(["既定", "調べもの", "新規"]);
});

test("一覧がまだ読めていない間は、設定を変えない", () => {
  const saved = { projects: PROJECTS.map(row), llm };

  expect(followProjects(saved, saved, PROJECTS, [])).toBe(saved);
  expect(followProjects(saved, saved, PROJECTS, PROJECTS)).toBe(saved); // 違いがなければ、同じものを返す
});

test("設定ファイルにだけあるプロジェクト（コアを起動し直す前）は、外さない", () => {
  const saved = { projects: PROJECTS.map(row), llm };
  const known = [PROJECTS[0], PROJECTS[1]]; // 動いているコアは、3 つ目をまだ知らない

  expect(followProjects(saved, saved, known, known)).toBe(saved);
  expect(followProjects(saved, saved, [], known)).toBe(saved); // 設定を開いた直後
});

test("チャットを、プロジェクトの並びのまま、プロジェクトごとに分ける", () => {
  const chats = [chat(4, "research"), chat(3, "default"), chat(2, "gone"), chat(1, "default")];

  const groups = groupByProject(PROJECTS, chats);

  expect(groups.map((group) => group.project.id)).toEqual(["default", "resume", "research"]);
  expect(groups.map((group) => group.chats.map((item) => item.id))).toEqual([[3, 1], [], [4]]);
});

test("三角を押すと、そのプロジェクトだけ開け閉めする", () => {
  const ids = ["default", "resume", "research"];

  expect(toggleCollapsed(["resume"], "default", false, ids)).toEqual(["resume", "default"]);
  expect(toggleCollapsed(["resume", "default"], "resume", false, ids)).toEqual(["default"]);
});

test("Option を押しながらだと、すべてのプロジェクトを同じ向きに開け閉めする", () => {
  const ids = ["default", "resume", "research"];

  expect(toggleCollapsed(["resume"], "default", true, ids)).toEqual(ids); // 開いていたものを閉じる → 全部閉じる
  expect(toggleCollapsed(["resume"], "resume", true, ids)).toEqual([]); // 閉じていたものを開く → 全部開く
});
