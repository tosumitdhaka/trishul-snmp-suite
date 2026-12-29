#!/usr/bin/env python3
"""Synthetic browser regression harness for the served workbench.

Run against a local production build (never a live instance):
  npm --prefix frontend run build
  npm --prefix frontend run preview -- --port 4173
  python scripts/check_traps_browser.py http://127.0.0.1:4173 --chromium /usr/bin/chromium
Requires Playwright 1.48+ and a compatible Chromium executable. Intercepts API/WS at the browser boundary,
so no SNMP devices, production credentials, actual traffic, or databases.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import re
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


def trap(ident, name=None, timestamp=None):
    timestamp = timestamp or '2026-01-01T00:00:00.000000Z'
    return {
        'id': ident, 'timestamp': timestamp,
        'source': '192.0.2.1:1162', 'community': '••••••',
        'trap_type': name or f'fixture-{ident}', 'varbinds': [],
    }


class Fixture:
    """Explicit deterministic HTTP response gates and controlled WS delivery."""

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.socket = None
        self.sockets = []
        self.deleted = []
        self.list_calls = []
        self.hold_delete = False
        self.delete_seen = asyncio.Event()
        self.delete_release = asyncio.Event()
        self.hold_page = False
        self.hold_reconcile = False
        self.page_seen = asyncio.Event()
        self.page_release = asyncio.Event()
        self.export_html = False
        self.export_calls = 0
        self.unknown = []

    async def install(self, ctx):
        await ctx.route('**/api/**', self.http)
        await ctx.route_web_socket('**/api/ws', self.ws)

    async def ws(self, ws):
        self.socket = ws
        self.sockets.append(ws)
        async def on_message(data):
            if data == 'ping':
                ws.send('pong')
        ws.on_message(on_message)

    async def frame(self, row):
        assert self.socket
        self.socket.send(json.dumps({'type': 'trap', 'trap': row}))

    async def add(self, row, send=True):
        self.rows.insert(0, row)
        if send:
            await self.frame(row)

    async def http(self, route):
        request = route.request
        parsed = urlsplit(request.url)
        path = parsed.path.removeprefix('/api')
        q = parse_qs(parsed.query)
        auth = request.headers.get('x-auth-token', '')
        user = 'second' if auth == 'fixture-second' else 'first'
        if path == '/settings/check' and auth not in ('fixture-first', 'fixture-second'):
            return await route.fulfill(status=401, json={'detail': 'No synthetic session'})
        def page(rows, limit, offset):
            return {'data': rows[offset:offset + limit], 'count': len(rows[offset:offset + limit]),
                    'total': len(rows), 'limit': limit, 'offset': offset}
        response = None
        if path == '/meta':
            response = {'name': 'Trishul SNMP Suite', 'version': '2.5.3', 'description': 'Synthetic fixture'}
        elif path == '/settings/check':
            response = {'status': 'authenticated', 'user': user}
        elif path == '/settings/login':
            requested = request.post_data_json['username']
            response = {'status': 'ok', 'token': f'fixture-{requested}', 'username': requested}
        elif path == '/settings/logout':
            response = {'status': 'ok'}
        elif path in ('/simulator/status', '/traps/status'):
            response = {'running': False, 'port': 1162, 'community': '••••••', 'resolve_mibs': False}
        elif path == '/simulator/logs':
            response = {'items': []}
        elif path == '/stats':
            response = {}
        elif path == '/mibs/bundle-summary':
            response = {'active_bundle_id': None, 'missing_capabilities': [], 'recompile_recommended': False}
        elif path == '/mibs/traps':
            response = {'traps': []}
        elif path == '/traps/export':
            self.export_calls += 1
            if self.export_html:
                return await route.fulfill(status=200, content_type='text/html',
                                            body='<html><title>SPA fallback</title></html>')
            response = self.rows
        elif path in ('/traps', '/traps/recent') and request.method == 'GET':
            limit, offset = int(q.get('limit', [250 if path.endswith('/recent') else 100])[0]), int(q.get('offset', [0])[0])
            self.list_calls.append((limit, offset))
            response = page(list(self.rows), limit, offset)
            if (offset and self.hold_page) or (offset == 0 and self.hold_reconcile):
                self.hold_page = False
                self.hold_reconcile = False
                self.page_seen.set()
                await self.page_release.wait()
        elif path.startswith('/traps') and request.method == 'DELETE':
            self.deleted.append((path, auth))
            if path == '/traps':
                self.rows = []
                response = {'status': 'cleared'}
            else:
                ident = int(path.rsplit('/', 1)[1])
                row = next(r for r in self.rows if r['id'] == ident)
                self.rows = [r for r in self.rows if r['id'] != ident]
                assert q.get('expected_at') == [row['timestamp']], 'DELETE is not bound to observed event timestamp'
                response = {'status': 'deleted', 'id': ident}
            self.delete_seen.set()
            if self.hold_delete:
                await self.delete_release.wait()
        else:
            self.unknown.append((request.method, path))
            return await route.fulfill(status=404, json={'detail': 'Unimplemented synthetic endpoint'})
        await route.fulfill(status=200, json=response)


async def sign_in(page, user):
    await page.get_by_label('Username').fill(user)
    await page.get_by_label('Password', exact=True).fill('synthetic-only-password')
    await page.get_by_role('button', name='Sign In', exact=True).click()


async def open_page(ctx, url, fixture, *, login=True):
    page = await ctx.new_page()
    await page.goto(url + '/#traps')
    if login:
        await sign_in(page, 'first')
    await expect(page.get_by_role('heading', name=re.compile('Received Traps'))).to_be_visible()
    await expect(page.get_by_role('button', name='Refresh received traps')).to_be_enabled()
    await expect(page.get_by_role('button', name='Pause', exact=True)).to_be_visible()
    return page


def row_button(page, name):
    return page.get_by_role('button', name=name, exact=True)


def labels(page):
    return page.locator('tbody tr td:nth-child(3) button')


async def count(page, n):
    await expect(labels(page)).to_have_count(n)


async def wait_event(event):
    await asyncio.wait_for(event.wait(), 5)


async def page_race(ctx, url):
    # Enough data to have two pages even if the displayed live window is 250.
    fix = Fixture([trap(i) for i in range(300, 0, -1)])
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    await expect(row_button(p, 'fixture-300')).to_be_visible()
    fix.hold_delete = True
    await row_button(p, 'Delete trap 300').click()
    await wait_event(fix.delete_seen)
    fix.hold_page = True
    await row_button(p, 'Older').click()
    await wait_event(fix.page_seen)
    # Deletion is committed, acknowledgement overtakes selected page read.
    fix.delete_release.set()
    await expect(p.get_by_text('Trap event removed.', exact=True)).to_be_visible()
    fix.page_release.set()
    await expect(p.get_by_text(re.compile(r'Page 2 of [23]'))).to_be_visible()
    await expect(labels(p).first).not_to_have_text('fixture-300')
    # Determine active page offset using actual requests, not a magic page size.
    offset = next(offset for _, offset in fix.list_calls if offset)
    await expect(labels(p).first).to_have_text(f'fixture-{299 - offset}')
    assert fix.deleted == [('/traps/300', 'fixture-first')]


async def page_clamp(ctx, url):
    # First find actual server-side page offset with 300 rows, then shrink
    # fixture to one row over that offset and delete that sole last-page row.
    fix = Fixture([trap(i) for i in range(300, 0, -1)])
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    await row_button(p, 'Older').click()
    await expect(p.get_by_text(re.compile(r'Page 2 of [23]'))).to_be_visible()
    offset = next(offset for _, offset in fix.list_calls if offset)
    fix.rows = [trap(i) for i in range(offset + 1, 0, -1)]
    await row_button(p, 'Refresh received traps').click()
    await count(p, 1)
    await row_button(p, 'Delete trap 1').click()
    await expect(p.get_by_text('Trap event removed.', exact=True)).to_be_visible()
    await expect(row_button(p, f'fixture-{offset + 1}')).to_be_visible()
    await expect(p.get_by_text(re.compile('Page 2 of'))).to_have_count(0)
    await expect(row_button(p, 'fixture-1')).to_have_count(0)


async def pause_window(ctx, url):
    fix = Fixture()
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    await row_button(p, 'Pause').click()
    for i in range(1, 181):
        await fix.add(trap(i))
    await expect(row_button(p, 'Resume (180)')).to_be_visible()
    before = len(fix.list_calls)
    await row_button(p, 'Refresh received traps').click()
    await expect(row_button(p, 'Refresh received traps')).to_be_enabled()
    assert len(fix.list_calls) > before
    await expect(row_button(p, 'Resume (180)')).to_be_visible()
    before = len(fix.list_calls)
    await fix.socket.close(code=1012, reason='synthetic disconnect')
    for _ in range(80):
        if len(fix.sockets) > 1 and len(fix.list_calls) > before:
            break
        await asyncio.sleep(.1)
    assert len(fix.sockets) > 1 and len(fix.list_calls) > before, 'Reconnect did not refresh'
    await expect(row_button(p, 'Resume (180)')).to_be_visible()
    for i in range(181, 261):
        await fix.add(trap(i))
    await expect(row_button(p, 'Resume (250)')).to_be_visible()
    await row_button(p, 'Refresh received traps').click()
    await expect(row_button(p, 'Refresh received traps')).to_be_enabled()
    await expect(row_button(p, 'Resume (250)')).to_be_visible()
    await row_button(p, 'Resume (250)').click()
    await expect(row_button(p, 'fixture-260')).to_be_visible()
    await count(p, 100)
    await row_button(p, 'Older').click()
    await expect(row_button(p, 'fixture-160')).to_be_visible()
    await row_button(p, 'Older').click()
    await expect(row_button(p, 'fixture-60')).to_be_visible()
    await expect(row_button(p, 'fixture-1')).to_be_visible()


async def clear_ordering(ctx, url, paused):
    old = trap(1, 'deleted-original', '2026-01-01T00:00:00.000001Z')
    fix = Fixture([old])
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    await expect(row_button(p, 'deleted-original')).to_be_visible()
    if paused:
        await row_button(p, 'Pause').click()
    fix.hold_delete = True
    await row_button(p, 'Clear all traps').click()
    await row_button(p, 'Clear Traps').click()
    await wait_event(fix.delete_seen)
    # New row reused SQLite ID, arrives before DELETE acknowledgement.
    await fix.add(trap(1, 'new-reused', '2026-01-01T00:00:00.000002Z'))
    fix.delete_release.set()
    await expect(p.get_by_text('Received traps cleared.', exact=True)).to_be_visible()
    # Let the post-DELETE snapshot complete before late frame delivery.
    await expect(row_button(p, 'Refresh received traps')).to_be_enabled()
    if paused:
        await expect(row_button(p, 'Resume (1)')).to_be_visible()
    else:
        await expect(row_button(p, 'new-reused')).to_be_visible()
    # A delayed pre-clear frame with reused ID must never replace new data.
    await fix.frame(old)
    # A legitimate post-clear new row should still arrive.
    await fix.add(trap(2, 'new-later', '2026-01-01T00:00:00.000003Z'))
    if paused:
        await row_button(p, 'Resume (2)').click()
    await expect(row_button(p, 'new-reused')).to_be_visible()
    await expect(row_button(p, 'new-later')).to_be_visible()
    await expect(row_button(p, 'deleted-original')).to_have_count(0)
    await count(p, 2)


async def clear_rest_boundary(ctx, url, paused):
    old = trap(1, 'old-boundary', '2026-01-01T00:00:00.000001Z')
    fix = Fixture([old])
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    await expect(row_button(p, 'old-boundary')).to_be_visible()
    if paused:
        await row_button(p, 'Pause').click()
    fix.hold_delete = True
    fix.hold_reconcile = True
    await row_button(p, 'Clear all traps').click()
    await row_button(p, 'Clear Traps').click()
    await wait_event(fix.delete_seen)
    fix.delete_release.set()
    await wait_event(fix.page_seen)
    # Authoritative REST snapshot has already captured an empty store,
    # but neither that GET nor late frame has been delivered yet.
    await fix.frame(old)
    await fix.add(trap(1, 'new-boundary', '2026-01-01T00:00:00.000002Z'))
    fix.page_release.set()
    if paused:
        await row_button(p, 'Resume (1)').click()
    await expect(row_button(p, 'new-boundary')).to_be_visible()
    await expect(row_button(p, 'old-boundary')).to_have_count(0)
    await count(p, 1)


async def single_delete_reused(ctx, url):
    old = trap(1, 'single-old', '2026-01-01T00:00:00.000001Z')
    fix = Fixture([old])
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    await expect(row_button(p, 'single-old')).to_be_visible()
    fix.hold_delete = True
    await row_button(p, 'Delete trap 1').click()
    await wait_event(fix.delete_seen)
    await fix.add(trap(1, 'single-new', '2026-01-01T00:00:00.000002Z'))
    fix.delete_release.set()
    await expect(p.get_by_text('Trap event removed.', exact=True)).to_be_visible()
    await expect(row_button(p, 'single-new')).to_be_visible()
    await fix.frame(old)
    await fix.add(trap(2, 'single-later', '2026-01-01T00:00:00.000003Z'))
    await expect(row_button(p, 'single-later')).to_be_visible()
    await expect(row_button(p, 'single-new')).to_be_visible()
    await expect(row_button(p, 'single-old')).to_have_count(0)
    await count(p, 2)


async def credential_switch(ctx, url):
    fix = Fixture([trap(1)])
    await fix.install(ctx)
    a = await open_page(ctx, url, fix)
    b = await open_page(ctx, url, fix, login=False)
    await row_button(a, 'Clear all traps').click()
    confirm = row_button(a, 'Clear Traps')
    await expect(confirm).to_be_visible()
    await b.get_by_title(re.compile(r'Account \(first\)')).click()
    await b.get_by_role('menuitem', name='Sign out').click()
    await sign_in(b, 'second')
    await expect(b.get_by_title(re.compile(r'Account \(second\)'))).to_be_visible()
    # Confirmation must be cancelled, or if retained in a stale-render tab,
    # clicking it must be harmless. Do not simulate a token directly.
    if await confirm.is_visible():
        await confirm.click()
    await expect(confirm).to_have_count(0)
    assert not fix.deleted, f'Unexpected DELETE on replacement session: {fix.deleted}'


async def direct_credential_replacement(ctx, url):
    # Same-origin second browser tab replaces a valid synthetic token directly,
    # without an intermediate logout or any user impersonation outside fixture.
    fix = Fixture([trap(1)])
    await fix.install(ctx)
    a = await open_page(ctx, url, fix)
    b = await open_page(ctx, url, fix, login=False)
    await row_button(a, 'Clear all traps').click()
    confirm = row_button(a, 'Clear Traps')
    await expect(confirm).to_be_visible()
    await b.evaluate("""() => {
        localStorage.setItem('trishul_token', 'fixture-second');
        localStorage.setItem('trishul_user', 'second');
    }""")
    if await confirm.is_visible():
        await confirm.click()
    await expect(confirm).to_have_count(0)
    assert not fix.deleted, f'Unexpected DELETE after direct credential replacement: {fix.deleted}'


async def export_media(ctx, url):
    fix = Fixture([trap(1)])
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    fix.export_html = True
    downloads = []
    p.on('download', lambda download: downloads.append(download))
    json_button = p.get_by_title('Download all received traps as JSON')
    await json_button.click()
    await expect(json_button).to_be_enabled()
    assert fix.export_calls == 1
    assert not downloads, 'HTML response initiated a bogus JSON download'
    await expect(p.get_by_text('Exported the received-trap snapshot to JSON.', exact=True)).to_have_count(0)
    fix.export_html = False
    async with p.expect_download() as info:
        await json_button.click()
    download = await info.value
    with open(await download.path(), encoding='utf-8') as f:
        assert json.load(f)[0]['id'] == 1


async def timestamp_order(ctx, url):
    # Tied millisecond, different microseconds; explicit UTC and naive UTC
    # (SQLite's legacy timestamp serialization) should mean the same instant.
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    fix = Fixture([trap(1, 'newest-micro', stamp + '.000003Z'),
                   trap(2, 'older-micro', stamp + '.000002Z'),
                   trap(3, 'oldest-micro', stamp + '.000001Z')])
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    await expect(labels(p)).to_have_text(['newest-micro', 'older-micro', 'oldest-micro'])
    await row_button(p, 'Time').click()
    await expect(labels(p)).to_have_text(['oldest-micro', 'older-micro', 'newest-micro'])
    fix.rows = [trap(4, 'naive-utc', stamp + '.000004')]
    await row_button(p, 'Refresh received traps').click()
    await expect(labels(p)).to_have_text(['naive-utc'])
    await expect(p.locator('tbody tr td:first-child')).to_have_text(re.compile(r'^(just now|\d+s ago)$'))


async def mobile(ctx, url):
    fix = Fixture()
    await fix.install(ctx)
    p = await open_page(ctx, url, fix)
    for width in (320, 375):
        await p.set_viewport_size({'width': width, 'height': 812})
        title = p.locator('header h1')
        await expect(title).to_have_text('Traps')
        for target in ('Open navigation menu', 'Open command palette'):
            box = await p.get_by_role('button', name=target).bounding_box()
            assert box and box['width'] >= 43.9 and box['height'] >= 43.9, (width, target, box)
        measurements = await title.evaluate('(e) => ({width:e.clientWidth, extent:e.scrollWidth})')
        assert measurements['width'] >= measurements['extent'] - 1, (width, measurements)


CASES = [
    ('page-race', page_race), ('page-clamp', page_clamp),
    ('paused-window-refresh-reconnect', pause_window),
    ('clear-live', lambda ctx, url: clear_ordering(ctx, url, False)),
    ('clear-paused', lambda ctx, url: clear_ordering(ctx, url, True)),
    ('clear-rest-boundary-live', lambda ctx, url: clear_rest_boundary(ctx, url, False)),
    ('clear-rest-boundary-paused', lambda ctx, url: clear_rest_boundary(ctx, url, True)),
    ('single-delete-reused-id', single_delete_reused), ('cross-tab-session-replacement', credential_switch),
    ('direct-cross-tab-credential-replacement', direct_credential_replacement),
    ('export-media', export_media), ('microseconds-utc', timestamp_order),
    ('mobile-header', mobile),
]


async def main(args):
    parsed = urlsplit(args.url)
    assert parsed.hostname in ('127.0.0.1', 'localhost', '::1'), 'Synthetic tests only accept loopback'
    failed = 0
    expect.set_options(timeout=12000)
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
        for name, test in CASES:
            if args.case and name not in args.case:
                continue
            ctx = await browser.new_context(viewport={'width': 1440, 'height': 900}, timezone_id='Asia/Kolkata')
            ctx.set_default_timeout(12000)
            try:
                await test(ctx, args.url.rstrip('/'))
                print(f'PASS {name}', flush=True)
            except Exception as exc:
                print(f'FAIL {name}: {type(exc).__name__}: {exc}', flush=True)
                failed += 1
            finally:
                await ctx.close()
        await browser.close()
    return failed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    parser.add_argument('--chromium')
    parser.add_argument('--case', action='append', choices=[name for name, _ in CASES])
    raise SystemExit(bool(asyncio.run(main(parser.parse_args()))))
