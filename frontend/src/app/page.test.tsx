import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import Home from "@/app/page";
import { Providers } from "@/app/providers";

test("the page renders in the theme, with the app's name as its heading", () => {
  const html = renderToString(
    <Providers>
      <Home />
    </Providers>,
  );

  expect(html).toMatch(/<h1[^>]*>Ask DART<\/h1>/);
});
