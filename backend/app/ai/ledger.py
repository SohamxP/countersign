"""Local development request ledger (.ai_cache/ledger.json) for quota tracking."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def load_ledger(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"days": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("days"), dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"days": {}}


def record_ledger_spend(
    path: Path,
    *,
    phase: str,
    requests: int,
    model: str | None = None,
    day: str | None = None,
) -> dict[str, Any]:
    """Accumulate live request spend per UTC date and phase."""
    utc_day = day or _utc_today()
    data = load_ledger(path)
    day_entry = data["days"].setdefault(
        utc_day, {"total_requests": 0, "phases": {}, "models": {}}
    )
    day_entry["total_requests"] = int(day_entry.get("total_requests", 0)) + max(0, requests)
    phases = day_entry.setdefault("phases", {})
    phases[phase] = int(phases.get(phase, 0)) + max(0, requests)
    if model:
        models = day_entry.setdefault("models", {})
        models[model] = int(models.get(model, 0)) + max(0, requests)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return day_entry


def get_daily_ledger_spend(path: Path, *, day: str | None = None) -> int:
    utc_day = day or _utc_today()
    data = load_ledger(path)
    day_entry = data.get("days", {}).get(utc_day, {})
    return int(day_entry.get("total_requests", 0))
