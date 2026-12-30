"""Tests for scripts/release_notes.py (GitHub release notes from the changelog)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "release_notes", Path(__file__).resolve().parent.parent / "scripts" / "release_notes.py"
)
assert _SPEC and _SPEC.loader
module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(module)

CHANGELOG = (
    "# Changelog\n\n## [3.8.0] - 2026-12-29\n\n### Ajouts\n\n- nouveau\n\n"
    "## [3.7.2] - 2026-12-23\n\n- corrigé\n\n## [3.7.1]\n\n## [3.7.0]\n\n- dernier\n"
)


def test_only_the_requested_section_is_returned() -> None:
    notes = module.release_notes(CHANGELOG, "3.8.0")
    assert notes.startswith("### Ajouts\n\n- nouveau\n\n**Changelog complet**")
    assert "corrigé" not in notes


def test_last_section_is_supported() -> None:
    assert module.release_notes(CHANGELOG, "3.7.0").startswith("- dernier\n")


@pytest.mark.parametrize("version", ["3.7.1", "3.7", "9.9.9"])
def test_empty_or_unknown_version_fails(version: str) -> None:
    with pytest.raises(ValueError, match=version):
        module.release_notes(CHANGELOG, version)
