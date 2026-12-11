import type { CoreStatus } from "../../core/types";
import { CORE_LABELS } from "./labels";

interface Props {
  core: CoreStatus;
  /** 選んでいるプロジェクトで、コンテナのツールが使えない理由。使えるなら空。 */
  toolboxNote: string;
  llmNote: string;
}

/** 画面の上の帯。コア、推論サーバ、コンテナのツールが使えないときに理由を出す。 */
export function StatusBanner({ core, toolboxNote, llmNote }: Props) {
  if (core.state !== "running") {
    return (
      <div className={`banner ${core.state}`}>
        {CORE_LABELS[core.state]}
        {core.note && <pre>{core.note}</pre>}
      </div>
    );
  }
  if (!llmNote && !toolboxNote) return null;
  return (
    <div className="banner warning">
      {llmNote && <div>推論サーバは使えません。{llmNote}</div>}
      {toolboxNote && <div>このプロジェクトでは、コンテナのツールは使えません。{toolboxNote}</div>}
    </div>
  );
}
