# Loadout

I lift and I run, and I got tired of having my training data split across two apps. Hevy knows about my lifting, my watch knows about my runs, but nothing put the two together. So I built Loadout: a small self-hosted dashboard that pulls my Hevy workouts and my uploaded run files into one combined training-load view, so I can actually see how hard a week was across both.

## Screenshots

**Dashboard**: combined load, active flags, and the 12-week lifting vs running chart.

![Dashboard](docs/screenshots/dashboard.png)

**Lifting**: weekly tonnage, sets per muscle group, and per-exercise drill-down.

![Lifting](docs/screenshots/lifting.png)

**Running**: upload a GPX/FIT file, see weekly distance and every logged run.

![Running](docs/screenshots/running.png)

**Settings**: Hevy key, training profile (used for the HR math), and timezone.

![Settings](docs/screenshots/settings.png)

## How it's put together

Flask app, SQLite for storage, server-rendered pages with a bit of Chart.js for the graphs. Nothing fancy on the frontend (Pico.css and Jinja2 templates), which kept me focused on the actual logic instead of fighting a JS framework.

```
Browser  (Pico.css · Chart.js · Jinja2)
   │  HTTP
Flask app
   ├ routes/     dashboard, sync, uploads, settings
   ├ services/   hevy_client, hevy_sync, muscle_mapping,
   │             load_compute, flags
   ├ parsers/    gpx_parser, fit_parser
   └ models.py · config.py
   │  SQLAlchemy
SQLite  (data/loadout.db)
   tables: user_settings, workouts, sets, runs,
           daily_load, unknown_exercises

Data comes in from the Hevy API (on sync) and from
GPX / FIT files (on upload).
```

## Why no Strava?

This is the question everyone asks, since Strava is the obvious place to get run data. I left it out on purpose.

Strava has tightened its API twice in two years. In 2024 they banned showing activity data in AI-assisted contexts and limited bulk access for third-party apps, and in June 2026 they moved to a paid API tier and killed the free developer access most hobby projects relied on. I didn't want a core feature of my project sitting on top of an API that keeps changing the rules.

Taking GPX/FIT uploads instead means it works with basically any watch or GPS device, there's no OAuth flow to maintain, and it'll keep working no matter what Strava or Garmin decide next. Yes, uploading a file is one extra step. I think not depending on someone else's platform is worth that step.

## How the load numbers work

### Lifting tonnage

Just volume. Weight times reps, summed over the day.

```
tonnage_day     = Σ (weight_kg × reps)  for all sets that day
leg_tonnage_day = same, but only sets where muscle_group = "legs"
```

Leg tonnage gets tracked separately because heavy legs the day before a run is a combo worth flagging.

### Running load

If the run has heart rate data, I use Banister TRIMP (male coefficient):

```
ΔHR_ratio = (avg_HR − resting_HR) / (max_HR − resting_HR)
TRIMP     = duration_min × ΔHR_ratio × 0.64 × e^(1.92 × ΔHR_ratio)
```

Resting HR defaults to 60 bpm and max HR to `220 − age` (197 at the default age of 23). You can set your age, resting HR, and an explicit max-HR override in Settings. If you set the override, it wins over the age formula.

No heart rate? Then I fall back to a pace-zone estimate:

```
pace        = duration_s / distance_m         (seconds per metre)
median_pace = median of the last 56 days

zone = easy     if pace ≥ 1.10 × median  → ×1.0
zone = moderate if within ±10% of median → ×1.5
zone = hard     if pace ≤ 0.90 × median  → ×2.0

elevation_mult = min(1.4, 1 + (elevation_gain_m / distance_m) × 6)
run_load       = duration_min × zone_multiplier × elevation_mult
```

If there aren't enough past runs to get a median, it just uses ×1.0. The elevation bump only applies to the pace-based path, because HR-based TRIMP already captures the cost of climbing and adding it there would double-count.

### Days and timezones

Workouts and runs get bucketed into a calendar day using the timezone in Settings (default `Europe/Ljubljana`). That way a run finishing at 11:50pm lands on the right day instead of getting pushed to the next UTC day. Change the timezone and all the daily loads get recomputed.

### Combined load

Lifting and running are on totally different scales, so I normalise each one against your own trailing 8-week max before adding them:

```
combined_load = normalize(lift_tonnage, max_lift_8w)
              + normalize(run_load,    max_run_8w)

normalize(v, m) = min(100, v / m × 100)
```

So combined load runs 0 to 200. It's recomputed from scratch after every sync or upload, so running it twice gives the same answer.

### Things I know aren't perfect

- TRIMP is one number per session, so it can't see intensity changes within a run.
- The TRIMP sex coefficient is hardcoded to the male value (1.92). The female value (1.67) isn't configurable yet.
- Resting HR defaults to 60 regardless of how fit you actually are.
- The pace-zone fallback is rougher than real HR-based TRIMP. A run from a heart rate monitor gives much better numbers.
- Because everything normalises to your own history, a quiet period followed by a big week will always show up as a spike. That's technically correct but can look scarier than it is.
- The load-spike flag is a plain 7-day vs 28-day ratio. Acute-to-chronic ratios are scientifically contested, so it's labelled informational only. I'm not claiming it's validated sports science.
- The elevation modifier is a simple linear gradient multiplier, not a proper grade-adjusted-pace model.

## Running it yourself

You'll need Python 3.12+ and pip.

```bash
git clone <repo>
cd loadout
pip install -r requirements.txt
python run.py
```

Then open http://127.0.0.1:5000.

On the first run it creates a few files in `data/`:

- `loadout.db` is the SQLite database
- `.fernet_key` encrypts your Hevy API key on disk
- `.secret_key` signs Flask sessions

Don't commit any of these. The whole `data/` folder is gitignored.

Once it's up, go to **Settings**, paste your Hevy API key (it's at hevyapp.com under Profile → Settings → API), and hit **Sync Hevy**. Then head to the **Running** page and upload some GPX or FIT files. The dashboard also re-syncs on its own if the last sync was more than 6 hours ago.

If you don't use Hevy, there's a CSV import on the dashboard (**Import workouts CSV**). One row per set, with columns `workout_id, title, start_time, end_time, exercise, weight_kg, reps` plus optional `rpe, set_type`. You can also export your computed daily loads from the **Export CSV** link.

### Docker

```bash
docker build -t loadout .
docker run -p 5000:5000 -v loadout-data:/app/data loadout
```

The image binds to `0.0.0.0` so other devices on your network can reach it. If you do that, set up auth first (see below).

### Putting it on your LAN

Out of the box it binds to `127.0.0.1` with no login, because it assumes one person on localhost. To open it up to your network, set Basic Auth and bind to all interfaces:

```bash
export LOADOUT_USERNAME=you
export LOADOUT_PASSWORD=a-long-random-secret
export LOADOUT_HOST=0.0.0.0
python run.py
```

When both the username and password are set, every request needs them. Leave them unset and the app stays open for the simple localhost case.

### Environment variables

| Variable | Default | What it does |
| --- | --- | --- |
| `FLASK_DEBUG` | `0` | Set to `1` for the Werkzeug debugger. Never do this on a bound interface. |
| `LOADOUT_HOST` | `127.0.0.1` | Interface to bind to. `0.0.0.0` for LAN. |
| `LOADOUT_PORT` | `5000` | Port to listen on. |
| `LOADOUT_USERNAME` | unset | Turns on Basic Auth when set together with the password. |
| `LOADOUT_PASSWORD` | unset | Password for Basic Auth. |

## Tests

```bash
pytest
```

What's covered:

- `test_load_compute.py` covers the pure functions in `load_compute.py`: tonnage, TRIMP, pace zones, normalisation, combined load. Includes edge cases like zero distance, HR at resting, and values above the max.
- `test_flags.py` covers all three flag rules, with synthetic data built to both trigger and not trigger each one.
- `test_parsers.py` covers GPX parsing against a small inline fixture, plus the FIT parser rejecting junk bytes. A full FIT round-trip needs a real `.fit` file, which isn't checked in (export one from your watch).
- `test_routes.py` has smoke tests for the five pages and three action endpoints: status codes and key bits of the response.
- `test_hevy_sync.py` covers timestamp parsing for offset timezones and garbage values, and that the skipped-count gets passed through.

Add `-v` for per-test output or `--tb=short` for shorter tracebacks.

## A note on the commit history

I built this locally before I was disciplined about committing, so it landed here in one commit rather than the ten or so it deserved. The reasoning that would normally live in commit messages is in [DECISIONS.md](./DECISIONS.md), and what I deliberately left out is in [LATER.md](./LATER.md). For a project built in the open from the first commit, see [napotnica](https://github.com/PuhmeisterLuka/napotnica).
