/** プロジェクトの選び方・並べ方と、削除するときの確かめを決める。 */

import type { Chat, Project, ProjectSettings, Settings } from "./types";

const DEFAULT_PROJECT_ID = "default";

/** いま選んでいるプロジェクト。前に選んだものがもうなければ、最初のものにする。 */
export function currentProject(projects: Project[], wanted: string | null): string {
  if (projects.some((project) => project.id === wanted)) return wanted as string;
  return projects[0]?.id ?? DEFAULT_PROJECT_ID;
}

/**
 * フォルダと宛先の両方を許しているか。
 * 読んだページに指示が仕込まれていると、フォルダの中身を許可した宛先へ送らせることができる。
 */
export function isRisky(
  project: Pick<ProjectSettings, "folders" | "allowed_hosts" | "open_web">,
): boolean {
  return project.folders.length > 0 && (project.open_web || project.allowed_hosts.length > 0);
}

/**
 * プロジェクトを削除する前の、確かめの画面の文。消えるものと、消えないものを伝える。
 * HIG：題名は状況を短く言う。
 */
export function deletionWarning(project: Project, chats: Chat[]): { message: string; detail: string } {
  const lost = chats.filter((chat) => chat.project_id === project.id).length;
  const chatsToo = lost > 0 ? `チャット ${lost} 件（記録ごと）と、` : "";
  return {
    message: `プロジェクト「${project.name}」を削除しますか？`,
    detail: `${chatsToo}プロジェクトの覚え書きが消えます。フォルダの中のファイルは消えません。この操作は取り消せません。`,
  };
}

/**
 * 設定の画面を開いている間に、メイン画面でプロジェクトが足されたり消されたりしたら、設定の内容を合わせる。
 *
 * settings は合わせる対象（保存済みか、編集中）。saved は保存済みの設定。before と now は、変わる前とあとの一覧。
 * 足すのは、保存済みの設定にないもの。外すのは、前の一覧にあって今の一覧にないものだけ
 * （設定ファイルにだけあって、コアがまだ知らないプロジェクトは外さない）。
 * 編集中の内容は保つ。違いがなければ、settings をそのまま返す。
 * 合わせないと、次の適用が「プロジェクトの増減」として断られる。
 */
export function followProjects(
  settings: Settings,
  saved: Settings,
  before: Project[],
  now: Project[],
): Settings {
  if (now.length === 0) return settings; // 一覧がまだ読めていない
  const alive = new Set(now.map((project) => project.id));
  const gone = new Set(before.filter((project) => !alive.has(project.id)).map((project) => project.id));
  const added = now
    .filter((project) => !saved.projects.some((known) => known.id === project.id))
    .map(({ note: _note, ...row }) => row);
  const kept = settings.projects.filter((row) => !gone.has(row.id));
  if (added.length === 0 && kept.length === settings.projects.length) return settings;
  return { ...settings, projects: [...kept, ...added] };
}

/** チャットを、プロジェクトの並びのまま、プロジェクトごとに分ける。チャットの並びは保つ。 */
export function groupByProject(
  projects: Project[],
  chats: Chat[],
): { project: Project; chats: Chat[] }[] {
  return projects.map((project) => ({
    project,
    chats: chats.filter((chat) => chat.project_id === project.id),
  }));
}

/**
 * プロジェクトを開け閉めしたあとの、閉じているプロジェクトの id。
 * all が真なら（Option を押しながら）、すべてのプロジェクトを、押したものと同じ向きにする。
 */
export function toggleCollapsed(
  collapsed: string[],
  id: string,
  all: boolean,
  ids: string[],
): string[] {
  const closing = !collapsed.includes(id);
  if (all) return closing ? ids : [];
  return closing ? [...collapsed, id] : collapsed.filter((other) => other !== id);
}
