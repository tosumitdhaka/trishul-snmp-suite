"""Loopback-only fixtures for the PR #89 deployed Chromium smoke.

The requests below go to the real candidate's API. Walk and trap targets are
fixed to the candidate container's own loopback; no external devices or mocks.
Never print session credentials or raw API responses.
"""
from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

SIM_PORT = 1061
TRAP_PORT = 1162
WALK_ROOT = "1.3.6.1.2.1.1.5"
WALK_OID = WALK_ROOT + ".0"
WALK_VALUE = "pr89-local-agent"
TRAP_OID = "1.3.6.1.6.3.1.1.5.1"
TRAP_VALUE = "pr89-local-notification"
MIB_NAME = "PR89-SMOKE-MIB"
MIB_CONTENT = b"""PR89-SMOKE-MIB DEFINITIONS ::= BEGIN

IMPORTS
    enterprises FROM SNMPv2-SMI;

pr89SmokeNode OBJECT IDENTIFIER ::= { enterprises 424242 }

END
"""


def assert_walk(result):
    assert result["mode"] == "parsed", "Walk must parse data"
    assert result["count"] == 1, "Expected one scalar instance from walk root"
    assert not result["truncated"], "Walk unexpectedly truncated"
    row = result["data"][0]
    assert row["oid"].lstrip(".") == WALK_OID
    assert row["value"] == WALK_VALUE, "Wrong loopback fixture value"


class Fixture:
    def __init__(self, page, token):
        self.page = page
        parsed = urlsplit(page.url)
        assert parsed.scheme == "http"
        assert parsed.hostname in ("localhost", "127.0.0.1") and parsed.port == 8980
        assert parsed.username is None and parsed.password is None
        assert token
        self.origin = f"{parsed.scheme}://{parsed.netloc}"
        self.headers = {"X-Auth-Token": token}
        self.token = token

    async def request(self, method, path, *, auth=True, **kwargs):
        assert path.startswith("/api/") or path == "/docs"
        response = await self.page.request.fetch(
            self.origin + path, method=method,
            headers=self.headers if auth else {},
            timeout=180_000, max_redirects=0, **kwargs,
        )
        # Avoid printing actual response bodies / headers in diagnostics.
        assert response.ok, f"{method} {path}: HTTP {response.status}"
        try:
            return await (response.text() if path == "/docs" else response.json())
        finally:
            await response.dispose()

    async def seed_simulator(self):
        # Use a numeric scalar override with an explicit SNMP wire type.
        result = await self.request("POST", "/api/simulator/data", data={
            WALK_OID: {"type": "octet-string", "value": WALK_VALUE},
        })
        assert result["status"] == "saved"
        saved = await self.request("GET", "/api/simulator/data")
        assert saved[WALK_OID]["value"] == WALK_VALUE

    async def walk(self):
        before = await self.request("GET", "/api/simulator/status")
        assert before["running"] and before["port"] == SIM_PORT
        logs_before = await self.request("GET", "/api/simulator/logs")
        result = await self.request("POST", "/api/walk/execute", data={
            "target": "127.0.0.1", "port": SIM_PORT, "community": "public",
            "oid": WALK_ROOT, "parse": True, "use_mibs": True,
            "json_format": "flat", "timeout_ms": 2000, "retries": 0,
            "bulk": False, "max_repetitions": 10,
        })
        assert_walk(result)
        for _ in range(40):
            after = await self.request("GET", "/api/simulator/status")
            logs = await self.request("GET", "/api/simulator/logs")
            new_entries = logs["items"][logs_before["total"]:]
            if after["requests"] > before["requests"] and any(
                WALK_OID in (row.get("returned_oids") or [])
                for row in new_entries
            ):
                return result
            await asyncio.sleep(0.25)
        raise AssertionError("No new responder request and matching activity after actual walk")

    async def send_trap(self):
        status = await self.request("GET", "/api/traps/status")
        assert status["running"] and status["port"] == TRAP_PORT
        before = await self.request("GET", "/api/traps?limit=100")
        prior_ids = {row["id"] for row in before["data"]}
        result = await self.request("POST", "/api/traps/send", data={
            "target": "127.0.0.1", "port": TRAP_PORT, "community": "public",
            "oid": TRAP_OID, "varbinds": [
                {"oid": WALK_OID, "type": "String", "value": TRAP_VALUE},
            ],
        })
        assert result["status"] == "sent"
        for _ in range(40):
            after = await self.request("GET", "/api/traps?limit=100")
            for row in after["data"]:
                if row["id"] in prior_ids or not row["id"]:
                    continue
                if row["trap_type"] not in ("coldStart", TRAP_OID):
                    continue
                if not row["source"].startswith("127.0.0.1:"):
                    continue
                if any(
                    item["oid"].lstrip(".") == WALK_OID
                    and TRAP_VALUE in str(item["value"])
                    for item in row["varbinds"]
                ):
                    assert after["total"] > before["total"]
                    return row
            await asyncio.sleep(0.25)
        raise AssertionError("No matching newly received loopback notification")

    async def assert_mib(self):
        # A stored source is not enough: the compiled module must be active.
        status = await self.request("GET", "/api/mibs/status")
        matches = [row for row in status["mibs"] if row["name"] == MIB_NAME]
        assert len(matches) == 1, "Uploaded module missing from active bundle"
        assert matches[0]["status"] == "active"
        assert matches[0]["objects"] >= 1, "No compiled smoke object"
        return status

    async def upload_mib(self):
        settings = await self.request("GET", "/api/settings/app")
        assert settings["mib_auto_fetch"] is False, "Smoke must not fetch remote dependencies"
        result = await self.request("POST", "/api/mibs/upload", multipart={
            "files": {"name": MIB_NAME + ".mib", "mimeType": "text/plain", "buffer": MIB_CONTENT},
            "compile_mode": "full",
        })
        await self.assert_mib()
        return result

    async def reload_mib(self):
        result = await self.request("POST", "/api/mibs/reload")
        await self.assert_mib()
        return result

    async def check_public(self):
        meta = await self.request("GET", "/api/meta", auth=False)
        assert meta["version"] == "2.5.3" and meta["name"] == "Trishul SNMP Suite"
        health = await self.request("GET", "/api/health", auth=False)
        assert health["status"] == "ok" and health["version"] == meta["version"]
        docs = await self.request("GET", "/docs", auth=False)
        assert "Swagger UI" in docs
        return meta

    async def check_ws(self):
        # Exercise the browser's native negotiation path (no query-string
        # credentials). Report only booleans, never handshake/header/token.
        result = await self.page.evaluate(
            """(token) => new Promise(resolve => {
              const socket = new WebSocket(
                location.origin.replace(/^http/, 'ws') + '/api/ws',
                ['trishul-auth', token]
              );
              let full = false;
              const finish = (ok) => {
                clearTimeout(timer);
                socket.close();
                resolve(ok);
              };
              const timer = setTimeout(() => finish(false), 15000);
              socket.onerror = () => finish(false);
              socket.onclose = () => { clearTimeout(timer); resolve(false); };
              socket.onmessage = ({data}) => {
                if (data === 'pong' && full) return finish(true);
                try {
                  const message = JSON.parse(data);
                  if (message.type === 'full_state') {
                    full = socket.protocol === 'trishul-auth'
                      && ['simulator', 'traps', 'stats', 'mibs'].every(k => k in message);
                    if (!full) return finish(false);
                    socket.send('ping');
                  }
                } catch { finish(false); }
              };
            })""",
            self.token,
        )
        assert result, "Authenticated browser WebSocket full_state/ping failed"
