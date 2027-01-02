import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let chromium;
let AxeBuilder;
try {
  ({ chromium } = require("playwright"));
  ({ default: AxeBuilder } = require("@axe-core/playwright"));
} catch (error) {
  console.error("Playwright or @axe-core/playwright is not installed. Run `npm install` in tests/ui (or set NODE_PATH).");
  throw error;
}

async function assertAccessible(page, label) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  const serious = results.violations.filter((violation) =>
    ["critical", "serious"].includes(violation.impact)
  );
  assert.equal(
    serious.length,
    0,
    `${label} has serious accessibility violations: ${serious
      .map(
        (violation) =>
          `${violation.id} (${violation.nodes.length} nodes: ${violation.nodes
            .slice(0, 4)
            .map((node) => node.target.join(" "))
            .join(", ")})`
      )
      .join(", ")}`
  );
}

const marketingCopy = [
  "The same word. Three meanings.",
  "Every word you and your agents use",
  "Every word, with its history.",
  "The shape of your vocabulary.",
  "Say it in their words.",
  "Bring your agent.",
  "This ledger is still quiet.",
  "Start a private lexicon.",
];

async function assertQuietDashboard(page, label) {
  const copy = await page.locator("#view").textContent();
  for (const phrase of marketingCopy) {
    assert.ok(!copy.includes(phrase), `${label} still shows marketing copy: ${phrase}`);
  }
  assert.equal(await page.locator("#view .lede").count(), 0, `${label} still has a page lede`);
}

const base = process.env.BASE_URL;
if (!base) throw new Error("BASE_URL is required");

const artifacts = process.env.UI_ARTIFACTS || path.join(process.cwd(), "tests", "ui", "artifacts");
fs.mkdirSync(artifacts, { recursive: true });

function findChrome() {
  const candidates = [
    process.env.CHROME_PATH,
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
  ].filter(Boolean);
  return candidates.find((candidate) => fs.existsSync(candidate));
}

async function screenshot(page, name) {
  await page.screenshot({ path: path.join(artifacts, name), fullPage: false });
}

async function main() {
  const executablePath = findChrome();
  const browser = await chromium.launch({
    headless: true,
    executablePath,
    args: ["--disable-gpu", "--no-sandbox"],
  });
  const failures = [];
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const page = await context.newPage();
    page.on("console", (message) => {
      if (message.type() === "error") failures.push(`console: ${message.text()}`);
    });
    page.on("pageerror", (error) => failures.push(`pageerror: ${error.message}`));
    page.on("requestfailed", (request) => {
      failures.push(`requestfailed: ${request.method()} ${request.url()} ${request.failure()?.errorText || ""}`);
    });

    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: /Overview/ }).waitFor();
    await assertQuietDashboard(page, "Overview");
    assert.ok(await page.locator(".ledger-strip").isVisible());
    assert.ok(await page.locator("#overview-map-canvas").isVisible());
    await assertAccessible(page, "Overview");
    await page.locator("#theme-toggle").click();
    await page.waitForTimeout(260);
    await assertAccessible(page, "Overview light");
    await page.locator("#theme-toggle").click();
    await page.waitForTimeout(260);
    await screenshot(page, "01-overview.png");

    await page.getByRole("link", { name: "Lexicon", exact: true }).click();
    await page.locator(".term-table tbody tr").first().waitFor();
    await assertQuietDashboard(page, "Lexicon");
    assert.ok((await page.locator(".term-table tbody tr").count()) > 0);
    const termSearch = page.locator("#lexicon-search");
    await termSearch.fill("thorough verifiable");
    await page.waitForResponse(
      (response) => response.url().includes("/api/v1/terms") && response.url().includes("q=")
    );
    await page.waitForTimeout(300);
    assert.ok((await page.locator(".term-table tbody tr").count()) > 0);
    await page.getByRole("button", { name: "Open rigorous", exact: true }).first().click();
    await page.locator("#word-sheet.is-open").waitFor();
    await page.waitForFunction(
      () => document.querySelector("#sheet-term")?.textContent?.trim() === "rigorous"
    );
    assert.equal((await page.locator("#sheet-term").textContent()).trim(), "rigorous");
    assert.ok((await page.locator(".token-box").textContent()).trim().length > 20);
    assert.ok((await page.locator(".sheet-body .revision-meta").count()) > 0);
    await page.getByRole("heading", { name: "Use timeline" }).waitFor();
    assert.ok(await page.locator(".timeline-chart").isVisible());
    assert.ok(await page.getByRole("heading", { name: "Pragmatics" }).isVisible());
    assert.ok(await page.getByRole("heading", { name: "Morphology" }).isVisible());
    await page.getByRole("heading", { name: "Classes", exact: true }).waitFor();
    const assignResponse = page.waitForResponse(
      (response) =>
        response.url().includes("/api/v1/taxonomy/assign") &&
        response.request().method() === "POST"
    );
    await page.locator(".taxonomy-select").first().selectOption({ label: "Animal" });
    await page.getByRole("button", { name: "Assign", exact: true }).click();
    await assignResponse;
    await page.locator(".taxonomy-chip").filter({ hasText: "Animal" }).first().waitFor();
    assert.ok(await page.getByText(/Stem hint:/).isVisible());
    assert.ok((await page.locator(".pragma-row").count()) >= 2);
    await page.locator("#sheet-definition").fill("a strict, repeatable check of a change");
    const saveDefinition = page.waitForResponse((response) =>
      response.url().includes("/api/v1/define")
    );
    await page.getByRole("button", { name: "Save meaning", exact: true }).click();
    await saveDefinition;
    await page.waitForFunction(
      () => document.querySelector("#sheet-term")?.textContent?.trim() === "rigorous"
    );
    const afterDefinition = await page.evaluate(async () =>
      (await fetch("/api/v1/term?owner=demo&scope=human&term=rigorous")).json()
    );
    assert.equal(
      afterDefinition.senses[0].definition,
      "a strict, repeatable check of a change"
    );
    assert.ok(afterDefinition.senses[0].revisions.length > 1);
    await screenshot(page, "02-word.png");
    await page.getByRole("heading", { name: "Pragmatics" }).scrollIntoViewIfNeeded();
    await screenshot(page, "02b-word-pragmatics.png");
    await page.getByRole("heading", { name: "Morphology" }).scrollIntoViewIfNeeded();
    await screenshot(page, "02c-word-morphology.png");
    await page.getByRole("button", { name: "Close word ledger" }).click();

    await page.getByRole("link", { name: "Map", exact: true }).click();
    await page.locator("#map-canvas").waitFor();
    await assertQuietDashboard(page, "Map");
    const canvasBytes = await page.evaluate(() => document.querySelector("#map-canvas").toDataURL().length);
    assert.ok(canvasBytes > 5000, "map canvas is blank");
    await page.locator(".map-index summary").click();
    assert.ok(await page.locator(".cell-list button").first().isVisible());
    assert.ok(await page.getByRole("heading", { name: "Class overlay" }).isVisible());
    assert.ok((await page.locator(".taxonomy-legend .taxonomy-row").count()) >= 3);
    assert.ok(await page.locator("#map-classes-toggle").isVisible());
    await page.locator("#map-classes-toggle").click();
    assert.equal(await page.locator("#map-classes-toggle").getAttribute("aria-pressed"), "false");
    await page.locator("#map-classes-toggle").click();
    assert.equal(await page.locator("#map-classes-toggle").getAttribute("aria-pressed"), "true");
    await screenshot(page, "03-map.png");

    const beforeGrid = await page.evaluate(async () =>
      (await fetch("/api/v1/grid?owner=demo&scope=human")).json()
    );
    const beforeCell = beforeGrid.nodes.find((node) => node.norm === "rigorous");
    assert.ok(beforeCell, "the demo grid should contain rigorous");
    const changed = await page.evaluate(async () => {
      const response = await fetch("/api/v1/define", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          owner: "demo",
          scope: "human",
          term: "rigorous",
          definition: "a different meaning about weather and launch windows",
          mode: "update",
        }),
      });
      return response.status;
    });
    assert.equal(changed, 201);
    for (const term of ["zephyr", "quasar", "nimbus"]) {
      const added = await page.evaluate(async (name) => {
        const response = await fetch("/api/v1/define", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            owner: "demo",
            scope: "human",
            term: name,
            definition: `a new ${name} term for the browser smoke test`,
            mode: "new",
          }),
        });
        return response.status;
      }, term);
      assert.equal(added, 201);
    }
    const reflowResponse = page.waitForResponse(
      (response) => response.url().includes("/api/v1/grid") && response.request().method() === "GET"
    );
    await page.getByRole("button", { name: "Reflow", exact: true }).click();
    await reflowResponse;
    await page.waitForTimeout(180);
    await screenshot(page, "03b-map-moving.png");
    await page.waitForTimeout(700);
    await screenshot(page, "03c-map-settled.png");
    const afterGrid = await page.evaluate(async () =>
      (await fetch("/api/v1/grid?owner=demo&scope=human")).json()
    );
    const afterCell = afterGrid.nodes.find((node) => node.norm === "rigorous");
    assert.ok(
      beforeCell.column !== afterCell.column || beforeCell.row !== afterCell.row,
      "a changed definition should move the word on the grid"
    );
    assert.equal(await page.locator("#map-words").textContent(), String(afterGrid.count));
    assert.equal(
      await page.locator("#map-dimensions").textContent(),
      `${afterGrid.width} × ${afterGrid.height}`
    );
    assert.equal(await page.locator("#map-cell-list button").count(), afterGrid.count);

    await page.getByRole("link", { name: "Semantics", exact: true }).click();
    await page.locator(".ontology-page").waitFor();
    await assertQuietDashboard(page, "Semantics");
    const semanticsText = await page.locator(".ontology-page").textContent();
    assert.ok(semanticsText.includes("Classes and mappings"));
    assert.ok(semanticsText.includes("SHACL rules"));
    await page.locator("#ontology-query").waitFor();
    await page.getByRole("button", { name: "Run query" }).click();
    await page.locator(".ontology-query-result .term-table").waitFor();
    assert.ok(
      (await page.locator(".ontology-query-result tbody tr").count()) > 0,
      "SPARQL default query returned no rows"
    );
    await screenshot(page, "04-semantics.png");

    await page.getByRole("link", { name: "Translate", exact: true }).click();
    await page.locator("#translate-text").waitFor();
    await assertQuietDashboard(page, "Translate");
    assert.equal(await page.locator("#translate-owner").inputValue(), "demo-peer");
    await page.locator("#translate-text").fill("Use gabagoo to clear the backlog.");
    await page.locator("#translate-submit").click();
    await page.locator(".translation-output").waitFor();
    const translated = (await page.locator(".translation-output").textContent()).toLowerCase();
    assert.ok(translated.includes("blorp"), `translation was ${translated}`);
    assert.ok((await page.locator(".mapping").count()) > 0);
    await screenshot(page, "04-translate.png");

    await page.getByRole("link", { name: "Bridge", exact: true }).click();
    await page.locator("#credential-form").waitFor();
    await assertQuietDashboard(page, "Bridge");
    assert.ok(await page.getByRole("heading", { name: "Background bot" }).isVisible());
    assert.ok(await page.getByText(/durable SQLite inbox/).isVisible());
    assert.ok(await page.getByRole("heading", { name: "Agent mesh" }).isVisible());
    await assertAccessible(page, "Bridge");
    await page.locator("#credential-model").fill("qa-model");
    await page.locator("#credential-label").fill("UI smoke");
    await page.locator("#credential-submit").click();
    await page.locator("#token-dialog").waitFor();
    assert.equal((await page.locator("#token-dialog-title").textContent()).trim(), "Agent token issued");
    assert.ok((await page.locator("#token-value").textContent()).startsWith("atl_a_"));
    await page.getByRole("button", { name: "Close token" }).click();

    await page.locator("#capture-open").click();
    await page.locator("#capture-text").fill("A QA message stored from the interface.");
    assert.equal(await page.locator("#capture-extract").isDisabled(), true);
    await page.locator("#capture-submit").click();
    await page.locator("#capture-dialog").waitFor({ state: "hidden" });
    await page.getByText(/Stored \d+ term/).waitFor();

    const mobile = await browser.newContext({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
    });
    const mobilePage = await mobile.newPage();
    mobilePage.on("console", (message) => {
      if (message.type() === "error") failures.push(`mobile console: ${message.text()}`);
    });
    mobilePage.on("pageerror", (error) => failures.push(`mobile pageerror: ${error.message}`));
    await mobilePage.goto(base, { waitUntil: "domcontentloaded" });
    await mobilePage.getByRole("heading", { name: /Overview/ }).waitFor();
    assert.ok(await mobilePage.locator(".rail").isVisible());
    assert.ok(await mobilePage.locator(".mobile-brand").isVisible());
    assert.equal(await mobilePage.locator(".rail-link").count(), 6);
    for (const name of ["Overview", "Lexicon", "Map", "Semantics", "Translate", "Bridge"]) {
      assert.ok(
        await mobilePage.getByRole("link", { name, exact: true }).isVisible(),
        `mobile navigation is missing ${name}`
      );
    }
    const overflow = await mobilePage.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1
    );
    assert.equal(overflow, false, "mobile overview overflows horizontally");
    await mobilePage.locator("#theme-toggle").click();
    await mobilePage.waitForTimeout(260);
    await assertAccessible(mobilePage, "Mobile light");
    await mobilePage.locator("#theme-toggle").click();
    await mobilePage.waitForTimeout(260);
    await screenshot(mobilePage, "05-mobile-overview.png");

    await mobilePage.getByRole("link", { name: "Lexicon", exact: true }).click();
    await mobilePage.locator(".term-table tbody tr").first().waitFor();
    const tableOverflow = await mobilePage
      .locator(".table-wrap")
      .evaluate((element) => element.scrollWidth > element.clientWidth + 1);
    assert.equal(tableOverflow, false, "mobile lexicon table overflows horizontally");
    await screenshot(mobilePage, "06-mobile-lexicon.png");

    for (const [width, height, name, touch] of [
      [360, 780, "07-narrow-overview.png", true],
      [720, 900, "08-zoom-equivalent.png", false],
    ]) {
      const layout = await browser.newContext({
        viewport: { width, height },
        isMobile: touch,
        hasTouch: touch,
      });
      const layoutPage = await layout.newPage();
      layoutPage.on("console", (message) => {
        if (message.type() === "error") failures.push(`${name} console: ${message.text()}`);
      });
      layoutPage.on("pageerror", (error) => failures.push(`${name} pageerror: ${error.message}`));
      await layoutPage.goto(base, { waitUntil: "domcontentloaded" });
      await layoutPage.getByRole("heading", { name: /Overview/ }).waitFor();
      assert.equal(await layoutPage.locator(".rail-link").count(), 6);
      const layoutOverflow = await layoutPage.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 1
      );
      assert.equal(layoutOverflow, false, `${name} overflows horizontally`);
      await screenshot(layoutPage, name);
      await layout.close();
    }

    if (failures.length) {
      throw new Error(`Browser failures:\n${failures.join("\n")}`);
    }
    console.log("UI_SMOKE_OK");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
