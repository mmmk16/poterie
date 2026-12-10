import type { CoreStatus } from "../../core/types";
import { CORE_LABELS } from "./labels";

interface Props {
  core: CoreStatus;
  toolboxNote: string;
}

/** 画面の上の帯。コアが使えないときと、コンテナのツールが使えないときに理由を出す。 */
export function StatusBanner({ core, toolboxNote }: Props) {
  if (core.state !== "running") {
    return (
      <div className={`banner ${core.state}`}>
        {CORE_LABELS[core.state]}
        {core.note && <pre>{core.note}</pre>}
      </div>
    );
  }
  if (toolboxNote) {
    return <div className="banner warning">コンテナのツールは使えません。{toolboxNote}</div>;
  }
  return null;
}
