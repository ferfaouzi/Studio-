"""Deterministic project templates (no AI needed): the offline path of the builder."""

import re

PYTEST_PIN = "pytest==9.2.0"


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_")
    return s if s and not s[0].isdigit() else f"app_{s}"


def python_cli(name: str) -> dict[str, str]:
    pkg = _slug(name)
    return {
        "README.md": f"# {name}\n\nCalculatrice en ligne de commande générée par "
        f"ALL-IN-ONE AI STUDIO.\n\n```\npython -m {pkg} 2 + 3\n```\n",
        "requirements.txt": f"{PYTEST_PIN}\n",
        f"{pkg}/__init__.py": '"""Simple calculator."""\n',
        f"{pkg}/core.py": (
            "OPS = {\n"
            "    '+': lambda a, b: a + b,\n"
            "    '-': lambda a, b: a - b,\n"
            "    '*': lambda a, b: a * b,\n"
            "    '/': lambda a, b: a / b,\n"
            "}\n\n\n"
            "def calculate(a: float, op: str, b: float) -> float:\n"
            "    if op not in OPS:\n"
            "        raise ValueError(f'unknown operator: {op}')\n"
            "    if op == '/' and b == 0:\n"
            "        raise ZeroDivisionError('division by zero')\n"
            "    return OPS[op](a, b)\n"
        ),
        f"{pkg}/__main__.py": (
            "import sys\n\n"
            f"from {pkg}.core import calculate\n\n\n"
            "def main(argv: list[str]) -> int:\n"
            "    if len(argv) != 3:\n"
            "        print('usage: A OP B', file=sys.stderr)\n"
            "        return 2\n"
            "    print(calculate(float(argv[0]), argv[1], float(argv[2])))\n"
            "    return 0\n\n\n"
            "if __name__ == '__main__':\n"
            "    raise SystemExit(main(sys.argv[1:]))\n"
        ),
        "tests/test_core.py": (
            "import pytest\n\n"
            f"from {pkg}.core import calculate\n"
            f"from {pkg}.__main__ import main\n\n\n"
            "def test_operations():\n"
            "    assert calculate(2, '+', 3) == 5\n"
            "    assert calculate(7, '-', 2) == 5\n"
            "    assert calculate(4, '*', 2.5) == 10\n"
            "    assert calculate(9, '/', 3) == 3\n\n\n"
            "def test_errors():\n"
            "    with pytest.raises(ZeroDivisionError):\n"
            "        calculate(1, '/', 0)\n"
            "    with pytest.raises(ValueError):\n"
            "        calculate(1, '%', 2)\n\n\n"
            "def test_cli(capsys):\n"
            "    assert main(['2', '+', '3']) == 0\n"
            "    assert capsys.readouterr().out.strip() == '5.0'\n"
        ),
        "tests/__init__.py": "",
    }


TEMPLATES = {"python_cli": python_cli}
