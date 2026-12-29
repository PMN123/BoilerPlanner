// Run against the built React app served by python3 webapp/server.py.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require(require.resolve("playwright", { paths: [__dirname, path.resolve(__dirname, "../scrape")] }));
const root = "http://127.0.0.1:" + (process.env.PORT || "8874");
const screenshots = process.argv.includes("--screens");
const key = "boilerplanner.v3";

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
  const saved = '{"activePlanId":"untouched","plans":[]}';
  await setStorage(saved);
  await page.goto(root + "/?demo=moves");
  await impact.waitFor();
  await page.locator(".summary-card").waitFor();
  assert.equal(await dialog.locator(".move-list button").count(), 5);
  assert.match(await impact.innerText(), /Resolves the CS 25100 conflict/);
  assert.match(await impact.innerText(), /CS 18200 AND \(CS 24000 OR CS 24200 OR STAT 24200\)/);
  assert.equal(await submit.innerText(), "Move to Spring 2027");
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
  await choose("Spring 2027");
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
    id: "test", name: "Alternative route", step: "board", majors: ["computer-science-bs"], minors: [],
    completed: ["CS 18000", "CS 18200", "STAT 24200"].map(course),
    constraints: { start_term: "Fall 2026", max_credits: 16, use_summers: false },
    semesters: [
      { term: "Fall 2026", courses: [] },
      { term: "Spring 2027", courses: [course("CS 25100")] },
      { term: "Fall 2027", courses: [course("CS 24000"), course("CS 99999")] },
    ],
  };
  const untouched = { ...plan, id: "other", name: "Control board" };
  await setStorage(JSON.stringify({ activePlanId: plan.id, strict: true, theme: "light", plans: [plan, untouched] }));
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
  assert.deepEqual(JSON.parse(await stored()).plans[1], untouched);
  console.log("PASS · missing catalog, alternative via STAT 24200, persisted Strict drop, separate workspace");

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
  await page.getByRole("tab", { name: "Control board" }).click();
  release();
  await delivered;
  await page.getByText("1 prereq", { exact: true }).waitFor();
  await page.getByRole("tab", { name: "Alternative route" }).click();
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
  assert.deepEqual(errors, []);
  console.log("PASS · stale response after switching plans ignored, no page errors");
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try { await run(browser); } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
