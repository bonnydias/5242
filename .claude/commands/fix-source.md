---
description: Diagnose and repair one site adapter (airbnb, booking, agoda, bayut, propertyfinder, dubizzle)
argument-hint: <source>
---
The `$ARGUMENTS` adapter is failing or returning nothing. Follow "When a site breaks" in CLAUDE.md:

1. Run `python -m towerwatch status`, then `python -m towerwatch check -v --only $ARGUMENTS --dry-run`.
2. Read the newest `data/debug/$ARGUMENTS-*` files. Decide: **blocked** (captcha, 403, bot wall) or
   **layout changed** (page loaded, data moved).
3. If blocked: do not try to defeat the bot check. Tell me, and suggest the options in CLAUDE.md.
4. If the layout changed: find where the listings and prices now live in the page (embedded JSON first,
   CSS selectors last), update `towerwatch/sources/`, save a trimmed real page as
   `tests/fixtures/$ARGUMENTS-<date>.html` with a matching `.expected.json` when it is a portal page,
   add a test, run `python -m pytest -q`, and re-run the dry-run check to show real prices parse.
5. Summarise what broke, what you changed, and the prices the fixed adapter now sees.
