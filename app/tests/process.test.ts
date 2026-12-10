import { expect, test } from "vitest";
import { findExecutable, searchPath, tail } from "../src/core/process";

test("PATH を先に、決まった場所をあとに探す", () => {
  const exists = (path: string) => path === "/usr/bin/uv" || path === "/opt/homebrew/bin/uv";

  expect(findExecutable("uv", "/bin:/usr/bin", ["/opt/homebrew/bin"], exists)).toBe("/usr/bin/uv");
  expect(findExecutable("uv", "/bin", ["/opt/homebrew/bin"], exists)).toBe("/opt/homebrew/bin/uv");
  expect(findExecutable("uv", "/bin", [], exists)).toBeNull();
});

test("子に渡す PATH には、決まった場所を重複なく足す", () => {
  expect(searchPath("/bin:/opt/homebrew/bin", ["/opt/homebrew/bin", "/usr/local/bin"])).toBe(
    "/bin:/opt/homebrew/bin:/usr/local/bin",
  );
  expect(searchPath(undefined, ["/usr/local/bin"])).toBe("/usr/local/bin");
});

test("出力は最後の数行だけ残す", () => {
  expect(tail("a\nb\nc\n", 2)).toBe("b\nc");
});
