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

function trackVisibility(target, onChange, threshold = 0.1) {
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
    if (window.innerWidth > 820) setOpen(false);
  });
}

/* --------------------------------------------------------------------------
   One-shot ASCII glyph-decode on hero subtitle
   -------------------------------------------------------------------------- */

function setupHeroDecode() {
  const target = document.getElementById("hero-decode");
  if (!target || motion.paused) return;
  const finalText = target.dataset.final || target.textContent || "";
  const glyphs = "#+*=%/:~";
  const duration = 480;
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
      out += i < revealed || ch === " " || ch === "." ? ch : glyphs[(i + Math.floor(now / 36)) % glyphs.length];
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
   Agent-POV Living Semantic Grid Theater (60fps Spring Physics + Trails + 409)
   -------------------------------------------------------------------------- */

const WORDS = [
  {
    id: "safe",
    word: "safe",
    cluster: "migration",
    lane: "collated · human + agents",
    uses: 14,
    rev: "#414",
    senses: [
      { rev: "#411 · you", def: "covered by tests", slotPref: 0, note: '#411 · you defined safe = "covered by tests"' },
      { rev: "#412 · atlas", def: "reversible + covered by tests", slotPref: 1, note: '#412 · atlas proposed reversible → safe glides beside rollback' },
      { rev: "#414 · synced", def: "reversible, zero data loss, covered by tests", slotPref: 4, note: '#414 · confirmed · safe settles at center beside rollback & done' },
    ],
    senseIdx: 2,
    bars: [1, 1, 2, 1, 3, 1, 0, 2, 1, 1, 4, 1, 2, 0, 1, 3, 1, 1, 2, 1, 0, 1, 4, 1, 2, 1, 0, 1, 2, 1],
  },
  {
    id: "rollback",
    word: "rollback",
    cluster: "migration",
    lane: "collated · human + agents",
    uses: 9,
    rev: "#410",
    senses: [
      { rev: "#410", def: "reversible schema step tested on a snapshot before deploy", slotPref: 3, note: '#410 · rollback anchored in migration cluster' },
      { rev: "#410 · v1", def: "git revert commit on main", slotPref: 2, note: 'rollback shifted toward release cluster' },
    ],
    senseIdx: 0,
    bars: [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 2, 1, 0, 0, 1, 1, 0, 1, 0, 2, 1, 0, 1, 1, 0, 2, 1, 1],
  },
  {
    id: "done",
    word: "done",
    cluster: "migration",
    lane: "human lane · confirmed",
    uses: 19,
    rev: "#405",
    senses: [
      { rev: "#405", def: "verified against live process, not just compiled", slotPref: 5, note: '#405 · done verified against live process' },
      { rev: "#405 · v1", def: "code written and unit tests pass", slotPref: 0, note: 'done shifted to baseline verification' },
    ],
    senseIdx: 0,
    bars: [2, 1, 0, 1, 2, 3, 1, 1, 0, 2, 2, 1, 3, 1, 0, 2, 1, 2, 3, 1, 0, 1, 2, 2, 1, 3, 1, 2, 1, 2],
  },
  {
    id: "ship",
    word: "ship",
    cluster: "release",
    lane: "human lane · confirmed",
    uses: 22,
    rev: "#398",
    senses: [
      { rev: "#398", def: "CI green, changelog updated, tagged release", slotPref: 2, note: '#398 · ship locked in release cluster' },
      { rev: "#398 · v1", def: "merged to main", slotPref: 8, note: 'ship relaxed to merged to main' },
    ],
    senseIdx: 0,
    bars: [0, 2, 1, 1, 0, 3, 2, 1, 0, 1, 2, 4, 1, 1, 0, 2, 3, 2, 1, 0, 2, 3, 1, 2, 1, 0, 2, 4, 3, 2],
  },
  {
    id: "trace",
    word: "trace",
    cluster: "observability",
    lane: "collated · 2 senses",
    uses: 18,
    rev: "2 senses",
    senses: [
      { rev: "sense 1", def: "recorded path of a local agent run, with timestamps", slotPref: 6, note: 'trace → local agent run path (observability cluster)' },
      { rev: "sense 2", def: "distributed OpenTelemetry span across services", slotPref: 1, note: 'trace shifted → distributed OTel span' },
    ],
    senseIdx: 0,
    bars: [1, 0, 1, 2, 2, 1, 0, 3, 2, 1, 1, 0, 2, 3, 2, 1, 1, 0, 1, 2, 3, 2, 1, 0, 2, 1, 3, 2, 1, 2],
  },
  {
    id: "clean",
    word: "clean",
    cluster: "release",
    lane: "human lane · confirmed",
    uses: 11,
    rev: "#402",
    senses: [
      { rev: "#402", def: "zero unused code, no speculative flags, passes lint", slotPref: 7, note: '#402 · clean confirmed in human lane' },
      { rev: "#402 · v1", def: "formatted with ruff", slotPref: 3, note: 'clean shifted to formatting only' },
    ],
    senseIdx: 0,
    bars: [0, 0, 1, 0, 1, 2, 1, 0, 0, 1, 1, 0, 2, 1, 0, 1, 1, 0, 2, 1, 0, 0, 1, 2, 1, 1, 0, 1, 2, 1],
  },
  {
    id: "scope",
    word: "scope",
    cluster: "release",
    lane: "human lane · confirmed",
    uses: 12,
    rev: "#395",
    senses: [
      { rev: "#395", def: "only the files and callers needed for this ticket", slotPref: 0, note: '#395 · scope pinned to ticket boundaries' },
      { rev: "#395 · v1", def: "target directory", slotPref: 6, note: 'scope broadened to target directory' },
    ],
    senseIdx: 0,
    bars: [1, 0, 1, 1, 0, 2, 1, 0, 1, 1, 0, 2, 1, 1, 0, 1, 2, 1, 0, 1, 1, 0, 2, 1, 1, 0, 1, 2, 1, 1],
  },
  {
    id: "review",
    word: "review",
    cluster: "observability",
    lane: "collated · human + agents",
    uses: 15,
    rev: "#401",
    senses: [
      { rev: "#401", def: "check diff against callers, failure paths, and live output", slotPref: 1, note: '#401 · review checks live output' },
      { rev: "#401 · v1", def: "style and lint pass", slotPref: 8, note: 'review narrowed to style pass' },
    ],
    senseIdx: 0,
    bars: [1, 1, 0, 2, 1, 1, 2, 0, 1, 2, 1, 1, 0, 2, 2, 1, 0, 1, 2, 1, 2, 0, 1, 2, 1, 1, 2, 1, 1, 2],
  },
  {
    id: "tunnel",
    word: "tunnel",
    cluster: "observability",
    lane: "collated · clarified",
    uses: 7,
    rev: "#409",
    senses: [
      { rev: "#409", def: "private agent vocab outside the shared owner feed", slotPref: 8, note: '#409 · tunnel flagged as private agent vocab' },
      { rev: "#409 · v1", def: "encrypted network path", slotPref: 2, note: 'tunnel shifted to network path' },
    ],
    senseIdx: 0,
    bars: [0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0, 1, 2, 1],
  },
  {
    id: "handoff",
    word: "handoff",
    cluster: "migration",
    lane: "collated · human + agents",
    uses: 10,
    rev: "#407",
    senses: [
      { rev: "#407", def: "transferring task with cursor state and verified evidence", slotPref: 9, note: '#407 · handoff carries cursor state' },
    ],
    senseIdx: 0,
    bars: [0, 1, 0, 1, 1, 0, 1, 2, 0, 1, 0, 1, 1, 0, 2, 1, 0, 1, 1, 0, 1, 2, 1, 0, 1, 1, 0, 1, 2, 1],
  },
  {
    id: "stale",
    word: "stale",
    cluster: "protocol",
    lane: "agent lane · protocol",
    uses: 13,
    rev: "409",
    senses: [
      { rev: "409", def: "agent cursor behind latest_seq; writes refused with 409", slotPref: 10, note: 'stale write refused with HTTP 409' },
    ],
    senseIdx: 0,
    bars: [0, 1, 1, 0, 2, 1, 0, 1, 1, 2, 0, 1, 1, 0, 2, 1, 1, 0, 1, 2, 1, 0, 1, 1, 2, 0, 1, 2, 1, 2],
  },
  {
    id: "cursor",
    word: "cursor",
    cluster: "protocol",
    lane: "agent lane · protocol",
    uses: 16,
    rev: "#414",
    senses: [
      { rev: "#414", def: "last acknowledged owner-feed sequence for an agent id", slotPref: 11, note: 'cursor tracks owner-feed sequence' },
    ],
    senseIdx: 0,
    bars: [1, 1, 1, 0, 2, 1, 1, 0, 2, 2, 1, 1, 0, 2, 1, 2, 1, 0, 1, 2, 2, 1, 0, 2, 1, 2, 1, 2, 1, 2],
  },
];

const GRID_TIERS = [
  { cols: 2, rows: 2, count: 4, label: "2 × 2 · 4 words" },
  { cols: 3, rows: 2, count: 6, label: "3 × 2 · 6 words" },
  { cols: 3, rows: 3, count: 9, label: "3 × 3 · 9 words" },
  { cols: 4, rows: 3, count: 12, label: "4 × 3 · 12 words" },
];

function setupSemanticTheater() {
  const stage = document.getElementById("theater-stage");
  const canvas = document.getElementById("theater-canvas");
  const tilesRoot = document.getElementById("theater-tiles");
  const hudDims = document.getElementById("hud-dims");
  const hudCursor = document.getElementById("hud-cursor");
  const dockNarrative = document.getElementById("dock-narrative");
  const dockWord = document.getElementById("dock-word");
  const dockLane = document.getElementById("dock-lane");
  const dockDef = document.getElementById("dock-def");
  const dockUses = document.getElementById("dock-uses");
  const dockBars = document.getElementById("dock-bars");

  const btn409 = document.getElementById("btn-sim-409");
  const btnShift = document.getElementById("btn-shift-meaning");
  const btnGrow = document.getElementById("btn-grow-grid");
  const btnAuto = document.getElementById("btn-auto-story");

  if (!stage || !canvas || !tilesRoot || !dockBars) return;
  const ctx = canvas.getContext("2d");

  // Persistent 30-day bars in dock
  const barNodes = Array.from({ length: 30 }, () => {
    const b = el("span", "bar");
    dockBars.append(b);
    return b;
  });

  let tierIdx = 2; // Start at 3x3 (9 words)
  let selectedId = "safe";
  let autoStory = !motion.paused;
  let visible = true;
  let stageW = 0;
  let stageH = 0;
  let rafId = 0;
  let cursorSeq = 414;

  // Shockwaves & laser beams for 409 events
  const pulses = [];

  // Physics state per word
  const bodies = new Map();

  const buildBodies = () => {
    WORDS.forEach((w) => {
      const btn = el("button", "sem-tile");
      btn.type = "button";
      btn.dataset.wordId = w.id;

      const head = el("div", "sem-tile-head");
      const nameEl = el("span", "sem-tile-word", w.word);
      const revEl = el("span", "sem-tile-rev", w.senses[w.senseIdx].rev);
      head.append(nameEl, revEl);

      const defEl = el("p", "sem-tile-def", w.senses[w.senseIdx].def);
      const foot = el("div", "sem-tile-foot");
      const clusterEl = el("span", "", w.cluster);
      const usesEl = el("span", "", `${w.uses} uses`);
      foot.append(clusterEl, usesEl);

      btn.append(head, defEl, foot);
      btn.addEventListener("click", () => {
        selectedId = w.id;
        autoStory = false;
        syncAutoBtn();
        updateDock(w, w.senses[w.senseIdx].note);
        refreshTileClasses();
      });

      tilesRoot.append(btn);
      bodies.set(w.id, {
        data: w,
        el: btn,
        revEl,
        defEl,
        x: 0,
        y: 0,
        vx: 0,
        vy: 0,
        tx: 0,
        ty: 0,
        w: 200,
        h: 100,
        active: false,
        initialized: false,
        trail: [],
        blockedUntil: 0,
        syncedUntil: 0,
      });
    });
  };

  const syncAutoBtn = () => {
    if (!btnAuto) return;
    btnAuto.classList.toggle("is-active", autoStory);
    btnAuto.setAttribute("aria-pressed", String(autoStory));
  };

  const updateDock = (wordObj, narrativeText) => {
    const sense = wordObj.senses[wordObj.senseIdx];
    if (dockWord) dockWord.textContent = wordObj.word;
    if (dockLane) dockLane.textContent = wordObj.lane;
    if (dockDef) dockDef.textContent = sense.def;
    if (dockUses) dockUses.textContent = `${wordObj.uses} uses`;
    if (dockNarrative && narrativeText) dockNarrative.textContent = narrativeText;
    if (hudCursor) hudCursor.textContent = `cursor #${cursorSeq}`;

    wordObj.bars.forEach((v, i) => {
      const node = barNodes[i];
      if (!node) return;
      node.style.setProperty("--bar-scale", String(v === 0 ? 0.08 : Math.min(1, v / 4)));
      node.classList.toggle("is-on", v > 0);
    });
  };

  const refreshTileClasses = (now = performance.now()) => {
    bodies.forEach((b) => {
      const isBlocked = now < b.blockedUntil;
      const isSynced = !isBlocked && now < b.syncedUntil;
      b.el.classList.toggle("is-selected", b.data.id === selectedId);
      b.el.classList.toggle("is-blocked", isBlocked);
      b.el.classList.toggle("is-synced", isSynced);
      b.el.setAttribute("aria-pressed", String(b.data.id === selectedId));
    });
  };

  const computeTargets = (snap = false) => {
    const rect = stage.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;
    stageW = rect.width;
    stageH = rect.height;

    const dpr = Math.min(window.devicePixelRatio || 1, 1.8);
    if (canvas.width !== Math.round(stageW * dpr) || canvas.height !== Math.round(stageH * dpr)) {
      canvas.width = Math.round(stageW * dpr);
      canvas.height = Math.round(stageH * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    const isNarrow = window.innerWidth <= 780;
    const tier = isNarrow
      ? { cols: 2, rows: 3, count: 6, label: "2 × 3 · 6 words" }
      : GRID_TIERS[tierIdx];

    if (hudDims) hudDims.textContent = tier.label;

    const padX = 16;
    const padY = 16;
    const gap = 12;
    const cellW = (stageW - padX * 2 - gap * (tier.cols - 1)) / tier.cols;
    const cellH = (stageH - padY * 2 - gap * (tier.rows - 1)) / tier.rows;

    const activeWords = WORDS.slice(0, tier.count);
    const usedSlots = new Set();
    const assigned = new Map();

    // Assign preferred semantic slots first so meaning shifts physically move tiles
    activeWords.forEach((w) => {
      const pref = w.senses[w.senseIdx].slotPref % tier.count;
      if (!usedSlots.has(pref)) {
        usedSlots.add(pref);
        assigned.set(w.id, pref);
      }
    });
    activeWords.forEach((w) => {
      if (assigned.has(w.id)) return;
      for (let s = 0; s < tier.count; s += 1) {
        if (!usedSlots.has(s)) {
          usedSlots.add(s);
          assigned.set(w.id, s);
          break;
        }
      }
    });

    WORDS.forEach((w) => {
      const b = bodies.get(w.id);
      if (!b) return;
      const isActive = assigned.has(w.id);
      b.active = isActive;
      b.el.hidden = !isActive;
      if (!isActive) return;

      const slot = assigned.get(w.id);
      const col = slot % tier.cols;
      const row = Math.floor(slot / tier.cols);
      b.w = cellW;
      b.h = cellH;
      b.tx = padX + col * (cellW + gap);
      b.ty = padY + row * (cellH + gap);
      b.el.style.width = `${Math.round(cellW)}px`;
      b.el.style.height = `${Math.round(cellH)}px`;

      const sense = w.senses[w.senseIdx];
      b.revEl.textContent = sense.rev;
      b.defEl.textContent = sense.def;

      if (!b.initialized || snap || motion.paused) {
        b.x = b.tx;
        b.y = b.ty;
        b.vx = 0;
        b.vy = 0;
        b.initialized = true;
        b.el.style.transform = `translate3d(${Math.round(b.x)}px, ${Math.round(b.y)}px, 0)`;
      }
    });
  };

  const trigger409 = () => {
    const safeBody = bodies.get("safe");
    if (!safeBody || !safeBody.active) return;
    selectedId = "safe";
    const now = performance.now();
    safeBody.blockedUntil = now + 2000;
    safeBody.syncedUntil = now + 4200;
    // Physical spring recoil on 409 impact
    safeBody.vx -= 14;
    safeBody.vy -= 4;
    safeBody.revEl.textContent = "409 · blocked";
    safeBody.defEl.textContent = "language_sync_required (other cursor 0 < 412)";

    pulses.push({
      kind: "409",
      x: safeBody.x + safeBody.w / 2,
      y: safeBody.y + safeBody.h / 2,
      fromX: stageW - 12,
      fromY: safeBody.y + safeBody.h / 2,
      start: now,
      dur: 1700,
    });

    updateDock(
      safeBody.data,
      '409 Conflict · refused stale write from "other" (cursor 0 < 412) → sync required',
    );
    refreshTileClasses(now);

    window.setTimeout(() => {
      const sense = safeBody.data.senses[safeBody.data.senseIdx];
      safeBody.revEl.textContent = sense.rev;
      safeBody.defEl.textContent = sense.def;
      cursorSeq = Math.max(cursorSeq, 414);
      pulses.push({
        kind: "sync",
        x: safeBody.x + safeBody.w / 2,
        y: safeBody.y + safeBody.h / 2,
        start: performance.now(),
        dur: 1200,
      });
      updateDock(safeBody.data, `#${cursorSeq} · synced & confirmed · "${sense.def}"`);
      refreshTileClasses(performance.now());
    }, 2050);
  };

  const shiftSelectedMeaning = () => {
    const targetWord = WORDS.find((w) => w.id === selectedId) || WORDS[0];
    if (targetWord.senses.length < 2) {
      selectedId = "safe";
    }
    const w = WORDS.find((item) => item.id === selectedId) || WORDS[0];
    w.senseIdx = (w.senseIdx + 1) % w.senses.length;
    cursorSeq += 1;
    computeTargets(false);
    const b = bodies.get(w.id);
    if (b) {
      b.syncedUntil = performance.now() + 1400;
      pulses.push({
        kind: "shift",
        x: b.tx + b.w / 2,
        y: b.ty + b.h / 2,
        start: performance.now(),
        dur: 1000,
      });
    }
    updateDock(w, w.senses[w.senseIdx].note);
    refreshTileClasses(performance.now());
  };

  const drawCanvas = (now) => {
    if (!ctx || !stageW || !stageH) return;
    ctx.clearRect(0, 0, stageW, stageH);

    // Subtle semantic coordinate hairlines
    ctx.strokeStyle = "rgba(167, 139, 250, 0.055)";
    ctx.lineWidth = 1;
    const step = 44;
    for (let x = step; x < stageW; x += step) {
      ctx.beginPath();
      ctx.moveTo(x + 0.5, 0);
      ctx.lineTo(x + 0.5, stageH);
      ctx.stroke();
    }
    for (let y = step; y < stageH; y += step) {
      ctx.beginPath();
      ctx.moveTo(0, y + 0.5);
      ctx.lineTo(stageW, y + 0.5);
      ctx.stroke();
    }

    // Semantic cluster neighborhood links for selected word
    const selBody = bodies.get(selectedId);
    if (selBody && selBody.active) {
      const sx = selBody.x + selBody.w / 2;
      const sy = selBody.y + selBody.h / 2;
      bodies.forEach((other) => {
        if (!other.active || other.data.id === selectedId) return;
        if (other.data.cluster !== selBody.data.cluster) return;
        const ox = other.x + other.w / 2;
        const oy = other.y + other.h / 2;
        ctx.save();
        ctx.setLineDash([4, 6]);
        ctx.strokeStyle = "rgba(127, 227, 245, 0.24)";
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(sx, sy);
        ctx.lineTo(ox, oy);
        ctx.stroke();
        ctx.restore();
      });
    }

    // Motion trails behind moving tiles
    bodies.forEach((b) => {
      if (!b.active || b.trail.length < 2) return;
      for (let i = 1; i < b.trail.length; i += 1) {
        const p0 = b.trail[i - 1];
        const p1 = b.trail[i];
        const alpha = (i / b.trail.length) * 0.48;
        ctx.strokeStyle = b.data.id === "safe"
          ? `rgba(127, 227, 245, ${alpha.toFixed(2)})`
          : `rgba(167, 139, 250, ${(alpha * 0.7).toFixed(2)})`;
        ctx.lineWidth = b.data.id === "safe" ? 2.5 : 1.5;
        ctx.beginPath();
        ctx.moveTo(p0.x, p0.y);
        ctx.lineTo(p1.x, p1.y);
        ctx.stroke();
      }
    });

    // Active 409 / sync / shift shockwave pulses
    for (let i = pulses.length - 1; i >= 0; i -= 1) {
      const p = pulses[i];
      const t = (now - p.start) / p.dur;
      if (t >= 1) {
        pulses.splice(i, 1);
        continue;
      }
      if (p.kind === "409") {
        // Incoming rogue write beam bouncing off shield
        if (t < 0.45) {
          const bt = t / 0.45;
          const bx = p.fromX + (p.x + 60 - p.fromX) * bt;
          ctx.strokeStyle = "rgba(251, 113, 133, 0.75)";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(p.fromX, p.fromY);
          ctx.lineTo(bx, p.y);
          ctx.stroke();
        }
        const r = 24 + t * 140;
        ctx.beginPath();
        ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(251, 113, 133, ${(0.8 * (1 - t)).toFixed(2)})`;
        ctx.lineWidth = 2.4;
        ctx.stroke();
      } else {
        const r = 18 + t * 120;
        ctx.beginPath();
        ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
        ctx.strokeStyle = p.kind === "sync"
          ? `rgba(127, 227, 245, ${(0.75 * (1 - t)).toFixed(2)})`
          : `rgba(167, 139, 250, ${(0.7 * (1 - t)).toFixed(2)})`;
        ctx.lineWidth = 2;
        ctx.stroke();
      }
    }
  };

  const tick = (now) => {
    const stiffness = 0.11;
    const damping = 0.74;

    bodies.forEach((b) => {
      if (!b.active) return;
      const dx = b.tx - b.x;
      const dy = b.ty - b.y;
      b.vx = (b.vx + dx * stiffness) * damping;
      b.vy = (b.vy + dy * stiffness) * damping;
      b.x += b.vx;
      b.y += b.vy;

      const speed = Math.hypot(b.vx, b.vy);
      if (speed > 0.35) {
        b.trail.push({ x: b.x + b.w / 2, y: b.y + b.h / 2 });
        if (b.trail.length > 18) b.trail.shift();
      } else if (b.trail.length > 0) {
        b.trail.shift();
      }

      b.el.style.transform = `translate3d(${b.x.toFixed(1)}px, ${b.y.toFixed(1)}px, 0)`;
    });

    refreshTileClasses(now);
    drawCanvas(now);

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
      computeTargets(true);
      drawCanvas(performance.now());
    }
  };

  // Interactive buttons
  btn409?.addEventListener("click", () => {
    autoStory = false;
    syncAutoBtn();
    trigger409();
  });

  btnShift?.addEventListener("click", () => {
    autoStory = false;
    syncAutoBtn();
    shiftSelectedMeaning();
  });

  btnGrow?.addEventListener("click", () => {
    autoStory = false;
    syncAutoBtn();
    tierIdx = (tierIdx + 1) % GRID_TIERS.length;
    computeTargets(false);
    updateDock(
      WORDS.find((w) => w.id === selectedId) || WORDS[0],
      `Grid expanded to ${GRID_TIERS[tierIdx].label} — words reflowed to new semantic slots`,
    );
  });

  btnAuto?.addEventListener("click", () => {
    autoStory = !autoStory;
    syncAutoBtn();
  });

  // Guided auto-story choreography: shift safe -> 409 block -> shift trace -> grow grid
  let storyTick = 0;
  window.setInterval(() => {
    if (!autoStory || motion.paused || !visible) return;
    storyTick = (storyTick + 1) % 4;
    if (storyTick === 1) {
      selectedId = "safe";
      shiftSelectedMeaning();
    } else if (storyTick === 2) {
      trigger409();
    } else if (storyTick === 3) {
      selectedId = "trace";
      shiftSelectedMeaning();
    } else {
      selectedId = "safe";
      WORDS[0].senseIdx = 2;
      computeTargets(false);
      updateDock(WORDS[0], WORDS[0].senses[2].note);
    }
  }, 3600);

  buildBodies();
  computeTargets(true);
  updateDock(WORDS[0], WORDS[0].senses[2].note);
  refreshTileClasses();
  syncAutoBtn();

  window.addEventListener("resize", () => computeTargets(true));
  trackVisibility(stage, (vis) => {
    visible = vis;
    syncLoop();
  });
  motion.listeners.add(syncLoop);
  syncLoop();
}

/* --------------------------------------------------------------------------
   01 Two Runs Step-Through
   -------------------------------------------------------------------------- */

const RUN_LABELS = {
  1: "Step 1 / 6 · you define safe = covered by tests",
  2: "Step 2 / 6 · atlas proposes reversible (#412)",
  3: "Step 3 / 6 · 409 refuses other's stale write",
  4: "Step 4 / 6 · other syncs cursor 412",
  5: "Step 5 / 6 · other challenges: add zero data loss?",
  6: "Step 6 / 6 · #414 confirmed · migration green",
};

function setupTwoRuns() {
  const root = document.getElementById("two-runs");
  const prevBtn = document.getElementById("runs-prev");
  const nextBtn = document.getElementById("runs-next");
  const statusLine = document.getElementById("runs-status-line");
  const progressFill = document.getElementById("runs-progress-fill");
  if (!root) return;

  const rows = Array.from(root.querySelectorAll("[data-run-step]"));
  if (!rows.length) return;

  const MAX_STEP = 6;
  let step = motion.paused ? MAX_STEP : 1;
  let visible = false;
  let manualOverride = false;

  trackVisibility(root, (v) => {
    visible = v;
  });

  const apply = () => {
    rows.forEach((row) => {
      row.classList.toggle("is-live", Number(row.dataset.runStep) === step);
    });
    if (statusLine) statusLine.textContent = RUN_LABELS[step] || "";
    if (progressFill) progressFill.style.transform = `scaleX(${(step / MAX_STEP).toFixed(4)})`;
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
      const s = Number(row.dataset.runStep);
      if (s >= 1 && s <= MAX_STEP) {
        manualOverride = true;
        step = s;
        apply();
      }
    });
  });

  apply();
  window.setInterval(() => {
    if (motion.paused || !visible || manualOverride) return;
    step = step >= MAX_STEP ? 1 : step + 1;
    apply();
  }, 2600);
}

/* --------------------------------------------------------------------------
   02 Benchmark Bars Reveal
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
   04 Install Tabs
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
      'atwintology token create --owner alex --model claude-opus --label "coding agent"',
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
      '  -H "Content-Type: application/json" \\',
      '  -d \'{"owner":"alex","text":"Make the migration safe.","async":true}\'',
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
      if (idx < spec.lines.length - 1) codeEl.append(document.createTextNode("\n"));
    });
    if (noteEl) noteEl.textContent = spec.note;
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
        window.requestAnimationFrame(() => codeEl.classList.remove("is-swapping"));
      });
    }
  };

  tabs.forEach((tab) => tab.addEventListener("click", () => renderTab(tab.dataset.installTab, true)));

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
  setupHeroDecode();
  setupSemanticTheater();
  setupTwoRuns();
  setupBenchReveal();
  setupInstallTabs();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
