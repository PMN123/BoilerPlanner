# Compare terms

A course can meet its own prerequisites and still put another course out of
order. **Compare terms** tests a single move against the current plan. Every
destination starts from the same board, so looking at one term never affects
the next result.

## Try the sample

Follow the [build instructions](../README.md#quick-start-web-app) and open
[the five-term demo](http://127.0.0.1:8000/?demo=moves). It uses synthetic
course history, skips saved plan storage and resets on reload. It contains
only part of a degree.

CS 25100 starts alongside CS 18200 and CS 24000. Open **Catalog rule**
to inspect the prerequisite wording. Select each destination to see the tradeoff.

| Destination | Projected credits | What happens |
| --- | ---: | --- |
| Fall 2026 | 9 / 16 | The two prerequisites are in this term. They need to come first. |
| Spring 2027 | 7 / 16 | Both are earlier. CS 25200 stays in order. |
| Summer 2027 | 11 / 9 | Calculus II and the open elective already take eight credits. |
| Fall 2027 | 7 / 16 | CS 25200 loses a prerequisite. |
| Spring 2028 | 6 / 16 | Both CS 25200 and CS 35400 lose a prerequisite. |

![Fall 2027 creates a downstream conflict and disables the move](move-conflict.png)

Choose **Move to Spring 2027**. The board runs its regular audit and the
prerequisite count drops from one to zero. Try dragging the course into
Fall 2027 with **Strict** on, then off. Reopen **Compare terms** to see how
returning to spring repairs CS 25200. On a [phone-sized screen](move-mobile.png),
scroll the term choices sideways.

## Evidence and limits

The comparison uses the [verified Spring 2027 snapshot](../banner_rules.json)
and any newer local lookups. Open **View prerequisites** for the course-level
table. **Refresh from Purdue** checks the latest available Course Search term
and rechecks both the board and the dialog. The selected destination stays in
place. If Purdue cannot be reached, the previous comparison remains visible.
See [catalog verification](catalog.md) for scope and timing caveats.

- Purdue's [CS 25100 prerequisite table](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/courseSearchResults/getPrerequisites?term=202720&subjectCode=CS&courseNumber=25100)
  requires CS 18200 plus one of CS 24000, CS 24200 or STAT 24200.
  [CS 25200](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/courseSearchResults/getPrerequisites?term=202720&subjectCode=CS&courseNumber=25200)
  lists CS 25000 and CS 25100. The minimum is C in each listed course.
  A prerequisite alternative does not replace the separate
  [degree requirement](https://www.cs.purdue.edu/undergraduate/curriculum/bachelor.html)
  for CS 24000.
- The check uses course order, Banner's listed options and the chosen
  credit limit, capped at nine for summer. It assumes planned courses will
  be completed successfully. It does not propagate an unmet prerequisite
  through every later course, predict offerings, check individual grades,
  guarantee access or grant advising approval. Check [Purdue registration
  details](https://www.purdue.edu/registrar/records/registration/) for the
  intended term.
- Placement assumptions and partial parses are marked for review. Missing
  records or unreadable rules cannot establish a fit. Unrelated existing
  issues stay in the board audit. A blocked destination cannot be applied in
  the dialog. With Strict off you can still explore it by dragging.

## API

`POST /api/plan/preview-move` accepts ordered semesters, completed codes, a
selected card UID, optional `max_credits` (default 16) and optional `to_term`
to test one drop. Only course identifiers, loads, slot flags and term names
are needed. There is no write to the saved plan.

```json
{
  "uid": "data",
  "completed": [{"code": "CS 18200"}, {"code": "STAT 24200"}],
  "semesters": [
    {"term": "Fall 2026", "courses": [{"uid": "data", "code": "CS 25100", "credits": 3}]},
    {"term": "Spring 2027", "courses": [{"uid": "open", "slot": true, "credits": 3}]}
  ]
}
```

The top-level `source` object identifies the selected record, term, check
time, official link and timing notes. Each option returns the selected
course's audit check, term load and cap,
a duplicate indicator, newly blocked courses and resolved conflicts. The
`review` list identifies other courses that would newly depend on placement
or a same-term assumption. If the
best alternative for another failing course loses more prerequisites, the
response tags it `already_blocked`. Resolved entries carry the former
failure. The UI prevents new same-term duplicates but keeps separate attempts
in different terms distinct. The endpoint rejects malformed requests with
HTTP 400 and bounds work at 30 terms, 200 cards and 250 completed records.

## Reproduce the checks

From the repository root, run the Python tests and build the UI.

```sh
python3 -B -m unittest discover -s tests -v
npm --prefix webapp/frontend ci
npm --prefix webapp/frontend run build
python3 webapp/server.py --host 127.0.0.1 --port 8874
```

In a second terminal use the existing Playwright dependency. The browser
runs headlessly with a fresh profile. The test uses the built app and its
local API, blocks outside browser requests and only uses synthetic data.

```sh
npm --prefix scrape ci
./scrape/node_modules/.bin/playwright install chromium
node tests/browser.cjs
```

Use `node tests/browser.cjs --screens` to regenerate the three demo screenshots.
Add `--live` to exercise real course lookup and refresh, including the
subsequent audit. This option needs network access and the Python dependencies.
