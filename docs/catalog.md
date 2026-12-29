# Checking prerequisites against Purdue

Purdue's [Browse Course Catalog](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/term/termSelection?mode=courseSearch)
listed **Spring 2027** (`202720`) as its newest term on December 29, 2026 UTC.
[Browse Classes](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/term/termSelection?mode=search)
already listed Summer 2027. BoilerPlanner selects the newest public **course**
term at lookup time. It checks the same snapshot across the plan and does
not predict the rules or offerings of future semesters.

## Check a course

In [the sample plan](http://127.0.0.1:8000/?demo=moves), open **Catalog rule** to see
the alternatives and grade thresholds. **Refresh from Purdue** rechecks one
course, keeps the destination selected and recalculates the plan. **View
prerequisites** links directly to Purdue's table. During a refresh the move
button is disabled. A confirmed absence from the latest term or a failed
comparison after a successful fetch also blocks that move until a retry succeeds.

For a course outside the local list, type its code in the course picker and
select **Look up at Purdue**. Selecting the result adds the course with its
listed credits. A restricted elective still uses its approved choices.

## Reproduce the comparison

Run from the project root after [installing the dependencies](../README.md#quick-start-web-app).

```sh
python3 scrape_courses.py --check --course "CS 25100" --course "CS 25200"
python3 scrape_courses.py --check --course "STAT 51600" --course "FIN 41601"
python3 scrape_courses.py --check
```

The final command checks all bundled codes and can take several minutes.
`--check` always reads fresh public responses and leaves the files unchanged.
It compares the rule text including grade thresholds, timing annotations,
format, title, credit range, restrictions and effective term. A newly checked timestamp is
expected. A difference or unavailable course causes a nonzero exit.
The command prints the term consulted and any differing fields.

To update only a local record, run the following and restart a running server
to load the CLI changes. The in-app refresh takes effect immediately.

```sh
python3 scrape_courses.py --refresh --course "CS 25100"
python3 scrape_courses.py --term 202710 --course "CS 25100" --output cache/fall-2026.json
```

The CLI also accepts `--input` with CSV columns `subject,number`. Free-text notes
stay out of requests and output. The default overlay is `cache/banner.json`.
A missing package, outage, unexpected response, unlisted course or failed
write leaves the previous record available. A refresh cannot downgrade a
newer course. Use a separate output for historical terms.

## Snapshot coverage

The [archive](../course_catalog.json) contained 151 requested codes.
Course Search returned active rows for all 139 previously successful records.
The 12 previously unsuccessful MGMT numbers were absent from the active
subject list. A direct detail page can survive after a course leaves that
list. The app checks both the selected term and exact active code.

The [snapshot](../banner_rules.json) adds CS 19300, CS 24200, CS 25300 and
STAT 24200. It includes 89 standard tables, 12 area tables (three with
numbered groups), and 42 explicit responses with no prerequisite information.
Every record carries its own UTC check time. The CLI also checks course
restrictions against the supplied profile. The board focuses on prerequisite
timing. Archived course descriptions have separate metadata provenance.
A live lookup also reads the current description. Program
requirements, substitutions and section eligibility require separate review.

| Course | What the Spring 2027 record says |
| --- | --- |
| [CS 25100](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/courseSearchResults/getPrerequisites?term=202720&subjectCode=CS&courseNumber=25100) | CS 18200 and one of CS 24000, CS 24200 or STAT 24200, each at C or above. |
| [CS 25200](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/courseSearchResults/getPrerequisites?term=202720&subjectCode=CS&courseNumber=25200) | CS 25000 and CS 25100, each at C or above. |
| [STAT 51600](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/courseSearchResults/getPrerequisites?term=202720&subjectCode=STAT&courseNumber=51600) | MA 26100 can be concurrent. MA 27101 is absent from the current choices. |
| [STAT 51700](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/courseSearchResults/getPrerequisites?term=202720&subjectCode=STAT&courseNumber=51700) | MA 51900, STAT 51600 or STAT 51900 at C− or above. The archived graduate-standing alternative is absent. |
| [FIN 41601](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/courseSearchResults/getPrerequisites?term=202720&subjectCode=FIN&courseNumber=41601) | FIN 41300 or MGMT 41300 at C− or above. The old record had no prerequisite text. |
| [MA 16100](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/courseSearchResults/getPrerequisites?term=202720&subjectCode=MA&courseNumber=16100) | Placement tests are separate from MA 15800 and MA 15900 credit. A test score cannot create a course. |

West Lafayette lecture sections independently matched the course alternatives
and C minima for [CS 25100 in spring](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/searchResults/getSectionPrerequisites?term=202720&courseReferenceNumber=13321)
and [summer](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/searchResults/getSectionPrerequisites?term=202730&courseReferenceNumber=28888),
and [CS 25200 in spring](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/searchResults/getSectionPrerequisites?term=202720&courseReferenceNumber=13333)
and [summer](https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/searchResults/getSectionPrerequisites?term=202730&courseReferenceNumber=25752).
This spot check does not establish other sections' requirements.

## Interpretation limits

- The base table omits same-term permissions. For 13 courses the app retains
  Fall 2026 annotations only when the entire sequence of operands, minimum
  grades, parentheses and connectors matches. The comparison labels this
  assumption. Other base-table choices use earlier completion. Purdue's
  [CS flowchart, page 2](https://www.cs.purdue.edu/undergraduate/docs/cs-prereq-flowchart-2024.pdf#page=2)
  independently supports taking MA 16100 alongside CS 18000.
- Area rules can explicitly permit or forbid concurrency. CS 18200 uses
  grouped sets of alternatives for programming and calculus. For CS 33400,
  CS 35500 and CS 42200, some standard-table rows mix AND and OR without
  complete grouping. If the two precedences disagree on a plan, the app
  requires review before recommending the move.
- The timing check does not inspect individual grades, confirm placement,
  apply unlisted degree substitutions, or establish enrollment eligibility.
  A valid empty response means Purdue lists no prerequisite information.
  Unknown table layouts and unsupported corequisites require manual review.
- The optional variant generator uses the same published alternatives, schedules
  prerequisites in earlier terms and preserves the chosen path while balancing
  loads. Its fixed track combinations require additional prior credit beyond
  the short example supplied for the auditor.
- Course Search is public and anonymous. The client selects a term and
  looks up public course identifiers. It does not sign in, submit a plan
  to Purdue or register anyone. Raw pages and session cookies are excluded
  from the saved rules.

[Offline tests](../tests/test_banner.py) cover incomplete responses, archive
fallback, the current snapshot and synthetic cases. See the [browser checks](compare-terms.md#reproduce-the-checks)
to exercise the actual web app.
