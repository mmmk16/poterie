import { expect, test } from "vitest";
import { CoreClient, CoreError, CoreUnavailable } from "../src/core/client";

interface Call {
  url: string;
  init: RequestInit;
}

/** 決まった応答を返し、呼ばれ方を覚える偽の fetch。 */
function fakeFetch(status: number, body: unknown) {
  const calls: Call[] = [];
  const fetcher = async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init: init ?? {} });
    return new Response(JSON.stringify(body), { status });
  };
  return { calls, fetcher };
}

const connected = () => ({ port: 4321, token: "secret" });

test("一覧は接続先にトークンを付けて取りに行く", async () => {
  const { calls, fetcher } = fakeFetch(200, [{ id: 1 }]);

  const chats = await new CoreClient(connected, fetcher).listChats();

  expect(chats).toEqual([{ id: 1 }]);
  expect(calls[0].url).toBe("http://127.0.0.1:4321/chats");
  expect(new Headers(calls[0].init.headers).get("Authorization")).toBe("Bearer secret");
});

test("新しいチャットは発言を JSON で送り、番号を返す", async () => {
  const { calls, fetcher } = fakeFetch(200, { id: 7 });

  const id = await new CoreClient(connected, fetcher).createChat("こんにちは");

  expect(id).toBe(7);
  expect(calls[0].url).toBe("http://127.0.0.1:4321/chats");
  expect(calls[0].init.method).toBe("POST");
  expect(JSON.parse(String(calls[0].init.body))).toEqual({ message: "こんにちは", project: "default" });
});

test("既存のチャットへの発言と、中身の取得", async () => {
  const { calls, fetcher } = fakeFetch(200, { id: 3 });
  const client = new CoreClient(connected, fetcher);

  await client.sendMessage(3, "続き");
  await client.getChat(3);

  expect(calls[0].url).toBe("http://127.0.0.1:4321/chats/3/messages");
  expect(calls[1].url).toBe("http://127.0.0.1:4321/chats/3");
});

test("推論サーバの様子を取りに行く", async () => {
  const { calls, fetcher } = fakeFetch(200, { available: false, note: "モデルを読み込んでいる。" });
  const client = new CoreClient(connected, fetcher);

  expect((await client.llm()).note).toBe("モデルを読み込んでいる。");

  expect(calls.map((call) => call.url)).toEqual(["http://127.0.0.1:4321/llm"]);
});

test("設定の取得と保存", async () => {
  const { calls, fetcher } = fakeFetch(200, { projects: [], llm: {} });
  const client = new CoreClient(connected, fetcher);

  const settings = await client.getSettings();
  await client.saveSettings(settings);

  expect(calls.map((call) => `${call.init.method} ${call.url}`)).toEqual([
    "GET http://127.0.0.1:4321/settings",
    "PUT http://127.0.0.1:4321/settings",
  ]);
  expect(JSON.parse(String(calls[1].init.body))).toEqual(settings);
});

test("中止は、そのチャットの stop を呼ぶ", async () => {
  const { calls, fetcher } = fakeFetch(200, { id: 3 });

  await new CoreClient(connected, fetcher).stopChat(3);

  expect(calls[0].url).toBe("http://127.0.0.1:4321/chats/3/stop");
  expect(calls[0].init.method).toBe("POST");
});

test("コアが断ったら、その理由を持つ CoreError", async () => {
  const { fetcher } = fakeFetch(409, { detail: "まだ作業中。" });

  const sending = new CoreClient(connected, fetcher).sendMessage(3, "続き");

  await expect(sending).rejects.toThrow(CoreError);
  await expect(sending).rejects.toThrow("まだ作業中。");
});

test("接続ファイルがなければ CoreUnavailable", async () => {
  const { fetcher } = fakeFetch(200, []);

  await expect(new CoreClient(() => null, fetcher).listChats()).rejects.toThrow(CoreUnavailable);
});

test("繋がらなければ CoreUnavailable", async () => {
  const refuse = async () => {
    throw new TypeError("fetch failed");
  };

  await expect(new CoreClient(connected, refuse).listChats()).rejects.toThrow(CoreUnavailable);
});

test("isHealthy は、繋がれば真、繋がらなければ偽", async () => {
  expect(await new CoreClient(connected, fakeFetch(200, { status: "ok" }).fetcher).isHealthy()).toBe(true);
  expect(await new CoreClient(connected, fakeFetch(401, {}).fetcher).isHealthy()).toBe(false);
  expect(await new CoreClient(() => null, fakeFetch(200, {}).fetcher).isHealthy()).toBe(false);
});

test("削除は、そのチャットに DELETE を送る", async () => {
  const { calls, fetcher } = fakeFetch(200, { id: 3 });

  await new CoreClient(connected, fetcher).deleteChat(3);

  expect(calls[0].url).toBe("http://127.0.0.1:4321/chats/3");
  expect(calls[0].init.method).toBe("DELETE");
});

test("プロジェクトの一覧、プロジェクトを選んだチャットの作成、塞がれた宛先", async () => {
  const { calls, fetcher } = fakeFetch(200, { id: 9, hosts: ["example.com"] });
  const client = new CoreClient(connected, fetcher);

  await client.listProjects();
  await client.createChat("調べて", "research");
  const hosts = await client.blockedHosts("research");

  expect(calls[0].url).toBe("http://127.0.0.1:4321/projects");
  expect(JSON.parse(String(calls[1].init.body))).toEqual({ message: "調べて", project: "research" });
  expect(calls[2].url).toBe("http://127.0.0.1:4321/toolbox/blocked?project=research");
  expect(hosts).toEqual(["example.com"]);
});

test("プロジェクトの追加は、名前とフォルダを送り、できたプロジェクトを返す", async () => {
  const { calls, fetcher } = fakeFetch(200, { id: "p1a2b3c4d", name: "仕事" });

  const created = await new CoreClient(connected, fetcher).createProject("仕事", ["/work"], true);

  expect(`${calls[0].init.method} ${calls[0].url}`).toBe("POST http://127.0.0.1:4321/projects");
  expect(JSON.parse(String(calls[0].init.body))).toEqual({
    name: "仕事",
    folders: ["/work"],
    secret: true,
  });
  expect(created.id).toBe("p1a2b3c4d");
});

test("プロジェクトの削除は、DELETE で頼む", async () => {
  const { calls, fetcher } = fakeFetch(200, { id: "research" });

  await new CoreClient(connected, fetcher).deleteProject("research");

  expect(`${calls[0].init.method} ${calls[0].url}`).toBe("DELETE http://127.0.0.1:4321/projects/research");
});
