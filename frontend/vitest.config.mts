import { defineConfig } from "vitest/config";

// Plain Node, no simulated browser: the tests cover logic, and pages are looked at in a real browser.
export default defineConfig({
  resolve: { tsconfigPaths: true }, // "@/..." imports
  test: { environment: "node" },
});
