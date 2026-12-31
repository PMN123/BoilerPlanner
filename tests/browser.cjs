// Run against the built React app served by python3 webapp/server.py.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require(require.resolve("playwright", { paths: [__dirname, path.resolve(__dirname, "../scrape")] }));
const root = "http://127.0.0.1:" + (process.env.PORT || "8874");
const screenshots = process.argv.includes("--screens");
const live = process.argv.includes("--live");
const key = "boilerplanner.v2";

async function run(browser) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/*", (r) => r.request().url().startsWith(root + "/") ? r.continue() : r.abort());
  const stored = () => page.evaluate((k) => localStorage.getItem(k), key);
  const setStorage = (value) => page.evaluate(([k, v]) => localStorage.setItem(k, v), [key, value]);
  const dialog = page.getByRole("dialog");
  const term = (s) => page.locator(".term-col").filter({ has: page.locator(".term-name", { hasText: s }) });
  const card = (s, code) => term(s).locator('[data-code="' + code + '"]');
  const choose = (s) => dialog.getByRole("button", { name: new RegExp("^" + s) }).click();
  const compare = (s, code) => card(s, code).locator("button.compare-btn").click();
  const submit = dialog.locator(".move-submit");
  const impact = dialog.locator(".move-impact");
  const shot = async (name) => {
    if (screenshots) await page.screenshot({ path: "docs/" + name + ".png", animations: "disabled" });
  };
  async function drag(source, code, target) {
    const a = await card(source, code).boundingBox();
    const b = await term(target).boundingBox();
    assert(a && b);
    await page.mouse.move(a.x + 15, a.y + 15);
    await page.mouse.down();
    await page.mouse.move(a.x + 25, a.y + 20, { steps: 3 });
    await page.mouse.move(b.x + 35, b.y + 52, { steps: 15 });
    await page.mouse.up();
    // dnd-kit suppresses document clicks for 50 ms after releasing the pointer.
    await page.waitForTimeout(70);
  }

  await page.goto(root);
  await page.getByPlaceholder("Search majors…").waitFor();
  const input = page.locator(".completed-add .course-input");
  const picker = page.locator(".completed-add .course-search");
  const lookup = picker.locator(".course-lookup");
  const match = picker.locator(".course-match");
  const chips = page.locator(".course-chip");
  const lookups = [];
  page.on("request", (r) => {
    if (r.url() === root + "/api/courses/ensure") lookups.push(r.postDataJSON());
  });
  await input.fill("cs 251");
  await picker.locator(".search-item").filter({ hasText: "CS 25100" }).first().waitFor();
  assert.equal(await lookup.count(), 0);
  await input.fill("ZZ 981");
  await lookup.waitFor();
  assert.deepEqual(lookups, []);
  await page.route("**/api/courses/ensure", (r) => r.fulfill({ status: 404, json: { ok: false } }), { times: 1 });
  await lookup.click();
  await picker.getByText(/Couldn’t verify/).waitFor();
  assert.deepEqual(lookups, [{ code: "ZZ 98100" }]);
  assert.equal(await chips.count(), 0);
  // Simulate a four-credit catalog match. No course should be selected until clicked.
  await page.route("**/api/courses/ensure", (r) => r.fulfill({
    json: { ok: true, course: { code: "ZZ 98100", title: "Sample Laboratory", credits: 4 } },
  }), { times: 1 });
  await lookup.click();
  await match.waitFor();
  assert.equal(await chips.count(), 0);
  await match.click();
  assert.match(await chips.innerText(), /ZZ 98100\s+4cr/);
  await chips.click();
  assert.equal(await chips.count(), 0);
  console.log("PASS · course picker, shorthand, opt-in lookup, fallback, real credit field and explicit selection");

  // The saved chip can have the same ID as the first one added after a reload.
  await setStorage(JSON.stringify({
    step: "wizard", semesters: [], completed: [{ code: "CS 18000", credits: 4, uid: "c0" }],
  }));
  await page.reload();
  await chips.filter({ hasText: "CS 18000" }).waitFor();
  await input.fill("cs 251");
  await picker.locator(".search-item").filter({ hasText: "CS 25100" }).first().click();
  await chips.filter({ hasText: "CS 25100" }).click();
  assert.deepEqual(JSON.parse(await stored()).completed.map((c) => c.code), ["CS 18000"]);
  await page.reload();
  await chips.filter({ hasText: "CS 18000" }).click();
  assert.equal(await chips.count(), 0);
  console.log("PASS · removing a new course preserves credits saved before reload");
  if (live) {
    // The server may already have a cached result from a previous live run.
    const code = "MA 26200";
    const found = await page.request.get(root + "/api/courses/search?q=MA%2026200");
    if (!(await found.json()).results.some((row) => row.code === code)) {
      await input.fill("ma262");
      const response = page.waitForResponse("**/api/courses/ensure", { timeout: 30_000 });
      await lookup.click();
      const info = await (await response).json();
      assert(info.ok && !info.cached && info.course.source.kind === "banner", info.error);
      assert.deepEqual(lookups.at(-1), { code });
      await match.waitFor();
      assert.equal(await match.locator(".si-title").innerText(), info.course.title);
      assert.equal(await match.locator(".si-cr").innerText(), info.course.credits + "cr");
      assert.equal(await chips.count(), 0);
      console.log("PASS · live lookup outside the bundle", code, info.course.title, info.course.credits);
    } else {
      await input.fill("ma262");
      await picker.locator(".search-item").filter({ hasText: code }).first().waitFor();
      console.log("PASS · previously fetched course loads from cache", code);
    }
    await input.fill("");
  }
  // Exercise normal wizard generation against the served bundle and Python API.
  const badRequest = await page.request.post(root + "/api/plan/preview-move", { data: { uid: "absent", semesters: [] } });
  assert.equal(badRequest.status(), 400);
  await page.getByPlaceholder("Search majors…").fill("computer science");
  await page.locator(".prog-row").filter({has: page.getByText("Computer Science", {exact: true})}).first().click();
  const warmed = page.waitForResponse("**/api/courses/ensure-batch");
  await page.getByRole("button", { name: /Generate my/ }).click();
  assert.equal((await (await warmed).json()).added.length, 0);
  await page.locator(".summary-card").waitFor();
  await page.locator('[data-code="CS 25100"] .compare-btn').first().click();
  await impact.waitFor();
  assert((await dialog.locator(".move-list button").count()) >= 4);
  await page.keyboard.press("Escape");
  console.log("PASS · generated Computer Science board, preview and HTTP validation");
  const saved = '{"step":"wizard","semesters":[]}';
  await setStorage(saved);
  await page.goto(root + "/?demo=moves");
  await impact.waitFor();
  await page.locator(".summary-card").waitFor();
  assert.equal(await dialog.locator(".move-list button").count(), 5);
  assert.match(await impact.innerText(), /Resolves the CS 25100 conflict/);
  assert.match(await impact.innerText(), /CS 18200 AND \(CS 24000 OR CS 24200 OR STAT 24200\)/);
  assert.equal(await submit.innerText(), "Move to Spring 2027");
  const source = dialog.locator(".move-source");
  const refresh = source.getByRole("button", { name: "Refresh from Purdue" });
  const update = source.getByRole("status");
  const stamp = () => source.locator("time").getAttribute("datetime");
  const initial = await stamp();
  assert(Number.isFinite(Date.parse(initial)));
  assert.match(await source.innerText(), /Purdue Banner/);
  const href = new URL(await source.getByRole("link").getAttribute("href"));
  assert.equal(href.hostname, "apps.mypurdue.purdue.edu");
  assert.equal(href.searchParams.get("subjectCode"), "CS");
  assert.equal(href.searchParams.get("courseNumber"), "25100");
  assert.match(href.searchParams.get("term"), /^20\d{4}$/);
  await shot("move-preview");
  await choose("Fall 2026");
  assert(await submit.isDisabled());
  assert.match(await impact.innerText(), /CS 18200 and CS 24000/);
  await choose("Summer 2027");
  assert(await submit.isDisabled());
  assert.match(await impact.innerText(), /11 \/ 9 credits/);
  await choose("Fall 2027");
  assert(await submit.isDisabled());
  assert.match(await impact.innerText(), /Blocks CS 25200/);
  await shot("move-conflict");
  // A failed upstream call must leave the chosen term, existing rule and plan alone.
  await page.route("**/api/courses/ensure", (r) => r.fulfill({ status: 502, json: { ok: false } }), { times: 1 });
  await refresh.click();
  await update.getByText(/previous comparison/).waitFor();
  assert.equal(await stamp(), initial);
  assert.match(await impact.innerText(), /Blocks CS 25200/);
  assert.equal(await stored(), saved);
  console.log("PASS · provenance link, failed catalog refresh retains comparison");
  if (live) {
    const result = page.waitForResponse("**/api/courses/ensure", { timeout: 30_000 });
    await refresh.click();
    assert(await refresh.isDisabled());
    const response = await result;
    const payload = await response.json();
    assert.deepEqual(response.request().postDataJSON(), { code: "CS 25100", term: "latest", refresh: true });
    assert(payload.ok && !payload.cached, payload.error);
    await update.getByText(/plan audit updated/).waitFor({ timeout: 12_000 });
    assert.equal(await stamp(), payload.course.source.checked_at);
    assert(Number.isFinite(Date.parse(await stamp())));
    assert.match(await impact.innerText(), /Blocks CS 25200/);
    assert.equal(await stored(), saved);
    console.log("PASS · real Purdue refresh, board re-audit and term retention", payload.course.source.label, await stamp());
  }
  await choose("Spring 2027");
  // If the course refresh succeeds but a new preview fails, the stale result
  // cannot be applied. A retry must recover without moving the course.
  await page.route("**/api/courses/ensure", (r) => r.fulfill({ status: 404, json: { ok: false } }), { times: 1 });
  await refresh.click();
  await update.getByText(/doesn’t list this code/).waitFor();
  assert(await submit.isDisabled());
  const fakeRefresh = (route) => route.fulfill({ json: { ok: true, code: "CS 25100" } });
  await page.route("**/api/courses/ensure", fakeRefresh, { times: 2 });
  await page.route("**/api/plan/preview-move", (r) => r.abort(), { times: 1 });
  await refresh.click();
  await update.getByText(/Couldn’t recheck/).waitFor();
  assert(await submit.isDisabled());
  await refresh.click();
  await update.getByText(/plan audit updated/).waitFor();
  assert(await submit.isEnabled());
  assert.equal(await stored(), saved);
  console.log("PASS · stale comparison locked and retry successful");
  await dialog.locator("summary").click();
  assert.match(await impact.innerText(), /Minimum Grade of C/);
  await page.keyboard.press("Escape");
  assert.equal(await card("Fall 2026", "CS 25100").count(), 1);
  await compare("Fall 2026", "CS 25100");
  await submit.click();
  await card("Spring 2027", "CS 25100").waitFor();
  await page.getByText("0 prereq", { exact: true }).waitFor();
  assert.equal(await page.locator(".course-card.bad").count(), 0);
  assert.equal(await stored(), saved);
  console.log("PASS · draft, catalog wording, cap, downstream conflict, cancel, apply, re-audit and storage isolation");

  await drag("Spring 2027", "CS 25100", "Fall 2027");
  await page.getByText(/Strict mode · Would block CS 25200/).waitFor();
  assert.equal(await card("Spring 2027", "CS 25100").count(), 1);
  await drag("Spring 2027", "CS 25100", "Summer 2027");
  await page.getByText(/Over the 9-credit limit/).waitFor();
  await page.getByLabel("Strict", { exact: true }).uncheck();
  await drag("Spring 2027", "CS 25100", "Fall 2027");
  await term("Fall 2027").locator('[data-code="CS 25200"].bad').waitFor();
  await compare("Fall 2027", "CS 25100");
  await impact.getByText(/Resolves CS 25200/).waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await stored(), saved);
  console.log("PASS · actual Strict and permissive drag-and-drop, conflict and resolution");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload();
  await impact.waitFor();
  assert(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth && d.getBoundingClientRect().right <= innerWidth));
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await shot("move-mobile");
  await submit.click();
  await card("Spring 2027", "CS 25100").waitFor();
  console.log("PASS · mobile layout and apply");

  await page.setViewportSize({ width: 1440, height: 900 });
  const course = (code) => ({ code, credits: 3 });
  const plan = {
    step: "board", majors: ["computer-science-bs"], minors: [],
    completed: ["CS 18000", "CS 18200", "STAT 24200"].map(course),
    constraints: { start_term: "Fall 2026", max_credits: 16, use_summers: false },
    semesters: [
      { term: "Fall 2026", courses: [] },
      { term: "Spring 2027", courses: [course("CS 25100")] },
      { term: "Fall 2027", courses: [course("CS 24000"), course("CS 99999")] },
    ],
  };
  await setStorage(JSON.stringify({ ...plan, minors: ["retired-minor"] }));
  await page.goto(root);
  await page.getByText(/retired-minor.*missing from this catalog/).waitFor();
  await page.getByRole("button", { name: "Edit degrees" }).click();
  await page.locator(".prog-chip").filter({ hasText: "retired-minor" }).click();
  assert.deepEqual(JSON.parse(await stored()).minors, []);
  console.log("PASS · an unavailable saved minor is visible and removable");

  const retired = { ...plan, majors: ["retired-major"] };
  const missingMajor = page.getByText(/retired-major.*missing from this catalog/);
  await setStorage(JSON.stringify(retired));
  await page.reload();
  await missingMajor.waitFor();
  await page.getByRole("button", { name: "Edit degrees" }).click();
  const priorBoard = JSON.parse(await stored()).semesters;
  await page.getByRole("button", { name: /Generate my/ }).click();
  await page.getByText(/saved courses are unchanged/).waitFor();
  assert.deepEqual(JSON.parse(await stored()).semesters, priorBoard);
  await page.reload();
  await missingMajor.waitFor();
  await card("Spring 2027", "CS 25100").waitFor();

  await setStorage(JSON.stringify({ ...retired, semesters: [] }));
  await page.reload();
  await missingMajor.waitFor();
  await page.getByRole("button", { name: "Edit degrees" }).click();
  await page.getByRole("button", { name: /Generate my/ }).click();
  await page.getByText(/Choose a different major or minor/).waitFor();
  assert.equal(JSON.parse(await stored()).step, "wizard");
  console.log("PASS · retired-only selection preserves the saved board and an empty board still audits");

  // Use the bundled index so a future review of a particular draft won't break this test.
  const { programs } = await (await page.request.get(root + "/api/programs?type=major")).json();
  const draft = programs.find((p) => p.has_requirements && !p.verified);
  const indexOnly = programs.find((p) => !p.has_requirements);
  await setStorage(JSON.stringify({ ...plan, majors: [...plan.majors, draft.id, indexOnly.id] }));
  await page.reload();
  const coverage = page.locator(".coverage-row");
  await coverage.filter({ hasText: "Computer Science" }).getByText("verified").waitFor();
  await coverage.filter({ hasText: draft.name }).getByText("draft").waitFor();
  await page.getByText(indexOnly.name + " has no requirement data.").waitFor();
  console.log("PASS · restored board distinguishes verified, draft and unavailable requirement data");

  await setStorage(JSON.stringify({ ...plan, strict: true, theme: "light" }));
  await page.goto(root);
  await page.getByText("1 prereq", { exact: true }).waitFor();
  await compare("Fall 2027", "CS 99999");
  await impact.getByText("Catalog data unavailable").waitFor();
  assert(await submit.isDisabled());
  await page.keyboard.press("Escape");
  await compare("Spring 2027", "CS 25100");
  await impact.getByText(/Matched requirements · CS 18200, STAT 24200/).waitFor();
  await page.keyboard.press("Escape");
  await drag("Spring 2027", "CS 25100", "Fall 2026");
  await card("Fall 2026", "CS 25100").waitFor();
  await page.reload();
  await card("Fall 2026", "CS 25100").waitFor();
  assert.equal(JSON.parse(await stored()).semesters[0].courses[0].code, "CS 25100");
  console.log("PASS · missing catalog, alternative via STAT 24200, persisted Strict drop");

  await page.route("**/api/plan/preview-move", (r) => r.abort(), { times: 1 });
  await compare("Fall 2026", "CS 25100");
  await dialog.getByRole("alert").waitFor();
  assert(await submit.isDisabled());
  await dialog.getByText("Try again").click();
  await impact.waitFor();
  assert(await submit.isEnabled());
  await page.keyboard.press("Escape");
  await page.getByText("1 prereq", { exact: true }).waitFor();
  console.log("PASS · failed preview cannot mutate, retry succeeds");

  // Hold an actual API result while another action edits the board.
  async function holdNext(pattern) {
    let release;
    const paused = new Promise((done) => { release = done; });
    let notify;
    const intercepted = new Promise((done) => { notify = done; });
    await page.route(pattern, async (route) => {
      const response = await route.fetch();
      notify();
      await paused;
      await route.fulfill({ response });
    }, { times: 1 });
    return { intercepted, release };
  }

  const { intercepted, release } = await holdNext("**/api/plan/preview-move");
  await drag("Fall 2026", "CS 25100", "Spring 2027");
  await intercepted;
  const delivered = page.waitForResponse("**/api/plan/preview-move");
  await page.getByRole("button", { name: "+ Add term" }).click();
  release();
  await delivered;
  await page.getByText("1 prereq", { exact: true }).waitFor();
  assert.equal(JSON.parse(await stored()).semesters.length, 4);
  await card("Fall 2026", "CS 25100").waitFor();
  const pending = await holdNext("**/api/audit");
  await compare("Fall 2026", "CS 25100");
  await choose("Spring 2027");
  await submit.click();
  await pending.intercepted;
  await page.getByRole("button", { name: "+ Add term" }).click();
  pending.release();
  await page.getByText("1 prereq", { exact: true }).waitFor();
  await card("Spring 2027", "CS 25100").waitFor();

  await page.route("**/api/audit", (r) => r.abort(), { times: 1 });
  await compare("Spring 2027", "CS 25100");
  await choose("Fall 2026");
  await submit.click();
  await page.getByRole("button", { name: "Retry audit" }).click();
  await page.getByText("1 prereq", { exact: true }).waitFor();
  await card("Fall 2026", "CS 25100").waitFor();
  console.log("PASS · post-move audit survives adding a term and can recover after request failure");
  await setStorage(JSON.stringify({
    ...plan, completed: [], semesters: [
      { term: "Fall 2026", courses: [course("MA 16100")] },
      { term: "Spring 2027", courses: [course("CS 18000")] },
    ],
  }));
  await page.reload();
  await compare("Spring 2027", "CS 18000");
  await choose("Fall 2026");
  await impact.getByText(/depends on an archived same-term permission/).waitFor();
  assert.match(await impact.innerText(), /Same-term options come from Fall 2026/);
  await page.keyboard.press("Escape");
  await compare("Fall 2026", "MA 16100");
  await impact.getByText(/Placement assumed/).waitFor();
  assert.match(await impact.innerText(), /ALEKS Math Assessment 085/);
  assert.doesNotMatch(await impact.innerText(), /MATH 00670/);
  await choose("Spring 2027");
  await impact.getByText(/Review CS 18000/).waitFor();
  await submit.click();
  await page.locator(".rail").getByText(/Confirm same-term permission/).waitFor();
  await page.locator(".rail").getByText(/Confirm placement/).waitFor();
  assert.equal(await page.locator(".rail .ok-issue").count(), 0);
  console.log("PASS · individual timing and placement assumptions shown for review");
  assert.deepEqual(errors, []);
  console.log("PASS · stale response after board edit ignored, no page errors");
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try { await run(browser); } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
