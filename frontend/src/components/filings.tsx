import { SideNav, SideNavItem, SideNavSection } from "@astryxdesign/core/SideNav";
import { Text } from "@astryxdesign/core/Text";
import { useEffect, useState, type ComponentProps } from "react";

import { byCompany, fetchFilings, shortName, type Filing } from "@/lib/filings";
import type { Labels } from "@/lib/labels";

/** The filings the answers draw on, by company; each opens on DART. */
export function Filings({ t }: { t: Labels }) {
  const [filings, setFilings] = useState<Filing[] | null>();
  useEffect(() => {
    fetchFilings().then(setFilings);
  }, []);

  const companies = byCompany(filings ?? []);
  let status = t.filingsLoading;
  if (filings) status = t.filingsCount(companies.length, filings.length);
  else if (filings === null) status = t.filingsFailed;
  return (
    <SideNav aria-label={t.filings} resizable={{ defaultWidth: 320, minWidth: 240, maxWidth: 480, autoSaveId: "filings" }}>
      <SideNavSection title={t.filings} subtitle={status}>
        {companies.map(([company, its]) => (
          <SideNavItem
            key={company}
            label={company}
            endContent={<Text type="supporting">{its.length}</Text>}
            collapsible={{ defaultIsCollapsed: true }}
          >
            {its.map(({ url, report, date }) => (
              <SideNavItem
                key={url}
                as={NewTab}
                href={url}
                size="sm"
                label={shortName(report)}
                endContent={<Text type="supporting">{date}</Text>}
              />
            ))}
          </SideNavItem>
        ))}
      </SideNavSection>
    </SideNav>
  );
}

/** DART opens beside the conversation, which a reload would lose. */
const NewTab = (props: ComponentProps<"a">) => <a {...props} target="_blank" rel="noopener noreferrer" />;
