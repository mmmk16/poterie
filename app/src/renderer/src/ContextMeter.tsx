import type { ContextUsage } from "../../core/types";
import { contextUsage } from "../../core/usage";

const RADIUS = 6;
const AROUND = 2 * Math.PI * RADIUS;

/** コンテキストの何 % を使っているかを、輪と数字で見せる。重ねると実数が出る。 */
export function ContextMeter({ context }: { context: ContextUsage }) {
  const { percent, level } = contextUsage(context);
  const detail = `コンテキスト：${context.used.toLocaleString()} / ${context.limit.toLocaleString()} トークン`;
  return (
    <span className={`context-meter ${level}`} title={detail} aria-label={`${detail}（${percent}%）`}>
      <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
        <circle className="track" cx="8" cy="8" r={RADIUS} />
        <circle
          className="used"
          cx="8"
          cy="8"
          r={RADIUS}
          strokeDasharray={`${(AROUND * percent) / 100} ${AROUND}`}
          transform="rotate(-90 8 8)"
        />
      </svg>
      {percent}%
    </span>
  );
}
