import { expect, test } from "vitest";
import { loginItem, openedAtLogin, setOpenAtLogin, type LoginHost } from "../src/core/login";

function host(isPackaged: boolean, openAtLogin = false, wasOpenedAtLogin = false) {
  const calls: { openAtLogin: boolean }[] = [];
  const fake: LoginHost = {
    isPackaged,
    getLoginItemSettings: () => ({ openAtLogin, wasOpenedAtLogin }),
    setLoginItemSettings: (settings) => {
      calls.push(settings);
      openAtLogin = settings.openAtLogin;
    },
  };
  return { fake, calls };
}

test("包まれたアプリでは、今の設定を返す", () => {
  expect(loginItem(host(true, true).fake)).toEqual({ available: true, openAtLogin: true });
});

test("開発中は、選べない", () => {
  const { fake, calls } = host(false, true);

  expect(loginItem(fake)).toEqual({ available: false, openAtLogin: false });
  expect(setOpenAtLogin(fake, true)).toEqual({ available: false, openAtLogin: false });
  expect(calls).toEqual([]); // 包んでいないアプリ（Electron 本体）を登録しない
});

test("切り替えると macOS に伝え、変わったあとの設定を返す", () => {
  const { fake, calls } = host(true);

  expect(setOpenAtLogin(fake, true)).toEqual({ available: true, openAtLogin: true });
  expect(calls).toEqual([{ openAtLogin: true }]);
});

test("ログインで開かれたかどうかが分かる", () => {
  expect(openedAtLogin(host(true, true, true).fake)).toBe(true);
  expect(openedAtLogin(host(true, true, false).fake)).toBe(false);
  expect(openedAtLogin(host(false, true, true).fake)).toBe(false);
});
