"""Release gate: verify block-level consensus vectors with every available client."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors/consensus-vectors-v2.json"


def run(command: list[str], cwd: Path) -> tuple[bool, str]:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    return result.returncode == 0, (result.stdout or result.stderr).strip()


def main() -> int:
    if not VECTORS.exists():
        print(f"missing vectors: {VECTORS}", file=sys.stderr)
        return 1

    results: dict[str, dict[str, object]] = {}
    py_code = (
        "import json,sys; "
        "from axiomcash.consensus_vectors import verify_block_vectors; "
        "p=json.load(open(sys.argv[1],encoding='utf-8')); "
        "ok,bad=verify_block_vectors(p); "
        "print(__import__('json').dumps({'supported':ok,'mismatches':bad})); "
        "raise SystemExit(0 if ok else 1)"
    )
    ok, output = run([sys.executable, "-c", py_code, str(VECTORS)], ROOT)
    results["python"] = json.loads(output) if output else {"supported": ok}

    js = ROOT / "axiomcash/jsclient/bin/axc-client.js"
    if shutil.which("node"):
        ok, output = run(["node", str(js), "verify-blocks", str(VECTORS)], ROOT)
        results["javascript"] = json.loads(output) if output else {"supported": ok}

    go = ROOT / "clients/go"
    if shutil.which("go"):
        ok, output = run(["go", "run", ".", str(VECTORS)], go)
        results["go"] = json.loads(output) if output else {"supported": ok}
    else:
        results["go"] = {"supported": False, "skipped": "go toolchain not installed"}

    rust = ROOT / "clients/rust"
    if shutil.which("cargo"):
        ok, output = run(["cargo", "run", "--quiet", "--", str(VECTORS)], rust)
        results["rust"] = json.loads(output) if output else {"supported": ok}
    else:
        results["rust"] = {"supported": False, "skipped": "rust toolchain not installed"}

    required = ["python", "javascript", "go", "rust"]
    failed = [
        name for name in required
        if not results.get(name, {}).get("supported") and "skipped" not in results.get(name, {})
    ]
    skipped = [name for name in required if "skipped" in results.get(name, {})]
    print(json.dumps({"results": results, "failed": failed, "skipped": skipped}, sort_keys=True))
    if failed:
        raise SystemExit(1)
    if skipped:
        print('go/rust toolchains unavailable; source implementations are committed and will run in CI', file=sys.stderr)


if __name__ == "__main__":
    main()
