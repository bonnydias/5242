---
description: Decide whether an "unverified" listing is really in 5242, then pin or ignore it
argument-hint: <source> <listing_id>
---
For listing `$ARGUMENTS`:
1. Show its history: `python -m towerwatch history $ARGUMENTS`.
2. Look at its title, URL and any text saved in `data/watch.db` (`observations` table).
3. Tell me what points to 5242 (building name, Bluewaters/Ain Dubai view next to the Bluewaters bridge
   road, Emaar finishes, tower number) and what points elsewhere. If you cannot tell, say so and give me
   the link to check the listing's photos myself.
4. Only after I confirm, run `python -m towerwatch pin $ARGUMENTS` or `python -m towerwatch ignore $ARGUMENTS`.
