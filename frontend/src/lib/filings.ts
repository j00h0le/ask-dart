/** What the corpus covers: `GET /filings` (`backend/api/events.py`). */
import { API_URL } from "./ask";

export type Filing = { company: string; report: string; date: string; url: string };

/** By company, newest first; null when the list can't be had. */
export async function fetchFilings(): Promise<Filing[] | null> {
  try {
    const response = await fetch(`${API_URL}/filings`);
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

export const byCompany = (filings: Filing[]) => [...Map.groupBy(filings, (filing) => filing.company)];

/** An event filing goes by its event: "주요사항보고서(회사합병결정)" is "회사합병결정". */
export const shortName = (report: string) =>
  report.replace(/주요사항보고서\((.+)\)$/, "$1").replace(/^(\[[^\]]+\])\s*/, "$1 ");
