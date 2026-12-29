"""Read-only Purdue Banner Course Search client.

Only public Course Search is used. Its term list is different from Class Search.
A fresh, anonymous search session is important: Banner remembers the first filter
set for the life of a search. No sessions, cookies or raw pages are persisted.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from html import unescape
from urllib.parse import urlencode


BASE = "https://apps.mypurdue.purdue.edu/StudentRegistrationSsb/ssb/"
SEARCH = BASE + "term/termSelection?mode=courseSearch"
USER_AGENT = "BoilerPlanner/1.0 (+https://github.com/PMN123/BoilerPlanner)"
PAGE_SIZE = 200
MATH_PLACEMENT = {"ALEKS Math Assessment", "SATR Math", "SAT Mathematics", "ACT Math"}
PANES = {
    "getPrerequisites": "preReqs",
    "getCorequisites": "coReqs",
    "getRestrictions": "restrictions",
    "getCourseDescription": "courseDescription",
}


class CatalogError(ValueError):
    """No validated record is available for this lookup."""


def valid_term(term: str) -> bool:
    return isinstance(term, str) and bool(re.fullmatch(r"20[0-9]{2}(?:10|13|20|30)", term))


def term_label(term: str) -> str:
    if not valid_term(term):
        raise CatalogError("Invalid Purdue term.")
    season = {"10": "Fall", "13": "Winter", "20": "Spring", "30": "Summer"}[term[-2:]]
    return f"{season} {int(term[:4]) - (season in {'Fall', 'Winter'})}"


def _active(row: dict, term: str) -> bool:
    start, end = row.get("termEffective"), row.get("termEnd")
    return valid_term(start) and (end == "999999" or valid_term(end)) and start <= term <= end


def course_parts(code: str) -> tuple[str, str]:
    match = re.fullmatch(r"([A-Z]{2,6}) ([A-Z0-9]{3,6})", code)
    if not match or not any(c.isdigit() for c in match[2]):
        raise CatalogError("Use a Purdue course code such as CS 25100.")
    return match[1], match[2]


def lookup_code(value: str) -> str:
    """Normalize typed shorthand before checking the public catalog."""
    code = " ".join(value.strip().upper().replace("-", " ").split())
    match = re.fullmatch(r"([A-Z]{2,6})\s*([0-9][0-9A-Z]{2,5})", code)
    if not match:
        return code
    subject, number = match.groups()
    if len(number) == 3 and number.isdigit():
        number += "00"
    return f"{subject} {number}"


def pane_url(code: str, term: str, pane: str = "getPrerequisites") -> str:
    subject, number = course_parts(code)
    if not valid_term(term) or pane not in PANES:
        raise CatalogError("Invalid catalog request.")
    return BASE + "courseSearchResults/" + pane + "?" + urlencode(
        {"term": term, "subjectCode": subject, "courseNumber": number}
    )


def parse_pane(document: str, pane: str):
    """Reject login, expired links and other HTTP 200 error pages."""
    from bs4 import BeautifulSoup

    # html.parser repairs incomplete markup. A response cut after a valid
    # first row would otherwise turn an AND rule into a single requirement.
    if not document.strip().startswith("<section ") or not document.rstrip().endswith("</section>"):
        raise CatalogError(f"Incomplete Purdue response for {pane}.")
    for tag in ("section", "table", "tbody", "tr", "td"):
        if len(re.findall(fr"<{tag}\b", document)) != document.count(f"</{tag}>"):
            raise CatalogError(f"Truncated {tag} in {pane}.")
    soup = BeautifulSoup(document, "html.parser")
    section = soup.select(f'section[aria-labelledby="{PANES[pane]}"]')
    if len(section) != 1 or not section[0].get_text(strip=True) or soup.select_one("form,script"):
        raise CatalogError(f"Unexpected Purdue response for {pane}.")
    return section[0]


class Client:
    def __init__(self, *, timeout: float = 12, delay: float = 0.25):
        self.timeout = timeout
        self.delay = delay
        self._next_request = 0.0

    def _request(self, session, url, **kwargs):
        import requests

        time.sleep(max(0, self._next_request - time.monotonic()))
        try:
            response = session.request(
                kwargs.pop("method", "GET"), url, timeout=self.timeout, allow_redirects=False,
                headers={"User-Agent": USER_AGENT}, **kwargs
            )
        except requests.RequestException as exc:
            raise CatalogError("Purdue Course Search could not be reached.") from exc
        finally:
            self._next_request = time.monotonic() + self.delay
        if response.status_code != 200:
            raise CatalogError(f"Purdue Course Search returned HTTP {response.status_code}.")
        return response

    def _json(self, session, endpoint, **kwargs):
        response = self._request(session, BASE + endpoint, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise CatalogError("Purdue Course Search did not return catalog data.") from exc

    def terms(self) -> dict[str, str]:
        import requests

        with requests.Session() as session:
            rows = self._json(session, "courseSearch/getTerms", params={
                "searchTerm": "", "offset": 0, "max": 25,
            })
        if not isinstance(rows, list) or not rows:
            raise CatalogError("Purdue returned no catalog terms.")
        terms = {}
        for row in rows:
            code = row.get("code") if isinstance(row, dict) else None
            if not valid_term(code) or not isinstance(row.get("description"), str):
                raise CatalogError("Invalid Purdue term.")
            label = row["description"].removesuffix(" (View Only)").strip()
            if label != term_label(code):
                raise CatalogError(f"Unexpected term label for {code}.")
            terms[code] = label
        return dict(sorted(terms.items(), reverse=True))

    def search(self, term: str, subject: str, number: str | None = None) -> dict[str, dict]:
        """Require an active catalog row before reading the independent panes.

        Inactive courses can still have live detail pages. A successful detail
        request alone is not evidence that the course belongs to this term.
        """
        if not valid_term(term) or not re.fullmatch(r"[A-Z]{2,6}", subject):
            raise CatalogError("Invalid catalog search.")
        if number is not None:
            course_parts(f"{subject} {number}")
        params = {"txt_term": term, "txt_subject": subject, "pageOffset": 0,
                  "pageMaxSize": PAGE_SIZE, "sortColumn": "courseNumber", "sortDirection": "asc"}
        if number:
            params["txt_courseNumber"] = number
        result = {}
        total = None
        import requests

        with requests.Session() as session:
            # This POST selects the term for a public search. It cannot register a student.
            init = self._json(session, "term/search?mode=courseSearch", method="POST", data={"term": term})
            if not isinstance(init, dict) or init.get("fwdURL") != "/StudentRegistrationSsb/ssb/courseSearch/courseSearch":
                raise CatalogError("Purdue did not select the requested catalog.")
            while True:
                page = self._json(session, "courseSearchResults/courseSearchResults", params=params)
                if (not isinstance(page, dict) or page.get("success") is not True
                        or page.get("pathMode") != "courseSearch"
                        or page.get("pageOffset") != params["pageOffset"]
                        or type(page.get("totalCount")) is not int
                        or not 0 <= page["totalCount"] <= 5000
                        or not isinstance(page.get("data"), list)):
                    raise CatalogError("Incomplete Purdue catalog results.")
                if total is None:
                    total = page["totalCount"]
                if total != page["totalCount"] or (not page["data"] and total):
                    raise CatalogError("Catalog results changed during lookup.")
                for row in page["data"]:
                    if (not isinstance(row, dict) or row.get("subject") != subject
                            or not isinstance(row.get("courseNumber"), str)
                            or not isinstance(row.get("courseTitle"), str) or not row["courseTitle"].strip()
                            or not _active(row, term)):
                        raise CatalogError("Unexpected course identity or effective term.")
                    code = f"{subject} {row['courseNumber']}"
                    if code in result:
                        raise CatalogError(f"Ambiguous catalog result for {code}.")
                    result[code] = row
                if len(result) >= total:
                    if len(result) != total:
                        raise CatalogError("Unexpected catalog result count.")
                    return result
                params["pageOffset"] = len(result)

    def fetch(self, code: str, term: str, row: dict) -> dict:
        """Read all requisite and metadata panes before publishing any change."""
        if f"{row.get('subject')} {row.get('courseNumber')}" != code:
            raise CatalogError("Course does not match the search result.")
        panes = {}
        import requests

        with requests.Session() as session:
            for pane in PANES:
                response = self._request(session, pane_url(code, term, pane))
                panes[pane] = response.text
        return {"code": code, "term": term, "row": row, "panes": panes,
                "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def _text(node) -> str:
    return " ".join(node.get_text(" ", strip=True).split())


def _base_rule(table, archive: dict) -> tuple[str, str | None]:
    headers = [_text(h) for h in table.select("thead th")]
    if headers != ["And/Or", "", "Test", "Score", "Subject", "Course Number", "Level", "Grade", ""]:
        raise CatalogError("Unrecognized prerequisite columns.")
    parts = []
    for row in table.select("tbody tr"):
        cells = [_text(td) for td in row.select("td")]
        if len(cells) != 9:
            raise CatalogError("Incomplete prerequisite row.")
        op, left, test, score, subject, number, level, grade, right = cells
        if not re.fullmatch(r"[( ]*", left) or not re.fullmatch(r"[) ]*", right):
            raise CatalogError("Invalid grouping in prerequisite table.")
        # A nested group can end on its own row.
        if right and not any(cells[:-1]):
            parts.append(right)
            continue
        if op not in {"And", "Or", ""}:
            raise CatalogError("Unknown or missing prerequisite connector.")
        if left and not any(cells[2:]):
            parts.extend([op.lower(), left])
            continue
        if test and score and not (subject or number or level or grade):
            if test not in MATH_PLACEMENT or not re.fullmatch(r"[0-9]+", score):
                raise CatalogError("This test or score requires manual review.")
            operand = f"[Placement: {test} {score}]"
        else:
            # Retired EE has no subject-code prefix. The archive retains its code.
            prefix = {"Electrical Engineering": "EE"}.get(subject, subject.partition("-")[0])
            course_parts(f"{prefix} {number}")
            if not (level or grade or test or score) and re.fullmatch(r"[0-9]X[A-Z]{3}", number):
                # Transfer designations such as ENGL 1XUWC have no level or grade.
                operand = f"{prefix} {number}"
            elif (test or score or level not in {"Undergraduate", "Graduate", "Professional"}
                  or not re.fullmatch(r"[A-FPS][+-]?", grade)):
                raise CatalogError("Incomplete course or minimum grade.")
            else:
                operand = f"{level} level {prefix} {number} Minimum Grade of {grade}"
        parts.extend([op.lower(), left, operand, right])

    rule = " ".join(x for x in parts if x)
    # This table contains no concurrency column. Carry the prior annotation
    # only for an identical *whole* rule, including grades and parentheses.
    previous = " ".join((archive.get("prerequisites_text") or "").split())
    marker = " [may be taken concurrently]"
    if marker in previous and archive.get("status") == "ok" and archive.get("term_label"):
        for test in re.findall(r"\[Placement: ([^\]]+)\]", rule):
            previous = previous.replace(test, f"[Placement: {test}]")
        if re.sub(r"\s+", "", previous.replace(marker, "")) == re.sub(r"\s+", "", rule):
            return previous, archive["term_label"]
    return rule, None


# Area prerequisites (CAPP) use a one-column table. A numbered rule has
# a free-text heading followed by authoritative, graded course operands.
_AREA_COURSE = re.compile(
    r"([A-Z]{2,6})-[^0-9()]+? ([0-9][A-Z0-9]{2,5})( Minimum Grade of [A-FPS][+-]?)? "
    r"(May (?:not )?be taken concurrently\.)"
)


def _area_rule(table) -> tuple[str, str]:
    cells = [_text(td) for td in table.select("tbody td")]
    if ([_text(h) for h in table.select("thead th")] != ["Area Prerequisites"]
            or len(cells) < 3 or not cells[0].startswith("Prerequisites:") or cells[1] != "General Requirements:"):
        raise CatalogError("Unrecognized area prerequisite header.")
    parts = []
    grouped = False
    for cell in cells[2:]:
        if "Rule:" in cell:
            group = re.fullmatch(
                r"(\)?\s*(?:or|and)?)\s*\(?Rule: (\d+): .+? for a total of 1 conditions? "
                r"\)?\s*(.*?) End of Rule \2", cell
            )
            if not group:
                raise CatalogError("Unsupported condition count or incomplete area rule.")
            op, _, body = group.groups()
            choices = []
            while body:
                item = _AREA_COURSE.match(body)
                if not item:
                    raise CatalogError("Unrecognized course in area rule.")
                choices.append(item.expand(r"\1 \2\3 \4"))
                body = body[item.end():].strip()
            if not choices:
                raise CatalogError("Missing area rule choices.")
            parts.append(f"{op} ( {' or '.join(choices)} )")
            grouped = True
        else:
            cell = cell.replace("Student Attributes: Graduate Standing", "Student Attribute: GR")
            cell = _AREA_COURSE.sub(r"\1 \2\3 \4", cell)
            parts.append(cell)
    return " ".join(parts), "groups" if grouped else "area"


def _prerequisites(section, code: str, archive: dict) -> tuple[str | None, str, str | None]:
    from audit_plan import parse_prerequisite_tokens, tokenize_prerequisite_text

    tables = section.select("table")
    if not tables and _text(section) == "Catalog Prerequisites No prerequisite information available.":
        return None, "none", None
    if len(tables) != 1 or not section.h3 or _text(section.h3) != "Catalog Prerequisites":
        raise CatalogError("Incomplete prerequisite section.")
    table = tables[0]
    if "basePreqTable" in table.get("class", []):
        rule, carry = _base_rule(table, archive)
        fmt = "base"
    elif "cappPreqTable" in table.get("class", []):
        rule, fmt = _area_rule(table)
        carry = None
    else:
        raise CatalogError("Unrecognized prerequisite format.")
    tokens, ignored = tokenize_prerequisite_text(rule, code)
    # The legacy interpreter tolerates incomplete inputs. Do not publish a
    # silently shortened rule from an incomplete response.
    expect_operand = True
    depth = 0
    for token in tokens:
        kind = token["type"]
        if kind == "LPAREN" and expect_operand:
            depth += 1
        elif kind == "RPAREN" and not expect_operand and depth:
            depth -= 1
        elif kind in {"COURSE", "ATTR", "TEST"} and expect_operand:
            expect_operand = False
        elif kind in {"AND", "OR"} and not expect_operand:
            expect_operand = True
        else:
            raise CatalogError("Invalid prerequisite grouping.")
    if ignored or expect_operand or depth or parse_prerequisite_tokens(tokens, fmt == "groups")[1]:
        raise CatalogError("The complete prerequisite rule could not be verified.")
    return rule, fmt, carry


def parse_record(raw: dict, label: str, archive: dict | None = None) -> dict:
    """Return a normalized record only when all public responses are trustworthy."""
    from catalog_data import dependencies

    row, code, term = raw["row"], raw["code"], raw["term"]
    subject, number = course_parts(code)
    if (row.get("subject") != subject or row.get("courseNumber") != number
            or not isinstance(row.get("courseTitle"), str) or not row["courseTitle"].strip()
            or label != term_label(term) or not _active(row, term)):
        raise CatalogError("The course or effective term does not match the request.")
    panels = {p: parse_pane(raw["panes"][p], p) for p in PANES}
    old = archive if archive and archive.get("code") == code else {}
    rule, fmt, carry = _prerequisites(panels["getPrerequisites"], code, old)
    if row.get("preRequisiteCheckMethodCde") != ("C" if fmt in {"area", "groups"} else "B"):
        raise CatalogError("Prerequisite type disagrees with Course Search.")
    coreq = panels["getCorequisites"]
    if _text(coreq) != "Corequisites No corequisite course information available.":
        raise CatalogError("Additional corequisite rules require manual review.")
    restrictions = panels["getRestrictions"]
    restriction_text = None
    if _text(restrictions) != "No course restriction information is available.":
        if not restrictions.select_one("span.status-bold"):
            raise CatalogError("Unexpected restriction format.")
        restriction_text = "\n".join(re.sub(r" \([A-Z0-9-]+\)$", "", _text(span))
                                     for span in restrictions.select("span") if _text(span))

    desc = _text(panels["getCourseDescription"])
    match = re.match(r"Credit Hours:\s*(\d+(?:\.\d+)?)(?: (?:to|or) (\d+(?:\.\d+)?))?\.\s*(.*)", desc, re.I)
    if not match:
        raise CatalogError("Unrecognized credit information.")
    low, high, detail = match.groups()
    credits = {"min": float(low), "max": float(high or low)}
    if not 0 <= credits["min"] <= credits["max"] <= 40:
        raise CatalogError("Invalid credit range.")
    return {
        "status": "ok", "code": code, "subject": subject, "number": number,
        "title": unescape(row["courseTitle"]).strip(), "department": row.get("department"),
        "description": detail, "credits": credits, "restrictions_text": restriction_text,
        "prerequisites_text": rule, "prerequisite_courses": dependencies(rule),
        "corequisite_courses": [], "rule_format": fmt,
        **({"concurrent_from": carry} if carry else {}),
        "checked_at": raw["checked_at"], "effective_term": row["termEffective"],
        "queried_term": term, "term_label": label, "url": pane_url(code, term),
        "source_kind": "banner",
    }
