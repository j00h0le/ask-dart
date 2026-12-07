/** Every word the UI shows, in Korean and English. */
import type { Failure, FailureCode, Final, Mode, Step } from "./ask";

const dollars = (usd: number) => "$" + usd.toFixed(usd < 0.01 ? 3 : 2);

type Example = { kind: string; question: string; mode: Mode };

export const ko = {
  about: "한국 기업 공시(DART)에 대해 묻고, 출처가 달린 답을 받으세요.",
  // not from the locked test sets (`evals/`)
  examples: [
    { kind: "수치", question: "LG화학의 2025년 영업이익은?", mode: "answer" },
    { kind: "비교", question: "삼성전자와 SK하이닉스의 2025년 영업이익을 비교해줘", mode: "answer" },
    { kind: "주요 사건", question: "NAVER가 2026년에 결정한 유상증자의 목적과 규모는?", mode: "answer" },
    { kind: "보고서", question: "삼성전자의 2025년 실적을 2024년과 비교하는 보고서를 써줘", mode: "report" },
  ] as Example[],
  filings: "수록 공시",
  filingsCount: (companies: number, filings: number) => `${companies}개 회사 · ${filings}건`,
  filingsLoading: "불러오는 중…",
  filingsFailed: "공시 목록을 불러오지 못했습니다.",
  footer:
    "자료: 금융감독원 전자공시시스템(DART). 답변의 정확성을 보장하지 않으며, 투자 조언이 아닙니다.",
  placeholder: "예: 삼성전자 2025년 영업이익은?",
  newChat: "새 대화",
  otherLanguage: "English",
  mode: "답변 형식",
  answer: "답변",
  report: "보고서",
  reportPlaceholder: "예: 삼성전자 2025년 실적 보고서를 써줘",
  partial: "일부만 답변",
  refuse: "근거를 찾지 못함",
  stoppedEarly: "질문당 한도에 도달해 조사를 일찍 마쳤습니다.",
  thinking: "생각하는 중…",
  writing: "내용을 쓰고 숫자를 확인하는 중…",
  stopped: "중지했습니다.",
  stepFailed: "찾지 못했습니다",
  steps: (n: number) => `조사 ${n}단계`,
  spent: (seconds: number, usd: number) => `${seconds.toFixed(1)}초 · ${dollars(usd)}`,
  contents: "목차",
  source: (n: number) => `출처 ${n}`,
  openOnDart: "DART에서 공시 보기",
  resizePanel: "출처 패널 크기 조절",
  company: "회사",
  section: "위치",
  item: "항목",
  period: "기간",
  basis: "기준",
  value: "값",
  agentRead: "에이전트가 읽은 내용",
  formula: "계산식",
  inputs: "입력값",
  copiedNumbers: "공시 본문에서 옮긴 숫자 (계산식에 표시)",
  tools: {
    search_filings: "공시 검색",
    read_section: "본문 읽기",
    get_report_facts: "보고서 항목 조회",
    get_financials: "재무제표 조회",
    calculate_metric: "계산",
  } as Record<string, string>,
  metrics: {
    operating_margin: "영업이익률",
    net_margin: "순이익률",
    gross_margin: "매출총이익률",
    cost_of_sales_ratio: "매출원가율",
    sga_ratio: "판관비율",
    debt_ratio: "부채비율",
    equity_ratio: "자기자본비율",
    growth: "증가율",
    cagr: "연평균성장률",
  } as Record<string, string>,
  failures: {
    thread_busy: "이 대화의 이전 질문이 아직 끝나지 않았습니다. 잠시 후 다시 물어보세요.",
    rate_limit: "질문이 너무 많습니다. 잠시 후 다시 물어보세요.",
    daily_limit: "오늘 사용할 수 있는 예산을 모두 썼습니다. 내일(한국 시간) 다시 물어보세요.",
    bad_request: "질문을 처리할 수 없습니다. 2,000자 이내로 다시 써 보세요.",
    no_answer: "답변을 완성하지 못했습니다. 다시 물어보세요.",
    internal: "문제가 생겼습니다. 다시 물어보세요.",
    cut_off: "연결이 끊겨 답변을 받지 못했습니다. 다시 물어보세요.",
    unreachable: "서버에 연결할 수 없습니다. 잠시 후 다시 물어보세요.",
  } as Record<FailureCode, string>,
  retryAfter: (wait: string) => `${wait} 후에 다시 물어볼 수 있습니다.`,
  seconds: (n: number) => `${n}초`,
  minutes: (n: number) => `${n}분`,
  hours: (n: number) => `${n}시간`,
};

export type Labels = typeof ko;

export const en: Labels = {
  about: "Ask about Korean company filings (DART) and get answers with their sources.",
  examples: [
    { kind: "Figure", question: "What was LG Chem's operating profit in 2025?", mode: "answer" },
    { kind: "Comparison", question: "Compare Samsung Electronics' and SK Hynix's 2025 operating profit", mode: "answer" },
    { kind: "Event", question: "Why did NAVER decide to issue new shares in 2026, and how much will it raise?", mode: "answer" },
    { kind: "Report", question: "Write a report comparing Samsung Electronics' 2025 results with 2024", mode: "report" },
  ],
  filings: "Covered filings",
  filingsCount: (companies, filings) => `${companies} companies · ${filings} filings`,
  filingsLoading: "Loading…",
  filingsFailed: "The list of filings couldn't be loaded.",
  footer:
    "Data: DART, the Financial Supervisory Service's filing system. Accuracy is not guaranteed, and nothing here is investment advice.",
  placeholder: "e.g. LG Chem's profit in 2025?", // one line on a phone
  newChat: "New chat",
  otherLanguage: "한국어",
  mode: "Reply format",
  answer: "Answer",
  report: "Report",
  reportPlaceholder: "e.g. A report on LG Chem's 2025",
  partial: "Partial answer",
  refuse: "No support found",
  stoppedEarly: "The research ended early: it reached the limit for one question.",
  thinking: "Thinking…",
  writing: "Writing and checking the numbers…",
  stopped: "Stopped.",
  stepFailed: "Nothing came back",
  steps: (n) => `${n} research ${n === 1 ? "step" : "steps"}`,
  spent: (seconds, usd) => `${seconds.toFixed(1)} s · ${dollars(usd)}`,
  contents: "Contents",
  source: (n) => `Source ${n}`,
  openOnDart: "Open the filing on DART",
  resizePanel: "Resize the source panel",
  company: "Company",
  section: "Section",
  item: "Item",
  period: "Period",
  basis: "Basis",
  value: "Value",
  agentRead: "What the agent read",
  formula: "Formula",
  inputs: "Inputs",
  copiedNumbers: "Numbers copied from a filing's text (shown in the formula)",
  tools: {
    search_filings: "Search filings",
    read_section: "Read section",
    get_report_facts: "Look up report data",
    get_financials: "Look up financials",
    calculate_metric: "Calculate",
  },
  metrics: {
    operating_margin: "Operating margin",
    net_margin: "Net margin",
    gross_margin: "Gross margin",
    cost_of_sales_ratio: "Cost of sales ratio",
    sga_ratio: "SG&A ratio",
    debt_ratio: "Debt ratio",
    equity_ratio: "Equity ratio",
    growth: "Growth",
    cagr: "Compound annual growth",
  },
  failures: {
    thread_busy: "This conversation's last question hasn't ended yet. Ask again in a moment.",
    rate_limit: "Too many questions. Ask again in a moment.",
    daily_limit: "Today's budget is used up. Ask again tomorrow (Korean time).",
    bad_request: "This question can't be processed. Try again in under 2,000 characters.",
    no_answer: "The answer couldn't be finished. Please ask again.",
    internal: "Something went wrong. Please ask again.",
    cut_off: "The connection was lost before the answer arrived. Please ask again.",
    unreachable: "Can't reach the server. Ask again in a moment.",
  },
  retryAfter: (wait) => `You can ask again in ${wait}.`,
  seconds: (n) => `${n} s`,
  minutes: (n) => `${n} min`,
  hours: (n) => `${n} h`,
};

export const labels = { ko, en };
export type Language = keyof typeof labels;

/** A tool call in plain words: what was done, and to what. */
export function describeStep({ name, args }: Pick<Step, "name" | "args">, t: Labels) {
  const parts: Record<string, unknown[]> = {
    search_filings: [args.query, args.company, args.year, args.report_type, args.section],
    read_section: [args.section || t.contents],
    get_report_facts: [args.company, args.item, args.period],
    get_financials: [args.company, args.accounts, args.periods, args.basis],
    calculate_metric: [
      t.metrics[String(args.metric)] ?? args.metric,
      withoutIds(args.expression),
      args.account,
      args.company,
      args.compare_to,
      args.period,
    ],
  };
  const target = (parts[name] ?? [])
    .filter(Boolean)
    .map((part) => (Array.isArray(part) ? part.join(", ") : String(part)))
    .join(" · ");
  return { name: t.tools[name] ?? name, target: target || undefined };
}

/** "1,200[p1] - 1,000[p1]" without its ids; nothing if only operators are left. */
function withoutIds(expression: unknown) {
  const shown = String(expression ?? "").replace(/\[[^\]]*\]/g, "").trim();
  return /[\p{L}\d]/u.test(shown) ? shown : undefined;
}

export function describeFailure({ code, retryAfter }: Failure, t: Labels) {
  if (!retryAfter) return { title: t.failures[code] };
  const wait =
    retryAfter < 60
      ? t.seconds(retryAfter)
      : retryAfter < 3600
        ? t.minutes(Math.ceil(retryAfter / 60))
        : t.hours(Math.ceil(retryAfter / 3600));
  return { title: t.failures[code], description: t.retryAfter(wait) };
}

/** Whether a limit on one question ended the research before the agent was done. */
export const endedEarly = ({ stop }: Final) => stop !== null && ["steps", "spend", "time"].includes(stop);
