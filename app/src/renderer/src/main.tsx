import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { SettingsWindow } from "./SettingsWindow";
import "./style.css";

// 同じページを 2 つのウィンドウで使う。設定ウィンドウは「#settings」を付けて開かれる。
const isSettings = location.hash === "#settings";
document.documentElement.dataset.window = isSettings ? "settings" : "main";

createRoot(document.getElementById("root")!).render(
  <StrictMode>{isSettings ? <SettingsWindow /> : <App />}</StrictMode>,
);
