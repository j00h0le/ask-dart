import { Button } from "@astryxdesign/core/Button";

import { labels } from "@/lib/labels";
import { setLanguage, useLanguage } from "@/lib/language";

export function LanguageButton() {
  const language = useLanguage();
  return (
    <Button
      label={labels[language].otherLanguage}
      variant="ghost"
      onClick={() => setLanguage(language === "ko" ? "en" : "ko")}
    />
  );
}
