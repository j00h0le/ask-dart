# Can an existing Python library replace our lxml parser for DART XBRL ZIPs (incl. notes)?

**Answer:** Probably not worth it. Only Arelle reads the full model (notes roles, dimensions, labels, units, decimals), but it is a heavy dependency and flags about half of DART filings as invalid XBRL. dart-fss and OpenDartReader only give statement-level tables or the raw ZIP, and py-xbrl is SEC-oriented and GPLv3.
**Confidence:** medium (primary sources read for metadata and dart-fss code; Arelle-on-DART behavior and speed not tested, nothing installed)

## Evidence

- dart-fss 0.5.0, released 2026-11-09, MIT, Python >=3.10, repo pushed 2026-11-09, 1 open issue. Hard dependencies include `arelle-release`, pandas, numpy, lxml, bs4 ([PyPI](https://pypi.org/pypi/dart-fss/json), [GitHub API](https://api.github.com/repos/josw123/dart-fss), checked 2026-12-02).
- dart-fss uses Arelle underneath: `xbrl.py` calls `Cntlr().modelManager.load(path)`, and `DartXbrl` wraps the `ModelXbrl`. It reads the parent-child (presentation) relationships, and takes the role code (D210000 etc.) from the bracketed Korean role label ([xbrl.py](https://raw.githubusercontent.com/josw123/dart-fss/master/dart_fss/xbrl/xbrl.py), [dart_xbrl.py](https://raw.githubusercontent.com/josw123/dart-fss/master/dart_fss/xbrl/dart_xbrl.py), checked 2026-12-02).
- dart-fss reaches statements only: getters for the eight statement types, with a filter that excludes note roles (e.g. D851100). Its HTML fallback explicitly skips '주석'. No notes-specific code found ([dart_xbrl.py](https://raw.githubusercontent.com/josw123/dart-fss/master/dart_fss/xbrl/dart_xbrl.py), [extract.py](https://raw.githubusercontent.com/josw123/dart-fss/master/dart_fss/fs/extract.py)).
- dart-fss output is a pandas table per role. Per-cell decimals, unit and fact id are not exposed. Dimension members are only column labels (ko/en, brackets stripped). Dates are shifted by one day (end made inclusive) ([table.py](https://raw.githubusercontent.com/josw123/dart-fss/master/dart_fss/xbrl/table.py)). Its underlying `ModelXbrl` is reachable (`DartXbrl.xbrl`), so it adds nothing over using Arelle directly for notes.
- OpenDartReader 0.3.3, 2026-08-10, MIT, Python >=3.13, 9 open issues. It only saves the XBRL ZIP (`finstate_xml`) and fetches the taxonomy list. It does not parse the ZIP, and its README says nothing on notes ([PyPI](https://pypi.org/pypi/opendartreader/json), [README](https://raw.githubusercontent.com/FinanceData/OpenDartReader/master/README.md)).
- Arelle (`arelle-release` 2.47.6, Apache-2.0 on PyPI, Python 3.11-3.14 classifiers, repo pushed 2026-11-30, 78 open issues). Core deps: lxml, numpy, openpyxl, pillow, pyparsing, regex, isodate, jsonschema, bottle and others ([PyPI](https://pypi.org/pypi/arelle-release/json), [GitHub API](https://api.github.com/repos/Arelle/Arelle)). In general it exposes facts with concept, context (period, `qnameDims` with member), unit, decimals, labels in any language and all relationship sets. This is from my knowledge of its API, not verified here.
- Arelle on DART: an arelle-users thread (July 2025) reports roughly half of 1,871 DART filings (2023 to Q1 2025) fail XBRL 2.1 / Dimensions 1.0 validation (role refs, label links, undefined explicit members, cycles) ([thread](https://groups.google.com/g/arelle-users/c/Ae0F_O_8QUI)). Loading is probably tolerant, but it is untested here, and facts may be dropped or warned about.
- py-xbrl 3.0.4, 2026-11-09, GPLv3, Python >=3.10, deps just requests/urllib3, 26 open issues. It is built for SEC instance documents. Docs mention no zip input, no non-SEC taxonomies and no labels (JSON output has a `dimensions` object) ([PyPI](https://pypi.org/pypi/py-xbrl/json), [docs](https://py-xbrl.readthedocs.io/en/latest/usage.html)). Fit for DART is unverified. GPLv3 is a licensing concern for a public portfolio repo.
- `python-xbrl`: not checked (old, believed unmaintained).
- Notes tagging itself is new: FSS extended XBRL tagging to listed companies' notes from FY2023, phased through FY2027. A new IFRS 18-based taxonomy is coming ([xbrl.org](https://www.xbrl.org/news/korea-rebuilds-its-xbrl-taxonomy-for-ifrs-18-and-opens-up-notes-data/)). Any parser must cope with taxonomy changes.

## Implications

Our notes work needs per-fact dimensions, labels, units and presentation roles. Only Arelle (directly, not dart-fss) could supply that, at the price of numpy/pillow/etc., slower loads and validation noise. Keeping the lxml module and borrowing dart-fss's role-code trick (regex the `[D8xxxxx]` from the role label) looks cheaper.

## Still unknown

Arelle's load time and memory per DART ZIP, and whether it silently drops facts on the invalid filings. A 30-minute spike on two cached ZIPs would settle it. Also not checked: python-xbrl, and the install size of Arelle.
