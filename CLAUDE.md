# tower5242-watch

A price watcher for **5242 Tower 1 and Tower 2 (52|42 by Emaar), Dubai Marina**. It checks short stays
(Airbnb, Booking.com, Agoda) and monthly/yearly rentals (Bayut, Property Finder, Dubizzle), keeps a
price history in SQLite, and alerts the owner the moment **one night costs less than AED 500** (all-in,
per night, including 2- and 3-night stays because many hosts have a minimum stay) or **a 1-month stay
costs less than AED 12,000** (Property Finder / Dubizzle monthly listings, Airbnb 30-night stays).
The longer-term goal is a 12-month lease in the building, so long-term listings and price drops matter too.

## Commands

```bash
python -m towerwatch check            # one check of every site; alerts; rebuilds data/report.html
python -m towerwatch check -v --only airbnb --dry-run   # debug one source without sending alerts
python -m towerwatch check --json     # machine-readable summary (use this in routines)
python -m towerwatch deals            # nights under the target from the last 72 h
python -m towerwatch status           # which sites are working / blocked
python -m towerwatch --config cloud.yaml check --json   # what the weekly (Thursday) cloud run does (DAILY_RUN.md)
python -m towerwatch pin airbnb <id>  # confirm a listing is in 5242 (ignore <source> <id> for the opposite)
python -m towerwatch calibrate --apply  # re-centre the map box on listings that name 5242
python -m pytest -q                   # tests (no network)
```

Exit codes of `check`: `0` no new deal, `2` at least one new deal alert, `3` every site failed.

## Layout

- `towerwatch/sources/` one adapter per site, each `fetch(ctx, db_state) -> SourceResult`.
  - `airbnb.py` uses the `pyairbnb` library (Airbnb's own StaysSearch endpoint, map box around the towers).
  - `booking.py`, `agoda.py` drive headless Chromium (Playwright) and read the rendered result cards.
    Agoda switches to the official Affiliate API when `AGODA_SITE_ID`/`AGODA_API_KEY` and `hotel_ids` are set.
  - `portals.py` Bayut / Property Finder / Dubizzle: reads the JSON the page embeds (`window.state`,
    `__NEXT_DATA__`) with a tree walker, not CSS classes.
- `building.py` decides whether a listing is in 5242 (text names it → `confirmed`; map pin within
  `likely_radius_m` and no neighbour named → `likely`, labelled "unverified" in alerts).
- `alerts.py` alert rules, de-duplication, delivery (console, desktop, ntfy, Telegram, email).
- `runner.py` one full check. `report.py` the dashboard. `db.py` SQLite schema.
- `config.example.yaml` holds every default; the owner's overrides live in `config.yaml`. Secrets live in `.env`.

## Rules for working in this repo

- Never log in to any site, never use the owner's accounts or cookies. Public search pages only.
- Keep request volume low: the date planner checks a few dates per run on purpose. Do not raise
  `rotating_dates_per_run`, `max_pages` or the schedule frequency to "catch more" without asking the owner;
  getting the owner's IP blocked by Airbnb or Booking would break the whole watcher.
- A site failing is expected now and then. A site failing **silently** is the real danger, so every
  adapter must return `ok=False` with an error (never swallow an exception and return an empty success).
- Never commit `.env` or `config.yaml`. The weekly cloud run (Thursdays; see `DAILY_RUN.md`, settings in `cloud.yaml`)
  commits only `data/history/` (CSV price history), `data/report.html` and `data/checks.log` to `main`.
  `data/watch.db` is never committed; it is rebuilt from `data/history/` on a fresh machine.
- This repository is public: never add keys, passwords, personal details or the owner's photos.
- Prices: `price_total_aed` is what the site quoted for the whole stay incl. the fees it showed.
  Keep that meaning when you change a parser; `base_per_night_aed` is the headline rate without fees.
  Stays of 28+ nights are `kind="monthly"` and compared with `monthly_threshold_aed`; shorter stays are
  compared per night (`price_total_aed / nights`). Every adapter loops over `ctx.stays` ((check-in, nights) pairs).

## When a site breaks (`/fix-source <name>`)

1. `python -m towerwatch status` and `python -m towerwatch check -v --only <name> --dry-run`.
2. Look at the newest files in `data/debug/<name>-*` (raw pages/errors saved on failure).
3. Blocked (captcha/403) is not a parser bug: report it, suggest a slower schedule, a residential
   connection or a proxy via `HTTPS_PROXY_FOR_SCRAPING`. Do not add captcha-solving or evasion tricks.
4. Layout changed: update the adapter, copy a trimmed real page to `tests/fixtures/`, add or extend a
   test in `tests/test_parsers.py`, run `python -m pytest -q`, then a real `--dry-run` check.
