import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import fs from "node:fs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const base = process.env.SITE_URL || "http://127.0.0.1:8124/";
const artifacts = process.env.UI_ARTIFACTS || "tests/ui/artifacts";
fs.mkdirSync(artifacts, { recursive: true });

function chrome() {
  return [
    process.env.CHROME_PATH,
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  ].find((candidate) => candidate && fs.existsSync(candidate));
}

const browser = await chromium.launch({
  headless: true,
  executablePath: chrome(),
  args: ["--disable-gpu", "--no-sandbox"],
});
const errors = [];
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(`console: ${message.text()}`);
  });
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`));
  await page.goto(base, { waitUntil: "networkidle" });

  const eye = await page.locator("#atwin-companion").evaluate((companion) => {
    const rect = companion.querySelector(".atwin-eye-shape rect");
    const bubble = companion.querySelector("#atwin-bubble");
    return {
      width: companion.getBoundingClientRect().width,
      eyeFill: rect.getAttribute("fill"),
      scanPattern: rect.getAttribute("fill")?.includes("atwin-scan"),
      bubble: bubble.textContent,
      fixed: getComputedStyle(companion).position,
    };
  });
  assert.equal(eye.fixed, "fixed");
  assert.ok(eye.width > 260, `eyes are too small: ${eye.width}`);
  assert.ok(eye.scanPattern);
  assert.equal(eye.eyeFill, "url(#atwin-scan)");
  await page.screenshot({ path: path.join(artifacts, "site-home.png") });

  const hits = await page.evaluate(async () => {
    const first = await window.AtwinLLM.retrieve("What is ATWINtology?");
    const gate = await window.AtwinLLM.retrieve("How does the 409 gate work?");
    const install = await window.AtwinLLM.retrieve("How do I set up an agent?");
    return {
      first: first.map((item) => item.title),
      gate: gate.map((item) => item.title),
      install: install.map((item) => item.title),
    };
  });
  console.log("retrieve", JSON.stringify(hits));
  assert.ok(hits.first.some((title) => /What is ATWINtology\?/.test(title)));
  assert.ok(hits.gate.length > 0);
  assert.ok(hits.install.some((title) => /How do I install an agent\?/.test(title)));

  const direct = await page.evaluate(async () => {
    const rdf = await window.AtwinLLM.answer("Do I need RDF?");
    const lanes = await window.AtwinLLM.answer("What are lanes?");
    const gate = await window.AtwinLLM.answer("How does the 409 gate work?");
    const guess = await window.AtwinLLM.answer("Why do agents guess?");
    const does = await window.AtwinLLM.answer("What does it do?");
    const cursor = await window.AtwinLLM.answer("What happens if an agent writes from an old cursor?");
    return { rdf, lanes, gate, guess, does, cursor };
  });
  assert.equal(direct.rdf.mode, "exact");
  assert.match(direct.rdf.answer, /^No\./);
  assert.equal(direct.lanes.mode, "exact");
  assert.match(direct.lanes.answer, /human:<owner>/);
  assert.equal(direct.gate.mode, "exact");
  assert.match(direct.gate.answer, /409/);
  assert.equal(direct.guess.mode, "exact");
  assert.match(direct.guess.answer, /guesses from its own private context/);
  assert.equal(direct.does.mode, "faq");
  assert.match(direct.does.answer, /local-first shared dictionary/);
  assert.equal(direct.cursor.mode, "faq");
  assert.match(direct.cursor.answer, /stale/);

  await page.locator("#atwin-launcher").click();
  await page.locator("#atwin-chat.is-open").waitFor();
  await page.evaluate(() => {
    window.AtwinLLM.answer = async (question, options) => {
      options.onStatus?.("Stub model");
      options.onToken?.("A short ");
      options.onToken?.("grounded answer.");
      return { answer: "A short grounded answer.", mode: "llm" };
    };
  });
  await page.locator("#atwin-input").fill("What is the 409 gate?");
  await page.locator("#atwin-send").click();
  await page.locator(".atwin-message-assistant").last().waitFor();
  await page.waitForFunction(() => document.querySelector(".atwin-message-assistant:last-child")?.textContent === "A short grounded answer.");
  assert.equal(await page.locator(".atwin-message-user").last().textContent(), "What is the 409 gate?");

  await page.evaluate(() => {
    window.AtwinLLM.answer = async () => ({
      answer: "Closest repository excerpt.",
      mode: "excerpts",
      reason: "ungrounded",
    });
  });
  await page.locator("#atwin-input").fill("Do I need RDF?");
  await page.locator("#atwin-send").click();
  await page.waitForFunction(
    () => document.querySelector("#atwin-status")?.textContent === "The local answer was not grounded. Showing the closest repository excerpts."
  );
  assert.ok(await page.locator(".atwin-message-assistant").last().evaluate((node) => node.classList.contains("is-degraded")));
  await page.screenshot({ path: path.join(artifacts, "site-chat.png") });

  await page.locator("#atwin-close").click();
  await page.waitForFunction(() => document.querySelector("#atwin-chat")?.hidden === true);
  await page.locator("#semantics").scrollIntoViewIfNeeded();
  await page.waitForTimeout(450);
  assert.equal(await page.locator("#atwin-bubble").textContent(), "Do I need RDF?");
  await page.screenshot({ path: path.join(artifacts, "site-semantics.png") });

  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 } });
  mobile.on("pageerror", (error) => errors.push(`mobile pageerror: ${error.message}`));
  await mobile.goto(base, { waitUntil: "networkidle" });
  await mobile.locator("#atwin-launcher").click();
  await mobile.locator("#atwin-chat.is-open").waitFor();
  await mobile.waitForTimeout(350);
  assert.ok(await mobile.evaluate(() => document.body.classList.contains("atwin-chat-open")));
  await mobile.screenshot({ path: path.join(artifacts, "site-mobile-chat.png") });
  await mobile.locator("#atwin-close").click();
  await mobile.waitForFunction(() => document.querySelector("#atwin-chat")?.hidden === true);
  await mobile.close();
  assert.equal(errors.length, 0, errors.join("\n"));
  console.log(JSON.stringify({ width: eye.width, bubble: eye.bubble, hits }, null, 2));
} finally {
  await browser.close();
}
