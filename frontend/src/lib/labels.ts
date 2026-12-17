/** Every word the UI shows, in Korean and English. */
import type { Failure, FailureCode, Final, Mode, SearchStage, Step } from "./ask";

function dollars(usd: number) {
  if (usd === 0) return "$0";
  return usd < 0.001 ? "<$0.001" : "$" + usd.toFixed(usd < 0.01 ? 3 : 2);
}

export type Example = { kind: string; question: string; mode: Mode };

/** A box in the diagrams of how the pipelines work. */
export type HowStep = { name: string; about: string };

export const ko = {
  about: "한국 기업 공시(DART)에 대해 묻고, 출처가 달린 답을 받으세요.",
  pipeline: "답변 방식",
  pipelines: {
    v1: { name: "기본", about: "기본 방식은 정해진 네 단계(이해, 검색, 작성, 확인)로 답합니다." },
    v2: { name: "에이전트", about: "에이전트 방식은 무엇을 찾아볼지 스스로 정합니다." },
  },
  how: {
    title: "작동 방식",
    back: "대화로 돌아가기",
    intro: "두 방식은 같은 공시와 같은 검색을 씁니다. 다음에 무엇을 할지 누가 정하는지가 다릅니다.",
    foundationTitle: "함께 쓰는 기반",
    foundation: [
      { name: "공시", about: "30개 회사의 사업보고서, 올해 분기·반기보고서, 주요사항보고서를 DART에서 가져옵니다." },
      { name: "본문과 수치", about: "보고서를 목차에 따라 나누고, 조각마다 회사와 기간을 붙입니다. 재무제표 수치는 따로 저장합니다." },
      { name: "하이브리드 검색", about: "뜻이 비슷한 본문(BGE-M3)과 단어가 일치하는 본문(BM25)을 함께 찾아 순위를 합칩니다(RRF)." },
      { name: "재정렬", about: "다국어 모델(Voyage rerank-3)이 상위 50개를 질문과 맞는 순서로 다시 정렬합니다." },
    ] as HowStep[],
    splitTitle: "갈라지는 지점",
    v1About: "코드가 순서를 정합니다. 모든 질문이 같은 네 단계를 거칩니다. 모델: Claude Haiku 5.5",
    v1: [
      { name: "질문 이해", about: "회사, 기간, 검색어를 정리합니다. 회사 이름이 모호하면 되묻고, 수록되지 않은 회사면 여기서 멈춥니다." },
      { name: "검색", about: "회사와 기간마다 한 번씩, 최대 6번 검색합니다. 기준 점수를 넘은 본문을 5개까지 쓰고, 수치 질문이면 재무제표 수치도 가져옵니다." },
      { name: "답변 작성", about: "문장마다 출처를 달고, 찾지 못한 내용을 밝힙니다." },
      { name: "근거 확인", about: "모델이 문장을 출처와 대조하고, 코드가 숫자를 확인합니다. 근거가 없는 문장은 뺍니다." },
    ] as HowStep[],
    v2About: "모델이 순서를 정합니다. 질문에 따라 단계 수가 달라집니다. 모델: Claude Sonnet 5.5",
    loopTitle: "조사 반복",
    loop: [
      { name: "다음 할 일 결정", about: "무엇이 더 필요한지 판단합니다." },
      { name: "도구 사용", about: "공시 검색(본문 8개씩), 본문 읽기, 보고서 항목 조회, 재무제표 조회, 계산 중에서 고릅니다." },
      { name: "결과 읽기", about: "찾은 내용으로 충분한지 봅니다." },
    ] as HowStep[],
    loopEnds: "충분할 때까지 처음으로 돌아갑니다. 단계, 비용, 시간 한도는 코드가 지킵니다.",
    v2: [
      { name: "답변이나 보고서 작성", about: "출처를 달아 쓰고, 찾지 못한 내용을 밝힙니다. 보고서는 이 방식만 씁니다." },
      { name: "숫자 확인", about: "코드가 출처 표시와 단위가 있는 숫자(원, %, 주, 명)를 대조합니다. 틀리면 한 번 고칠 기회를 주고, 그래도 맞지 않는 문장은 뺍니다." },
    ] as HowStep[],
    endings: "끝은 같습니다. 답하거나, 일부만 답하고 빠진 것을 밝히거나, 근거가 없다고 하거나, 어느 회사인지 되묻습니다.",
    scoresTitle: "비교 결과",
    scoresAbout: "같은 질문 143개를 두 방식에 한 번씩 물었습니다. 질문에 따라 강점이 달라 승자를 정하지 않습니다.",
    measure: "항목",
    scores: {
      outcome: "답변, 일부 답변, 거절, 되묻기를 맞게 선택",
      figures: "질문한 수치가 정확함",
      refusals: "답할 수 없는 질문에 답하지 않음",
      falseRefusals: "답할 수 있는 질문을 잘못 거절",
      seconds: "걸린 시간 (중앙값)",
      usd: "질문당 비용 (중앙값)",
    },
    scoresNote: "최종 측정, 2026년 12월. 답할 수 없는 질문에는 거절하거나, 질문한 내용이 공시에 없다고 밝히는 일부 답변을 하면 맞는 것으로 봅니다. 개발 중 한 번도 보지 않은 질문 20개에서는 기본 방식이 70%, 에이전트 방식이 100% 맞게 선택했고, 질문한 수치는 각각 61%, 89%가 정확했습니다. 한 번씩만 측정해 작은 차이는 우연일 수 있습니다.",
    fullResults: "전체 결과 보기 (영어)",
  },
  // not from the locked test sets (`evals/`); each needs the filings' text, so the agent searches and reranks
  examples: [
    { kind: "회사 비교", question: "삼성전자와 SK하이닉스는 2025년 사업보고서에서 AI 메모리 수요와 경쟁 상황을 각각 어떻게 설명해?", mode: "answer" },
    { kind: "연도별 변화", question: "현대자동차의 전동화 전략은 2024년과 2025년 사업보고서 사이에 어떻게 달라졌어?", mode: "answer" },
    { kind: "원인 분석", question: "LG에너지솔루션의 2025년 매출은 줄었는데 영업이익은 왜 늘었어?", mode: "answer" },
    { kind: "보고서", question: "하이브와 JYP엔터테인먼트의 2025년 사업 전략과 위험 요인을 비교하는 보고서를 써줘", mode: "report" },
  ] as Example[],
  filings: "수록 공시",
  filingsCount: (companies: number, filings: number) => `${companies}개 회사 · ${filings}건`,
  filingsLoading: "불러오는 중… 처음에는 20초쯤 걸릴 수 있습니다.",
  filingsFailed: "공시 목록을 불러오지 못했습니다.",
  footer:
    "자료: 금융감독원 전자공시시스템(DART). 답변의 정확성을 보장하지 않으며, 투자 조언이 아닙니다. 질문은 답변을 위해 외부 AI 서비스로 전송되고 대화는 약 30일간 저장됩니다. 질문과 답변은 서비스 점검을 위해 외부 기록 서비스(Langfuse)에 더 오래 남을 수 있으니, 개인정보를 입력하지 마세요.",
  placeholder: "예: 삼성전자 2025년 영업이익은?",
  newChat: "새 대화",
  otherLanguage: "English",
  toDark: "다크 모드로 전환",
  toLight: "라이트 모드로 전환",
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
  how: {
    title: "How it works",
    back: "Back to the chat",
    intro: "Both use the same filings and the same search. They differ in who decides what to do next.",
    foundationTitle: "What they share",
    foundation: [
      { name: "Filings", about: "Annual reports, this year's quarterly and half-year reports, and major-event reports of 30 companies, from DART." },
      { name: "Passages and figures", about: "Reports are split by section, and each passage is labelled with its company and period. Financial statement figures are stored separately." },
      { name: "Hybrid search", about: "Finds passages close in meaning (BGE-M3) and passages with the same words (BM25), and merges the two rankings (RRF)." },
      { name: "Reranking", about: "A multilingual model (Voyage rerank-3) reorders the top 50 by how well they fit the question." },
    ],
    splitTitle: "Where they split",
    v1About: "Code sets the order: every question goes through the same four steps. Model: Claude Haiku 5.5",
    v1: [
      { name: "Understand the question", about: "Works out the companies, periods and search terms. It asks back if a company name is ambiguous, and stops here if the company isn't covered." },
      { name: "Search", about: "One search per company and period, up to 6. It keeps up to 5 passages above a score cutoff, and adds financial statement figures if the question asks for one." },
      { name: "Write the answer", about: "Cites a source for each statement and says what it couldn't find." },
      { name: "Check the claims", about: "A model compares each statement with its sources, and code checks the numbers. Unsupported statements are removed." },
    ],
    v2About: "The model sets the order: the number of steps depends on the question. Model: Claude Sonnet 5.5",
    loopTitle: "Research loop",
    loop: [
      { name: "Decide what to do next", about: "Works out what is still needed." },
      { name: "Use a tool", about: "Search filings (8 passages at a time), read a section, look up report data, look up financials, or calculate." },
      { name: "Read the results", about: "Judges whether that is enough." },
    ],
    loopEnds: "Goes back to the start until it has enough. Code enforces limits on steps, cost and time.",
    v2: [
      { name: "Write the answer or report", about: "Cites its sources and says what it couldn't find. Only this pipeline writes reports." },
      { name: "Check the numbers", about: "Code checks the citations and the numbers that have a unit (won, %, shares, people). A mistake gets one chance to be fixed; a sentence that still fails is removed." },
    ],
    endings:
      "Both end the same way: an answer, a partial answer that says what's missing, a refusal when the filings don't support one, or a question back about which company you mean.",
    scoresTitle: "How they compare",
    scoresAbout: "The same 143 questions, asked once of each. Their strengths depend on the question, so there is no winner.",
    measure: "Measure",
    scores: {
      outcome: "Right choice to answer, answer in part, refuse or ask back",
      figures: "Requested figures correct",
      refusals: "Didn't answer unanswerable questions",
      falseRefusals: "Wrongly refused answerable questions",
      seconds: "Time (median)",
      usd: "Cost per question (median)",
    },
    scoresNote: "The final scores, December 2026. For an unanswerable question, a refusal or a partial answer saying that what was asked isn't in the filings both count as right. On 20 held-out questions never seen while building, Standard made the right choice on 70% and Agentic on 100%, with requested figures correct on 61% and 89%. Each was run once, so small differences may be chance.",
    fullResults: "See the full results",
  },
  examples: [
    { kind: "Two companies", question: "How do Samsung Electronics and SK Hynix each describe AI memory demand and competition in their 2025 annual reports?", mode: "answer" },
    { kind: "Year to year", question: "How did Hyundai Motor's electrification strategy change between its 2024 and 2025 annual reports?", mode: "answer" },
    { kind: "Cause", question: "Why did LG Energy Solution's operating profit rise in 2025 while its revenue fell?", mode: "answer" },
    { kind: "Report", question: "Write a report comparing HYBE's and JYP Entertainment's 2025 business strategies and risks", mode: "report" },
  ],
  filings: "Covered filings",
  filingsCount: (companies, filings) => `${companies} companies · ${filings} filings`,
  filingsLoading: "Loading… the first visit can take about 20 seconds.",
  filingsFailed: "The list of filings couldn't be loaded.",
  footer:
    "Data: DART, the Financial Supervisory Service's filing system. Accuracy is not guaranteed, and nothing here is investment advice. Questions are sent to outside AI services to be answered, and conversations are kept for about 30 days. Questions and answers may stay longer in an outside logging service (Langfuse) so we can check how the site is working. Please don't enter personal information.",
  placeholder: "e.g. LG Chem's profit in 2025?", // one line on a phone
  newChat: "New chat",
  otherLanguage: "한국어",
  toDark: "Switch to dark mode",
  toLight: "Switch to light mode",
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
