"""Decide which offers deserve an alert, de-duplicate, and deliver through the configured channels."""
from __future__ import annotations

import json
import platform
import shutil
import smtplib
import subprocess
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Optional

from .config import env
from .db import DB
from .models import LIKELY, MONTHLY, NIGHTLY, YEARLY, Offer

SOURCE_NAMES = {
    "airbnb": "Airbnb", "booking": "Booking.com", "agoda": "Agoda", "bayut": "Bayut",
    "propertyfinder": "Property Finder", "dubizzle": "Dubizzle",
}


@dataclass
class Alert:
    key: str
    kind: str          # deal | drop | new_listing | source_down
    title: str
    body: str
    url: str = ""
    price: float = 0.0
    priority: str = "high"   # urgent | high | default


def effective_night_price(offer: Offer, alerts_cfg: dict) -> Optional[float]:
    """The per-night number compared with your threshold."""
    if offer.kind != NIGHTLY:
        return None
    if alerts_cfg.get("compare", "total") == "base" and offer.base_per_night_aed:
        price = float(offer.base_per_night_aed)
    else:
        price = float(offer.per_night_aed or 0)
    if alerts_cfg.get("add_tourism_dirham"):
        beds = offer.bedrooms if offer.bedrooms else 1
        price += float(alerts_cfg.get("tourism_dirham_per_bedroom_aed", 10)) * max(beds, 1)
    return round(price, 2)


def _fmt_aed(x: float) -> str:
    return f"AED {x:,.0f}"


def _unit_label(o: Offer) -> str:
    parts = []
    if o.tower:
        parts.append(f"Tower {o.tower}")
    if o.bedrooms is not None:
        parts.append("Studio" if o.bedrooms == 0 else f"{o.bedrooms:g}BR")
    return " · ".join(parts) if parts else "unit"


def _note(o: Offer) -> str:
    note = (o.extra or {}).get("note")
    return f" ({note})" if note else ""


def _was(o: Offer) -> str:
    orig = (o.extra or {}).get("original_price")
    return f" (was {_fmt_aed(orig / (o.nights or 1))})" if orig else ""


def _date_label(d: Optional[str]) -> str:
    if not d:
        return ""
    return datetime.fromisoformat(d).strftime("%a %d %b")


def _stay_label(o: Offer) -> str:
    """'for Sun 20 Dec' or 'on a 3-night stay, Mon 05 Jan - Thu 08 Jan (AED 1,140 total)'."""
    nights = o.nights or 1
    if not o.checkin:
        return "as a listed daily rate"
    if nights == 1:
        return f"for {_date_label(o.checkin)}"
    end = _date_label(o.checkout) if o.checkout else f"{nights} nights later"
    return f"on a {nights}-night stay, {_date_label(o.checkin)} - {end} ({_fmt_aed(o.price_total_aed)} total)"


def build_alerts(db: DB, offers: list[Offer], cfg: dict) -> list[Alert]:
    a_cfg = cfg["alerts"]
    threshold = float(a_cfg["nightly_threshold_aed"])
    drop_pct = float(a_cfg.get("price_drop_pct") or 0)
    alerts: list[Alert] = []
    for o in offers:
        src = SOURCE_NAMES.get(o.source, o.source)
        unverified = " (building unverified)" if o.match == LIKELY else ""
        if o.match == LIKELY and not a_cfg.get("alert_on_likely", True):
            continue
        if o.kind == NIGHTLY:
            price = effective_night_price(o, a_cfg)
            if price is None or price <= 0:
                continue
            nights = o.nights or 1
            stay_tag = f" ({nights}-night stay)" if nights > 1 else ""
            if price < threshold:
                key = f"deal|{o.source}|{o.listing_id}|{o.checkin}|{nights}"
                alerts.append(Alert(
                    key=key, kind="deal", price=price, url=o.url, priority="urgent",
                    title=f"5242 deal: {_fmt_aed(price)}/night on {src}{stay_tag}",
                    body=(f"{_unit_label(o)}{unverified} - {_fmt_aed(price)} per night"
                          f"{' all-in' if a_cfg.get('compare','total') == 'total' and o.fees_included else ''}{_was(o)} "
                          f"{_stay_label(o)}{_note(o)}. Below your {_fmt_aed(threshold)} target.\n{o.title}")))
                continue
            prev_best = db.previous_best(o)
            if drop_pct and prev_best and price <= prev_best * (1 - drop_pct / 100):
                key = f"drop|{o.source}|{o.listing_id}|{o.checkin}|{nights}"
                alerts.append(Alert(
                    key=key, kind="drop", price=price, url=o.url, priority="default",
                    title=f"5242 price drop on {src}: {_fmt_aed(price)}/night{stay_tag}",
                    body=(f"{_unit_label(o)}{unverified} {_stay_label(o)} fell from "
                          f"{_fmt_aed(prev_best)} to {_fmt_aed(price)} per night.\n{o.title}")))
        else:
            period = "month" if o.kind == MONTHLY else "year"
            limit = a_cfg.get("monthly_threshold_aed") if o.kind == MONTHLY else a_cfg.get("yearly_threshold_aed")
            price = float(o.price_total_aed)
            when = f" for {o.nights} nights from {_date_label(o.checkin)}" if o.checkin else ""
            if o.match == LIKELY and not a_cfg.get("alert_on_likely", True):
                continue
            if limit and price < float(limit):
                label = "1-month stay" if o.kind == MONTHLY else "yearly rent"
                alerts.append(Alert(
                    key=f"lt-deal|{o.source}|{o.listing_id}|{o.kind}|{o.checkin or ''}", kind="deal", price=price,
                    url=o.url, priority="urgent", title=f"5242 {label} under target: {_fmt_aed(price)} on {src}",
                    body=(f"{_unit_label(o)}{unverified} on {src}: {_fmt_aed(price)}/{period}{when}. "
                          f"Below your {_fmt_aed(float(limit))} target.\n{o.title}")))
                continue
            prev_best = db.previous_best(o)
            if drop_pct and prev_best and price <= prev_best * (1 - drop_pct / 100):
                alerts.append(Alert(
                    key=f"lt-drop|{o.source}|{o.listing_id}|{o.kind}|{o.checkin or ''}", kind="drop", price=price,
                    url=o.url, title=f"5242 rent drop on {src}: {_fmt_aed(price)}/{period}",
                    body=(f"{_unit_label(o)}{unverified}{when} fell from {_fmt_aed(prev_best)} to "
                          f"{_fmt_aed(price)}/{period}.\n{o.title}")))
            elif a_cfg.get("new_long_term_listing") and db.is_new_listing(o) and db.get_state("seeded_" + o.source):
                alerts.append(Alert(
                    key=f"lt-new|{o.source}|{o.listing_id}|{o.kind}", kind="new_listing", price=price, url=o.url,
                    priority="default", title=f"New 5242 {period}ly listing on {src}: {_fmt_aed(price)}",
                    body=f"{_unit_label(o)}: {_fmt_aed(price)}/{period}.\n{o.title}"))
    return alerts


def dedupe(db: DB, alerts: list[Alert], realert_hours: float) -> list[Alert]:
    """Drop alerts already sent recently, unless the price is lower than the one we told you about."""
    fresh: list[Alert] = []
    seen_keys = set()
    now = datetime.now(timezone.utc)
    # Cheapest first so that if two sources report the same night, you hear about the best one.
    for a in sorted(alerts, key=lambda x: x.price):
        if a.key in seen_keys:
            continue
        seen_keys.add(a.key)
        rec = db.alert_record(a.key)
        if rec:
            age_h = (now - datetime.fromisoformat(rec["sent_at"])).total_seconds() / 3600
            if age_h < realert_hours and (rec["price_aed"] is None or a.price >= rec["price_aed"] - 0.5):
                continue
        fresh.append(a)
    return fresh


# ---------------------------------------------------------------- delivery
REMOTE_CHANNELS = ("ntfy", "telegram", "email")


class Notifier:
    def __init__(self, channels_cfg: dict):
        self.cfg = channels_cfg
        self.errors: list[str] = []

    def enabled(self, name: str) -> bool:
        c = self.cfg.get(name)
        return c if isinstance(c, bool) else bool((c or {}).get("enabled", False))

    def remote_enabled(self) -> list[str]:
        return [n for n in REMOTE_CHANNELS if self.enabled(n)]

    def reached_you(self, delivered: list[str]) -> bool:
        """True once the alert reached a phone/email channel (or, with none set up, the screen).

        An alert only printed to the log while ntfy was down must be retried on the next run,
        so it does not count as sent.
        """
        remote = self.remote_enabled()
        if remote:
            return any(d in remote for d in delivered)
        return bool(delivered)

    def send(self, alert: Alert) -> list[str]:
        delivered = []
        for name, fn in (("console", self._console), ("desktop", self._desktop), ("ntfy", self._ntfy),
                         ("telegram", self._telegram), ("email", self._email)):
            if not self.enabled(name):
                continue
            try:
                if fn(alert):
                    delivered.append(name)
            except Exception as exc:  # noqa: BLE001 - one broken channel must not stop the others
                self.errors.append(f"{name}: {exc}")
        return delivered

    def _console(self, a: Alert) -> bool:
        print(f"\n🔔 {a.title}\n   {a.body.replace(chr(10), chr(10) + '   ')}\n   {a.url}\n", flush=True)
        return True

    def _desktop(self, a: Alert) -> bool:
        system = platform.system()
        if system == "Darwin" and shutil.which("osascript"):
            script = f'display notification {json.dumps(a.body[:200])} with title {json.dumps(a.title)} sound name "Glass"'
            subprocess.run(["osascript", "-e", script], check=False, timeout=10)
            return True
        if system == "Linux" and shutil.which("notify-send"):
            subprocess.run(["notify-send", "-u", "critical", a.title, a.body[:200]], check=False, timeout=10)
            return True
        return False

    def _ntfy(self, a: Alert) -> bool:
        c = self.cfg["ntfy"]
        topic = env(c.get("topic_env"))
        if not topic:
            raise RuntimeError(f"set {c.get('topic_env')} in .env")
        url = c.get("server", "https://ntfy.sh").rstrip("/") + "/" + urllib.parse.quote(topic)
        prio = {"urgent": "5", "high": "4", "default": "3"}.get(a.priority, "3")
        headers = {"Title": a.title.encode("utf-8").decode("latin-1", "ignore"), "Priority": prio,
                   "Tags": "rotating_light,house" if a.kind == "deal" else "chart_with_downwards_trend"}
        if a.url:
            headers["Click"] = a.url
        req = urllib.request.Request(url, data=a.body.encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300

    def _telegram(self, a: Alert) -> bool:
        c = self.cfg["telegram"]
        token, chat = env(c.get("bot_token_env")), env(c.get("chat_id_env"))
        if not token or not chat:
            raise RuntimeError(f"set {c.get('bot_token_env')} and {c.get('chat_id_env')} in .env")
        text = f"🔔 {a.title}\n{a.body}" + (f"\n{a.url}" if a.url else "")
        data = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "false"}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status == 200

    def _email(self, a: Alert) -> bool:
        c = self.cfg["email"]
        user, pwd, to = env(c.get("username_env")), env(c.get("password_env")), env(c.get("to_env"))
        if not (user and pwd and to):
            raise RuntimeError("set SMTP_USERNAME, SMTP_PASSWORD and ALERT_EMAIL_TO in .env")
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = a.title, user, to
        msg.set_content(a.body + (f"\n\n{a.url}" if a.url else ""))
        with smtplib.SMTP(c.get("smtp_host", "smtp.gmail.com"), int(c.get("smtp_port", 587)), timeout=20) as s:
            s.starttls()
            s.login(user, pwd)
            s.send_message(msg)
        return True


def source_down_alert(source: str, failures: int, error: str, blocked: bool) -> Alert:
    name = SOURCE_NAMES.get(source, source)
    why = "is blocking the bot" if blocked else "returned something the parser did not understand"
    return Alert(
        key=f"down|{source}", kind="source_down", priority="high",
        title=f"5242 watcher: {name} checks failing",
        body=(f"{name} {why} for {failures} runs in a row, so deals there could be missed.\n"
              f"Last error: {error[:200]}\nFix: open the project in Claude Code and run /fix-source {source}"))
