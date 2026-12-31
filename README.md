# BoilerPlanner

Can I put off Data Structures until fall and still take Systems Programming that semester?

BoilerPlanner lets Purdue students try a course move before changing their
schedule. In this [sample plan](docs/compare-terms.md), both courses fit
under the fall credit limit. But Systems Programming (CS 25200) requires
Data Structures (CS 25100) **in an earlier term**.

[Try the interactive example on my portfolio](https://pmn123.github.io/#planner) · [Run the full planner locally](#quick-start-web-app)

![The planner compares five destinations for CS 25100 and shows why spring works](docs/move-preview.png)

| Move CS 25100 to | Credits after the move | Result in the sample |
| --- | ---: | --- |
| Spring 2027 | 7 of 16 | Both prerequisites are complete and CS 25200 can stay in the fall. |
| Summer 2027 | 11 of 9 | The term would be two credits over its limit. |
| Fall 2027 | 7 of 16 | CS 25200 would lose its prerequisite. |

## Quick start (web app)

From the repository root with Python 3.10+ and Node 20+, build the React
board and start the Python server. Skipping the build opens the older UI.

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
npm --prefix webapp/frontend ci
npm --prefix webapp/frontend run build
python3 webapp/server.py --host 127.0.0.1 --port 8000
```

Open the [five-term demo](http://127.0.0.1:8000/?demo=moves). Compare fall
and spring, then choose **Move to Spring 2027**. The prerequisite count
drops from one to zero. Reload to reset the sample.

Open the [planner](http://127.0.0.1:8000/) to pick a program and enter
prior credit. The browser saves your plan locally and sends it to the Python
server for scheduling and checks. The server can look up missing course
codes in Purdue's public catalog. The demo skips saved plans entirely.

## How a move is checked

[The preview](webapp/move_preview.py) starts each destination from the
original board, moves just the selected card and reruns the
[same timing checks](webapp/server.py) as the full audit. It compares the
results by card ID so two attempts at the same course stay distinct.
**Strict** applies those checks to drag and drop. Turn it off to explore
a conflict without changing the rules used by the audit.

Run `python3 -B -m unittest discover -s tests` to check the Python code.
The [move tests](tests/test_move_preview.py) cover repeated courses and
changes to later terms. The [saved plan tests](tests/test_saved_programs.py)
check what happens when a minor disappears from the index. The
[browser checks](docs/compare-terms.md#reproduce-the-checks) exercise the
built app, including reloads and failed requests.

## Coverage

The bundled index lists 963 programs. Of the 438 with requirement trees,
eight have [hand-edited rules](webapp/programs/verified/). The rest are
imports marked **draft**. Some core requirements use credit placeholders.

The [Spring 2027 snapshot](docs/catalog.md#snapshot-coverage) contains 143
course records from Purdue Banner. The planner uses one set of rules across
terms. Future offerings, grades, enrollment restrictions and some same-term
permissions need separate confirmation. Check myPurduePlan and your advisor
before registering.

[Development guide](docs/development.md) · [Catalog sources and limits](docs/catalog.md) · [MIT license](LICENSE)
