# Later

Stuff I left out of this build but would come back to.

- Per-run load is stored on the Run model, but I still recompute everything from scratch after each sync or upload. Once run history gets long that full rewrite is wasteful, so an incremental update path would be the fix.
- The TRIMP sex coefficient is hardcoded to the male value (1.92). The female value (1.67) should be a setting, I just didn't get to it.
- Exercise drill-down matches on the exact exercise name. Rename a lift in Hevy and it shows up as a separate exercise. Fuzzy matching and grouping renamed variants would clean that up.
- CSV import expects a fixed set of columns. A small column-mapping step would make it work with exports that don't line up.
- Basic Auth is a single username and password from env vars. Real multi-user accounts would need proper session login, which is more than this needs right now.
- Sync is a stale-check on page load. A Hevy webhook pushing changes would beat polling, if Hevy ever exposes one.
- The elevation modifier is a flat linear gradient multiplier on pace-based load. A proper grade-adjusted-pace model would be more honest about what climbing actually costs.
- Recompute runs inside the request. Fine for one person's history, but a big enough dataset would want it pushed to a background job.

## Already done

These were on this list earlier and are now in the app:

- CSRF protection on the POST forms (hand-rolled token in `app/security.py`)
- Pagination on the run list (`RUNS_PER_PAGE`)
- CSV workout import (`app/services/csv_import.py`)
- Timezone-aware day bucketing so late runs land on the right day
- Daily-load CSV export
- Bodyweight-adjusted tonnage on the Lifting page
- Light/dark toggle in the nav
- Exercise search and drill-down
- Personalised TRIMP with resting HR and age-based max HR
- SQLite WAL mode
- Dockerfile
- Optional Basic Auth for serving on a LAN
- Auto-sync when the last sync is stale
- Elevation modifier on pace-based load