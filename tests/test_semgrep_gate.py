"""The semgrep gate fails on high findings and on broken scans, passes below the threshold."""

import json

import pytest

import semgrep_gate


def report(tmp_path, severities, errors=(), scanned=("a.py",)):
    results = [
        {"check_id": "rule", "path": "a.py", "start": {"line": 1}, "extra": {"severity": s}}
        for s in severities
    ]
    path = tmp_path / "r.json"
    path.write_text(
        json.dumps({"results": results, "errors": list(errors), "paths": {"scanned": list(scanned)}})
    )
    return str(path)


@pytest.mark.parametrize("severity", ["ERROR", "HIGH", "CRITICAL"])
def test_high_or_above_blocks(tmp_path, severity):
    assert semgrep_gate.main([report(tmp_path, [severity])]) == 1


@pytest.mark.parametrize("severities", [[], ["WARNING", "INFO"], ["MEDIUM", "LOW"]])
def test_below_threshold_passes(tmp_path, severities):
    assert semgrep_gate.main([report(tmp_path, severities)]) == 0


def test_scanner_error_is_not_clean(tmp_path):
    assert semgrep_gate.main([report(tmp_path, [], errors=[{"message": "boom"}])]) == 2


def test_nothing_scanned_is_not_clean_unless_allowed(tmp_path):
    path = report(tmp_path, [], scanned=())
    assert semgrep_gate.main([path]) == 2
    assert semgrep_gate.main([path, "--allow-empty"]) == 0


def test_unreadable_report(tmp_path):
    (tmp_path / "bad.json").write_text("<html>error</html>")
    assert semgrep_gate.main([str(tmp_path / "bad.json")]) == 2


def test_unknown_severity(tmp_path):
    assert semgrep_gate.main([report(tmp_path, ["SEVERE"])]) == 2
