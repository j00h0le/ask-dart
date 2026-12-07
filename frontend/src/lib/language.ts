/** The UI's language, remembered in the browser. The server renders Korean. */
import type { Language } from "./labels";
import { savedChoice } from "./saved";

export const { get: getLanguage, set: setLanguage, use: useLanguage } = savedChoice<Language>(
  "language",
  ["ko", "en"],
  "ko",
);
