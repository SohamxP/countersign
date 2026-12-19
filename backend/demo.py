"""Opt-in local walkthrough. Uses a fresh session and simulated approvals only."""

import json
import time
from http.client import HTTPConnection
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


class LocalDemo:
    def __init__(self):
        self.headers = {"Content-Type": "application/json"}
        session = self.request("/demo/sessions", {})
        if session.get("simulated") is not True:
            raise RuntimeError("Expected a simulated session")
        self.headers["Authorization"] = "Bearer " + session["access_token"]

    def request(self, path, payload=None):
        # Never follow redirects or send the session token outside loopback.
        connection = HTTPConnection("127.0.0.1", 8000, timeout=5)
        try:
            connection.request(
                "GET" if payload is None else "POST",
                "/api" + path,
                body=None if payload is None else json.dumps(payload),
                headers=self.headers,
            )
            response = connection.getresponse()
            if response.status not in (200, 201, 202):
                raise RuntimeError(f"{path} returned HTTP {response.status}")
            return json.loads(response.read())
        finally:
            connection.close()

    def step(self, path, payload, expected):
        job = self.request(path, payload)
        deal = "/deals/" + job["deal_id"]
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            progress = self.request("/jobs/" + job["job_id"])
            if progress["status"] == "completed":
                break
            if progress["status"] == "failed":
                raise RuntimeError("Scripted job failed")
            time.sleep(0.1)
        else:
            raise TimeoutError("Check that DEMO_WORKER is enabled")
        view = self.request(deal)
        action = view["actions"][-1]
        if (
            not view["simulated"]
            or action["status"] != "pending"
            or action["proposal"]["action"] != expected
        ):
            raise RuntimeError(f"Expected a pending simulated {expected}")
        self.request(
            "/actions/" + action["id"] + "/approve",
            {"state_version": view["state_version"]},
        )
        result = self.request(deal)
        print(f"Simulated {expected} approved -> {result['state']}")
        return deal


def main():
    demo = LocalDemo()
    deal = demo.step("/inbox/ingest", fixture("CompleteEmail"), "pitch")
    demo.step(deal + "/recover", {}, "follow_up")
    for name, action in (
        ("CreatorReply", "counteroffer"),
        ("BrandAcceptance", "counteroffer"),
        ("CreatorAcceptance", "confirm"),
    ):
        demo.step(deal + "/reply", fixture(name), action)
    final = demo.request(deal)
    if final["state"] != "CONFIRMED" or final["offers"][-1]["status"] != "confirmed":
        raise RuntimeError("Expected a confirmed simulated offer")
    print(
        "Simulated agreement:",
        final["offers"][-1]["currency"],
        final["offers"][-1]["amount"],
    )


if __name__ == "__main__":
    main()
