const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
const MOTION_KEY = "atwintology.motion";

function readMotion() {
  try {
    return localStorage.getItem(MOTION_KEY);
  } catch {
    return null;
  }
}

function writeMotion(value) {
  try {
    localStorage.setItem(MOTION_KEY, value);
  } catch {
    /* Private browsing: keep in-memory state only. */
  }
}

const storedMotion = readMotion();
const motion = {
  paused: storedMotion === "off" ? true : storedMotion === "on" ? false : motionQuery.matches,
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function trackVisibility(target, onChange) {
  if (!target) return;
  if (!("IntersectionObserver" in window)) {
    onChange(true);
    return;
  }
  const observer = new IntersectionObserver(
    (entries) => onChange(entries.some((entry) => entry.isIntersecting)),
    { threshold: 0.15 },
  );
  observer.observe(target);
}

/* --------------------------------------------------------------------------
   Header motion toggle & mobile nav
   -------------------------------------------------------------------------- */

function setupMotion() {
  const button = document.getElementById("motion-toggle");
  if (!button) return;
  const apply = () => {
    button.setAttribute("aria-pressed", String(!motion.paused));
    button.title = motion.paused ? "Play motion" : "Pause motion";
  };
  apply();
  button.addEventListener("click", () => {
    motion.paused = !motion.paused;
    writeMotion(motion.paused ? "off" : "on");
    apply();
  });
  motionQuery.addEventListener?.("change", (event) => {
    if (readMotion() === null) {
      motion.paused = event.matches;
      apply();
    }
  });
}

function setupNav() {
  const toggle = document.getElementById("nav-toggle");
  const panel = document.getElementById("mobile-nav");
  if (!toggle || !panel) return;
  const setOpen = (open) => {
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    toggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    document.body.classList.toggle("nav-open", open);
  };
  toggle.addEventListener("click", () => setOpen(panel.hidden));
  panel.addEventListener("click", (event) => {
    if (event.target.closest("a")) setOpen(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden) setOpen(false);
  });
  window.addEventListener("resize", () => {
    if (window.innerWidth > 780) setOpen(false);
  });
}

/* --------------------------------------------------------------------------
   Two-Runs Interactive Step-Through
   -------------------------------------------------------------------------- */

function setupTwoRuns() {
  const root = document.getElementById("two-runs");
  const prevBtn = document.getElementById("runs-prev");
  const nextBtn = document.getElementById("runs-next");
  const label = document.getElementById("runs-step-label");
  if (!root) return;

  const rows = Array.from(root.querySelectorAll("[data-run-step]"));
  if (!rows.length) return;

  const MAX_STEP = 6;
  let step = motion.paused ? MAX_STEP : 1;
  let visible = true;
  let manualOverride = false;

  trackVisibility(root, (value) => {
    visible = value;
  });

  const apply = () => {
    rows.forEach((row) => {
      const rowStep = Number(row.dataset.runStep);
      row.classList.toggle("is-live", rowStep === step);
    });
    if (label) {
      label.textContent = `Step ${step} / ${MAX_STEP}`;
    }
  };

  prevBtn?.addEventListener("click", () => {
    manualOverride = true;
    step = step <= 1 ? MAX_STEP : step - 1;
    apply();
  });

  nextBtn?.addEventListener("click", () => {
    manualOverride = true;
    step = step >= MAX_STEP ? 1 : step + 1;
    apply();
  });

  apply();
  window.setInterval(() => {
    if (motion.paused || !visible || manualOverride) return;
    step = step >= MAX_STEP ? 1 : step + 1;
    apply();
  }, 2800);
}

/* --------------------------------------------------------------------------
   Interactive Semantic Plate <-> Word Ledger
   -------------------------------------------------------------------------- */

const LEXICON = [
  {
    word: "safe",
    lane: "collated · human + agents",
    uses: 14,
    window: "Dec 23 · 14:02 → 14:12",
    definition: "reversible, zero data loss, covered by tests",
    revisions: [
      { text: "covered by tests", meta: "you · 14:01" },
      { text: "reversible + covered by tests", meta: "atlas · 14:02" },
      { text: "no data loss", meta: "other · 14:08" },
      { text: "reversible, zero data loss, covered by tests", meta: "you · 14:12" },
    ],
    bars: [1, 1, 2, 1, 3, 1, 0, 2, 1, 1, 4, 1, 2, 0, 1, 3, 1, 1, 2, 1, 0, 1, 4, 1, 2, 1, 0, 1, 2, 1],
  },
  {
    word: "ship",
    lane: "human lane · confirmed",
    uses: 22,
    window: "Dec 19 · 09:15 → Dec 23 · 13:40",
    definition: "CI green, changelog updated, tagged release",
    revisions: [
      { text: "merged to main", meta: "atlas · Dec 19" },
      { text: "CI green and merged to main", meta: "you · Dec 21" },
      { text: "CI green, changelog updated, tagged release", meta: "you · Dec 23" },
    ],
    bars: [0, 2, 1, 1, 0, 3, 2, 1, 0, 1, 2, 4, 1, 1, 0, 2, 3, 2, 1, 0, 2, 3, 1, 2, 1, 0, 2, 4, 3, 2],
  },
  {
    word: "trace",
    lane: "collated · 2 senses",
    uses: 18,
    window: "Dec 20 · 11:04 → Dec 23 · 12:55",
    definition: "the recorded path of a single local agent run, with timestamps",
    revisions: [
      { text: "distributed OpenTelemetry span", meta: "other · Dec 20" },
      { text: "the recorded path of a run", meta: "you · Dec 21" },
      { text: "the recorded path of a single local agent run, with timestamps", meta: "you · Dec 23" },
    ],
    bars: [1, 0, 1, 2, 2, 1, 0, 3, 2, 1, 1, 0, 2, 3, 2, 1, 1, 0, 1, 2, 3, 2, 1, 0, 2, 1, 3, 2, 1, 2],
  },
  {
    word: "clean",
    lane: "human lane · confirmed",
    uses: 11,
    window: "Dec 21 · 16:20 → Dec 23 · 11:08",
    definition: "zero unused code, no speculative flags, passes lint and pytest",
    revisions: [
      { text: "formatted with ruff", meta: "atlas · Dec 21" },
      { text: "zero unused code, no speculative flags, passes lint and pytest", meta: "you · Dec 23" },
    ],
    bars: [0, 0, 1, 0, 1, 2, 1, 0, 0, 1, 1, 0, 2, 1, 0, 1, 1, 0, 2, 1, 0, 0, 1, 2, 1, 1, 0, 1, 2, 1],
  },
  {
    word: "done",
    lane: "human lane · confirmed",
    uses: 19,
    window: "Dec 18 · 10:12 → Dec 23 · 14:05",
    definition: "verified against the running process, not just compiled",
    revisions: [
      { text: "code written and unit tests pass", meta: "atlas · Dec 18" },
      { text: "verified against the running process, not just compiled", meta: "you · Dec 22" },
    ],
    bars: [2, 1, 0, 1, 2, 3, 1, 1, 0, 2, 2, 1, 3, 1, 0, 2, 1, 2, 3, 1, 0, 1, 2, 2, 1, 3, 1, 2, 1, 2],
  },
  {
    word: "rollback",
    lane: "collated · human + agents",
    uses: 9,
    window: "Dec 22 · 08:40 → Dec 23 · 14:04",
    definition: "reversible schema step tested on a snapshot before deploy",
    revisions: [
      { text: "git revert commit", meta: "other · Dec 22" },
      { text: "reversible schema step tested on a snapshot before deploy", meta: "atlas · Dec 23" },
    ],
    bars: [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 2, 1, 0, 0, 1, 1, 0, 1, 0, 2, 1, 0, 1, 1, 0, 2, 1, 1],
  },
  {
    word: "scope",
    lane: "human lane · confirmed",
    uses: 12,
    window: "Dec 20 · 15:10 → Dec 23 · 10:30",
    definition: "only the files and callers required for the current ticket",
    revisions: [
      { text: "target directory", meta: "atlas · Dec 20" },
      { text: "only the files and callers required for the current ticket", meta: "you · Dec 22" },
    ],
    bars: [1, 0, 1, 1, 0, 2, 1, 0, 1, 1, 0, 2, 1, 1, 0, 1, 2, 1, 0, 1, 1, 0, 2, 1, 1, 0, 1, 2, 1, 1],
  },
  {
    word: "review",
    lane: "collated · human + agents",
    uses: 15,
    window: "Dec 19 · 14:00 → Dec 23 · 13:18",
    definition: "check diff against callers, failure paths, and live output",
    revisions: [
      { text: "style and lint check", meta: "other · Dec 19" },
      { text: "check diff against callers, failure paths, and live output", meta: "you · Dec 22" },
    ],
    bars: [1, 1, 0, 2, 1, 1, 2, 0, 1, 2, 1, 1, 0, 2, 2, 1, 0, 1, 2, 1, 2, 0, 1, 2, 1, 1, 2, 1, 1, 2],
  },
  {
    word: "tunnel",
    lane: "collated · clarified",
    uses: 7,
    window: "Dec 22 · 17:45 → Dec 23 · 12:10",
    definition: "private agent vocabulary that bypasses the shared owner feed",
    revisions: [
      { text: "encrypted network path", meta: "other · Dec 22" },
      { text: "private agent vocabulary that bypasses the shared owner feed", meta: "you · Dec 23" },
    ],
    bars: [0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0, 1, 2, 1],
  },
  {
    word: "handoff",
    lane: "collated · human + agents",
    uses: 10,
    window: "Dec 21 · 12:00 → Dec 23 · 13:50",
    definition: "transferring a task with cursor state, open risks, and verified evidence",
    revisions: [
      { text: "short summary message", meta: "atlas · Dec 21" },
      { text: "transferring a task with cursor state, open risks, and verified evidence", meta: "you · Dec 23" },
    ],
    bars: [0, 1, 0, 1, 1, 0, 1, 2, 0, 1, 0, 1, 1, 0, 2, 1, 0, 1, 1, 0, 1, 2, 1, 0, 1, 1, 0, 1, 2, 1],
  },
  {
    word: "stale",
    lane: "agent lane · protocol",
    uses: 13,
    window: "Dec 21 · 09:30 → Dec 23 · 14:08",
    definition: "agent cursor behind latest_seq; writes refused with HTTP 409",
    revisions: [
      { text: "older than 1 hour", meta: "other · Dec 21" },
      { text: "agent cursor behind latest_seq; writes refused with HTTP 409", meta: "atlas · Dec 23" },
    ],
    bars: [0, 1, 1, 0, 2, 1, 0, 1, 1, 2, 0, 1, 1, 0, 2, 1, 1, 0, 1, 2, 1, 0, 1, 1, 2, 0, 1, 2, 1, 2],
  },
  {
    word: "cursor",
    lane: "agent lane · protocol",
    uses: 16,
    window: "Dec 20 · 10:00 → Dec 23 · 14:12",
    definition: "last acknowledged owner-feed sequence number for a given agent id",
    revisions: [
      { text: "database pagination token", meta: "atlas · Dec 20" },
      { text: "last acknowledged owner-feed sequence number for a given agent id", meta: "atlas · Dec 23" },
    ],
    bars: [1, 1, 1, 0, 2, 1, 1, 0, 2, 2, 1, 1, 0, 2, 1, 2, 1, 0, 1, 2, 2, 1, 0, 2, 1, 2, 1, 2, 1, 2],
  },
  {
    word: "lane",
    lane: "human lane · confirmed",
    uses: 8,
    window: "Dec 22 · 11:20 → Dec 23 · 12:40",
    definition: "isolated write namespace (human:<owner> or agent:<owner>:<model>)",
    revisions: [
      { text: "separate database table", meta: "other · Dec 22" },
      { text: "isolated write namespace (human:<owner> or agent:<owner>:<model>)", meta: "you · Dec 23" },
    ],
    bars: [0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 1, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0, 1, 1, 0, 1, 1, 0, 1, 1],
  },
  {
    word: "sense",
    lane: "collated · human + agents",
    uses: 9,
    window: "Dec 21 · 13:45 → Dec 23 · 11:50",
    definition: "a distinct meaning of a term with its own revision history and vector",
    revisions: [
      { text: "synonym entry", meta: "other · Dec 21" },
      { text: "a distinct meaning of a term with its own revision history and vector", meta: "you · Dec 23" },
    ],
    bars: [0, 1, 0, 0, 1, 1, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1, 1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 1, 1, 1],
  },
  {
    word: "drift",
    lane: "collated · human + agents",
    uses: 11,
    window: "Dec 20 · 18:05 → Dec 23 · 13:22",
    definition: "silent divergence between what two agents mean by the same term",
    revisions: [
      { text: "embedding cosine shift", meta: "atlas · Dec 20" },
      { text: "silent divergence between what two agents mean by the same term", meta: "you · Dec 23" },
    ],
    bars: [0, 1, 1, 0, 1, 1, 2, 0, 1, 0, 1, 1, 0, 2, 1, 0, 1, 1, 0, 2, 1, 0, 1, 1, 1, 0, 2, 1, 1, 1],
  },
  {
    word: "clarify",
    lane: "human lane · confirmed",
    uses: 6,
    window: "Dec 22 · 19:00 → Dec 23 · 12:05",
    definition: "explicit human decision marking near-duplicate terms as same or different",
    revisions: [
      { text: "auto-merge close vectors", meta: "other · Dec 22" },
      { text: "explicit human decision marking near-duplicate terms as same or different", meta: "you · Dec 23" },
    ],
    bars: [0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 1, 0, 1, 0, 0, 1, 0, 0, 1, 0, 1, 0, 0, 1, 0, 1, 1, 1, 1],
  },
];

const PLATE_SIZES = {
  0: { cols: 1, rows: 1, label: "1 × 1 · one word" },
  2: { cols: 2, rows: 2, label: "2 × 2 · four words" },
  4: { cols: 3, rows: 3, label: "3 × 3 · nine words" },
  6: { cols: 4, rows: 4, label: "4 × 4 · sixteen words" },
};

function setupLedgerAndMap() {
  const grid = document.getElementById("semantic-grid");
  const sizeCaption = document.getElementById("map-caption-size");
  const sizeButtons = Array.from(document.querySelectorAll("[data-plate-size]"));

  const wordTitle = document.getElementById("word-title");
  const wordUses = document.getElementById("word-uses");
  const wordWindow = document.getElementById("word-window");
  const wordDefinition = document.getElementById("word-definition");
  const wordRevisions = document.getElementById("word-revisions");
  const wordLane = document.getElementById("word-lane-badge");
  const timelineUses = document.getElementById("timeline-uses");
  const wordBars = document.getElementById("word-bars");

  if (!grid || !wordTitle || !wordRevisions || !wordBars) return;

  let activeSizeKey = 4; // 3x3 default
  let selectedWord = "safe";

  const renderLedger = (entry) => {
    wordTitle.textContent = entry.word;
    if (wordUses) wordUses.textContent = `${entry.uses} uses`;
    if (timelineUses) timelineUses.textContent = `${entry.uses} uses`;
    if (wordWindow) wordWindow.textContent = entry.window;
    if (wordDefinition) wordDefinition.textContent = entry.definition;
    if (wordLane) wordLane.textContent = entry.lane;

    wordRevisions.replaceChildren();
    entry.revisions.forEach((rev, idx) => {
      const isCurrent = idx === entry.revisions.length - 1;
      const row = el("div", `revision-row${isCurrent ? " is-current" : ""}`);
      row.append(
        el("span", "rev-index", String(idx + 1).padStart(2, "0")),
        el("span", "rev-text", rev.text),
        el("span", "rev-meta", rev.meta),
      );
      wordRevisions.append(row);
    });

    wordBars.replaceChildren();
    entry.bars.forEach((height) => {
      const bar = el("span", "bar");
      bar.style.height = `${Math.max(3, height * 10)}px`;
      if (height > 0) bar.classList.add("is-on");
      wordBars.append(bar);
    });
  };

  const renderGrid = () => {
    const spec = PLATE_SIZES[activeSizeKey] || PLATE_SIZES[4];
    const count = spec.cols * spec.rows;
    const visibleWords = LEXICON.slice(0, count);

    if (!visibleWords.some((item) => item.word === selectedWord)) {
      selectedWord = visibleWords[0].word;
    }

    grid.style.gridTemplateColumns = `repeat(${spec.cols}, minmax(0, 1fr))`;
    grid.replaceChildren();

    visibleWords.forEach((entry) => {
      const isSelected = entry.word === selectedWord;
      const cell = el("button", `grid-cell${isSelected ? " is-selected" : ""}`);
      cell.type = "button";
      cell.setAttribute("aria-pressed", String(isSelected));
      cell.append(
        el("span", "grid-cell-word", entry.word),
        el("span", "grid-cell-meta", `${entry.uses} uses`),
      );
      cell.addEventListener("click", () => {
        selectedWord = entry.word;
        renderGrid();
      });
      grid.append(cell);
    });

    if (sizeCaption) {
      sizeCaption.textContent = spec.label;
    }

    const currentEntry = visibleWords.find((item) => item.word === selectedWord) || visibleWords[0];
    renderLedger(currentEntry);
  };

  sizeButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      activeSizeKey = Number(btn.dataset.plateSize);
      sizeButtons.forEach((b) => b.classList.toggle("is-active", b === btn));
      renderGrid();
    });
  });

  renderGrid();
}

/* --------------------------------------------------------------------------
   Tabbed Install & Connect Terminal
   -------------------------------------------------------------------------- */

const INSTALL_TABS = {
  cli: {
    lines: [
      "git clone https://github.com/oldpengwin/ATWINtology.git",
      "cd ATWINtology && python -m pip install -e .",
      "atwintology demo --owner demo && atwintology serve --open",
    ],
    note: "Clones the repo, installs the atwintology CLI, seeds a removable demo ledger, and opens the local UI on 127.0.0.1:8755.",
  },
  skill: {
    lines: [
      "atwintology install-skill --target .",
      "atwintology token create --owner alex --model claude-opus --label \"coding agent\"",
    ],
    note: "Writes ./atwintology/SKILL.md for Claude Code, Cursor, or Codex and issues a scoped token that can only write its own model lane.",
  },
  cordis: {
    lines: [
      "atwintology serve",
      "# In Cordis: enable integrations/dsh-atwintology",
      "# Injects bounded delta before each turn + captures both lanes after turn",
    ],
    note: "First-party host adapter: pre-turn delta injection, post-turn async capture, and 5 native tools (look, search, sync, define, act).",
  },
  api: {
    lines: [
      "curl -s http://127.0.0.1:8755/api/v1/language/updates?owner=alex&since=0",
      "curl -s -X POST http://127.0.0.1:8755/api/v1/ingest \\",
      "  -H \"Content-Type: application/json\" \\",
      "  -d '{\"owner\":\"alex\",\"text\":\"Make the migration safe.\",\"async\":true}'",
    ],
    note: "Loopback HTTP API with cursor-gated writes (409 on stale cursor) and durable 202 async write-behind receipts.",
  },
};

function setupInstallTabs() {
  const tabs = Array.from(document.querySelectorAll("[data-install-tab]"));
  const codeEl = document.getElementById("install-command");
  const noteEl = document.getElementById("install-tab-note");
  const copyBtn = document.getElementById("copy-command");
  if (!tabs.length || !codeEl) return;

  let activeKey = "cli";

  const renderTab = (key) => {
    const spec = INSTALL_TABS[key] || INSTALL_TABS.cli;
    activeKey = key;

    codeEl.replaceChildren();
    spec.lines.forEach((line, idx) => {
      if (!line.startsWith("#")) {
        codeEl.append(el("span", "prompt", "$ "));
      }
      codeEl.append(document.createTextNode(line));
      if (idx < spec.lines.length - 1) {
        codeEl.append(document.createTextNode("\n"));
      }
    });

    if (noteEl) {
      noteEl.textContent = spec.note;
    }

    tabs.forEach((tab) => {
      const selected = tab.dataset.installTab === key;
      tab.classList.toggle("is-active", selected);
      tab.setAttribute("aria-selected", String(selected));
    });
  };

  tabs.forEach((tab) => {
    tab.addEventListener("click", () => renderTab(tab.dataset.installTab));
  });

  copyBtn?.addEventListener("click", async () => {
    const spec = INSTALL_TABS[activeKey] || INSTALL_TABS.cli;
    const raw = spec.lines.filter((line) => !line.startsWith("#")).join("\n");
    const original = copyBtn.textContent;
    try {
      await navigator.clipboard.writeText(raw);
      copyBtn.textContent = "Copied";
    } catch {
      copyBtn.textContent = "Copy failed";
    }
    window.setTimeout(() => {
      copyBtn.textContent = original;
    }, 1600);
  });

  renderTab("cli");
}

function init() {
  setupMotion();
  setupNav();
  setupTwoRuns();
  setupLedgerAndMap();
  setupInstallTabs();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
