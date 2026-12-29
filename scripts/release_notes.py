"""Print the CHANGELOG section of one version, used as GitHub release notes.

Usage:
    python scripts/release_notes.py 3.7.2
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
CHANGELOG_URL = "https://github.com/morgeek/HA-Plugin-pour-Eau-du-Grand-Lyon/blob/main/CHANGELOG.md"


def release_notes(changelog_text: str, version: str) -> str:
    """Return the section of ``version``, or raise ValueError when missing or empty."""
    section = re.search(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", changelog_text, re.MULTILINE | re.DOTALL
    )
    body = section.group(1).strip() if section else ""
    if not body:
        raise ValueError(f"aucune note pour la version {version} dans le CHANGELOG")
    return f"{body}\n\n**Changelog complet** : {CHANGELOG_URL}\n"


if __name__ == "__main__":
    print(release_notes(CHANGELOG.read_text(encoding="utf-8"), sys.argv[1]), end="")
