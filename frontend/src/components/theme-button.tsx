import { Button } from "@astryxdesign/core/Button";
import { Icon } from "@astryxdesign/core/Icon";
import { useMediaQuery } from "@astryxdesign/core/hooks";
import type { SVGProps } from "react";

import { labels } from "@/lib/labels";
import { useLanguage } from "@/lib/language";
import { otherMode, setThemeMode, useThemeMode } from "@/lib/theme-mode";

const line = { fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round" } as const;

const Moon = (props: SVGProps<SVGSVGElement>) => (
  <svg viewBox="0 0 24 24" {...line} {...props}>
    <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
  </svg>
);

const Sun = (props: SVGProps<SVGSVGElement>) => (
  <svg viewBox="0 0 24 24" {...line} {...props}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);

/** Switches between light and dark; the icon shows the mode it switches to. */
export function ThemeButton() {
  const t = labels[useLanguage()];
  const mode = useThemeMode();
  const next = otherMode(mode, useMediaQuery("(prefers-color-scheme: dark)"));
  return (
    <Button
      label={next === "dark" ? t.toDark : t.toLight}
      variant="ghost"
      icon={<Icon icon={next === "dark" ? Moon : Sun} />}
      isIconOnly
      onClick={() => setThemeMode(next)}
    />
  );
}
