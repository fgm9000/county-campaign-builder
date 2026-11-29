"""Run the page's JavaScript under Node so pytest checks the exact code the browser ships."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"
NODE_TIMEOUT_SECONDS = 30


def _run_node(source: str, *flags: str) -> str:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js is required to test the page scripts.")
    proc = subprocess.run(
        [node, "--input-type=module", *flags],
        input=source,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=NODE_TIMEOUT_SECONDS,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"node failed with code {proc.returncode}:\n{proc.stderr}")
    return proc.stdout


def check_syntax(module: str) -> None:
    """Parse one file of web/ without running it."""
    _run_node((WEB_DIR / module).read_text(encoding="utf-8"), "--check")


def evaluate(module: str, expression: str, calls: Sequence[Sequence[object]]) -> list[object]:
    """Return what ``expression``, a function of ``module``, yields for each argument list."""
    # The module is piped as source: web/ has no package.json declaring it as ESM.
    source = (
        f"{(WEB_DIR / module).read_text(encoding='utf-8')}\n"
        f"const calls = {json.dumps([list(args) for args in calls])};\n"
        f"const results = calls.map((args) => ({expression})(...args));\n"
        "process.stdout.write(JSON.stringify(results));\n"
    )
    results: list[object] = json.loads(_run_node(source))
    return results
