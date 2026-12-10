import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "vitest";
import { connectionPath, readConnection } from "../src/core/connection";

const folder = () => mkdtempSync(join(tmpdir(), "poterie-"));

test("接続ファイルを読む", () => {
  const path = join(folder(), "connection.json");
  writeFileSync(path, JSON.stringify({ port: 1234, token: "abc" }));

  expect(readConnection(path)).toEqual({ port: 1234, token: "abc" });
});

test("ファイルがなければ null", () => {
  expect(readConnection(join(folder(), "nothing.json"))).toBeNull();
});

test("書きかけや壊れたファイルは null", () => {
  const path = join(folder(), "connection.json");
  writeFileSync(path, '{"port": 12');

  expect(readConnection(path)).toBeNull();
});

test("置き場所は POTERIE_HOME が優先で、なければホームの .poterie", () => {
  expect(connectionPath({ POTERIE_HOME: "/data" }, "/Users/me")).toBe("/data/connection.json");
  expect(connectionPath({}, "/Users/me")).toBe("/Users/me/.poterie/connection.json");
});
