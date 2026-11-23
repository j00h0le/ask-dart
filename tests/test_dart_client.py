"""Offline tests for DART client helpers (no network calls)."""

import zipfile

import pytest

from backend.ingest.dart_client import pick_main_document

RCEPT = "20260310002820"


def make_zip(path, files: dict[str, bytes]):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def test_picks_the_file_named_after_the_receipt_number(tmp_path):
    zip_path = make_zip(
        tmp_path / "f.zip",
        {
            f"{RCEPT}_00760.xml": b"<audit report, bigger>" * 100,
            f"{RCEPT}.xml": b"<main report>",
        },
    )
    name, data, names = pick_main_document(zip_path, RCEPT)
    assert name == f"{RCEPT}.xml"
    assert data == b"<main report>"
    assert sorted(names) == sorted([f"{RCEPT}.xml", f"{RCEPT}_00760.xml"])


def test_falls_back_to_the_largest_xml(tmp_path):
    zip_path = make_zip(
        tmp_path / "f.zip",
        {"a.xml": b"small", "b.XML": b"much bigger file", "readme.txt": b"x" * 1000},
    )
    name, data, names = pick_main_document(zip_path, RCEPT)
    assert name == "b.XML"
    assert data == b"much bigger file"
    assert "readme.txt" not in names


def test_zip_without_xml_raises(tmp_path):
    zip_path = make_zip(tmp_path / "f.zip", {"readme.txt": b"x"})
    with pytest.raises(ValueError):
        pick_main_document(zip_path, RCEPT)
