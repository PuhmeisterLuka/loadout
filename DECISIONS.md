# Decisions

A few notes on choices that the code doesn't explain on its own, mostly the reasoning behind things that could have gone another way.

## Max HR comes from age, with an optional override

Max HR is `220 - age`, where age is a setting (default 23, which gives the 197 bpm I started with). If you know your real tested max you can set `max_hr_override` and that wins over the formula. Resting HR is a setting too (default 60). All three feed into TRIMP through `_hr_params()` in `hevy_sync.py`. I did it this way instead of one hardcoded max HR because the whole point of TRIMP is that it's personal, and a fixed number makes the running load wrong for anyone who isn't me.

## Combined load tops out at 200

Lifting and running are on completely different scales, so I normalise each to 0 to 100 against your own trailing 8-week max and add them. That means the combined number can reach 200. The dashboard chart's Y axis is fixed at 200 so the scale doesn't jump around as the data changes.

## Pace zones: easy at 110% of median, hard at 90%

A run's pace relative to the trailing 8-week median sets its zone. At or above 1.10x the median is easy, at or below 0.90x is hard, anything in between is moderate. Those ratios are constants in `config.py` so they're easy to tweak.

## Median pace is drawn from the 56 days before each run

When a run has no HR and gets scored by pace, the median it's compared against comes from runs strictly before it, inside a 56-day window. That's the same 8-week window the combined-load normalisation uses, so the two stay consistent.

## Elevation only adjusts pace-based load

Runs scored by pace (no HR) get an elevation multiplier of `min(1.4, 1 + gradient * 6)`, where gradient is `elevation_gain_m / distance_m`. HR-based TRIMP runs don't get it, because heart rate already reflects how hard the climbing was, and adding an elevation bump on top would count it twice. The 1.4 cap and the factor of 6 are constants in `config.py`.

## Each run's load is stored on the Run row

`Run.load` is written during recompute so the running table can show a run's contribution without recalculating it. It's nullable: runs that were imported before the column existed read as null until the next recompute, and the table just shows a dash for those.

## The leg/run conflict flag works on calendar days

The flag logic is pure and runs on daily aggregates rather than raw timestamps, so "a run within 24 hours of a heavy leg day" is implemented as "a run on the heavy leg day or the next calendar day." That's a bit more generous than a strict 24-hour clock (it can catch a run up to roughly 48 hours out if the leg day was early in the day), but keeping the flags working off daily buckets is simpler and good enough for what the flag is warning about.

## Leg-day flag uses real leg tonnage, not a proxy

`daily_load` stores `lift_tonnage_legs`, the leg-only tonnage for the day. The flag computes the 75th percentile over days that had any leg sets and compares the current day against it. Early on I was tempted to use total tonnage as a stand-in, but storing leg tonnage separately means the flag actually measures what it claims to.

## Days are bucketed in your local timezone

Timestamps are stored as naive UTC. At recompute time each one is treated as UTC and converted to the timezone in `user_settings.timezone` (default `Europe/Ljubljana`) with `zoneinfo`, and the local calendar date is the bucket. That's why a run finishing at 23:50 UTC lands on the right local day instead of getting bumped to the next. Changing the timezone in Settings kicks off a full `recompute_all`, since every bucket can move. If the timezone name is invalid it falls back to the default, and if the timezone database itself is missing (which happens on Windows and on slim base images without `tzdata`) it falls back to UTC, so the recompute always runs instead of crashing.

## Hevy sync always walks the full history

`HevyClient.fetch_all_workouts` pages through every workout on each sync. I had incremental sync by `updated_at` at one point and took it out: the Hevy v1 API doesn't guarantee newest-first ordering, so the early-return I was using would silently drop workouts whenever an older one showed up before a newer one in a page. For one user the full walk is cheap, and the `hevy_id` upsert makes running it again idempotent, so I'd rather have correct than clever here.

## Hevy page size of 10

The public Hevy v1 API documents 10 as both the default and the maximum page size, so that's what's in `config.py`.

## Auto-sync on dashboard load when the data is stale

If the last sync is older than `STALE_SYNC_HOURS` (6) and an API key is set, opening the dashboard triggers a sync. It's a stale-check on page load, not a background scheduler, which keeps the app a single process with no extra threads or dependencies like APScheduler. It's skipped entirely under testing so the suite never touches the network.

## CSV import reuses the Hevy path

`CsvWorkoutSource` implements the same `WorkoutSource` protocol as `HevyClient`, turning a flat CSV (one row per set) into the nested workout/exercise/set dicts that `sync_workouts` already knows how to upsert. Imported workouts get a `csv-` prefixed id so they can't collide with real Hevy ids. Doing it this way means CSV import goes through the exact same dedup and recompute path as a real sync, instead of being a second ingestion route I'd have to keep in step.

## FIT sport check looks in two places

Some FIT files don't include the top-level `sport` message, so the parser checks that first and then falls back to the `sport` field on the `session` message.

## Unknown exercises go to both a table and a file

When an exercise name doesn't map to a muscle group it's recorded in the `unknown_exercises` table and also appended to `data/unknown_exercises.log`. The file is handy because it survives a database reset, so I don't lose the running list of names I still need to map.

## Lifting and running pages live in dashboard.py

The `/lifting` and `/running` pages are blueprints (`bp_lifting`, `bp_running`) defined inside `dashboard.py` rather than getting their own route files. They're both read-only views that lean on the same query helpers as the dashboard, so splitting them into separate modules would have been more files for no real benefit. They're imported and registered in the app factory so all the blueprint wiring sits in one place.

## Two keys, both in data/

There are two separate keys: a Fernet key that encrypts the Hevy API key before it's stored, and a Flask secret key for signing sessions. Both are generated on first run and live in `data/`, which is gitignored, so neither ends up in the repo. Keeping them separate means rotating the session key doesn't touch the stored API key.

## CSRF with a hand-rolled token instead of Flask-WTF

Every POST form carries a hidden `_csrf_token`, a per-session random hex string kept in the Flask session. A `before_request` hook checks it with `hmac.compare_digest` and returns 400 on a mismatch. I deliberately didn't pull in Flask-WTF: about 40 lines in `app/security.py` cover the only threat that matters here (some other tab POSTing to 127.0.0.1:5000), and adding WTForms would have changed how every form is handled for no real gain at this scale. The check reads `CSRF_ENABLED` from config so the tests can switch it off.

## Basic Auth is off unless you set the env vars

When `LOADOUT_USERNAME` and `LOADOUT_PASSWORD` are both set, a `before_request` hook enforces HTTP Basic Auth with a constant-time comparison. When they're not set the app stays open, which keeps the zero-config localhost case simple. This is the switch to flip before binding to `0.0.0.0`, like in the Docker image, for use on a LAN.

## SQLite in WAL mode

`PRAGMA journal_mode=WAL` runs once in the app factory after `create_all`. It lets a read (like a CSV export download) happen while a write (a sync or upload recompute) is in flight, which started mattering once the dashboard could auto-sync on page load. WAL sticks to the database file, so running the pragma every startup is harmless.

## The dashboard chart normalises on the client

The server sends raw lift tonnage and run load. The chart JS normalises those to 0 to 100 against the max in the visible window. So the chart's normalisation isn't identical to the stored `combined_load`, which uses the trailing 8-week window from compute time. That's on purpose: the chart is just a visual, and the stored value is the one the flags actually use.

## Theme toggle is client-side and three-state

The nav button cycles Auto, Light, Dark. Auto (the default) clears the override and lets `prefers-color-scheme` decide; Light and Dark write `data-theme` on `<html>` and save it in `localStorage`. A small inline script in the head applies the saved choice before first paint so there's no flash of the wrong theme. The dark palette is written twice in CSS, once under `@media (prefers-color-scheme: dark)` for Auto and once under `:root[data-theme=dark]` for the explicit pick, both with the same values.