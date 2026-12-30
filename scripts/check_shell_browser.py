#!/usr/bin/env python3
"""Exercise the real workbench shell with synthetic browser API responses.

Instructions mirror check_traps_browser.py; no external traffic/devices.
"""
from __future__ import annotations

import argparse
import asyncio

from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect
from check_traps_browser import Fixture, sign_in


WORKSPACES = {
    'overview': 'Overview',
    'simulator': 'Simulator',
    'walker': 'Walk & Parse',
    'traps': 'Traps',
    'browser': 'MIB Browser',
    'mibs': 'MIB Manager',
    'settings': 'Settings',
}


async def check_shell(browser, url):
    for width in (320, 375, 768, 1440):
        ctx = await browser.new_context(viewport={'width': width, 'height': 800})
        fixture = Fixture()
        await fixture.install(ctx)
        page = await ctx.new_page()
        await page.goto(f'{url}/#overview')
        await sign_in(page, 'first')
        for workspace, title in WORKSPACES.items():
            await page.goto(f'{url}/#{workspace}')
            heading = page.locator('header h1')
            await expect(heading).to_have_text(title)
            assert await heading.evaluate('(el) => el.clientWidth >= el.scrollWidth && el.clientWidth > 0'), (width, title)
            assert await page.locator('header').evaluate('(el) => el.clientWidth >= el.scrollWidth'), width
            if width < 768:
                for label in ('Open navigation menu', 'Open command palette', 'Switch to dark mode', 'Account (first)'):
                    button = page.locator('header').get_by_role('button', name=label, exact=True)
                    bbox = await button.bounding_box()
                    assert bbox and bbox['width'] >= 44 and bbox['height'] >= 44, (width, label, bbox)
        await page.goto(f'{url}/#overview')
        account = page.get_by_role('button', name='Account (first)')
        await account.focus()
        await page.keyboard.press('ArrowDown')
        settings = page.get_by_role('menuitem', name='Settings & Auth')
        await expect(settings).to_be_focused()
        await page.keyboard.press('ArrowDown')
        await expect(page.get_by_role('menuitem', name='Sign out')).to_be_focused()
        await page.keyboard.press('Escape')
        await expect(account).to_be_focused()
        await expect(settings).not_to_be_visible()
        palette = page.get_by_role('button', name='Open command palette')
        await palette.click()
        search = page.get_by_role('combobox', name='Command palette search')
        await expect(search).to_be_focused()
        dialog = page.get_by_role('dialog', name='Command Palette')
        assert await dialog.evaluate('(el) => el.clientWidth >= el.scrollWidth'), width
        assert await dialog.get_by_role('option').first.evaluate('(el) => el.clientWidth >= el.scrollWidth'), width
        await page.keyboard.press('Escape')
        await expect(palette).to_be_focused()
        if width < 768:
            nav = page.get_by_role('button', name='Open navigation menu')
            await nav.click()
            await expect(page.get_by_role('dialog', name='Trishul Workbench')).to_be_visible()
            await page.keyboard.press('Escape')
            await expect(nav).to_be_focused()
        print(f'{width}px: all 7 titles visible, shell width/focus/palette checks passed')
        await ctx.close()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    parser.add_argument('--chromium', default='/usr/bin/chromium')
    args = parser.parse_args()
    if urlsplit(args.url).hostname not in ('localhost', '127.0.0.1', '::1'):
        parser.error('Synthetic checks require a loopback URL')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=args.chromium, args=['--no-sandbox'])
        try:
            await check_shell(browser, args.url.rstrip('/'))
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
