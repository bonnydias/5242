---
description: Show the cheapest 5242 nights and current long-term rents from recent checks
allowed-tools: Bash(python -m towerwatch:*), Bash(python3 -m towerwatch:*), Read
---
Run `python -m towerwatch --config cloud.yaml deals` and `python -m towerwatch --config cloud.yaml deals --under 600`, then `python -m towerwatch --config cloud.yaml report`.
Summarise: nights under the target (if any), the 5 cheapest nights coming up, and the cheapest monthly and
yearly listings per bedroom count (query `data/watch.db` with sqlite3 if needed). Link every listing.
Mention the path of the dashboard file. Do not change any file.
