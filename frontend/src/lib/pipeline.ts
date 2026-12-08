/** The pipeline in front, remembered in the browser. */
import type { Pipeline } from "./ask";
import { savedChoice } from "./saved";

export const { set: setPipeline, use: usePipeline } = savedChoice<Pipeline>("pipeline", ["v1", "v2"], "v2");
