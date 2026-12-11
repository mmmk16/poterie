import { expect, test } from "vitest";
import { contextUsage } from "../src/core/usage";

test("割合は、使った量を上限で割って四捨五入する", () => {
  expect(contextUsage({ used: 20316, limit: 32768 })).toEqual({ percent: 62, level: "normal" });
});

test("70% から注意、90% から危険", () => {
  const level = (used: number) => contextUsage({ used, limit: 1000 }).level;

  expect([699, 700, 899, 900].map(level)).toEqual(["normal", "caution", "caution", "danger"]);
});

test("上限を超えても、100% より上は出さない", () => {
  expect(contextUsage({ used: 1200, limit: 1000 })).toEqual({ percent: 100, level: "danger" });
});
