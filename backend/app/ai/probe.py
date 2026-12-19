"""Data-driven OpenRouter free-model discovery and ranking probe.

Does NOT make any chat completion calls. Inspects GET {base_url}/models and
GET {base_url}/models/{id}/endpoints (if available) to rank safe `:free` models.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx

from app.ai.config import OPENROUTER_DEFAULT_BASE_URL, _load_env_files

_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[bB]\b")


def parse_model_size_b(model_id: str, name: str = "", description: str = "") -> float | None:
    """Extract stated parameter size in billions (e.g. 31.0 for '31b') if present."""
    for text in (model_id, name, description):
        match = _SIZE_RE.search(text or "")
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                pass
    return None


def _is_zero_price(pricing: dict[str, Any] | None) -> bool:
    if not isinstance(pricing, dict):
        return False
    try:
        prompt = float(pricing.get("prompt", 1))
        completion = float(pricing.get("completion", 1))
    except (TypeError, ValueError):
        return False
    return prompt == 0.0 and completion == 0.0


def evaluate_and_rank_models(
    models_data: list[dict[str, Any]],
    endpoints_by_id: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Filter, annotate, and rank free OpenRouter model candidates deterministically."""
    endpoints_map = endpoints_by_id or {}
    candidates: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for item in models_data:
        model_id = str(item.get("id") or "")
        if not model_id:
            continue
        if model_id == "openrouter/free":
            excluded.append({"id": model_id, "reason": "random router (non-reproducible)"})
            continue
        if not model_id.endswith(":free"):
            continue
        if not _is_zero_price(item.get("pricing")):
            excluded.append({"id": model_id, "reason": "non-zero prompt/completion pricing"})
            continue

        params = set(item.get("supported_parameters") or [])
        has_tools = "tools" in params
        has_json_schema = "structured_outputs" in params or "response_format" in params
        has_reasoning_param = "reasoning" in params or "include_reasoning" in params
        name = str(item.get("name") or "")
        desc = str(item.get("description") or "")
        size_b = parse_model_size_b(model_id, name, desc)
        ctx = int(item.get("context_length") or 0)

        ep_list = endpoints_map.get(model_id)
        if ep_list is not None:
            active_eps = [
                ep for ep in ep_list if ep.get("status", 0) == 0 or ep.get("uptime_last_30m", 100) is None or float(ep.get("uptime_last_30m", 100)) >= 50.0
            ]
            uptimes = [
                float(ep["uptime_last_30m"])
                for ep in ep_list
                if ep.get("uptime_last_30m") is not None
            ]
            avg_uptime = round(sum(uptimes) / len(uptimes), 2) if uptimes else None
            if len(ep_list) == 0 or len(active_eps) == 0:
                excluded.append(
                    {"id": model_id, "reason": "no active/healthy serving endpoints"}
                )
                continue
        else:
            avg_uptime = None

        if not has_tools:
            excluded.append({"id": model_id, "reason": "missing 'tools' support"})
            continue

        # Detect reasoning-only / heavy always-on reasoning models
        id_lower = model_id.lower()
        desc_lower = desc.lower()
        is_explicit_reasoning_only = any(
            tok in id_lower for tok in ("-reasoning", "toolcall")
        ) or ("thinking" in desc_lower and not has_reasoning_param)
        if is_explicit_reasoning_only:
            excluded.append(
                {"id": model_id, "reason": "reasoning-only or toolcall-only without text/control"}
            )
            continue

        is_instruct = any(
            tok in id_lower or tok in desc_lower
            for tok in ("-it:", "instruct", "lightning")
        )
        in_sweet_spot = size_b is not None and 7.0 <= size_b <= 70.0
        too_small = size_b is not None and size_b < 3.0
        too_heavy = size_b is not None and size_b > 100.0
        if too_small:
            excluded.append({"id": model_id, "reason": f"model size {size_b}B < 3B"})
            continue

        # Deterministic score (higher is better)
        score = 0.0
        if is_instruct:
            score += 30.0
        if in_sweet_spot:
            score += 25.0
        elif too_heavy:
            score -= 10.0
        if has_json_schema:
            score += 20.0
        if has_reasoning_param:
            # Supports disabling/controlling reasoning via OpenRouter unified param
            score += 10.0
        elif "thinking" not in desc_lower and "reasoning" not in desc_lower:
            # Pure non-reasoning model
            score += 15.0
        if avg_uptime is not None:
            score += round(avg_uptime / 10.0, 2)
        if ctx >= 65536:
            score += 5.0
        if "vl" in id_lower or "omni" in id_lower:
            # Multimodal/VL models often carry reasoning overhead vs pure text instruct
            score -= 5.0

        candidates.append(
            {
                "id": model_id,
                "name": name,
                "context_length": ctx,
                "size_b": size_b,
                "tools": has_tools,
                "json_schema": has_json_schema,
                "reasoning_control": has_reasoning_param,
                "is_instruct": is_instruct,
                "uptime_last_30m": avg_uptime,
                "endpoint_count": len(ep_list) if ep_list is not None else None,
                "score": round(score, 2),
                "supported_parameters": sorted(params),
            }
        )

    candidates.sort(key=lambda c: (-c["score"], -(c["uptime_last_30m"] or 0), c["id"]))
    return {
        "candidates": candidates,
        "excluded": excluded,
    }


def probe_openrouter_models(
    *,
    output_path: Path | None = None,
    fetch_endpoints: bool = True,
) -> dict[str, Any]:
    """Query OpenRouter /models (and per-model /endpoints) with zero chat calls."""
    _load_env_files()
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    base = os.environ.get("OPENROUTER_BASE_URL", OPENROUTER_DEFAULT_BASE_URL).strip().rstrip("/")
    headers = {
        "HTTP-Referer": "https://github.com/SohamxP/dealpilot",
        "X-Title": "DealPilot",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    with httpx.Client(timeout=20.0, headers=headers) as client:
        resp = client.get(f"{base}/models")
        resp.raise_for_status()
        models_data = resp.json().get("data", [])

        endpoints_by_id: dict[str, list[dict[str, Any]]] = {}
        endpoints_supported = False
        if fetch_endpoints:
            for item in models_data:
                mid = str(item.get("id") or "")
                if not mid.endswith(":free") or mid == "openrouter/free":
                    continue
                # Strip :free only on URL path if needed? OpenRouter accepts full id path
                ep_url = f"{base}/models/{mid}/endpoints"
                try:
                    ep_resp = client.get(ep_url)
                    if ep_resp.status_code == 200:
                        endpoints_supported = True
                        ep_data = ep_resp.json().get("data", {})
                        endpoints_by_id[mid] = list(ep_data.get("endpoints") or [])
                except httpx.HTTPError:
                    pass

    ranked = evaluate_and_rank_models(
        models_data, endpoints_by_id if endpoints_supported else None
    )
    result = {
        "base_url": base,
        "total_catalog_models": len(models_data),
        "endpoints_probe_available": endpoints_supported,
        "consumes_completion_quota": False,
        **ranked,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def format_probe_table(result: dict[str, Any]) -> str:
    lines = [
        f"OpenRouter catalog: {result['total_catalog_models']} models | "
        f"endpoints_probe={result['endpoints_probe_available']} | "
        f"consumes_completion_quota={result['consumes_completion_quota']}",
        "",
        f"{'Rank':<4} {'Model ID':<42} {'Size':<6} {'Ctx':<8} {'Tools':<5} {'JSON':<5} {'ReasCtrl':<8} {'Uptime':<7} {'Score':<6}",
        "-" * 98,
    ]
    for idx, c in enumerate(result["candidates"], 1):
        size_s = f"{c['size_b']}B" if c["size_b"] is not None else "?"
        up_s = f"{c['uptime_last_30m']}%" if c["uptime_last_30m"] is not None else "n/a"
        lines.append(
            f"{idx:<4} {c['id']:<42} {size_s:<6} {c['context_length']:<8} "
            f"{str(c['tools']):<5} {str(c['json_schema']):<5} "
            f"{str(c['reasoning_control']):<8} {up_s:<7} {c['score']:<6}"
        )
    if result["excluded"]:
        lines.append("\nExcluded :free models:")
        for ex in result["excluded"]:
            lines.append(f"  - {ex['id']}: {ex['reason']}")
    return "\n".join(lines)


def main() -> None:
    out = Path(__file__).resolve().parents[3] / "evaluation" / "model_candidates.json"
    res = probe_openrouter_models(output_path=out)
    print(format_probe_table(res))


if __name__ == "__main__":
    main()
