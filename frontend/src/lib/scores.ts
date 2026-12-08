import type { Pipeline } from "./ask";

type Scores = {
  outcome: number;
  refusals: string;
  falseRefusals: number;
  figures: number;
  seconds: number;
  usd: number;
};

/** Checkpoint 6b's comparison, copied from README.md's results table (a test holds them together). */
export const scores: Record<Pipeline, Scores> = {
  v1: { outcome: 0.77, refusals: "19/19", falseRefusals: 0.09, figures: 0.78, seconds: 11.0, usd: 0.0013 },
  v2: { outcome: 0.83, refusals: "15/19", falseRefusals: 0.04, figures: 0.89, seconds: 8.9, usd: 0.027 },
};

export const RESULTS_URL =
  "https://github.com/j00h0le/ask-dart/blob/main/evals/results/README.md#checkpoint-6b-v1-and-v2-compared";
