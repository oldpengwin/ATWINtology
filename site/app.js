const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
const MOTION_KEY = "atwintology.motion";

function readMotion() {
  try { return localStorage.getItem(MOTION_KEY); } catch { return null; }
}
function writeMotion(v) {
  try { localStorage.setItem(MOTION_KEY, v); } catch { /* ignore */ }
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

window.atwinMotion = motion;

function el(tag, className, text) {
  const n = document.createElement(tag);
  if (className) n.className = className;
  if (text !== undefined) n.textContent = text;
  return n;
}

function trackVisibility(target, onChange) {
  if (!target || !("IntersectionObserver" in window)) {
    onChange(true);
    return;
  }
  const io = new IntersectionObserver(
    (entries) => onChange(entries.some((e) => e.isIntersecting)),
    { threshold: 0.08 },
  );
  io.observe(target);
}

/* --------------------------------------------------------------------------
   Header motion toggle & mobile nav
   -------------------------------------------------------------------------- */

function setupMotion() {
  const btn = document.getElementById("motion-toggle");
  if (!btn) return;
  const apply = () => {
    btn.setAttribute("aria-pressed", String(!motion.paused));
    btn.title = motion.paused ? "Play motion" : "Pause motion";
  };
  apply();
  btn.addEventListener("click", () => {
    motion.setPaused(!motion.paused);
    writeMotion(motion.paused ? "off" : "on");
    apply();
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
  panel.addEventListener("click", (e) => { if (e.target.closest("a")) setOpen(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) setOpen(false); });
  window.addEventListener("resize", () => { if (window.innerWidth > 780) setOpen(false); });
}

/* --------------------------------------------------------------------------
   1. Live Colored Halftone Wave Hero Canvas (5-color brand palette)
   -------------------------------------------------------------------------- */

function setupHalftoneHero() {
  const canvas = document.getElementById("halftone-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  // Brand palette RGB stops: Velvet Orchid -> Dusty Grape -> Ocean Blue -> Steel Blue -> Ash Grey
  const stops = [
    [84, 46, 113],   // #542e71 velvet-orchid
    [106, 102, 163], // #6a66a3 dusty-grape
    [0, 135, 189],   // #0087bd ocean-blue
    [132, 169, 192], // #84a9c0 steel-blue
    [179, 203, 185], // #b3cbb9 ash-grey
  ];

  let w = 0;
  let h = 0;
  let visible = true;
  let raf = 0;
  let mouseX = 0.72;
  let mouseY = 0.42;

  const resize = () => {
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.6);
    w = rect.width;
    h = rect.height;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  };

  const sampleColor = (t) => {
    const clamped = Math.max(0, Math.min(1, t)) * (stops.length - 1);
    const i = Math.min(stops.length - 2, Math.floor(clamped));
    const f = clamped - i;
    const c0 = stops[i];
    const c1 = stops[i + 1];
    return [
      Math.round(c0[0] + (c1[0] - c0[0]) * f),
      Math.round(c0[1] + (c1[1] - c0[1]) * f),
      Math.round(c0[2] + (c1[2] - c0[2]) * f),
    ];
  };

  const draw = (now) => {
    if (!w || !h) return;
    ctx.clearRect(0, 0, w, h);
    const t = now * 0.00055;
    const spacing = w < 640 ? 18 : 16;

    for (let y = spacing / 2; y < h; y += spacing) {
      const ny = y / h;
      for (let x = spacing / 2; x < w; x += spacing) {
        const nx = x / w;
        // Weight halftone stronger toward the right/top-right so hero copy stays crisp
        const field =
          Math.sin(nx * 4.2 - t) * 0.35 +
          Math.cos(ny * 3.8 + t * 0.85) * 0.35 +
          Math.sin((nx + ny) * 3.1 + t * 0.6) * 0.3;

        const dx = nx - mouseX;
        const dy = ny - mouseY;
        const dist = Math.hypot(dx, dy);
        const ripple = Math.max(0, 1 - dist * 2.1) * 0.45;

        const rightBias = Math.pow(Math.max(0, nx - 0.12), 1.15);
        const intensity = Math.max(0, (field * 0.5 + 0.52 + ripple) * (0.3 + rightBias * 0.9));
        if (intensity < 0.16) continue;

        const radius = Math.min(spacing * 0.42, intensity * 5.2);
        const [r, g, b] = sampleColor(nx * 0.72 + (1 - ny) * 0.28 + Math.sin(t * 0.5) * 0.08);
        const alpha = Math.min(0.85, intensity * 0.62);

        ctx.fillStyle = `rgba(${r},${g},${b},${alpha.toFixed(2)})`;
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  };

  const tick = (now) => {
    draw(now);
    if (!motion.paused && visible) {
      raf = window.requestAnimationFrame(tick);
    } else {
      raf = 0;
    }
  };

  const sync = () => {
    if (!motion.paused && visible) {
      if (!raf) raf = window.requestAnimationFrame(tick);
    } else {
      if (raf) { window.cancelAnimationFrame(raf); raf = 0; }
      draw(2400);
    }
  };

  resize();
  draw(2400);
  window.addEventListener("resize", () => { resize(); draw(performance.now()); });
  canvas.parentElement?.addEventListener("pointermove", (e) => {
    const r = canvas.getBoundingClientRect();
    mouseX = (e.clientX - r.left) / Math.max(1, r.width);
    mouseY = (e.clientY - r.top) / Math.max(1, r.height);
  });
  trackVisibility(canvas, (v) => { visible = v; sync(); });
  motion.listeners.add(sync);
  sync();
}

/* --------------------------------------------------------------------------
   2. Simple Interactive Moving Word Grid (3 Clear Stories)
   -------------------------------------------------------------------------- */

const BASE_TILES = [
  { id: "safe", word: "safe", def: "covered by tests", tag: "you" },
  { id: "rollback", word: "rollback", def: "can undo cleanly", tag: "agent 1" },
  { id: "tested", word: "tested", def: "real suite ran and passed", tag: "you" },
  { id: "ship", word: "ship", def: "CI green and tagged", tag: "you" },
  { id: "clean", word: "clean", def: "no dead code or junk", tag: "you" },
  { id: "gabagoo", word: "gabagoo", def: "spawn 20 agents on backlog", tag: "your slang" },
  { id: "roaming", word: "roaming", def: "walking around aimlessly", tag: "close match" },
  { id: "wandering", word: "wandering", def: "walking around aimlessly", tag: "close match" },
  { id: "trace", word: "trace", def: "recorded log of a run", tag: "agent 2" },
];

const SAFE_STEPS = [
  {
    story: '1/4 · You say "safe" means covered by tests. It starts in your corner.',
    slots: { safe: 0, tested: 1, ship: 2, rollback: 3, clean: 4, gabagoo: 5, roaming: 6, wandering: 7, trace: 8 },
    safeDef: "covered by tests",
    safeTag: "you",
    safeCls: "is-focus",
  },
  {
    story: '2/4 · Agent 1 adds "reversible" — watch "safe" glide down next to "rollback".',
    slots: { tested: 0, ship: 1, clean: 2, rollback: 3, safe: 4, gabagoo: 5, roaming: 6, wandering: 7, trace: 8 },
    safeDef: "reversible + covered by tests",
    safeTag: "agent 1",
    safeCls: "is-focus",
  },
  {
    story: '3/4 · Agent 2 tries to write on an old meaning — stopped with 409 until it syncs.',
    slots: { tested: 0, ship: 1, clean: 2, rollback: 3, safe: 4, gabagoo: 5, roaming: 6, wandering: 7, trace: 8 },
    safeDef: "409 — sync before writing",
    safeTag: "stopped",
    safeCls: "is-warn",
    recoil: true,
  },
  {
    story: '4/4 · All three agree. "safe" settles right between "rollback" and "tested".',
    slots: { ship: 0, clean: 1, gabagoo: 2, rollback: 3, safe: 4, tested: 5, roaming: 6, wandering: 7, trace: 8 },
    safeDef: "tested, reversible, no data loss",
    safeTag: "agreed",
    safeCls: "is-settled",
  },
];

const GROW_TIERS = [
  { cols: 1, rows: 1, count: 1, story: "1×1 · First word enters your dictionary." },
  { cols: 2, rows: 1, count: 2, story: "1×2 · Second word opens the grid sideways." },
  { cols: 2, rows: 2, count: 4, story: "2×2 · Four words settle into corners." },
  { cols: 3, rows: 2, count: 6, story: "3×2 · Six words — your own slang fits right in." },
  { cols: 3, rows: 3, count: 9, story: "3×3 · Nine words, clustered by what they mean to you." },
];

function setupSimpleGrid() {
  const stage = document.getElementById("grid-stage");
  const canvas = document.getElementById("grid-trails");
  const tilesRoot = document.getElementById("grid-tiles");
  const storyEl = document.getElementById("grid-story");
  const nextBtn = document.getElementById("grid-next-btn");
  const sceneBtns = Array.from(document.querySelectorAll("[data-scene]"));
  const clarifyBanner = document.getElementById("clarify-banner");
  const btnDiff = document.getElementById("btn-clarify-diff");
  const btnSame = document.getElementById("btn-clarify-same");

  if (!stage || !canvas || !tilesRoot) return;
  const ctx = canvas.getContext("2d");

  let scene = "safe"; // "safe" | "split" | "grow"
  let safeIdx = 0;
  let growIdx = 0;
  let splitState = "close"; // "close" | "different" | "same"
  let visible = true;
  let raf = 0;
  let sw = 0;
  let sh = 0;

  const bodies = new Map();
  BASE_TILES.forEach((item) => {
    const tile = el("div", "g-tile");
    const wordEl = el("span", "g-word", item.word);
    const defEl = el("span", "g-def", item.def);
    const tagEl = el("span", "g-tag", item.tag);
    tile.append(wordEl, defEl, tagEl);
    tilesRoot.append(tile);
    bodies.set(item.id, {
      data: item,
      el: tile,
      defEl,
      tagEl,
      x: 0,
      y: 0,
      vx: 0,
      vy: 0,
      tx: 0,
      ty: 0,
      w: 180,
      h: 96,
      active: true,
      init: false,
      trail: [],
    });
  });

  const applyScene = (snap = false) => {
    const rect = stage.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;
    sw = rect.width;
    sh = rect.height;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.6);
    if (canvas.width !== Math.round(sw * dpr) || canvas.height !== Math.round(sh * dpr)) {
      canvas.width = Math.round(sw * dpr);
      canvas.height = Math.round(sh * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    const narrow = window.innerWidth <= 780;
    let cols = narrow ? 2 : 3;
    let rows = narrow ? 3 : 3;
    let count = narrow ? 6 : 9;
    let slots = {};

    // Reset classes & defaults
    bodies.forEach((b) => {
      b.el.classList.remove("is-focus", "is-warn", "is-settled");
      b.defEl.textContent = b.data.def;
      b.tagEl.textContent = b.data.tag;
    });

    if (clarifyBanner) clarifyBanner.hidden = scene !== "split";
    if (nextBtn) nextBtn.hidden = scene === "split";

    if (scene === "safe") {
      const s = SAFE_STEPS[safeIdx];
      slots = s.slots;
      if (storyEl) storyEl.textContent = s.story;
      const sb = bodies.get("safe");
      if (sb) {
        sb.defEl.textContent = s.safeDef;
        sb.tagEl.textContent = s.safeTag;
        sb.el.classList.add(s.safeCls);
        if (s.recoil && !snap && !motion.paused) {
          sb.vx -= 14;
          sb.vy -= 4;
        }
      }
      if (narrow) {
        // Keep key 6 tiles visible on mobile
        slots = { safe: s.slots.safe % 6, rollback: 3, tested: s.slots.tested % 6, ship: 0, clean: 1, gabagoo: 2 };
      }
    } else if (scene === "split") {
      if (splitState === "close") {
        slots = { roaming: 3, wandering: 4, safe: 0, ship: 1, clean: 2, gabagoo: 5, rollback: 6, tested: 7, trace: 8 };
        if (storyEl) storyEl.textContent = '"roaming" and "wandering" landed side-by-side. Tell it if they are different.';
        bodies.get("roaming")?.el.classList.add("is-warn");
        bodies.get("wandering")?.el.classList.add("is-warn");
      } else if (splitState === "different") {
        slots = { roaming: 0, safe: 1, ship: 2, rollback: 3, clean: 4, gabagoo: 5, tested: 6, trace: 7, wandering: 8 };
        if (storyEl) storyEl.textContent = "Split! Roaming moved to deliberate movement; wandering moved across the grid.";
        const r = bodies.get("roaming");
        const wn = bodies.get("wandering");
        if (r) { r.defEl.textContent = "walking around on purpose"; r.tagEl.textContent = "deliberate"; r.el.classList.add("is-settled"); }
        if (wn) { wn.defEl.textContent = "drifting with no goal"; wn.tagEl.textContent = "aimless"; wn.el.classList.add("is-focus"); }
      } else {
        slots = { roaming: 4, wandering: 3, safe: 0, ship: 1, clean: 2, gabagoo: 5, rollback: 6, tested: 7, trace: 8 };
        if (storyEl) storyEl.textContent = "Kept together as synonyms — both map to the same meaning.";
        bodies.get("roaming")?.el.classList.add("is-settled");
        bodies.get("wandering")?.el.classList.add("is-settled");
      }
    } else if (scene === "grow") {
      const tier = GROW_TIERS[growIdx];
      cols = narrow && tier.cols > 2 ? 2 : tier.cols;
      rows = Math.ceil(tier.count / cols);
      count = tier.count;
      if (storyEl) storyEl.textContent = tier.story;
      BASE_TILES.slice(0, count).forEach((item, i) => { slots[item.id] = i; });
      bodies.get(BASE_TILES[count - 1].id)?.el.classList.add("is-focus");
    }

    const pad = 16;
    const gap = 12;
    const cellW = (sw - pad * 2 - gap * (cols - 1)) / cols;
    const cellH = (sh - pad * 2 - gap * (rows - 1)) / rows;

    const used = new Set();
    BASE_TILES.forEach((item, idx) => {
      const b = bodies.get(item.id);
      if (!b) return;
      const isVisible = scene === "grow" ? idx < count : (narrow ? idx < 6 : true);
      b.active = isVisible;
      b.el.hidden = !isVisible;
      if (!isVisible) return;

      let slot = slots[item.id] !== undefined ? slots[item.id] % (cols * rows) : idx % (cols * rows);
      while (used.has(slot)) slot = (slot + 1) % (cols * rows);
      used.add(slot);

      const c = slot % cols;
      const r = Math.floor(slot / cols);
      b.w = cellW;
      b.h = cellH;
      b.tx = pad + c * (cellW + gap);
      b.ty = pad + r * (cellH + gap);
      b.el.style.width = `${Math.round(cellW)}px`;
      b.el.style.height = `${Math.round(cellH)}px`;

      if (!b.init || snap || motion.paused) {
        b.x = b.tx;
        b.y = b.ty;
        b.vx = 0;
        b.vy = 0;
        b.init = true;
        b.el.style.transform = `translate3d(${Math.round(b.x)}px, ${Math.round(b.y)}px, 0)`;
      }
    });
  };

  const drawTrails = () => {
    if (!ctx || !sw || !sh) return;
    ctx.clearRect(0, 0, sw, sh);
    bodies.forEach((b) => {
      if (!b.active || b.trail.length < 2) return;
      for (let i = 1; i < b.trail.length; i += 1) {
        const p0 = b.trail[i - 1];
        const p1 = b.trail[i];
        const a = (i / b.trail.length) * 0.55;
        ctx.strokeStyle = `rgba(0, 135, 189, ${a.toFixed(2)})`;
        ctx.lineWidth = 2.4;
        ctx.beginPath();
        ctx.moveTo(p0.x, p0.y);
        ctx.lineTo(p1.x, p1.y);
        ctx.stroke();
      }
    });
  };

  const tick = () => {
    bodies.forEach((b) => {
      if (!b.active) return;
      b.vx = (b.vx + (b.tx - b.x) * 0.12) * 0.74;
      b.vy = (b.vy + (b.ty - b.y) * 0.12) * 0.74;
      b.x += b.vx;
      b.y += b.vy;
      if (Math.hypot(b.vx, b.vy) > 0.35) {
        b.trail.push({ x: b.x + b.w / 2, y: b.y + b.h / 2 });
        if (b.trail.length > 16) b.trail.shift();
      } else if (b.trail.length) {
        b.trail.shift();
      }
      b.el.style.transform = `translate3d(${b.x.toFixed(1)}px, ${b.y.toFixed(1)}px, 0)`;
    });
    drawTrails();
    if (!motion.paused && visible) {
      raf = window.requestAnimationFrame(tick);
    } else {
      raf = 0;
    }
  };

  const syncLoop = () => {
    if (!motion.paused && visible) {
      if (!raf) raf = window.requestAnimationFrame(tick);
    } else {
      if (raf) { window.cancelAnimationFrame(raf); raf = 0; }
      applyScene(true);
      drawTrails();
    }
  };

  sceneBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      scene = btn.dataset.scene;
      sceneBtns.forEach((b) => b.classList.toggle("is-active", b === btn));
      if (scene === "split") splitState = "close";
      if (scene === "grow") growIdx = 0;
      applyScene(false);
    });
  });

  nextBtn?.addEventListener("click", () => {
    if (scene === "safe") {
      safeIdx = (safeIdx + 1) % SAFE_STEPS.length;
    } else if (scene === "grow") {
      growIdx = (growIdx + 1) % GROW_TIERS.length;
    }
    applyScene(false);
  });

  btnDiff?.addEventListener("click", () => { splitState = "different"; applyScene(false); });
  btnSame?.addEventListener("click", () => { splitState = "same"; applyScene(false); });

  // Gentle auto-advance on the "safe" story while visible
  window.setInterval(() => {
    if (motion.paused || !visible) return;
    if (scene === "safe") {
      safeIdx = (safeIdx + 1) % SAFE_STEPS.length;
      applyScene(false);
    } else if (scene === "grow") {
      growIdx = (growIdx + 1) % GROW_TIERS.length;
      applyScene(false);
    }
  }, 3400);

  applyScene(true);
  window.addEventListener("resize", () => applyScene(true));
  trackVisibility(stage, (v) => { visible = v; syncLoop(); });
  motion.listeners.add(syncLoop);
  syncLoop();
}

/* --------------------------------------------------------------------------
   3. Slang Translator & Trend Bars
   -------------------------------------------------------------------------- */

const PHRASES = {
  gabagoo: {
    in: '“run gabagoo”',
    mid: "spawn 20 agents and clear the backlog",
    out: "fan out 20 workers across open tasks",
  },
  ship: {
    in: '“ship it”',
    mid: "tests green, changelog updated, tagged release",
    out: "run pytest, update CHANGELOG.md, push tag",
  },
  clean: {
    in: '“make it clean”',
    mid: "delete dead code, zero speculative abstractions",
    out: "prune unused helpers and keep the diff minimal",
  },
};

function setupSlangAndTrends() {
  const picks = Array.from(document.querySelectorAll("[data-phrase]"));
  const tIn = document.getElementById("t-in");
  const tMid = document.getElementById("t-mid");
  const tOut = document.getElementById("t-out");

  picks.forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = PHRASES[btn.dataset.phrase] || PHRASES.gabagoo;
      picks.forEach((b) => b.classList.toggle("is-active", b === btn));
      if (tIn) tIn.textContent = p.in;
      if (tMid) tMid.textContent = p.mid;
      if (tOut) tOut.textContent = p.out;
    });
  });

  const barsRoot = document.getElementById("trend-bars");
  if (barsRoot) {
    const heights = [0.15, 0.22, 0.18, 0.3, 0.25, 0.42, 0.36, 0.48, 0.4, 0.55, 0.52, 0.65, 0.58, 0.72, 0.68, 0.8, 0.74, 0.85, 0.78, 0.92, 0.86, 0.96, 0.9, 1];
    barsRoot.replaceChildren();
    heights.forEach((h) => {
      const b = el("span", "t-bar");
      b.style.setProperty("--h", String(h));
      barsRoot.append(b);
    });
  }
}

/* --------------------------------------------------------------------------
   4. Install Tabs
   -------------------------------------------------------------------------- */

const INSTALL_TABS = {
  cli: {
    lines: [
      "git clone https://github.com/oldpengwin/ATWINtology.git",
      "cd ATWINtology && python -m pip install -e .",
      "atwintology demo --owner demo && atwintology serve --open",
    ],
    note: "Requires Python 3.10+. Opens the local browser app on 127.0.0.1:8755.",
  },
  skill: {
    lines: [
      "atwintology install --owner alex --model claude-opus",
      "# Read-only by default. Add --write for agent-lane write tools.",
    ],
    note: "Detects Claude Code, Cursor, Codex and OpenCode. Installs SKILL.md, creates or reuses the agent token, and patches user-level MCP configs. Read-only by default; add --write.",
  },
  cordis: {
    lines: [
      "atwintology serve",
      "# Enable integrations/dsh-atwintology in Cordis",
    ],
    note: "Hooks directly into each turn so agents read your definitions automatically.",
  },
};

function setupInstall() {
  const tabs = Array.from(document.querySelectorAll("[data-install-tab]"));
  const codeEl = document.getElementById("install-command");
  const noteEl = document.getElementById("install-tab-note");
  const copyBtn = document.getElementById("copy-command");
  if (!tabs.length || !codeEl) return;

  let active = "cli";
  const render = (key) => {
    const spec = INSTALL_TABS[key] || INSTALL_TABS.cli;
    active = key;
    codeEl.replaceChildren();
    spec.lines.forEach((line, i) => {
      if (!line.startsWith("#")) codeEl.append(el("span", "prompt", "$ "));
      codeEl.append(document.createTextNode(line));
      if (i < spec.lines.length - 1) codeEl.append(document.createTextNode("\n"));
    });
    if (noteEl) noteEl.textContent = spec.note;
    tabs.forEach((t) => {
      const sel = t.dataset.installTab === key;
      t.classList.toggle("is-active", sel);
      t.setAttribute("aria-selected", String(sel));
    });
  };

  tabs.forEach((t) => t.addEventListener("click", () => render(t.dataset.installTab)));
  copyBtn?.addEventListener("click", async () => {
    const raw = (INSTALL_TABS[active] || INSTALL_TABS.cli).lines.filter((l) => !l.startsWith("#")).join("\n");
    const orig = copyBtn.textContent;
    try { await navigator.clipboard.writeText(raw); copyBtn.textContent = "Copied"; } catch { copyBtn.textContent = "Failed"; }
    window.setTimeout(() => { copyBtn.textContent = orig; }, 1600);
  });

  render("cli");
}

function init() {
  setupMotion();
  setupNav();
  setupHalftoneHero();
  setupSimpleGrid();
  setupSlangAndTrends();
  setupInstall();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
