/// <reference types="vite/client" />

import type { PoterieApi } from "../../core/types";

declare global {
  interface Window {
    poterie: PoterieApi;
  }
}
