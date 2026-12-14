/** Light or dark, remembered in the browser. Until someone picks, it follows the computer's setting. */
import { savedChoice } from "./saved";

export type ThemeMode = "system" | "light" | "dark";

export const { get: getThemeMode, set: setThemeMode, use: useThemeMode } = savedChoice<ThemeMode>(
  "theme-mode",
  ["system", "light", "dark"],
  "system",
);

/** The mode on screen. */
export const shownMode = (mode: ThemeMode, systemIsDark: boolean): "light" | "dark" =>
  mode === "system" ? (systemIsDark ? "dark" : "light") : mode;

/** The mode the switch moves to. */
export const otherMode = (mode: ThemeMode, systemIsDark: boolean): "light" | "dark" =>
  shownMode(mode, systemIsDark) === "dark" ? "light" : "dark";
