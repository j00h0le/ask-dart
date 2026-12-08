/** Every word the UI shows, in Korean and English. */
import type { Failure, FailureCode, Final, Mode, SearchStage, Step } from "./ask";

function dollars(usd: number) {
  if (usd === 0) return "$0";
  return usd < 0.001 ? "<$0.001" : "$" + usd.toFixed(usd < 0.01 ? 3 : 2);
}

export type Example = { kind: string; question: string; mode: Mode };

export const ko = {
  about: "한국 기업 공시(DART)에 대해 묻고, 출처가 달린 답을 받으세요.",
  pipeline: "답변 방식",
  pipelines: {
    v1: { name: "기본", about: "기본 방식은 정해진 네 단계(이해, 검색, 작성, 확인)로 답합니다." },
    v2: { name: "에이전트", about: "에이전트 방식은 무엇을 찾아볼지 스스로 정합니다." },
  },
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
  source: (label: string) => `출처 ${label}`,
  openOnDart: "DART에서 공시 보기",
  resizePanel: "오른쪽 패널 크기 조절",
  resizeTrace: "검색 과정과 출처의 높이 조절",
  debug: "디버그",
  trace: {
    title: "검색 과정",
    searches: "검색 선택",
    search: (n: number, of: number) => `검색 ${n} / ${of}`,
    movedUp: "순위 상승",
    noQuestion: "질문하면 공시 검색 과정이 여기에 표시됩니다.",
    noneYet: "아직 공시 검색이 없습니다.",
    none: "이 질문에는 공시 검색을 하지 않았습니다.",
    answeredWithout: "공시 검색 없이 답했습니다.",
    noPassages: "찾은 본문이 없습니다.",
    widened: "필터로 찾지 못해 더 넓게 다시 검색했습니다.",
    passages: (n: number) => `에이전트에게 전달한 본문 ${n}개`,
    kept: (n: number, dropped: number) =>
      `모델에게 전달한 본문 ${n}개${dropped ? ` · 기준 점수 미달 ${dropped}개` : ""}`,
    underCutoff: "기준 점수 미달, 전달 안 함",
    passage: "본문",
    ranks: "단계별 순위입니다. —는 상위 100위 밖입니다.",
    mergedRanks: "Dense와 BM25는 검색어별 순위 중 가장 높은 순위, RRF는 검색어를 합친 뒤의 순위입니다. —는 상위 100위 밖입니다.",
    found: (n: number) => `${n}개`,
    cached: "캐시",
    status: { waiting: "대기", running: "진행 중", done: "완료", failed: "실패", skipped: "실행 안 함" },
  },
  company: "회사",
  section: "위치",
  item: "항목",
  period: "기간",
  basis: "기준",
  value: "값",
  agentRead: "모델이 읽은 내용",
  formula: "계산식",
  inputs: "입력값",
  copiedNumbers: "공시 본문에서 옮긴 숫자 (계산식에 표시)",
  tools: {
    search_filings: "공시 검색",
    read_section: "본문 읽기",
    get_report_facts: "보고서 항목 조회",
    get_financials: "재무제표 조회",
    calculate_metric: "계산",
    // v1's stages
    understand: "질문 이해",
    search: "검색",
    write: "답변 작성",
    check: "근거 확인",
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
  pipeline: "How it answers",
  pipelines: {
    v1: { name: "Standard", about: "Standard answers in four fixed steps: understand, search, write, check." },
    v2: { name: "Agentic", about: "Agentic decides for itself what to look up." },
  },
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
  source: (label) => `Source ${label}`,
  openOnDart: "Open the filing on DART",
  resizePanel: "Resize the right panel",
  resizeTrace: "Resize the retrieval trace and the source",
  debug: "Debug",
  trace: {
    title: "Retrieval trace",
    searches: "Choose a search",
    search: (n, of) => `Search ${n} of ${of}`,
    movedUp: "Moved up",
    noQuestion: "Ask a question to see its filing searches here.",
    noneYet: "No filing search yet.",
    none: "No filing search for this question.",
    answeredWithout: "Answered without a filing search.",
    noPassages: "No passages found.",
    widened: "The filters found nothing, so this search runs without them.",
    passages: (n) => (n === 1 ? "1 passage given to the agent" : `Top ${n} passages given to the agent`),
    kept: (n, dropped) =>
      `${n === 1 ? "1 passage" : `${n} passages`} given to the model${dropped ? ` · ${dropped} under the cutoff` : ""}`,
    underCutoff: "Under the cutoff, not given to the model",
    passage: "Passage",
    ranks: "Ranks at each stage. — means outside the top 100.",
    mergedRanks:
      "Dense and BM25 show the best rank from any query; RRF is the rank once the queries are merged. — means outside the top 100.",
    found: (n) => `${n} kept`,
    cached: "cached",
    status: { waiting: "Waiting", running: "Running", done: "Done", failed: "Failed", skipped: "Not run" },
  },
  company: "Company",
  section: "Section",
  item: "Item",
  period: "Period",
  basis: "Basis",
  value: "Value",
  agentRead: "What the model read",
  formula: "Formula",
  inputs: "Inputs",
  copiedNumbers: "Numbers copied from a filing's text (shown in the formula)",
  tools: {
    search_filings: "Search filings",
    read_section: "Read section",
    get_report_facts: "Look up report data",
    get_financials: "Look up financials",
    calculate_metric: "Calculate",
    understand: "Understand the question",
    search: "Search",
    write: "Write the answer",
    check: "Check the claims",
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

/** A search's stages, by their technical names in both languages. */
export const stageNames: Record<SearchStage["name"], string> = {
  dense: "Dense retrieval",
  bm25: "Sparse retrieval (BM25)",
  fusion: "Reciprocal rank fusion",
  merge: "Query merge",
  rerank: "Reranking",
};

export const labels = { ko, en };
export type Language = keyof typeof labels;

/** A step in plain words: what was done, and to what. */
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
