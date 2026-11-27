# What do OpenDART's terms say about storing, showing, attributing and commercially using API data, and do they restrict a public demo?

**Answer:** The 오픈API 이용약관 (effective 2020-01-21) has no clause on storage, redistribution, attribution or commercial use. It covers call quotas, one key per member, no key sharing, and a ban on abusive traffic. Nothing in it forbids a public demo that keeps its own key server-side. Copyright in the filings themselves was not settled by a primary source.
**Confidence:** medium. I read the full terms page, but they are silent on most points, and I could not open the statute text.

## Evidence

- Anyone (individual, company, organization) may use the API ("활용을 원하시는 누구든지...") ([OpenDART intro](https://opendart.fss.or.kr/intro/main.do), checked 2026-11-25).
- 제11조①: services are "원칙적으로 무료" (free in principle). Some may become paid, with prior notice. Commercial use is neither allowed nor banned in the text ([이용약관](https://opendart.fss.or.kr/intro/terms.do), checked 2026-11-25).
- 제10조④⑤: usage has a quota posted on the site, and FSS may change it with notice. No number is in the terms.
- 제10조⑥: use can be restricted for "과도한 네트워크 접속, 불법적인 해킹시도" that hinder operation. 제20조④: FSS can claim damages for deliberate abuse.
- The 20,000 per day figure comes only from the dev guide, which describes error 020 ("요청 제한을 초과하였습니다") as usually appearing at about 20,000 requests. It says the threshold can differ ([API guide](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001), checked 2026-11-25). Other limits: 100 results per page, and a 3-month search window without a corp_code.
- 제19조②: members must not let third parties use their ID, password or 인증키. 제19조⑤: no more than one key per member. 제19조③: the member bears any damage from a leaked or misused key. 제19조④: report a stolen key immediately. 제20조②: key theft or deliberate leaking can end the contract with no prior notice.
- 제20조② also allows suspension for use meant to harm the national interest or public good, harm another person's reputation, or cause others economic loss.
- 제16조①: copyright in the "오픈API 서비스 및 관련 프로그램" belongs to FSS. This covers the service and its programs, not filings. 제16조④ and 제5조: matters the terms don't cover follow the Copyright Act and the 공공데이터법 (Public Data Act).
- 제23조①: FSS does not guarantee accuracy or completeness. Filings are written under the filer's own responsibility.
- Secondary only: a search summary says Copyright Act 제7조 excludes government notices, statutes and court rulings from protection. A private company's 사업보고서 is not in that list, so do not assume filings are public domain ([search result list](https://korea.legal/wiki/%ec%a0%80%ec%9e%91%ea%b6%8c%eb%b2%95-%ec%a0%9c7%ec%a1%b0/), secondary, not opened). An Apify page claims a "§5" key-per-consumer rule, which I could not match to the real terms. I did not use it.

## What this means for Ask DART

- Keep the DART key server-side only. Never ship it to the browser, never log or commit it, and never offer it as a shared or public API (제19조).
- Do not proxy DART as a general API. Serve only answers, short excerpts and citations, and rate-limit the public endpoint.
- Keep ingestion offline and cached in `data/raw/`, and stay far below 20,000 calls a day with backoff on error 020. Handle 011 and 901 explicitly.
- Keep excerpts short and cite every one with a link to the filing in DART's viewer. Do not bulk-republish filing text or offer data downloads.
- Add a footer saying the data comes from DART (금융감독원 전자공시시스템), that accuracy is not guaranteed (제23조), and that this is not investment advice. Attribution is not required, but this is cheap and sensible.
- Keep the demo non-commercial: free, no ads, no paywall.

## Still unknown

- Whether filings are copyrighted by the filers. Only the filing page's own notice, the 공공데이터법 and Copyright Act 제7조 could settle it, and I could not open any of them. I also did not check the dart.fss.or.kr footer or 저작권 notice.
- Whether FSS treats storing and showing excerpts as redistribution. The terms don't say. Ask FSS at 1332 or the OpenDART Q&A if the demo grows beyond a portfolio piece.
