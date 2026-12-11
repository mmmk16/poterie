import { useEffect, useState } from "react";
import type { LoginItem } from "../../core/login";

/** 設定の「一般」ペイン。変更は、選んだその場で反映する。 */
export function GeneralPane() {
  const [login, setLogin] = useState<LoginItem | null>(null);

  useEffect(() => {
    void window.poterie.getLoginItem().then(setLogin);
  }, []);

  if (login === null) return null;
  return (
    <>
      <label>
        <input
          type="checkbox"
          checked={login.openAtLogin}
          disabled={!login.available}
          onChange={(event) => void window.poterie.setOpenAtLogin(event.target.checked).then(setLogin)}
        />
        ログイン時に開く
      </label>
      <p className="secondary">
        {login.available
          ? "ログインするとメニューバーに現れ、推論サーバがモデルをメモリに読み込みます。ウィンドウは出しません。"
          : "アプリとして包んだもの（poterie.app）でだけ選べます。"}
      </p>
    </>
  );
}
