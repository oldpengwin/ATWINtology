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
   3. Two-Runs Interactive Step-Through + Live Dual-World Narrative Canvas
   -------------------------------------------------------------------------- */

const STEP_CAPTIONS = {
  1: "step 1 · you define safe = covered by tests",
  2: "step 2 · atlas proposes reversible (#412)",
  3: "step 3 · 409 blocks stale write from cursor 0",
  4: "step 4 · other syncs delta to cursor 412",
  5: "step 5 · other challenges: add zero data loss?",
  6: "step 6 · you confirm #414 · all 3 agents aligned",
};

function setupTwoRuns() {
  const root = document.getElementById("two-runs");
  const prevBtn = document.getElementById("runs-prev");
  const nextBtn = document.getElementById("runs-next");
  const label = document.getElementById("runs-step-label");
  const progressFill = document.getElementById("runs-progress-fill");
  const stageStatus = document.getElementById("stage-status-label");
  const stageCanvas = document.getElementById("narrative-stage");
  if (!root) return;

  const rows = Array.from(root.querySelectorAll("[data-run-step]"));
  if (!rows.length) return;

  const MAX_STEP = 6;
  let step = motion.paused ? MAX_STEP : 1;
  let visible = true;
  let manualOverride = false;
  let stepChangedAt = performance.now();

  trackVisibility(root, (value) => {
    visible = value;
  });

  const apply = () => {
    stepChangedAt = performance.now();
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

  // Live 60fps Dual-World Narrative Canvas
  if (stageCanvas) {
    const ctx = stageCanvas.getContext("2d");
    let w = 0;
    let h = 0;
    let raf = 0;

    const resizeStage = () => {
      const rect = stageCanvas.getBoundingClientRect();
      if (rect.width < 1 || rect.height < 1) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 1.8);
      w = rect.width;
      h = rect.height;
      stageCanvas.width = Math.round(w * dpr);
      stageCanvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const drawNode = (x, y, tag, color, active) => {
      ctx.save();
      if (active) {
        ctx.beginPath();
        ctx.arc(x, y, 16, 0, Math.PI * 2);
        ctx.fillStyle = color.replace("1)", "0.18)");
        ctx.fill();
      }
      ctx.beginPath();
      ctx.arc(x, y, 7, 0, Math.PI * 2);
      ctx.fillStyle = "#0e0c14";
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = color;
      ctx.stroke();

      ctx.font = '600 10px "Azeret Mono", Consolas, monospace';
      ctx.fillStyle = "#efe9dd";
      ctx.textAlign = "center";
      ctx.fillText(tag, x, y + 21);
      ctx.restore();
    };

    const drawPacket = (x1, y1, x2, y2, t, color) => {
      const px = x1 + (x2 - x1) * t;
      const py = y1 + (y2 - y1) * t;
      ctx.save();
      ctx.beginPath();
      ctx.arc(px, py, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.restore();
    };

    const renderStage = (now) => {
      if (!w || !h || !ctx) return;
      ctx.clearRect(0, 0, w, h);

      const midX = w / 2;
      const cy = h * 0.5;
      const phase = ((now - stepChangedAt) % 2400) / 2400;
      const drift = Math.min(1, (step - 1) / 4);

      // Center split line
      ctx.strokeStyle = "rgba(167, 139, 250, 0.16)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(midX + 0.5, 14);
      ctx.lineTo(midX + 0.5, h - 14);
      ctx.stroke();

      // --- LEFT WORLD: PRIVATE DRIFT & COLLISION ---
      const lx = midX * 0.5;
      const spread = 38 + drift * 34;
      const lyYou = { x: lx - spread * 0.85, y: cy - 34 - drift * 8 };
      const lyAtlas = { x: lx - spread * 0.15, y: cy + 36 + drift * 6 };
      const lyOther = { x: lx + spread * 0.88, y: cy - 12 };

      // Dashed fracture lines
      ctx.save();
      ctx.setLineDash([4, 5]);
      ctx.strokeStyle = step >= 4 ? "rgba(251, 113, 133, 0.55)" : "rgba(239, 233, 221, 0.14)";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(lyYou.x, lyYou.y);
      ctx.lineTo(lyAtlas.x, lyAtlas.y);
      ctx.lineTo(lyOther.x, lyOther.y);
      ctx.stroke();
      ctx.restore();

      // Collision shockwave at steps 4-6
      if (step >= 4) {
        const shockR = 10 + phase * 34;
        ctx.save();
        ctx.beginPath();
        ctx.arc(lx + 12, cy + 4, shockR, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(251, 113, 133, ${(0.75 * (1 - phase)).toFixed(2)})`;
        ctx.lineWidth = 2;
        ctx.stroke();
        ctx.font = '600 10px "Azeret Mono", Consolas, monospace';
        ctx.fillStyle = "#fb7185";
        ctx.textAlign = "center";
        ctx.fillText("COLLISION", lx + 12, cy + 8);
        ctx.restore();
      }

      drawNode(lyYou.x, lyYou.y, "YOU", "rgba(232, 121, 249, 1)", step === 1);
      drawNode(lyAtlas.x, lyAtlas.y, "ATLAS", "rgba(167, 139, 250, 1)", step === 2);
      drawNode(lyOther.x, lyOther.y, "OTHER", "rgba(127, 227, 245, 1)", step === 3);

      // --- RIGHT WORLD: 409 GATE + #414 SHARED CONSENSUS ---
      const rx = midX + midX * 0.5;
      const hub = { x: rx, y: cy };
      const rYou = { x: rx - Math.min(130, midX * 0.34), y: cy - 38 };
      const rAtlas = { x: rx - Math.min(130, midX * 0.34), y: cy + 38 };
      const rOther = { x: rx + Math.min(132, midX * 0.35), y: cy };

      // Connection lines to hub
      [
        [rYou, "rgba(232, 121, 249, 0.32)"],
        [rAtlas, "rgba(167, 139, 250, 0.32)"],
        [rOther, step === 3 ? "rgba(251, 113, 133, 0.45)" : "rgba(127, 227, 245, 0.34)"],
      ].forEach(([pt, col]) => {
        ctx.beginPath();
        ctx.moveTo(pt.x, pt.y);
        ctx.lineTo(hub.x, hub.y);
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      });

      // Hub consensus ring
      const pulseR = 26 + ((now * 0.014) % 18);
      ctx.beginPath();
      ctx.arc(hub.x, hub.y, pulseR, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(167, 139, 250, ${(0.45 * (1 - (pulseR - 26) / 18)).toFixed(2)})`;
      ctx.lineWidth = 1.4;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(hub.x, hub.y, 24, 0, Math.PI * 2);
      ctx.fillStyle = "#120e1e";
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = step === 6 ? "#7fe3f5" : "#a78bfa";
      ctx.stroke();

      ctx.font = '600 10px "Azeret Mono", Consolas, monospace';
      ctx.fillStyle = "#efe9dd";
      ctx.textAlign = "center";
      ctx.fillText(step >= 6 ? "#414" : step >= 2 ? "#412" : "#411", hub.x, hub.y + 3);

      // Step-specific animated packets
      if (step === 1) {
        drawPacket(rYou.x, rYou.y, hub.x, hub.y, phase, "#e879f9");
      } else if (step === 2) {
        drawPacket(rAtlas.x, rAtlas.y, hub.x, hub.y, phase, "#a78bfa");
      } else if (step === 3) {
        // 409 shield bounce
        const bounceT = phase < 0.5 ? phase * 1.1 : (1 - phase) * 1.1;
        drawPacket(rOther.x, rOther.y, hub.x + 32, hub.y, bounceT, "#fb7185");
        ctx.beginPath();
        ctx.arc(hub.x, hub.y, 33, -0.6, 0.6);
        ctx.strokeStyle = "#fb7185";
        ctx.lineWidth = 2.6;
        ctx.stroke();
        ctx.font = '600 10px "Azeret Mono", Consolas, monospace';
        ctx.fillStyle = "#fb7185";
        ctx.fillText("409", hub.x + 48, hub.y - 16);
      } else if (step === 4) {
        // Sync wave outward to OTHER
        drawPacket(hub.x, hub.y, rOther.x, rOther.y, phase, "#7fe3f5");
      } else if (step === 5) {
        drawPacket(rOther.x, rOther.y, hub.x, hub.y, phase, "#7fe3f5");
      } else if (step === 6) {
        drawPacket(rYou.x, rYou.y, hub.x, hub.y, phase, "#e879f9");
        drawPacket(rAtlas.x, rAtlas.y, hub.x, hub.y, (phase + 0.33) % 1, "#a78bfa");
        drawPacket(rOther.x, rOther.y, hub.x, hub.y, (phase + 0.66) % 1, "#7fe3f5");
      }

      drawNode(rYou.x, rYou.y, "YOU", "rgba(232, 121, 249, 1)", step === 1 || step === 6);
      drawNode(rAtlas.x, rAtlas.y, "ATLAS", "rgba(167, 139, 250, 1)", step === 2 || step === 6);
      drawNode(rOther.x, rOther.y, "OTHER", "rgba(127, 227, 245, 1)", step >= 3);
    };

    const tickStage = (now) => {
      renderStage(now);
      if (!motion.paused && visible) {
        raf = window.requestAnimationFrame(tickStage);
      } else {
        raf = 0;
      }
    };

    const syncStage = () => {
      if (!motion.paused && visible) {
        if (!raf) raf = window.requestAnimationFrame(tickStage);
      } else {
        if (raf) {
          window.cancelAnimationFrame(raf);
          raf = 0;
        }
        renderStage(performance.now());
      }
    };

    resizeStage();
    renderStage(performance.now());
    window.addEventListener("resize", () => {
      resizeStage();
      renderStage(performance.now());
    });
    motion.listeners.add(syncStage);
    syncStage();
  }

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
      cell.append(
        el("span", "grid-cell-word", entry.word),
        el("span", "grid-cell-meta", `${entry.uses} uses`),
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
