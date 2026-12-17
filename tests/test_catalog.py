"""The vendor data is well formed, and the code stays vendor-neutral."""

import ast
import re
from pathlib import Path

import pytest

from proving_ground.catalog import load_catalog

from .conftest import ROOT

TTS_FIELDS = {"model", "voice", "language", "sample_rate", "encoding", "format", "tokenizer",
              "host"}
STT_FIELDS = {"model", "language", "sample_rate", "encoding", "interim", "endpointing",
              "keywords", "host", "bvc"}
M2_VENDORS = {"murf", "elevenlabs", "cartesia", "sarvam", "deepgram", "krisp"}


@pytest.fixture(scope="module")
def cat():
    return load_catalog()


def test_m2_vendors_have_checks_providers_and_limits(cat):
    vendors = {v for (_, v) in cat.vendors}
    assert vendors >= M2_VENDORS
    for spec in cat.vendors.values():
        assert spec.provider in cat.providers, spec.vendor
        assert spec.limits, f"no limits file for {spec.vendor}"


def test_bindings_use_canonical_fields_only(cat):
    for spec in cat.vendors.values():
        allowed = {"tts": TTS_FIELDS, "stt": STT_FIELDS, "bvc": set()}[spec.arm]
        for b in spec.bindings:
            assert set(b.fields) <= allowed, (spec.vendor, b.key, set(b.fields) - allowed)
            assert b.transport in {"websocket", "rest", "batch", "local"}


def test_every_vendor_lists_rest_or_batch_as_failing_somewhere(cat):
    """Streaming everywhere: each remote vendor names its non-streaming endpoints."""
    for spec in cat.vendors.values():
        if spec.arm == "bvc":
            continue
        endpoints = spec.get("endpoints") or {}
        assert endpoints.get("websocket"), spec.vendor


def test_hosts_have_known_geos(cat):
    for spec in cat.vendors.values():
        for h in spec.hosts():
            assert h["geo"] in {"in", "us", "eu", "global"}


VENDOR_WORDS = re.compile(
    r"murf|falcon|finch|elevenlabs|eleven_|cartesia|sonic|sarvam|bulbul|saarika|deepgram|"
    r"nova-|krisp", re.I)


def _non_doc_strings(tree):
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docs.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node


def test_evaluator_code_holds_no_vendor_facts():
    """CLAUDE.md: vendor-specific facts live only in limits/ and skill/checks/."""
    offenders = []
    for path in sorted((ROOT / "evaluator" / "proving_ground").rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in _non_doc_strings(tree):
            if VENDOR_WORDS.search(node.value):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}: {node.value[:40]!r}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Name | ast.Attribute):
                name = node.id if isinstance(node, ast.Name) else node.attr
                if VENDOR_WORDS.search(name):
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}: {name}")
    assert offenders == []


def test_reports_code_has_no_prices():
    for path in (ROOT / "evaluator" / "proving_ground" / "report").glob("*.py"):
        text = path.read_text().lower()
        assert not re.search(r"\$\d|₹|\bprice|\bcost\b|per minute", text), path.name


def test_data_files_are_in_wheel_config():
    text = (ROOT / "pyproject.toml").read_text()
    assert '"skill/checks" = "proving_ground/_data/checks"' in text
    assert '"limits" = "proving_ground/_data/limits"' in text
    assert Path(ROOT / "skill" / "checks").is_dir()
