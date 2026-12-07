/** Whether the retrieval trace is open, remembered in the browser. */
import { savedChoice } from "./saved";

export const { set: setDebug, use: useDebug } = savedChoice("debug", ["off", "on"], "off");
