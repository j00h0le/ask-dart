/** The pipeline in front. Every visit opens on the agent; a choice lasts while the tab is open. */
import type { Pipeline } from "./ask";
import { savedChoice } from "./saved";

export const {
  get: getPipeline,
  set: setPipeline,
  use: usePipeline,
} = savedChoice<Pipeline>("pipeline", ["v1", "v2"], "v2", () => sessionStorage);
