"""The results report renders the layer table from saved runs, so its numbers can't drift from them."""

import json

import pytest

from evals import report


def summary(mean: float, n: int = 81, ks=("5", "10", "20", "50")) -> dict:
    return {k: {"all": {"n": n, "mean": mean, "ci_low": mean - 0.1, "ci_high": mean + 0.1}} for k in ks}


def save(tmp_path, name: str, ko: float = 0.61, en: float = 0.19, latency=True, ks=("5", "10", "20", "50")):
    data = {"summary": {"ko": summary(ko, ks=ks), "en": summary(en, n=16, ks=ks)}}
    if latency:
        data["latency"] = {"searches": 150, "median_ms": 23.4, "p95_ms": 39.0}
    (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")


ROWS = [
    {"row": "2ps", "label": "Hybrid, `ps` form", "file": "b.json", "style": "target"},
    {"row": "1a", "label": "Keyword, old chunks", "file": "a.json", "style": "historical"},
]


def test_table_has_one_line_per_row_with_numbers_from_the_runs(tmp_path):
    save(tmp_path, "b.json")
    save(tmp_path, "a.json", ko=0.15, latency=False, ks=("5", "10", "20"))
    lines = report.render(ROWS, tmp_path).splitlines()
    assert len(lines) == 2 + len(ROWS)
    target, historical = lines[2], lines[3]
    assert target.startswith("| **2ps. Hybrid, `ps` form** | `b.json` | 81 |")
    assert "0.61 [0.51–0.71]" in target
    assert "| 0.19 (16) |" in target  # English R@10, with its n
    assert "23 / 39" in target
    assert historical.startswith("| *1a. Keyword, old chunks* |")
    assert historical.endswith("|  | 0.19 (16) |  |")  # no R@50 in that run, no latency


def test_unknown_style_is_refused(tmp_path):
    save(tmp_path, "b.json")
    with pytest.raises(ValueError, match="style"):
        report.render([{**ROWS[0], "style": "loud"}], tmp_path)


def test_missing_run_is_refused(tmp_path):
    with pytest.raises(FileNotFoundError):
        report.render(ROWS[:1], tmp_path)


DOC = "# Results\n\nIntro.\n\n<!-- report:layers start -->\nold table\n<!-- report:layers end -->\n\nAfter.\n"


def test_update_replaces_only_between_the_markers():
    out = report.update(DOC, "| new |\n")
    assert out == DOC.replace("old table\n", "| new |\n")


def test_update_without_markers_is_refused():
    with pytest.raises(ValueError, match="markers"):
        report.update("# Results\n", "| new |\n")


def test_check_mode_reports_a_stale_readme(tmp_path, capsys):
    save(tmp_path, "b.json")
    (tmp_path / "rows.json").write_text(json.dumps(ROWS[:1]), encoding="utf-8")
    readme = tmp_path / "README.md"
    readme.write_text(DOC, encoding="utf-8")
    args = ["--results", str(tmp_path), "--readme", str(readme)]
    assert report.main([*args, "--check"]) == 1
    assert "out of date" in capsys.readouterr().err
    assert report.main(args) == 0
    assert report.main([*args, "--check"]) == 0
    assert "**2ps." in readme.read_text(encoding="utf-8")


def test_the_repo_readme_is_up_to_date():
    """The committed table matches the committed runs (what check.sh task enforces)."""
    assert report.main(["--check"]) == 0
