# BoilerPlanner

BoilerPlanner builds a draft Purdue degree plan from your programs, prior credit
and term preferences. Fill selective slots, choose a concentration and move
courses between terms while the board checks progress and prerequisite timing.

## Compare terms before moving a course

Select **Compare terms** on any course card. Pick a term to see its projected
credit load, the prerequisite expression, which requirements match and what
would change for other courses. Only **Move to …** changes the board.

![CS 25100 fits in spring, exceeds the summer cap and would block CS 25200 in fall](docs/move-preview.png)

Try the [five-term example](docs/compare-terms.md) after the [local setup](#quick-start-web-app).
The sample opens separately from saved plans and resets on reload.

**Strict** checks a drop against the same rules as the preview. With Strict off,
you can still drag to explore a conflict. **Auto-arrange** is a separate
whole-board heuristic. Check its results in the Issues panel.

## Catalog

The program index contains 963 entries, including 438 with requirement trees.
Course prerequisites come separately from Purdue's public
[Banner Course Search](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/term/termSelection?mode=courseSearch).
The [Spring 2027 snapshot](banner_rules.json) covers 143 courses. See the
[verification notes](docs/catalog.md) for the checked codes, changes and limits.

In **Compare terms**, **View prerequisites** opens Purdue's record.
**Refresh from Purdue** checks the latest course catalog, then reruns the board
audit and the term comparison. To add an uncached course, enter its code and
choose **Look up at Purdue**. Check the title and credits before selecting it.

A Python standard-library server hosts the JSON API and built React app.
A fresh source checkout needs a frontend build before the first launch.

> ⚠️ The bundled requirement data is an encoded **starter**. Always verify against
> [myPurduePlan](https://www.purdue.edu/registrar/) and your academic advisor
> before registering. This repository ships **no personal academic records**.

---

## Why it's different

- **Any major, any plan.** Each program is a declarative JSON file describing a
  tree of requirements (`all_of`, `one_of`, `choose N`, credit buckets, and
  selectable concentration tracks). Adding a new major is one JSON file — **no
  code changes**. A generic engine evaluates them all.
- **Selectives that stay honest.** A "choose 3" requirement gives you three slots,
  each restricted to the official approved list — you can't accidentally fill a
  concentration spot with an unrelated course. Concentrations are pick-a-track cards
  that expand into the right constrained slots.
- **Move previews.** Compare existing destinations without changing the
  schedule. A course can fit its own prerequisites and still block another.
- **Prerequisite timing.** The board checks grouped course alternatives, explicit
  same-term permissions and placement tests. It flags cases where the grouping
  changes the result. Minimum grades appear in the expandable catalog rule.
- **Offline use.** A failed lookup leaves the previous verified rule intact.
  The comparison shows its term, check date and any timing assumptions.
- **Synthetic demo.** Open `?demo=moves` to practice a timing repair with
  sample courses in either theme.

| Light theme | Requirement detail |
| --- | --- |
| ![light](docs/screenshot-light.png) | ![requirements](docs/screenshot-requirements.png) |

---

## Quick start (web app)

```bash
# From the root of this checkout, with Node 20+ and Python 3.10+
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
npm --prefix webapp/frontend ci
npm --prefix webapp/frontend run build
python3 webapp/server.py
```

Open [the sample board](http://127.0.0.1:8000/?demo=moves) or
[start a plan](http://127.0.0.1:8000/). The server chooses the frontend at
startup. If you saw the legacy UI, build the bundle and restart the server.
For an offline board, the Python standard library is enough. Live lookups use
`requests` and `beautifulsoup4` from `requirements.txt`.

The browser saves the plan in `localStorage`. Generation, audits and previews
send plan inputs to the app server for calculation. Run locally to keep those
calculations on your machine. Catalog requests send the term and public course
identifiers to Purdue. The planner never sends grades or a plan to Course Search.

### Deploy it live (one click)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/PMN123/BoilerPlanner)

The repo ships a [`Dockerfile`](Dockerfile) + [`render.yaml`](render.yaml) that build
the React bundle and run the Python server, so a fresh host serves the full app. On
[Render](https://render.com)'s free tier: click the button (or **New ＋ → Web Service →**
connect this repo — the Dockerfile is auto-detected), accept the defaults, and Render
gives you a public `https://…onrender.com` URL. `$PORT` is injected automatically; no
config needed. (Free instances sleep after ~15 min idle, so the first visit waits a few
seconds while it wakes.) The same image runs on Railway, Fly.io, or any Docker host.

### Developing the frontend

The UI lives in [`webapp/frontend/`](webapp/frontend/) (React + TS + Vite). Rebuild
the served bundle after changing it:

```bash
cd webapp/frontend
npm install
npm run build          # -> ../static/dist (what python server.py serves)
# or: npm run dev      # hot-reload at :5173, proxies /api to python server on :8000
```

### Scraping programs (any major/minor)

[`scrape_programs.py`](scrape_programs.py) builds `programs_index.json` (the
searchable list) and best-effort requirement files in `webapp/programs/generated/`.
`catalog.purdue.edu` is behind AWS WAF, so a tiny headless-Chrome helper
([`scrape/waf_fetch.mjs`](scrape/waf_fetch.mjs), Playwright) mints the challenge
token once; the Python scraper reuses it.

```bash
cd scrape && npm install && cd ..        # one-time: Playwright (uses system Chrome)
python scrape_programs.py                                  # index only (~960 programs)
python scrape_programs.py --requirements --types major,minor   # + requirement trees
```

Useful URLs:

- `http://127.0.0.1:8000/?demo=moves` opens the temporary CS example.

---

## Adding / fixing a program (any major)

Programs load from three layers, merged by slug (later wins):

1. `programs_index.json` — the scraped searchable list (lightweight).
2. [`webapp/programs/generated/`](webapp/programs/generated/) — best-effort scraped
   requirement trees, flagged `"verified": false` (shown as **draft** in the UI).
3. [`webapp/programs/verified/`](webapp/programs/verified/) — hand-checked files that
   **override** the generated draft for the same slug.

To correct a program, copy its `generated/<slug>.json` to `verified/<slug>.json`, fix
it, and restart the server. Shared building blocks (calculus, university core) live in
[`webapp/programs/_shared.json`](webapp/programs/_shared.json), pulled in with
`{ "$include": "name" }`.

```jsonc
{
  "id": "computer-science-bs",
  "name": "Computer Science",
  "degree": "BS",
  "type": "major",
  "college": "College of Science",
  "total_credits": 120,
  "requirements": [
    { "id": "core", "name": "CS Core", "kind": "all_of",
      "courses": ["CS 18000", "CS 18200", "CS 24000", "CS 25000", "CS 25100", "CS 25200"] },

    { "id": "track", "name": "Concentration", "kind": "track_select", "choose": 1,
      "tracks": [ /* each track is an all_of of required + choose nodes */ ] },

    { "id": "selectives", "name": "CS Selectives", "kind": "choose", "choose": 3,
      "constraints": { "max_by_subject": { "MA": 1 } },
      "options": ["CS 31400", "CS 44800", "CS 48300", "MA 35301"] },

    { "$include": "university_core_science" }
  ]
}
```

Requirement node kinds:

| `kind` | meaning |
| --- | --- |
| `all_of` | every listed course / child node is required |
| `one_of` | at least one course / child node satisfies it |
| `choose` | pick `choose` N (or `choose_credits` N) of `options`; supports `constraints.max_by_subject` |
| `credits` | accumulate `credits` from courses matching a `match` filter (or a `placeholder` bucket) |
| `track_select` | choose `choose` of `tracks` (each an `all_of`-style node) |

Starter programs included: Computer Science (BS + minor), Mathematics, Statistics
(Math Emphasis), Data Science, Artificial Intelligence, Computer Engineering, and
the Finance minor — spanning the Colleges of Science, Engineering, and the Daniels
School of Business.

---

## How it fits together

```
webapp/
├── server.py          stdlib HTTP server — JSON API + static SPA, no dependencies
├── engine.py          generic, major-agnostic requirement evaluator
├── move_preview.py    simulated destinations and per-course changes
├── catalog.py         catalog search / credits / prereq audit + on-demand scrape
├── programs_store.py  loads programs/*.json and resolves $include fragments
├── programs/          one JSON per major/minor  ← add majors here
├── frontend/          React board, comparison dialog and workspace store
└── static/            built bundle under dist/ and legacy fallback UI

audit_plan.py          structured prerequisite & restriction parser (reused by the web app)
scrape_courses.py      live lookup and comparison CLI
purdue_banner.py       public Course Search client and response parser
catalog_data.py        shared offline loading and atomic cache writes
course_catalog.json    original Fall 2026 archive
banner_rules.json      Spring 2027 prerequisite facts
cache/banner.json      local lookup results, ignored by Git
```

### JSON API

| Method & path | Purpose |
| --- | --- |
| `GET /api/meta` | catalog size, term, program count |
| `GET /api/programs` | list available programs |
| `GET /api/programs/{id}` | full requirement tree |
| `GET /api/courses/search?q=` | search the catalog |
| `GET /api/courses/{code}` | course detail (scrapes if missing) |
| `POST /api/courses/ensure` | `{"code":"CS 25100","refresh":true,"term":"latest"}` refreshes one course |
| `POST /api/courses/ensure-batch` | Fetch missing course codes while preserving cached entries |
| `POST /api/audit` | audit a posted plan against selected programs |
| `POST /api/plan/preview-move` | [compare a course across one or all existing terms](docs/compare-terms.md#api) |

---

## Command-line tools (optional)

The original scripts still work for a file-based workflow:

```bash
pip install -r requirements.txt

# 1. verify a live rule against the bundled facts without writing any files
python scrape_courses.py --check --course "CS 25100"

# 2. audit an example plan (ships with no personal data)
python audit_plan.py --plan examples/plan.example.yaml \
                     --completed examples/completed.example.json

# 3. export a workbook
python export_simple_plan_spreadsheet.py --plan examples/plan.example.yaml \
                     --output plan.xlsx
```

`requirements/*.json` hold the encoded rules used by the legacy `audit_plan.py`
auditor; the web app uses the newer generic schema in `webapp/programs/`.

---

## Notes & limits

- Requirement data is hand-encoded and may lag the live catalog — **verify with advising**.
- Some Banner tables omit concurrent timing. Review the source notes and
  confirm any same-term plan with Purdue.
- College-of-Science / university-core categories are modeled as credit
  placeholders until a real degree audit fills them in.
- A timing match does not establish grades, course access, section availability or enrollment eligibility.

## License

[MIT](LICENSE) — built as a student project, shared for the Purdue community.
