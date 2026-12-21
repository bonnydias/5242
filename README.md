# 5242 Price Watch

A watcher for **5242 Tower 1 and Tower 2 (52|42 by Emaar), Dubai Marina**. Every Thursday morning a Claude Code
cloud scheduled task checks Airbnb, Booking.com and Property Finder and sends you a notification from
Claude. It tells you about any night under **AED 500** (all-in, including 2- and 3-night stays from hosts
with a minimum stay), any **1-month stay under AED 12,000**, and the cheapest night and month seen.

## How the weekly cloud run works

- A scheduled task starts a fresh cloud session every Thursday at 8:44 am Dubai time and follows [`DAILY_RUN.md`](DAILY_RUN.md).
- Settings for that run are in [`cloud.yaml`](cloud.yaml) (targets, dates searched, sites).
- The price history lives in `data/history/` as CSV files. The run rebuilds its database from them,
  checks prices, and commits the updated history back to `main`, so price drops and "already told you"
  work from one week to the next. `data/report.html` is the dashboard from the latest run.
- To change the time or stop it: Claude Code on the web → Scheduled tasks (or ask Claude in a session).

This repository is public: anyone can see the code and the public listing prices it collected. It holds
no keys, passwords or personal details.

## What it checks (tested 20 Dec 2026)

| Site | What | Status |
|---|---|---|
| **Airbnb** | 1-, 2- and 3-night stays per date, and 30-night (1-month) stays, all listings on the map around both towers | ✅ tested live |
| **Booking.com** | 1-, 2- and 3-night stays: listings nearest the towers (5242 units come up 30–90 m away), keeps those that name 5242 | ✅ tested live |
| **Agoda** | the properties Agoda's own search suggestions return for "5242 Tower" (10 found), priced for 4 stays a day; prices are before taxes + 5% VAT estimate | ✅ tested live |
| **Property Finder** | daily, weekly, monthly and yearly rentals in 5242 Tower 1 and Tower 2 (all pages) | ✅ tested live |
| **Bayut** | yearly / monthly / daily rentals | ✉️ the site blocks automated visitors, so the weekly run reads Bayut's saved-search alert emails in your Gmail |
| **Dubizzle** | short-term section (1-month stays) and long-term rentals | ✉️ same: the weekly run reads Dubizzle's saved-search alert emails in your Gmail |
| **Expedia, Hotels.com** | same operators' 5242 units | ⛔ block automated visitors ("Bot or Not?") |
| **Marriott Homes & Villas** | ~8 5242 units | ⛔ blocks automated visitors ("Access Denied") |
| **Deluxe Holiday Homes** (deluxehomes.com) | manages many 5242 units | not added: prices load through its booking engine; its units are listed on Booking.com and Agoda, which are covered |
| **Blueground** | furnished monthly stays | not added: its pages don't expose building names reliably; its units also appear on Property Finder / Dubizzle |

The watcher never tries to get past a bot check, a captcha or a login. When a site blocks it, it says so
once, so you know which site you're not covered on. For Bayut and Dubizzle, use their own **saved search
alerts** (free, official): search "5242 Towers, Dubai Marina" for rent (on Dubizzle: Property for rent →
Short-term → Monthly, max price 12,000), then tap "Save search" / "Get alerts".

### What the first check found

- **Short stays (Airbnb, 20 Dec–3 Jan):** the cheapest 5242 night was **AED 631** (1BR), with most
  1BRs between AED 690 and AED 1,300. This is peak season (Christmas, NYE), so no night was under AED 400.
- **Yearly rent (Property Finder, 180 listings):** 1BR AED 105k–175k · 2BR AED 155k–420k · 3BR AED 235k–360k.
- **Monthly (11 listings):** 1BR AED 15k–20k · 2BR AED 20k–43k.
- **Minimum stays are real here:** a 3-night search showed 94 listings around the towers vs 60 for one
  night, including three 52|42 listings that never appear in 1-night searches. The same 1BR was
  AED 541/night on a 3-night stay vs AED 631 for one night.
- **Airbnb 1-month stays (from 30 Dec):** 5242 units from AED 23,046. Peak season; nothing under AED 12,000 yet.

**How close is it to the targets?** On 20 Dec (peak season) the cheapest 5242 night was AED 541 per
night on a 3-night stay, about 8% above the AED 500 target, so a sub-500 night is plausible on quiet
weekdays after New Year and likely in the low season (roughly June–September). The cheapest 1-month stay
was AED 14,584 (Airbnb, 30 nights from 19 Jan) against the AED 12,000 target. The run always checks the
7 nights until the next Thursday, because that's where same-week price cuts appear.

## How "under AED 500" is decided

- **Minimum stays:** many hosts and property managers require 2 or 3 nights, and Airbnb / Booking.com
  hide such a listing from any shorter search. So every run also searches 2- and 3-night stays and
  divides the total by the nights. An alert then reads e.g. *"AED 380 per night all-in on a 3-night stay,
  Mon 05 Jan – Thu 08 Jan (AED 1,140 total)"*. Change the lengths under `search: stays:`.

- **All-in by default** (`compare: total`): the price the site shows for the night including its fees
  (Airbnb's price "for 1 night" already includes cleaning and service fees; on Booking.com the stay
  total is used, not its "Per night" figure, and a "+ taxes and charges" line is added). A AED 350 headline with a AED 150 cleaning fee is not a deal.
- Dubai's **Tourism Dirham** (about AED 10–15 per bedroom per night) is often collected separately at
  check-in. Set `add_tourism_dirham: true` to include an estimate.
- Listings are **confirmed** in 5242 when their text names it (`5242`, `52|42`, `52/42`, `52-42`…) or you
  pinned them. A listing with no building name but a map pin within 75 m of a tower is **likely**, and its
  alert says "building unverified". Neighbouring buildings named in the text, and 5+ bedroom units
  (5242 has none), are dropped.
- You hear about the same deal once per 24 h, unless its price drops further.

## 1-month stays under AED 12,000

`monthly_threshold_aed: 12000` alerts on any 5242 monthly listing on Property Finder (and Dubizzle /
Bayut when they let the watcher in) and on Airbnb 30-night stays (move-in in 3 days, 2 weeks and a
month, searched every 6 hours). In peak season expect AED 15,000+; sub-12,000 months are mostly a summer thing.
Dubizzle and Property Finder monthly prices often exclude the Tourism Dirham (about AED 300 a month) and
a refundable deposit.

## Optional: run it on your own computer instead (every 20 minutes)

Run it on your own computer, not a server: Airbnb and Booking.com block datacenter traffic far more often
than a home connection, and a UAE connection shows UAE prices. You need **Python 3.10+**
([python.org/downloads](https://www.python.org/downloads/); on Windows tick "Add python.exe to PATH").

**Mac**: unzip into your home folder (not Documents, Desktop or Downloads: macOS stops background
jobs from reading those), then in Terminal:

```bash
cd ~ && unzip ~/Downloads/tower5242-watch.zip && cd tower5242-watch
```

```bash
bash scripts/setup_mac.sh
```

**Windows**: unzip to e.g. `C:\Users\<you>\tower5242-watch`, open PowerShell in that folder, then:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
```

The script installs everything, creates a private alert topic and shows it to you, waits while you
install the free **ntfy** app on your phone and subscribe to that topic, sends a test alert, runs the first
check, and schedules a check every 20 minutes. Checks only run while the computer is on and awake.

Check it is running: `data/checks.log` gets one line per check. Stop it: `bash scripts/install_mac.sh --remove`
(Mac) or `Unregister-ScheduledTask -TaskName "5242 price watch" -Confirm:$false` (Windows).

Prefer Telegram or email to ntfy? Fill those lines in `.env` and enable the channel in `config.yaml`
(see `config.example.yaml`). Linux / Raspberry Pi: `bash scripts/setup_mac.sh` works there too (uses cron).

Useful afterwards:

```bash
.venv/bin/python -m towerwatch report --open   # the dashboard (Windows: .venv\Scripts\python)
```

## Using it with Claude Code

Open the folder in Claude Code; `CLAUDE.md` tells Claude how the project works. Slash commands:

- `/check` runs a check now and summarises deals, drops and broken sites.
- `/deals` lists the cheapest nights and current monthly/yearly rents.
- `/fix-source airbnb` (or `booking`, `agoda`, `propertyfinder`, …): when a site changes its page,
  Claude reads the saved debug page, repairs the parser, adds a test and re-checks. This is the main reason
  to keep it in Claude Code: scrapers break every few weeks, and this makes the fix a one-line request.
- `/verify-listing airbnb <id>` decides whether an "unverified" listing is really in 5242, then pins or ignores it.

You can also run it as a **Claude Code cloud scheduled task** (hourly minimum) once the project is in a
GitHub repository. The task runs `python -m towerwatch check --json`, notifies you on exit code 2, and
runs `/fix-source` when a site keeps failing. It's slower than a 20-minute local schedule and runs from
a datacenter, so treat it as a backup, not the main watcher.

## Other commands

```bash
python -m towerwatch deals --under 600        # nights under any price from recent checks
python -m towerwatch deals --month-under 15000  # and 1-month stays under any price
python -m towerwatch status                   # which sites are working
python -m towerwatch pin airbnb <listing id>  # always treat as 5242 (e.g. your friend's 1203 listing)
python -m towerwatch ignore airbnb <id>       # never alert on it
python -m towerwatch rematch                  # re-apply building rules to stored history
python -m towerwatch history airbnb <id>      # price history of one listing
python -m pytest -q                           # 40 tests, no network needed
```

## Good to know

- Airbnb, Booking.com and Agoda don't offer public price APIs, and their terms don't allow automated
  collection. This bot reads public search pages, slowly (a few searches every 20 minutes, no login), for
  your own use. Expect an occasional block; the watcher tells you when that happens. Agoda's Affiliate
  API is the fully sanctioned route for Agoda.
- Airbnb only lists units **available** for the dates searched, so in peak season you see fewer 5242 listings.
- "Immediately" means within one check interval (20 minutes by default). Checking much more often
  mostly gets you blocked.
