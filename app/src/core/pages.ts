/** 読んだページの範囲を、足し合わせて文にする。ページは 1 から数え、範囲は両端を含む。 */

export type PageRange = [number, number];

/** 画面に出す 1 行。complete は、全ページを読んだか。 */
export interface Reading {
  text: string;
  complete: boolean;
}

/** 隣り合う範囲と重なる範囲をつなげ、小さい順に並べる。 */
export function merge(ranges: PageRange[]): PageRange[] {
  const merged: PageRange[] = [];
  for (const [first, last] of [...ranges].sort((a, b) => a[0] - b[0])) {
    const previous = merged.at(-1);
    if (previous && first <= previous[1] + 1) previous[1] = Math.max(previous[1], last);
    else merged.push([first, last]);
  }
  return merged;
}

/** 全 total ページのうち、読んでいない範囲。 */
export function unread(ranges: PageRange[], total: number): PageRange[] {
  const gaps: PageRange[] = [];
  let next = 1;
  for (const [first, last] of merge(ranges)) {
    if (first > next) gaps.push([next, first - 1]);
    next = last + 1;
  }
  if (next <= total) gaps.push([next, total]);
  return gaps;
}

/** 「a.pdf：全 161 ページのうち 1〜134 ページを読んだ。135〜161 ページは未読。」 */
export function describe(name: string, total: number, ranges: PageRange[]): Reading {
  const gaps = unread(ranges, total);
  if (gaps.length === 0) return { text: `${name}：全 ${total} ページを読んだ。`, complete: true };
  const text = `${name}：全 ${total} ページのうち ${spans(merge(ranges))} ページを読んだ。${spans(gaps)} ページは未読。`;
  return { text, complete: false };
}

function spans(ranges: PageRange[]): string {
  return ranges.map(([first, last]) => (first === last ? `${first}` : `${first}〜${last}`)).join("・");
}
