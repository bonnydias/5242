"""Shared helpers for source adapters: HTTP with a real-browser fingerprint, debug dumps, JSON extraction."""
from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator, Optional

from ..building import BuildingMatcher
from ..config import env

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")

BLOCK_MARKERS = [
    "captcha", "are you a robot", "verify you are human", "access denied", "px-captcha", "incapsula",
    "request unsuccessful", "cf-challenge", "challenge-platform", "just a moment...", "bot detection",
    "unusual traffic", "pardon our interruption",
]


class Blocked(Exception):
    """The site refused the request (captcha, 403, bot wall)."""


@dataclass
class Context:
    cfg: dict
    matcher: BuildingMatcher
    stays: list[tuple[date, int]]     # (check-in, nights) pairs to price on this run
    debug_dir: Path
    verbose: bool = False

    @property
    def dates(self) -> list[date]:
        return sorted({d for d, _ in self.stays})

    @property
    def search(self) -> dict:
        return self.cfg["search"]

    @property
    def proxy(self) -> str:
        return env(self.search.get("proxy_env"))

    def log(self, msg: str) -> None:
        if self.verbose:
            print(f"    {msg}", flush=True)

    def pause(self) -> None:
        lo, hi = self.search.get("polite_delay_seconds", [4, 9])
        time.sleep(random.uniform(float(lo), float(hi)))

    def save_debug(self, source: str, label: str, content: str | bytes, ext: str = "html") -> str:
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        safe = re.sub(r"[^a-zA-Z0-9_-]+", "-", label)[:60]
        path = self.debug_dir / f"{source}-{stamp}-{safe}.{ext}"
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(path, mode, **({} if mode == "wb" else {"encoding": "utf-8"})) as fh:
            fh.write(content)
        # keep the folder small: last 40 files per source
        files = sorted(self.debug_dir.glob(f"{source}-*"))
        for old in files[:-40]:
            old.unlink(missing_ok=True)
        return str(path)


def http_get(url: str, ctx: Context, referer: str = "", accept_json: bool = False) -> tuple[int, str]:
    """GET with a Chrome TLS fingerprint when curl_cffi is installed (far fewer bot blocks), else urllib."""
    headers = {
        "User-Agent": UA,
        "Accept": "application/json,text/plain,*/*" if accept_json else
                  "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.9",
    }
    if referer:
        headers["Referer"] = referer
    proxies = {"http": ctx.proxy, "https": ctx.proxy} if ctx.proxy else None
    try:
        from curl_cffi import requests as creq  # type: ignore
        r = creq.get(url, headers=headers, impersonate="chrome", timeout=40, proxies=proxies)
        return r.status_code, r.text
    except ImportError:
        import urllib.request
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:  # type: ignore[attr-defined]
            return e.code, e.read().decode("utf-8", "replace")


def looks_blocked(status: int, text: str) -> bool:
    if status in (403, 405, 429, 503):
        return True
    head = (text or "")[:6000].lower()
    return any(m in head for m in BLOCK_MARKERS) and len(text or "") < 120_000


# ------------------------------------------------------------------ JSON in HTML
_NEXT = re.compile(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_LDJSON = re.compile(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
_ASSIGN = re.compile(r'window\.(?:state|__INITIAL_STATE__|__PRELOADED_STATE__|__APOLLO_STATE__)\s*=\s*', re.S)


def _balanced_json(text: str, start: int) -> Optional[str]:
    """Return the JSON object/array that starts at text[start] (handles strings and nesting)."""
    while start < len(text) and text[start] in " \t\r\n(":
        start += 1
    if start >= len(text) or text[start] not in "{[":
        return None
    open_c = text[start]
    close_c = "}" if open_c == "{" else "]"
    depth, i, in_str, esc = 0, start, False, False
    while i < len(text):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c in "{[":
                depth += 1
            elif c in "}]":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
        i += 1
    return None


def extract_json_blobs(html: str) -> list[Any]:
    """Every JSON document embedded in a page: __NEXT_DATA__, window.state = {...}, JSON-LD."""
    blobs: list[Any] = []
    for m in _NEXT.finditer(html):
        try:
            blobs.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            pass
    for m in _ASSIGN.finditer(html):
        raw = _balanced_json(html, m.end())
        if raw:
            try:
                blobs.append(json.loads(raw))
            except json.JSONDecodeError:
                pass
    for m in _LDJSON.finditer(html):
        try:
            blobs.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            pass
    return blobs


def walk(obj: Any) -> Iterator[dict]:
    """Yield every dict nested anywhere inside obj."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)


_NUM = re.compile(r"(\d[\d,\s]*(?:\.\d+)?)")


def parse_money(text: Any) -> Optional[float]:
    """'AED 1,234' / '1 234 AED' / 'د.إ 350' / 350 -> float. Returns None if no number."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = _NUM.search(str(text).replace("\u202f", " ").replace("\xa0", " "))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "").replace(" ", ""))
    except ValueError:
        return None


def first(d: dict, *paths: str, default: Any = None) -> Any:
    """first(d, 'a.b.c', 'x.y') -> value at the first path that exists and is not empty."""
    for p in paths:
        cur: Any = d
        ok = True
        for part in p.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
                cur = cur[int(part)]
            else:
                ok = False
                break
        if ok and cur not in (None, "", [], {}):
            return cur
    return default
