"""Interactive synthetic HTTP verification. Run with PYTHONPATH=backend from repo root."""

import json
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import app

MODEL = "nvidia/nemotron-3.5-lightning:free"


def fixture(name):
    return json.loads(Path(f"backend/fixtures/{name}.json").read_text())


def run(c, unseen=False, incomplete=False):
    def post(path, data):
        r = c.post("/api/" + path, json=data)
        if not r.is_success:
            raise SystemExit(f"HTTP {r.status_code}")
        return r.json()

    def job(path, data):
        ticket = post(path, data)
        for _ in range(120):
            progress = c.get("/api/jobs/" + ticket["job_id"]).json()
            if progress["status"] in ("completed", "failed"):
                break
            time.sleep(0.6)
        print(progress["status"], progress["activity"], flush=True)
        if (
            not all(
                a["provider"] == "openrouter"
                and a["model"] == MODEL
                and "safety_fallback" not in a["summary"]
                for a in progress["activity"]
            )
            or not progress["activity"]
        ):
            raise SystemExit("Unverified provider activity")
        if progress["status"] != "completed":
            raise SystemExit("Stopped before review")
        return ticket["deal_id"]

    def view():
        return c.get("/api/deals/" + deal).json()

    def review(expected, party):
        state = view()
        print(state["state"], state["campaign_terms"], flush=True)
        pending = [a for a in state["actions"] if a["status"] == "pending"]
        if len(pending) != 1:
            raise SystemExit("Expected one pending action")
        action = pending[0]
        p = action["proposal"]
        print(
            p["action"],
            p.get("recipient"),
            p.get("proposed_budget"),
            p.get("draft_message", ""),
            flush=True,
        )
        if (p["action"], p.get("recipient")) != (expected, party):
            raise SystemExit("Unexpected proposal")
        if input("Type approve for this simulated action: ") != "approve":
            raise SystemExit("Left pending")
        post(
            "actions/" + action["id"] + "/approve",
            {"state_version": action["deal_version"]},
        )

    c.headers.pop("Authorization", None)
    token = post("demo/sessions", {})["access_token"]
    c.headers.update({"Authorization": "Bearer " + token})
    email = fixture("IncomingEmail" if incomplete else "CompleteEmail")
    if unseen:
        email.update(
            subject="Trail gear partnership",
            body="Our outdoor campaign has USD 6180 gross for three Instagram Stories due 2031-03-10 UTC. Net 45. Organic only. No exclusivity.",
        )
    deal = job("inbox/ingest", email)
    if incomplete:
        pending = view()["actions"][-1]
        assert (
            pending["proposal"]["action"] == "clarify"
            and pending["status"] == "pending"
        )
        print("Incomplete brief awaiting clarification")
        return
    matches = c.get("/api/deals/" + deal + "/matches").json()
    assert any(m["creator_id"] == view()["creator_id"] for m in matches)
    review("pitch", "creator")
    if unseen:
        job("deals/" + deal + "/recover", {})
        pending = view()["actions"][-1]
        assert (
            pending["status"] == "pending"
            and pending["proposal"]["action"] == "follow_up"
        )
        assert pending["proposal"]["recipient"] == "creator"
        print("Recovery pending for creator")
    for name, action, party in [
        ("CreatorReply", "counteroffer", "brand"),
        ("BrandAcceptance", "counteroffer", "creator"),
        ("CreatorAcceptance", "confirm", None),
    ]:
        event = fixture(name)
        if unseen:
            event["body"] = {
                "CreatorReply": "For this package could you bring the gross fee up to USD 6725?",
                "BrandAcceptance": "We approve USD 6725 gross with all other campaign terms unchanged.",
                "CreatorAcceptance": "I accept USD 6725 gross with all other campaign terms unchanged.",
            }[name]
        job("deals/" + deal + "/reply", event)
        review(action, party)
    assert view()["state"] == "CONFIRMED"
    print("Final state", view()["state"])


if __name__ == "__main__":
    settings = app.state.settings
    if (
        settings.database_url.get_secret_value() != "postgresql:///dealpilot_ai_verify"
        or settings.ai_mode != "live"
        or not settings.zero_cost_mode
        or settings.render
        or os.getenv("OPENROUTER_MODELS") != MODEL
        or os.getenv("AI_DEV_CACHE") != "false"
    ):
        raise SystemExit("Local free-model live settings required")
    with create_engine(settings.postgres_url()).connect() as db:
        if db.scalar(
            text("select version_num from dealpilot.alembic_version")
        ) != "9481d18ff621" or db.scalar(
            text(
                "select count(*) from dealpilot.jobs where status in ('running','queued')"
            )
        ):
            raise SystemExit("Check migrations or outstanding work")
    with TestClient(app) as client:
        if os.getenv("FULL_CHECK") == "1":
            run(client)
            run(client, incomplete=True)
            run(client, unseen=True)
        else:
            run(client, unseen=os.getenv("UNSEEN") == "1")
