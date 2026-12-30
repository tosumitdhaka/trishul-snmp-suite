#!/usr/bin/env python3
"""Run the nine release smoke rows on an installed, disposable PR #89 image.

Requires a fresh test-only volume and Playwright Chromium. No intercepts,
stubs, screenshots of credentials, or production targets. The matching
protocol smoke helper validates the actual local SNMP and WebSocket responses.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import traceback

from playwright.async_api import async_playwright, expect

from pr89_protocol_smoke import (
    Fixture, MIB_CONTENT, MIB_NAME, SIM_PORT, TRAP_PORT, WALK_OID, assert_walk,
    WALK_ROOT, WALK_VALUE, TRAP_VALUE,
)

URL = "http://localhost:8980"


async def sign_in(page, password):
    await page.get_by_label("Username", exact=True).fill("admin")
    await page.get_by_label("Password", exact=True).fill(password)
    await page.get_by_role("button", name="Sign In", exact=True).click()
    await expect(page.get_by_role("button", name="Account (admin)")).to_be_visible(timeout=60000)


async def sign_out(page):
    await page.get_by_role("button", name="Account (admin)").click()
    await page.get_by_role("menuitem", name="Sign out").click()
    await expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()


async def navigate(page, workspace, title):
    # Use the real shell navigation without disconnecting the live WebSocket.
    nav = page.get_by_role("navigation", name="Workspace navigation")
    await nav.get_by_role("button", name=title, exact=True).click()
    await expect(page.locator("header h1")).to_have_text(title, timeout=60000)
    await expect(page.locator("header").get_by_text("Live", exact=True).last).to_be_visible(timeout=60000)


async def get_token(page):
    token = await page.evaluate("localStorage.getItem('trishul_token')")
    assert isinstance(token, str) and token, "Authenticated browser token absent"
    return token


async def auth_get(page, path, token):
    return await page.request.get(f"{URL}/api/{path}", headers={"X-Auth-Token": token})


async def auth_json(page, path, token):
    response = await auth_get(page, path, token)
    assert response.ok, f"{path}: HTTP {response.status}"
    return await response.json()


async def dashboard(page, token):
    await navigate(page, "overview", "Overview")
    runtime = page.get_by_role("region", name="Runtime status and quick controls")
    await expect(runtime.get_by_text("SNMP Simulator", exact=True)).to_be_visible()
    await expect(runtime.get_by_text("Trap Receiver", exact=True)).to_be_visible()
    await expect(runtime.get_by_text("MIBs Loaded", exact=True)).to_be_visible()
    await expect(runtime.get_by_text("Loading telemetry", exact=False)).to_have_count(0, timeout=60000)
    stats = await auth_json(page, "stats", token)
    telemetry = page.get_by_role("region", name="Activity telemetry")
    for label, value in (
        ("SNMP Requests", stats["simulator"]["snmp_requests_served"]),
        ("Traps Received", stats["traps"]["traps_received_total"]),
        ("Walks Executed", stats["walker"]["walks_executed"]),
    ):
        cell = telemetry.get_by_text(label, exact=True).locator("..")
        await expect(cell.locator(":scope > div").last).to_have_text(f"{value:,}", timeout=60000)
    return stats


async def smoke(page):
    # Deliberately fail closed if the test-only clean-install credentials are absent.
    # Password and token values are never logged. This script rotates only that
    # disposable installation's operator credentials.
    initial = "admin123"
    rotated = "PR89-fixture-" + secrets.token_hex(6)
    # Capture just safe event types/IDs, not wire payloads or credential
    # headers, to establish that mounted workspace activity arrived via
    # real WebSocket frames rather than a successful REST refresh alone.
    simulator_events = []
    trap_event_ids = set()

    def observe_frame(payload):
        try:
            msg = json.loads(payload)
        except (ValueError, TypeError):
            return
        if not isinstance(msg, dict):
            return
        if msg.get("type") == "simulator_log":
            if WALK_OID in (msg.get("entry", {}).get("returned_oids") or []):
                simulator_events.append(True)
        elif msg.get("type") == "trap":
            event_id = msg.get("trap", {}).get("id")
            if isinstance(event_id, int):
                trap_event_ids.add(event_id)

    def observe_socket(socket):
        if socket.url.startswith("ws://localhost:8980/api/ws"):
            socket.on("framereceived", observe_frame)

    page.on("websocket", observe_socket)
    await page.goto(URL, wait_until="domcontentloaded")
    await sign_in(page, initial)
    logged_out_token = await get_token(page)
    await sign_out(page)
    assert (await auth_get(page, "settings/check", logged_out_token)).status == 401
    await sign_in(page, initial)
    old_token = await get_token(page)
    await navigate(page, "settings", "Settings")
    await page.get_by_role("button", name=re.compile("Access & Security")).click()
    await page.get_by_label("Current password", exact=True).fill(initial)
    await page.get_by_label("New password", exact=True).fill(rotated)
    await page.get_by_label("Confirm password", exact=True).fill(rotated)
    await page.get_by_role("button", name="Update Credentials").click()
    await expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible(timeout=60000)
    assert (await auth_get(page, "settings/check", old_token)).status == 401
    await page.get_by_label("Username", exact=True).fill("admin")
    await page.get_by_label("Password", exact=True).fill(initial)
    await page.get_by_role("button", name="Sign In", exact=True).click()
    await expect(page.get_by_role("alert").filter(has_text="Invalid credentials")).to_be_visible(timeout=60000)
    await sign_in(page, rotated)
    token = await get_token(page)
    print("PASS 1/9: Browser login/logout/rotation; old credentials and tokens rejected.", flush=True)

    fixture = Fixture(page, token)
    baseline = await dashboard(page, token)
    print("PASS 2/9: Overview service status and API-matched counters; Live connection.", flush=True)

    await navigate(page, "simulator", "Simulator")
    await expect(page.get_by_text("STOPPED", exact=True)).to_be_visible(timeout=60000)
    await fixture.seed_simulator()
    await page.locator("#next-sim-port").fill(str(SIM_PORT))
    await page.locator("#next-sim-comm").fill("public")
    await page.get_by_role("button", name="Start", exact=True).click()
    await expect(page.get_by_text("RUNNING", exact=True)).to_be_visible(timeout=60000)
    # Issue the real API walk from this tab, keeping Simulator mounted; live
    # telemetry must append simulated request activity to the terminal.
    lines = page.get_by_text(re.compile(r"(?:Simulator GET(?:NEXT|BULK)? simulated|Walk activity: \d+ GET(?:NEXT|BULK) requests?)"))
    assert await lines.count() == 0, "Expected clean simulator log"
    await fixture.walk()
    await expect(lines.first).to_be_visible(timeout=60000)
    assert simulator_events, "No matching simulator activity WebSocket frame"
    await expect(page.locator("header").get_by_text("Live", exact=True).last).to_be_visible()
    print("PASS 3/9: Started simulator via UI, real UDP-backed walk, live simulator activity appended.", flush=True)

    await navigate(page, "walker", "Walk & Parse")
    await page.get_by_role("button", name="Local Sim").click()
    await expect(page.locator("#next-walk-host")).to_have_value("127.0.0.1")
    await expect(page.locator("#next-walk-port")).to_have_value(str(SIM_PORT))
    await page.locator("#next-walk-oid").fill(WALK_ROOT)
    await page.get_by_label("Structured", exact=True).check()
    await page.get_by_label("Resolve MIBs", exact=True).check()
    async with page.expect_response(lambda r: "/api/walk/execute" in r.url and r.request.method == "POST") as walk_info:
        await page.get_by_role("button", name="Run Walk", exact=True).click()
    walk_response = await walk_info.value
    assert walk_response.ok, f"Walk HTTP {walk_response.status}"
    assert_walk(await walk_response.json())
    result_row = page.get_by_role("row").filter(has_text=WALK_VALUE)
    await expect(result_row).to_have_count(1, timeout=60000)
    await expect(result_row).to_contain_text(WALK_OID)
    print("PASS 4/9: Walk & Parse local simulator returns expected structured OID/value.", flush=True)

    await navigate(page, "traps", "Traps")
    await expect(page.get_by_text("STOPPED", exact=True)).to_be_visible(timeout=60000)
    await page.locator("#next-rx-port").fill(str(TRAP_PORT))
    await page.locator("#next-rx-comm").fill("public")
    await page.get_by_role("button", name="Start", exact=True).click()
    await expect(page.get_by_text("LISTENING", exact=True)).to_be_visible(timeout=60000)
    # The table preview shows only the first two varbinds; the unique
    # payload value is checked in the matching row's inspector.
    assert await page.get_by_role("button", name=re.compile(r"Inspect trap \d+")).count() == 0
    trap = await fixture.send_trap()
    inspector = page.get_by_role("button", name=f"Inspect trap {trap['id']}", exact=True)
    await expect(inspector).to_be_visible(timeout=60000)
    assert trap["id"] in trap_event_ids, "No matching received-trap WebSocket frame"
    table_row = inspector.locator("xpath=ancestor::tr")
    await expect(table_row).to_contain_text("127.0.0.1")
    await inspector.click()
    details = page.get_by_role("dialog", name=trap["trap_type"])
    varbinds = details.get_by_role("heading", name=re.compile(r"VarBinds \(\d+\)")).locator("..")
    await expect(varbinds.get_by_text(TRAP_VALUE, exact=False)).to_be_visible()
    await details.get_by_role("button", name=f"Close {trap['trap_type']}").click()
    print("PASS 5/9: UI-started listener received one real local UDP trap, shown live.", flush=True)

    activity_stats = await dashboard(page, token)
    assert activity_stats["simulator"]["snmp_requests_served"] > baseline["simulator"]["snmp_requests_served"]
    assert activity_stats["walker"]["walks_executed"] >= baseline["walker"]["walks_executed"] + 2
    assert activity_stats["traps"]["traps_received_total"] >= baseline["traps"]["traps_received_total"] + 1

    # Disable any external MIB discovery in this synthetic-only test. Fresh
    # defaults are asserted before upload instead of contacting remote sources.
    cfg = await auth_json(page, "settings/app", token)
    assert cfg["mib_auto_fetch"] is False, "Remote MIB auto-fetch must be off in preflight"
    await navigate(page, "mibs", "MIB Manager")
    await page.get_by_label("Select MIB files to upload").set_input_files({
        "name": f"{MIB_NAME}.mib", "mimeType": "text/plain", "buffer": MIB_CONTENT,
    })
    dialog = page.get_by_role("dialog", name="Upload & Validate MIB Files")
    await expect(dialog).to_be_visible(timeout=60000)
    await expect(dialog.get_by_text("READY", exact=True)).to_be_visible(timeout=60000)
    await dialog.get_by_role("button", name="Upload & Compile", exact=True).click(timeout=60000)
    await expect(dialog).not_to_be_visible(timeout=300000)
    await page.get_by_label("Filter MIB sources").fill(MIB_NAME)
    source_row = page.get_by_role("row").filter(has_text=MIB_NAME)
    await expect(source_row).to_have_count(1, timeout=60000)
    await expect(source_row).to_contain_text("ACTIVE")
    await fixture.assert_mib()
    async with page.expect_response(lambda r: "/api/mibs/reload" in r.url and r.request.method == "POST", timeout=300000) as reload_info:
        await page.get_by_role("button", name="Reload MIBs", exact=True).click()
    reload_response = await reload_info.value
    assert reload_response.ok, f"Reload HTTP {reload_response.status}"
    await expect(page.get_by_role("button", name="Reload MIBs", exact=True)).to_be_enabled(timeout=300000)
    await expect(source_row).to_contain_text("ACTIVE")
    await fixture.assert_mib()
    print("PASS 6/9: MIB uploaded and compiled via UI, reload completed, module active in UI/API.", flush=True)

    await navigate(page, "settings", "Settings")
    pref = page.get_by_label("Recent events limit", exact=True)
    await expect(pref).to_have_value(str(cfg["overview_event_limit"]), timeout=60000)
    changed = 9 if cfg["overview_event_limit"] != 9 else 10
    await pref.fill(str(changed))
    async with page.expect_response(lambda r: "/api/settings/app" in r.url and r.request.method == "POST") as save_info:
        await page.get_by_role("button", name="Save Preferences").click()
    save_response = await save_info.value
    assert save_response.ok, f"Settings save HTTP {save_response.status}"
    await expect(page.get_by_role("button", name="Save Preferences", exact=True)).to_be_disabled(timeout=60000)
    saved = await auth_json(page, "settings/app", token)
    assert saved["overview_event_limit"] == changed, "Settings not persisted"
    await page.get_by_role("button", name=re.compile("Maintenance & About")).click()
    await expect(page.get_by_role("heading", name="Telemetry Statistics")).to_be_visible()
    await expect(page.get_by_text("Workbench Runtime", exact=True)).to_be_visible()
    await expect(page.get_by_text("v2.5.3", exact=True).first).to_be_visible()
    await page.reload(wait_until="domcontentloaded")
    await navigate(page, "settings", "Settings")
    await expect(page.get_by_label("Recent events limit")).to_have_value(str(changed), timeout=60000)
    await dashboard(page, token)
    print("PASS 7/9: Settings saved and survived reload; metadata and updated dashboard counters visible.", flush=True)

    await fixture.check_public()
    print("PASS 8/9: Public health/meta/docs respond with candidate metadata.", flush=True)
    await fixture.check_ws()
    print("PASS 9/9: Authenticated real WebSocket handshake, full state and ping/pong.", flush=True)


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=os.getenv("PR89_CHROMIUM") or None, args=["--no-sandbox"])
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            page.set_default_timeout(60000)
            await smoke(page)
        finally:
            await browser.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        # The default Playwright exception may include request headers or
        # browser data. Report only the test source locations and class.
        print(f"FAIL: {type(exc).__name__}", flush=True)
        for frame in traceback.extract_tb(exc.__traceback__):
            if frame.filename.endswith(("pr89_browser_smoke.py", "pr89_protocol_smoke.py")):
                print(f"  {os.path.basename(frame.filename)}:{frame.lineno}: {frame.name}", flush=True)
        raise SystemExit(1) from None
