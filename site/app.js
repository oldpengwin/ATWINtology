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
  listeners: new Set(),
  setPaused(next) {
    this.paused = next;
    this.listeners.forEach((fn) => fn(next));
  },
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function trackVisibility(target, onChange, threshold = 0.12) {
  if (!target) return;
  if (!("IntersectionObserver" in window)) {
    onChange(true);
    return;
  }
  const observer = new IntersectionObserver(
    (entries) => onChange(entries.some((entry) => entry.isIntersecting)),
    { threshold },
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
    motion.setPaused(!motion.paused);
    writeMotion(motion.paused ? "off" : "on");
    apply();
  });
  motionQuery.addEventListener?.("change", (event) => {
    if (readMotion() === null) {
      motion.setPaused(event.matches);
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
   1. Ambient Semantic-Mesh Hero Field (Ponytail-style subtle canvas)
   -------------------------------------------------------------------------- */

const FIELD_TOKENS = [
  "safe · #414", "409 sync", "cursor:412", "human:alex", "agent:atlas",
  "FTS5 + RRF", "23 µs gate", "ship · #398", "trace · 2 senses", "clean",
  "done", "rollback", "0.14 ms queue", "WAL · 17 MB", "clarify:Q-19",
  "confirm · #414", "propose · #412", "challenge · #413", "lane:human",
];

function setupHeroField() {
  const canvas = document.getElementById("hero-field");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  let width = 0;
  let height = 0;
  let visible = true;
  let rafId = 0;

  const particles = Array.from({ length: 24 }, (_, idx) => ({
    text: FIELD_TOKENS[idx % FIELD_TOKENS.length],
    x: ((idx * 173) % 100) / 100,
    y: ((idx * 41 + 9) % 88) / 100,
    vx: 0.000018 + (idx % 4) * 0.000007,
    hue: idx % 5 === 0 ? "cyan" : idx % 7 === 0 ? "lav" : idx % 11 === 0 ? "pink" : "dim",
    phase: idx * 0.7,
  }));

  const resize = () => {
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    width = rect.width;
    height = rect.height;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  };

  const renderFrame = (timeMs) => {
    if (!width || !height) return;
    ctx.clearRect(0, 0, width, height);

    // Subtle coordinate grid
    ctx.strokeStyle = "rgba(239, 233, 221, 0.035)";
    ctx.lineWidth = 1;
    const step = 48;
    for (let x = 0; x < width; x += step) {
      ctx.beginPath();
      ctx.moveTo(x + 0.5, 0);
      ctx.lineTo(x + 0.5, height);
      ctx.stroke();
    }
    for (let y = 0; y < height; y += step) {
      ctx.beginPath();
      ctx.moveTo(0, y + 0.5);
      ctx.lineTo(width, y + 0.5);
      ctx.stroke();
    }

    ctx.font = '400 11px "Azeret Mono", Consolas, monospace';
    ctx.textBaseline = "middle";

    for (const p of particles) {
      const px = ((p.x + timeMs * p.vx) % 1.12 - 0.06) * width;
      const py = p.y * height;
      const pulse = 0.65 + 0.35 * Math.sin(timeMs * 0.0012 + p.phase);

      if (p.hue === "cyan") {
        ctx.fillStyle = `rgba(127, 227, 245, ${(0.24 * pulse).toFixed(3)})`;
      } else if (p.hue === "lav") {
        ctx.fillStyle = `rgba(180, 156, 255, ${(0.28 * pulse).toFixed(3)})`;
      } else if (p.hue === "pink") {
        ctx.fillStyle = `rgba(255, 159, 216, ${(0.22 * pulse).toFixed(3)})`;
      } else {
        ctx.fillStyle = `rgba(239, 233, 221, ${(0.12 * pulse).toFixed(3)})`;
      }
      ctx.fillText(p.text, px, py);
    }
  };

  const tick = (now) => {
    renderFrame(now);
    if (!motion.paused && visible) {
      rafId = window.requestAnimationFrame(tick);
    } else {
      rafId = 0;
    }
  };

  const syncLoop = () => {
    if (!motion.paused && visible) {
      if (!rafId) rafId = window.requestAnimationFrame(tick);
    } else {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = 0;
      }
      renderFrame(1200);
    }
  };

  resize();
  renderFrame(1200);
  window.addEventListener("resize", () => {
    resize();
    renderFrame(performance.now());
  });
  trackVisibility(canvas, (isVis) => {
    visible = isVis;
    syncLoop();
  });
  motion.listeners.add(syncLoop);
  syncLoop();
}

/* --------------------------------------------------------------------------
   2. One-Shot ASCII Glyph-Decode Subtitle (Ponytail-inspired)
   -------------------------------------------------------------------------- */

function setupHeroDecode() {
  const target = document.getElementById("hero-decode");
  if (!target || motion.paused) return;
  const finalText = target.dataset.final || target.textContent || "";
  const glyphs = "#+*=%/:~";
  const duration = 520;
  const start = performance.now();

  const frame = (now) => {
    if (motion.paused) {
      target.textContent = finalText;
      return;
    }
    const progress = Math.min(1, (now - start) / duration);
    const revealed = Math.floor(progress * finalText.length);
    let out = "";
    for (let i = 0; i < finalText.length; i += 1) {
      const ch = finalText[i];
      if (i < revealed || ch === " " || ch === ".") {
        out += ch;
      } else {
        out += glyphs[(i + Math.floor(now / 36)) % glyphs.length];
      }
    }
    target.textContent = out;
    if (progress < 1) {
      window.requestAnimationFrame(frame);
    } else {
      target.textContent = finalText;
    }
  };

  window.requestAnimationFrame(frame);
}

/* --------------------------------------------------------------------------
   3. Two-Runs Interactive Step-Through + Agent-POV Moving Word Grid
   -------------------------------------------------------------------------- */

const STEP_CAPTIONS = {
  1: "step 1 · you define safe = covered by tests",
  2: "step 2 · atlas proposes reversible → safe glides toward rollback",
  3: "step 3 · 409 blocks other's stale write (cursor 0 < 412)",
  4: "step 4 · other syncs delta and acks cursor 412",
  5: "step 5 · other challenges: add zero data loss?",
  6: "step 6 · #414 confirmed · safe settles beside rollback & done",
};

const AGENT_GRID_TILES = [
  { id: "safe", word: "safe", badge: "#411 · you", def: "covered by tests", foot: "human lane · baseline" },
  { id: "rollback", word: "rollback", badge: "#410", def: "reversible schema step tested on a snapshot first", foot: "cluster · migration" },
  { id: "ship", word: "ship", badge: "#398", def: "CI green, changelog updated, tagged release", foot: "human lane · confirmed" },
  { id: "done", word: "done", badge: "#405", def: "verified against live process, not just compiled", foot: "human lane · confirmed" },
  { id: "scope", word: "scope", badge: "#395", def: "only the files and callers needed for this ticket", foot: "cluster · boundaries" },
  { id: "trace", word: "trace", badge: "2 senses", def: "recorded path of a local agent run, timestamped", foot: "collated · 2 senses" },
];

// Slot index (0..5) per tile for each step 1..6 (3x2 desktop / 2x3 mobile)
const STEP_LAYOUTS = {
  1: { safe: 0, rollback: 1, ship: 2, done: 3, scope: 4, trace: 5 },
  2: { rollback: 0, safe: 1, ship: 2, done: 3, scope: 4, trace: 5 },
  3: { rollback: 0, safe: 1, ship: 2, done: 3, scope: 4, trace: 5 },
  4: { rollback: 0, safe: 1, ship: 2, done: 3, trace: 4, scope: 5 },
  5: { rollback: 0, scope: 1, ship: 2, done: 3, safe: 4, trace: 5 },
  6: { scope: 0, trace: 1, ship: 2, rollback: 3, safe: 4, done: 5 },
};

const SAFE_STEP_STATE = {
  1: { badge: "#411 · you", def: "covered by tests", foot: "human lane · baseline", cls: "is-focus" },
  2: { badge: "#412 · atlas", def: "reversible + covered by tests", foot: "gliding toward rollback", cls: "is-focus" },
  3: { badge: "409 · blocked", def: "language_sync_required (cursor 0 < 412)", foot: "stale write refused", cls: "is-blocked" },
  4: { badge: "sync · #412", def: "reversible + covered by tests", foot: "other synced cursor 412", cls: "is-focus" },
  5: { badge: "#413 · challenge", def: "reversible, zero data loss, or tested?", foot: "reflowing semantic cluster", cls: "is-focus" },
  6: { badge: "#414 · synced", def: "reversible, zero data loss, covered by tests", foot: "confirmed · settled beside rollback & done", cls: "is-synced" },
};

function setupTwoRuns() {
  const root = document.getElementById("two-runs");
  const prevBtn = document.getElementById("runs-prev");
  const nextBtn = document.getElementById("runs-next");
  const label = document.getElementById("runs-step-label");
  const progressFill = document.getElementById("runs-progress-fill");
  const stageStatus = document.getElementById("stage-status-label");
  const gridStage = document.getElementById("agent-grid-stage");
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

  // Build persistent GPU-positioned word tiles
  const tileMap = new Map();
  if (gridStage) {
    gridStage.replaceChildren();
    AGENT_GRID_TILES.forEach((item) => {
      const tile = el("div", "word-tile");
      tile.dataset.tileId = item.id;

      const top = el("div", "word-tile-top");
      const nameEl = el("span", "word-tile-name", item.word);
      const badgeEl = el("span", "word-tile-badge", item.badge);
      top.append(nameEl, badgeEl);

      const defEl = el("p", "word-tile-def", item.def);
      const footEl = el("div", "word-tile-foot", item.foot);
      tile.append(top, defEl, footEl);

      gridStage.append(tile);
      tileMap.set(item.id, { tile, badgeEl, defEl, footEl });
    });
  }

  const layoutTiles = () => {
    if (!gridStage || !tileMap.size) return;
    const rect = gridStage.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;

    const isMobile = window.innerWidth <= 780;
    const cols = isMobile ? 2 : 3;
    const rowsCount = isMobile ? 3 : 2;
    const gap = 10;
    const cellW = (rect.width - gap * (cols - 1)) / cols;
    const cellH = (rect.height - gap * (rowsCount - 1)) / rowsCount;

    const layout = STEP_LAYOUTS[step] || STEP_LAYOUTS[6];
    const safeState = SAFE_STEP_STATE[step] || SAFE_STEP_STATE[6];

    AGENT_GRID_TILES.forEach((item) => {
      const ref = tileMap.get(item.id);
      if (!ref) return;
      const slot = layout[item.id] ?? 0;
      const col = slot % cols;
      const rowIdx = Math.floor(slot / cols);
      const x = Math.round(col * (cellW + gap));
      const y = Math.round(rowIdx * (cellH + gap));
      ref.tile.style.transform = `translate3d(${x}px, ${y}px, 0)`;

      if (item.id === "safe") {
        ref.badgeEl.textContent = safeState.badge;
        ref.defEl.textContent = safeState.def;
        ref.footEl.textContent = safeState.foot;
        ref.tile.classList.remove("is-focus", "is-blocked", "is-synced");
        ref.tile.classList.add(safeState.cls);
      }
    });
  };

  const apply = () => {
    rows.forEach((row) => {
      const rowStep = Number(row.dataset.runStep);
      row.classList.toggle("is-live", rowStep === step);
    });
    if (label) {
      label.textContent = `Step ${step} / ${MAX_STEP}`;
    }
    if (progressFill) {
      progressFill.style.transform = `scaleX(${(step / MAX_STEP).toFixed(4)})`;
    }
    if (stageStatus) {
      stageStatus.textContent = STEP_CAPTIONS[step] || "";
    }
    layoutTiles();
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

  rows.forEach((row) => {
    row.addEventListener("click", () => {
      const clickedStep = Number(row.dataset.runStep);
      if (clickedStep >= 1 && clickedStep <= MAX_STEP) {
        manualOverride = true;
        step = clickedStep;
        apply();
      }
    });
  });

  window.addEventListener("resize", layoutTiles);

  apply();
  window.setInterval(() => {
    if (motion.paused || !visible || manualOverride) return;
    step = step >= MAX_STEP ? 1 : step + 1;
    apply();
  }, 2600);
}

/* --------------------------------------------------------------------------
   4. Scroll-Triggered Benchmark Bar Reveal
   -------------------------------------------------------------------------- */

function setupBenchReveal() {
  const grid = document.getElementById("bench-grid");
  if (!grid) return;
  if (motion.paused || !("IntersectionObserver" in window)) {
    grid.classList.add("is-visible");
    return;
  }
  const observer = new IntersectionObserver(
    (entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        grid.classList.add("is-visible");
        observer.disconnect();
      }
    },
    { threshold: 0.2 },
  );
  observer.observe(grid);
}

/* --------------------------------------------------------------------------
   5. Interactive Semantic Plate <-> Word Ledger (Stagger + scaleY Bars)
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

  // Create persistent 30 bar nodes so height transitions smoothly via GPU scaleY
  const barNodes = Array.from({ length: 30 }, () => {
    const bar = el("span", "bar");
    wordBars.append(bar);
    return bar;
  });

  let activeSizeKey = 4;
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

    entry.bars.forEach((height, idx) => {
      const bar = barNodes[idx];
      if (!bar) return;
      const scale = height === 0 ? 0.08 : Math.min(1, height / 4);
      bar.style.setProperty("--bar-scale", String(scale));
      bar.classList.toggle("is-on", height > 0);
    });
  };

  const renderGrid = (animateEntrance = false) => {
    const spec = PLATE_SIZES[activeSizeKey] || PLATE_SIZES[4];
    const count = spec.cols * spec.rows;
    const visibleWords = LEXICON.slice(0, count);

    if (!visibleWords.some((item) => item.word === selectedWord)) {
      selectedWord = visibleWords[0].word;
    }

    grid.style.gridTemplateColumns = `repeat(${spec.cols}, minmax(0, 1fr))`;
    grid.replaceChildren();

    visibleWords.forEach((entry, idx) => {
      const isSelected = entry.word === selectedWord;
      const cell = el("button", `grid-cell${isSelected ? " is-selected" : ""}`);
      cell.type = "button";
      cell.setAttribute("aria-pressed", String(isSelected));
      const head = el("div", "grid-cell-head");
      head.append(
        el("span", "grid-cell-word", entry.word),
        el("span", "grid-cell-meta", `${entry.uses} uses`),
      );
      cell.append(
        head,
        el("span", "grid-cell-def", entry.definition),
      );
      if (animateEntrance && !motion.paused) {
        cell.classList.add("is-entering");
        cell.style.transitionDelay = `${Math.min(idx * 18, 220)}ms`;
        window.requestAnimationFrame(() => {
          window.requestAnimationFrame(() => {
            cell.classList.remove("is-entering");
          });
        });
      }
      cell.addEventListener("click", () => {
        selectedWord = entry.word;
        renderGrid(false);
      });
      grid.append(cell);
    });

    if (sizeCaption) {
      sizeCaption.textContent = spec.label;
    }

    const currentEntry = visibleWords.find((item) => item.word === selectedWord) || visibleWords[0];
    renderLedger(currentEntry);
  };

  const autoBtn = document.getElementById("plate-auto-btn");
  let autoGrow = !motion.paused;
  let gridVisible = false;
  const sizeOrder = [0, 2, 4, 6];

  trackVisibility(grid, (vis) => {
    gridVisible = vis;
  });

  const syncAutoBtn = () => {
    if (!autoBtn) return;
    autoBtn.setAttribute("aria-pressed", String(autoGrow));
    autoBtn.classList.toggle("is-active", autoGrow);
  };

  autoBtn?.addEventListener("click", () => {
    autoGrow = !autoGrow;
    syncAutoBtn();
  });

  sizeButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      autoGrow = false;
      syncAutoBtn();
      activeSizeKey = Number(btn.dataset.plateSize);
      sizeButtons.forEach((b) => b.classList.toggle("is-active", b === btn));
      renderGrid(true);
    });
  });

  window.setInterval(() => {
    if (!autoGrow || motion.paused || !gridVisible) return;
    const nextIdx = (sizeOrder.indexOf(activeSizeKey) + 1) % sizeOrder.length;
    activeSizeKey = sizeOrder[nextIdx];
    sizeButtons.forEach((b) => b.classList.toggle("is-active", Number(b.dataset.plateSize) === activeSizeKey));
    renderGrid(true);
  }, 3400);

  syncAutoBtn();
  renderGrid(false);
}

/* --------------------------------------------------------------------------
   6. Tabbed Install & Connect Terminal (Smooth Crossfade)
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

  const populate = (spec) => {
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
  };

  const renderTab = (key, animate = false) => {
    const spec = INSTALL_TABS[key] || INSTALL_TABS.cli;
    activeKey = key;

    tabs.forEach((tab) => {
      const selected = tab.dataset.installTab === key;
      tab.classList.toggle("is-active", selected);
      tab.setAttribute("aria-selected", String(selected));
    });

    populate(spec);
    if (animate && !motion.paused) {
      codeEl.classList.add("is-swapping");
      window.requestAnimationFrame(() => {
        window.requestAnimationFrame(() => {
          codeEl.classList.remove("is-swapping");
        });
      });
    }
  };

  tabs.forEach((tab) => {
    tab.addEventListener("click", () => renderTab(tab.dataset.installTab, true));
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

  renderTab("cli", false);
}

function init() {
  setupMotion();
  setupNav();
  setupHeroField();
  setupHeroDecode();
  setupTwoRuns();
  setupBenchReveal();
  setupLedgerAndMap();
  setupInstallTabs();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
