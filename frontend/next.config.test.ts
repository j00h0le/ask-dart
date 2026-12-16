import { expect, test } from "vitest";

import config from "./next.config";

test("every page refuses to be framed and tells other sites nothing about the visit", async () => {
  const [{ source, headers }] = await config.headers!();
  expect(source).toBe("/(.*)");
  expect(Object.fromEntries(headers.map((h) => [h.key, h.value]))).toEqual({
    "Content-Security-Policy": "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
  });
});
