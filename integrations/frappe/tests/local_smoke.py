"""Opt-in local HTTP smoke. Only run on a disposable scripted site."""

import json
import time
from getpass import getpass
from pathlib import Path

import requests


def smoke(password, fixture, port=8001):
    base = f"http://127.0.0.1:{port}/api/"
    session = requests.Session()
    session.trust_env = False
    session.headers["Host"] = "crm.localhost"
    rpc = base + "method/dealpilot_bridge.api."

    def call(op, **args):
        result = session.post(rpc + op, json=args, timeout=40, allow_redirects=False)
        assert result.status_code == 200, (op, result.status_code)
        return result.json()["message"]

    assert session.post(rpc + "start_session", timeout=10).status_code == 403
    login = session.post(
        base + "method/login",
        data={"usr": "Administrator", "pwd": password},
        timeout=10,
        allow_redirects=False,
    )
    assert login.status_code == 200
    assert call("start_session") == {"ready": True}
    job = call("ingest", event=json.loads(Path(fixture).read_text()))
    for _ in range(15):
        progress = call("poll", job_id=job["job_id"])
        if progress["status"] in ("completed", "failed"):
            break
        time.sleep(1)
    assert progress["status"] == "completed" and progress["activity"]
    deal = progress["deal_id"]
    data = call("details", deal_id=deal)
    assert data["state"] == "PENDING_APPROVAL" and call("matches", deal_id=deal)
    first = call("sync", deal_id=deal, brand_name="Example")
    assert first == call("sync", deal_id=deal)
    url = base + "resource/CRM Deal/" + first["name"]
    assert session.put(url, json={"status": "Won"}, timeout=10).status_code == 417
    assert session.get(url, timeout=10).json()["data"]["status"] == "Negotiation"
    print("Verified synthetic pending deal", first["name"])


if __name__ == "__main__":
    smoke(
        getpass("Local Administrator password: "),
        Path(__file__).resolve().parents[3] / "backend/fixtures/CompleteEmail.json",
    )
