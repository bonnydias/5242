---
description: Check 5242 prices now and tell me about any deal
allowed-tools: Bash(python -m towerwatch:*), Bash(python3 -m towerwatch:*), Read
---
Run `python -m towerwatch --config cloud.yaml check --json` in the project root.

Then report back in this order, short:
1. Any **deal** (a night under the target): price, night, tower/bedrooms, site, link. Put these first.
2. Price drops and new monthly/yearly listings.
3. The cheapest night found even if it is above the target, and on which date.
4. Any site that is blocked or erroring, in one line each, with the suggestion to run `/fix-source <site>`.

If the exit code was 3 (every site failed), say so plainly: the watcher is blind right now.
Do not change any file.
