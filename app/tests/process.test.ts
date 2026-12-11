import { expect, test } from "vitest";
import { coreLaunch, findExecutable, searchPath, tail } from "../src/core/process";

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

test("開発中は、ソースの置き場で uv run する", () => {
  const launch = coreLaunch(
    { resources: null, projectFolder: "/src/poterie" },
    { PATH: "/bin" },
    "/Users/me",
    (path) => path === "/opt/homebrew/bin/uv",
  );

  expect(launch).toMatchObject({
    command: "/opt/homebrew/bin/uv",
    args: ["run", "poterie", "core", "serve", "--stop-on-stdin-close"],
    cwd: "/src/poterie",
  });
});

test("uv がなければ、理由を返す", () => {
  const launch = coreLaunch({ resources: null, projectFolder: "/src" }, {}, "/Users/me", () => false);

  expect(launch).toEqual({ error: "uv が見つからない。" });
});

test("包まれているときは、中の Python でコアを立てる", () => {
  const launch = coreLaunch(
    { resources: "/Applications/poterie.app/Contents/Resources", projectFolder: "/unused" },
    { PATH: "/bin", HOME: "/Users/me" },
    "/Users/me",
    () => false,
  );

  if ("error" in launch) throw new Error(launch.error);
  expect(launch.command).toBe("/Applications/poterie.app/Contents/Resources/python/bin/python3");
  expect(launch.args).toEqual(["-m", "poterie", "core", "serve", "--stop-on-stdin-close"]);
  expect(launch.cwd).toBe("/Users/me");
  expect(launch.env).toMatchObject({
    HOME: "/Users/me",
    PYTHONPATH: "/Applications/poterie.app/Contents/Resources/core",
    POTERIE_RESOURCES: "/Applications/poterie.app/Contents/Resources",
    PYTHONDONTWRITEBYTECODE: "1", // 署名した .app の中に、あとからファイルを書かない
  });
  expect(launch.env.PATH).toContain("/opt/homebrew/bin"); // docker と llama-server を探せる
});
