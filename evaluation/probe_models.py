"""CLI wrapper for data-driven OpenRouter free model probe."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.ai.probe import format_probe_table, probe_openrouter_models


def main() -> None:
    out = ROOT / "evaluation" / "model_candidates.json"
    res = probe_openrouter_models(output_path=out)
    print(format_probe_table(res))


if __name__ == "__main__":
    main()
