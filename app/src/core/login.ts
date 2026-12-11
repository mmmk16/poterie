/** 「ログイン時に開く」。設定は macOS が持つ。包んでいないアプリ（開発中）では選べない。 */

/** Electron の app のうち、ここで使う部分。 */
export interface LoginHost {
  isPackaged: boolean;
  getLoginItemSettings(): { openAtLogin: boolean; wasOpenedAtLogin?: boolean };
  setLoginItemSettings(settings: { openAtLogin: boolean }): void;
}

export interface LoginItem {
  /** 選べるかどうか。開発中は偽。 */
  available: boolean;
  openAtLogin: boolean;
}

/** 今の設定。 */
export function loginItem(host: LoginHost): LoginItem {
  if (!host.isPackaged) return { available: false, openAtLogin: false };
  return { available: true, openAtLogin: host.getLoginItemSettings().openAtLogin };
}

/** 設定を変え、変わったあとの設定を返す。 */
export function setOpenAtLogin(host: LoginHost, value: boolean): LoginItem {
  if (host.isPackaged) host.setLoginItemSettings({ openAtLogin: value });
  return loginItem(host);
}

/** ログインで自動的に開かれたか。そのときはウィンドウを出さず、メニューバーにだけ現れる。 */
export function openedAtLogin(host: LoginHost): boolean {
  return host.isPackaged && host.getLoginItemSettings().wasOpenedAtLogin === true;
}
