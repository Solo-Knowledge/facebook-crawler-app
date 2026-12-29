"""Unit tests for fixture corpus manifest, anonymization, and local site lifecycle."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from tests.support.web import local_site

CORPUS_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "corpus.json"
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"

FORBIDDEN_PATTERNS = [
    "c_user=",
    "xs=",
    "datr=",
    "sb=",
    "EAAB",
    "password",
    "secret",
]


def test_fixture_corpus_has_expected_and_no_secrets() -> None:
    """Every corpus entry must point to valid files and contain no secrets."""
    assert CORPUS_PATH.is_file(), f"Missing corpus file at {CORPUS_PATH}"

    with CORPUS_PATH.open("r", encoding="utf-8") as f:
        corpus = json.load(f)

    assert isinstance(corpus, list), "Corpus manifest must be a list"
    assert len(corpus) >= 8, f"Corpus must have at least 8 fixtures, got {len(corpus)}"

    repo_root = Path(__file__).resolve().parents[2]

    for item in corpus:
        assert isinstance(item, dict), f"Invalid corpus item: {item}"
        assert "name" in item
        assert "html_file" in item
        assert "expected_file" in item
        assert "locale" in item
        assert "observed_at" in item
        assert "provenance" in item
        assert "tc_ids" in item

        html_path = repo_root / item["html_file"]
        expected_path = repo_root / item["expected_file"]

        assert html_path.is_file(), f"HTML file does not exist: {html_path}"
        assert expected_path.is_file(), f"Expected JSON file does not exist: {expected_path}"

        html_content = html_path.read_text(encoding="utf-8")
        assert len(html_content.strip()) > 0, f"HTML file is empty: {html_path}"

        for pattern in FORBIDDEN_PATTERNS:
            assert pattern not in html_content, (
                f"Forbidden pattern '{pattern}' found in {html_path}"
            )

        with expected_path.open("r", encoding="utf-8") as ef:
            expected_data = json.load(ef)
        assert isinstance(expected_data, (dict, list)), (
            f"Expected file must contain a JSON object or array: {expected_path}"
        )


def test_local_site_lifecycle() -> None:
    """local_site serves fixtures and closes ephemeral socket upon exit."""
    scenario = "post_standard"

    with local_site(scenario, root_path=FIXTURES_DIR) as site:
        assert site.base_url.startswith("http://127.0.0.1:")
        url = f"{site.base_url}/html/post_standard.html"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            assert resp.status == 200
            content = resp.read().decode("utf-8")
            assert "Standard Post" in content
        assert site.total_requests >= 1

    # After exit, server must be stopped and port connection should fail
    try:
        urllib.request.urlopen(f"{site.base_url}/html/post_standard.html", timeout=1.0)
    except (urllib.error.URLError, ConnectionRefusedError, OSError):
        pass
    else:
        raise AssertionError("Server should not accept connections after exiting context manager")
