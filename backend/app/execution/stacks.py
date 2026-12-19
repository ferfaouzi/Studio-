"""Stack detection and the real commands used to install and test each stack."""

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Stack:
    name: str
    install: list[list[str]]  # each needs network unless listed in offline_install
    offline_install: list[list[str]]
    test: list[str] | None


def detect(root: Path) -> Stack | None:
    if (root / "package.json").exists():
        return Stack(
            "node",
            install=[["npm", "install", "--no-audit", "--no-fund"]],
            offline_install=[],
            test=["npm", "test", "--silent"],
        )
    if (
        (root / "requirements.txt").exists()
        or (root / "pyproject.toml").exists()
        or any(root.glob("*.py"))
        or any(root.glob("*/*.py"))
    ):
        install = []
        if (root / "requirements.txt").exists() and (root / "requirements.txt").read_text().strip():
            install.append(
                [".venv/bin/python", "-m", "pip", "install", "-q", "-r", "requirements.txt"]
            )
        elif (root / "pyproject.toml").exists():
            install.append([".venv/bin/python", "-m", "pip", "install", "-q", "-e", "."])
        has_tests = any(root.rglob("test_*.py")) or any(root.rglob("*_test.py"))
        return Stack(
            "python",
            install=install,
            offline_install=[["python3", "-m", "venv", ".venv"]],
            test=[".venv/bin/python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--color=no"]
            if has_tests
            else None,
        )
    return None


_PYTEST = re.compile(r"(\d+) (passed|failed|errors?|skipped)")


def parse_test_summary(stack: str, lines: list[str]) -> dict:
    """Read counts from the runner's real output. Unknown formats return {} (not invented)."""
    if stack == "python":
        for line in reversed(lines):
            found = _PYTEST.findall(line)
            if found:
                out = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
                for n, kind in found:
                    out["errors" if kind.startswith("error") else kind] += int(n)
                return out
    return {}
