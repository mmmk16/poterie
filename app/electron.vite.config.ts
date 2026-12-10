import react from "@vitejs/plugin-react";
import { defineConfig } from "electron-vite";
import type { Plugin } from "vite";

const POLICY = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:";

/** 組み立てた画面に、読み込めるものを自分のファイルだけに絞る指定を入れる。 */
const contentSecurityPolicy: Plugin = {
  name: "poterie-content-security-policy",
  transformIndexHtml: (html) =>
    html.replace("<head>", `<head>\n    <meta http-equiv="Content-Security-Policy" content="${POLICY}" />`),
};

export default defineConfig({
  main: {},
  // レンダラは sandbox の中で動くので、preload は依存を外に出さず 1 つのファイルにまとめる。
  preload: { build: { externalizeDeps: false } },
  renderer: { plugins: [react(), contentSecurityPolicy] },
});
