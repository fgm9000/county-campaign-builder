"""Run web/break_even.js under Node so pytest checks the exact code the browser ships."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import cast

REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = REPO_ROOT / "web" / "break_even.js"
NODE_TIMEOUT_SECONDS = 30


def evaluate_break_even(
    function: str, calls: Sequence[Sequence[object]]
) -> list[dict[str, object] | None]:
    """Return what the browser ``function`` yields for each list of positional arguments."""
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js is required to test web/break_even.js.")
    # The module is piped as source: web/ has no package.json declaring it as ESM.
    source = (
        f"{MODULE_PATH.read_text(encoding='utf-8')}\n"
        f"const calls = {json.dumps([list(args) for args in calls])};\n"
        f"const results = calls.map((args) => {function}(...args));\n"
        "process.stdout.write(JSON.stringify(results));\n"
    )
    proc = subprocess.run(
        [node, "--input-type=module"],
        input=source,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=NODE_TIMEOUT_SECONDS,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"node failed with code {proc.returncode}:\n{proc.stderr}")
    return cast("list[dict[str, object] | None]", json.loads(proc.stdout))
