import type { Pipeline } from "./ask";

type Scores = {
  outcome: number;
  refusals: string;
  falseRefusals: number;
  figures: number;
  seconds: number;
  usd: number;
};

/** The final scores on the 143 development and probe questions (task 9.3), copied from README.md's results table (a test holds them together). */
export const scores: Record<Pipeline, Scores> = {
  v1: { outcome: 0.77, refusals: "19/19", falseRefusals: 0.09, figures: 0.78, seconds: 11.0, usd: 0.0013 },
  v2: { outcome: 0.94, refusals: "19/19", falseRefusals: 0.01, figures: 0.91, seconds: 7.8, usd: 0.028 },
};

export const RESULTS_URL =
  "https://github.com/j00h0le/ask-dart/blob/main/evals/results/README.md#final-scoring-v1-and-v2-task-93-adr-0080";
