"""AI code generation and repair through the gateway. Output is strict JSON file edits."""

import json
import re

from app.ai_gateway.router import Gateway
from app.ai_gateway.types import ChatMessage
from app.execution.workspace import safe_relpath

GEN_SYSTEM = """You are the code generation engine of ALL-IN-ONE AI STUDIO.
Produce a complete, runnable project with automated tests.
Rules:
- Python 3.13 with pytest unless the user asks otherwise. Put pinned dependencies in
  requirements.txt and always include pytest==9.2.0.
- Tests must run offline with `python -m pytest`.
- Reply with ONE JSON object and nothing else:
  {"summary": "...", "files": [{"path": "relative/path", "content": "..."}]}"""

REPAIR_SYSTEM = """You are the automatic repair engine of ALL-IN-ONE AI STUDIO.
You get failing test output and the project files. Make the smallest change that fixes the
failure without weakening, skipping or deleting tests.
Reply with ONE JSON object and nothing else:
{"explanation": "...", "files": [{"path": "relative/path", "content": "full new content"}]}"""


class CodegenError(ValueError):
    pass


def parse_files(text: str) -> tuple[dict[str, str], str]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise CodegenError("model did not return JSON")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise CodegenError(f"invalid JSON from model: {exc.msg}") from exc
    files = {}
    for f in data.get("files") or []:
        if not isinstance(f, dict) or not isinstance(f.get("content"), str):
            raise CodegenError("malformed file entry")
        files[str(safe_relpath(str(f.get("path", ""))))] = f["content"]
    if not files:
        raise CodegenError("model returned no files")
    return files, str(data.get("summary") or data.get("explanation") or "")


def generate(gw: Gateway, instruction: str, *, user_id, model_id=None) -> tuple[dict, str, dict]:
    served = gw.chat(
        [ChatMessage("user", instruction)],
        user_id=user_id,
        model_id=model_id,
        system=GEN_SYSTEM,
        max_tokens=32000,
    )
    files, summary = parse_files(served.result.text)
    return files, summary, {"model": served.result.model, "provider": served.provider.slug}


_TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")


def repair(
    gw: Gateway, files: dict[str, str], failure: str, *, user_id, model_id=None
) -> tuple[dict, str]:
    listing = "\n\n".join(f"--- {p} ---\n{c}" for p, c in files.items())[:150_000]
    prompt = f"Failing output:\n{failure[-12_000:]}\n\nProject files:\n{listing}"
    served = gw.chat(
        [ChatMessage("user", prompt)],
        user_id=user_id,
        model_id=model_id,
        system=REPAIR_SYSTEM,
        max_tokens=32000,
    )
    changed, explanation = parse_files(served.result.text)
    for path in changed:
        if _TEST_FILE.search(path) and path in files:
            raise CodegenError(f"repair tried to modify existing test {path}")
    return changed, explanation
