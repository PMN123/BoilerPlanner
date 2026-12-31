# Developing BoilerPlanner

After [local setup](../README.md#quick-start-web-app), leave the Python
server on port 8000 and run `npm --prefix webapp/frontend run dev` in
another terminal. Vite serves the board on port 5173 and proxies `/api`
to Python. Rebuild the frontend before running the
[browser tests](compare-terms.md#reproduce-the-checks) against Python.
The [Dockerfile](../Dockerfile) builds the board in a separate Node stage.

## Following a plan through the app

1. The [React store](../webapp/frontend/src/store.ts) keeps the selected
   programs, prior credits and semesters in the browser. It assigns new
   IDs to restored cards on each load.
2. The [scheduler](../webapp/scheduler.py) builds a draft plan with course
   choices and open slots. Auto-arrange is a heuristic. Check the Issues
   panel after using it.
3. The [audit](../webapp/server.py) evaluates degree requirements and
   checks course timing separately. A program ID missing from the index
   appears in `unknown_programs` and prevents a positive result. A listed
   program without requirements stays visible in `programs` with an empty
   requirement list.
4. The [move preview](../webapp/move_preview.py) compares a single change
   against the original schedule. See the [request format](compare-terms.md#api)
   and the [synthetic plan](../webapp/frontend/src/moveDemo.ts).

## Program rules

[ProgramStore](../webapp/programs_store.py) loads the
[search index](../programs_index.json) first. It overlays
[generated requirements](../webapp/programs/generated/) and then
[reviewed files](../webapp/programs/verified/) by program ID. A program's
directory determines its review status.

To correct a draft, check the rules against the appropriate catalog year,
put the reviewed JSON in `webapp/programs/verified/` under the same ID and
restart the server. The [Computer Science file](../webapp/programs/verified/computer-science-bs.json)
shows a full example. Use `{"$include": "name"}` to reuse a block from
[`_shared.json`](../webapp/programs/_shared.json).

| Rule in the [evaluator](../webapp/engine.py) | What it checks |
| --- | --- |
| `all_of` | Every listed course or child node |
| `one_of` | At least one alternative |
| `choose` | A course or credit count from `options`, subject to any `constraints.max_by_subject` |
| `credits` | A credit threshold for courses matching a filter |
| `track_select` | A required number of tracks, each with its own rules |

## JSON API

| Method and path | Purpose |
| --- | --- |
| `GET /api/meta` | Catalog size, term and program count |
| `GET /api/programs` | Search programs with `q`, `type` and `limit` |
| `GET /api/programs/{id}` | Get a program's requirement tree |
| `GET /api/courses/search?q=` | Search local course records |
| `GET /api/courses/{code}` | Get course details, looking up missing codes |
| `POST /api/courses/ensure` | Refresh one code with `{"code":"CS 25100","refresh":true,"term":"latest"}` |
| `POST /api/courses/ensure-batch` | Look up missing codes and keep cached entries |
| `POST /api/plan/scaffold` | Build a draft board |
| `POST /api/audit` | Evaluate the submitted plan |
| `POST /api/plan/preview-move` | Compare a card across one or all existing terms |

## File-based tools

Run these from the repository root in the same Python environment. The
example plan is intentionally incomplete. The older command-line auditor
uses the [legacy requirements](../requirements/) for degree coverage and
shares its prerequisite parser with the web app.

```sh
python3 audit_plan.py --plan examples/plan.example.yaml \
  --completed examples/completed.example.json
python3 export_simple_plan_spreadsheet.py --plan examples/plan.example.yaml \
  --output sample_plan.xlsx
```

To compare a bundled rule with a live Purdue record, see the
[catalog verification commands](catalog.md#reproduce-the-comparison).
