"""Headless Chromium for sites that only render prices with JavaScript (Booking.com, Agoda)."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

from .base import UA, Context


@contextmanager
def browser_page(ctx: Context):
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as exc:
        raise RuntimeError("playwright is not installed: pip install playwright && playwright install chromium") from exc

    # Plain headless Chromium: no tricks to hide that it is automated. If a site challenges it,
    # the adapter reports "blocked" and stops; it never tries to get past a bot check.
    launch_kwargs = {"headless": os.environ.get("TOWERWATCH_HEADFUL", "") != "1", "args": ["--no-sandbox"]}
    exe = os.environ.get("CHROMIUM_PATH", "")
    if exe and Path(exe).exists():
        launch_kwargs["executable_path"] = exe
    if ctx.proxy:
        launch_kwargs["proxy"] = {"server": ctx.proxy}
    with sync_playwright() as p:
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            user_agent=UA, locale="en-GB", timezone_id="Asia/Dubai",
            viewport={"width": 1366, "height": 900},
            extra_http_headers={"Accept-Language": "en-GB,en;q=0.9"},
        )
        page = context.new_page()
        try:
            yield page
        finally:
            context.close()
            browser.close()


def dismiss_cookie_banners(page) -> None:
    for sel in ("#onetrust-accept-btn-handler", "button:has-text('Accept')", "button:has-text('Got it')",
                "[aria-label='Dismiss sign-in info.']", "button[aria-label='Dismiss sign in information.']"):
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=800):
                loc.click(timeout=1500)
        except Exception:  # noqa: BLE001
            pass
