"""Fixed REST operations. Only the server supplies the origin and credentials."""

import json
import re
import time
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit


class BridgeError(Exception):
    """Only fixed, safe strings reach the RPC boundary."""


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise BridgeError("Invalid Countersign deal ID")
    return value


def select(data, names):
    return {k: data[k] for k in names.split() if k in data}


def event(data, reply=False):
    fields = (
        "event_id sender_role body received_at"
        if reply
        else "event_id sender subject body received_at"
    )
    if (
        not isinstance(data, dict)
        or set(data) != set(fields.split())
        or not all(
            isinstance(v, str) and v.strip() and len(v) <= 32000 for v in data.values()
        )
    ):
        raise BridgeError("Invalid simulated event")
    if reply and data["sender_role"] not in ("brand", "creator"):
        raise BridgeError("Invalid simulated sender")
    return data


class Client:
    def __init__(self, origin, token=None):
        parsed = urlsplit(origin)
        if (
            not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path.strip("/")
            or parsed.query
            or parsed.fragment
        ):
            raise BridgeError("Invalid Countersign origin")
        if parsed.scheme == "https":
            self.connection = HTTPSConnection
        elif origin in {
            "http://127.0.0.1:8000",
            "http://localhost:8000",
            "http://dp-api:8000",
        }:
            self.connection = HTTPConnection
        else:
            raise BridgeError("HTTPS required outside local development")
        self.host = parsed.netloc
        self.token = token

    def _call(self, path, payload=None, key=None):
        write = payload is not None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if path == "/demo/sessions":
            if key:
                headers["X-Demo-Key"] = key
        elif self.token:
            headers["Authorization"] = "Bearer " + self.token
        else:
            raise BridgeError("Start a Countersign session")
        for attempt in range(2):
            conn = self.connection(self.host, timeout=12)
            try:
                conn.request(
                    "POST" if write else "GET",
                    "/api" + path,
                    body=json.dumps(payload) if write else None,
                    headers=headers,
                )
                res = conn.getresponse()
                if res.status in (200, 201, 202):
                    return json.loads(res.read(2_000_001))
                if res.status == 409:
                    raise BridgeError("Conflict or stale version. Refresh the deal.")
                if res.status in (401, 403, 404):
                    raise BridgeError(
                        "Countersign access denied or resource unavailable"
                    )
                if res.status not in (502, 503, 504):
                    raise BridgeError("Countersign rejected the request")
            except (OSError, HTTPException, ValueError):
                pass
            finally:
                conn.close()
            if write:
                raise BridgeError("Outcome unknown. Refresh before repeating a change.")
            if not attempt:
                time.sleep(0.25)
        raise BridgeError("Countersign unavailable")

    def start(self, key):
        data = self._call("/demo/sessions", {}, key)
        if (
            data.get("simulated") is not True
            or data.get("token_type") != "bearer"
            or not data.get("access_token")
        ):
            raise BridgeError("Invalid demo session")
        self.token = data["access_token"]
        return self.token

    def enqueue(self, operation, deal_id=None, data=None):
        if operation == "ingest":
            path = "/inbox/ingest"
            payload = event(data)
        elif operation in ("reply", "recover", "negotiate"):
            path = f"/deals/{identifier(deal_id)}/{operation}"
            payload = event(data, True) if operation == "reply" else {}
        else:
            raise BridgeError("Unknown operation")
        result = self._call(path, payload)
        return select(result, "job_id deal_id status")

    def job(self, job_id):
        data = self._call("/jobs/" + identifier(job_id))
        result = select(data, "job_id deal_id status")
        result["activity"] = [
            select(
                a, "provider model tools latency_ms input_tokens output_tokens summary"
            )
            for a in data["activity"]
        ]
        return result

    def deal(self, deal_id):
        data = self._call("/deals/" + identifier(deal_id))
        if data.get("id") != deal_id or data.get("simulated") is not True:
            raise BridgeError("Unexpected deal")
        result = select(data, "id state state_version creator_id stalled_at simulated")
        result["campaign_terms"] = select(
            data["campaign_terms"],
            "budget currency deliverables deadline payment_terms usage_rights exclusivity_days",
        )
        result["messages"] = [
            select(m, "event_id sender_role direction content occurred_at simulated")
            for m in data["messages"]
        ]
        result["actions"] = []
        for action in data["actions"]:
            item = select(action, "id status deal_version")
            item["proposal"] = select(
                action["proposal"],
                "action recipient proposed_budget currency max_exclusivity_days reason draft_message requires_approval offer_version creator_id brand_event_id creator_event_id",
            )
            result["actions"].append(item)
        result["offers"] = [
            select(o, "version status amount currency") for o in data["offers"]
        ]
        return result

    def last_activity(self, deal_id):
        for offset in range(0, 1000, 100):
            page = self._call(f"/deals?limit=100&offset={offset}")
            for row in page:
                if row["id"] == deal_id:
                    return row["last_activity"]
            if len(page) < 100:
                break
        return None

    def matches(self, deal_id):
        rows = self._call(f"/deals/{identifier(deal_id)}/matches")
        return [
            select(row, "creator_id score components checks evidence clarification")
            for row in rows
        ]

    def decide(self, deal_id, action_id, version, decision, notes=None):
        identifier(action_id)
        if (
            decision not in ("approve", "reject")
            or type(version) is not int
            or version < 1
        ):
            raise BridgeError("Invalid decision or version")
        current = self.deal(deal_id)
        if current["state_version"] != version or not any(
            a["id"] == action_id
            and a["deal_version"] == version
            and a["status"] == "pending"
            for a in current["actions"]
        ):
            raise BridgeError("Conflict or stale version. Refresh the deal.")
        result = self._call(
            f"/actions/{action_id}/{decision}",
            {"state_version": version, "notes": notes},
        )
        return select(result, "id status deal_version")
