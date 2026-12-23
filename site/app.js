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
    /* Private mode. The page still works for this visit. */
  }
}

const storedMotion = readMotion();
const motion = {
  paused: storedMotion === "off" ? true : storedMotion === "on" ? false : motionQuery.matches,
};

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function fitCanvas(canvas) {
  const rect = canvas.getBoundingClientRect();
  if (rect.width < 1 || rect.height < 1) return null;
  const dpr = Math.min(window.devicePixelRatio || 1, 1.6);
  const width = Math.max(1, Math.round(rect.width * dpr));
  const height = Math.max(1, Math.round(rect.height * dpr));
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, width: rect.width, height: rect.height };
}

function trackVisibility(target, onChange) {
  if (!target) return;
  if (!("IntersectionObserver" in window)) {
    onChange(true);
    return;
  }
  const observer = new IntersectionObserver(
    (entries) => onChange(entries.some((entry) => entry.isIntersecting)),
    { threshold: 0.12 },
  );
  observer.observe(target);
}

function makeRamp(stops, steps = 96) {
  const ramp = [];
  for (let index = 0; index < steps; index += 1) {
    const position = (index / (steps - 1)) * (stops.length - 1);
    const left = Math.min(Math.floor(position), stops.length - 2);
    const mix = position - left;
    const rgb = stops[left].map((channel, axis) =>
      Math.round(channel + (stops[left + 1][axis] - channel) * mix),
    );
    ramp.push(`rgb(${rgb[0]},${rgb[1]},${rgb[2]})`);
  }
  return ramp;
}

const HERO_STOPS = [
  [255, 122, 69],
  [255, 79, 139],
  [155, 107, 255],
  [62, 224, 200],
  [255, 122, 69],
];

const MAP_WORDS = [
  "safe", "trace", "handoff", "scope", "backlog", "tunnel", "context", "consent",
  "consensus", "memory", "meaning", "promise", "review", "ship", "collate", "surface",
  "sense", "use", "time", "judgment", "agent", "human", "evidence", "tone",
  "tempo", "trust", "signal", "noise", "shape", "drift", "pass", "read",
  "write", "keep", "revise", "draft", "hold", "span", "guard", "landing",
  "circle", "open", "close", "narrow", "broad", "plain", "strange", "keep",
  "ask", "answer", "wait", "move", "settle", "begin", "again", "near",
  "far", "shared", "private", "common", "own", "other", "same", "new",
];

function setupMotion() {
  const button = document.getElementById("motion-toggle");
  const apply = () => {
    if (!button) return;
    button.setAttribute("aria-pressed", String(!motion.paused));
    button.title = motion.paused ? "Play motion" : "Pause motion";
  };
  if (!button) return;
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
    if (window.innerWidth > 920) setOpen(false);
  });
}

function setupCopy() {
  const button = document.getElementById("copy-command");
  if (!button) return;
  const command = button.dataset.copy || "";
  button.addEventListener("click", async () => {
    const original = button.textContent;
    try {
      await navigator.clipboard.writeText(command);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Copy failed";
    }
    window.setTimeout(() => {
      button.textContent = original;
    }, 1700);
  });
}

function setupHeroField() {
  const canvas = document.getElementById("hero-field");
  if (!canvas) return;
  const ramp = makeRamp(HERO_STOPS);
  let visible = true;
  trackVisibility(canvas, (value) => {
    visible = value;
  });

  const draw = (time) => {
    const size = fitCanvas(canvas);
    if (!size) return;
    const { ctx, width, height } = size;
    ctx.clearRect(0, 0, width, height);
    const spacing = Math.max(7, Math.min(10, width / 62));
    const cols = Math.ceil(width / spacing) + 1;
    const rows = Math.ceil(height / spacing) + 1;
    const cx = width * 0.59;
    const cy = height * 0.63;

    for (let row = 0; row < rows; row += 1) {
      for (let col = 0; col < cols; col += 1) {
        const x = col * spacing + Math.sin(row * 0.7 + time * 0.00012) * spacing * 0.16;
        const y = row * spacing + Math.cos(col * 0.6 + time * 0.0001) * spacing * 0.16;
        const dx = x - cx;
        const dy = y - cy;
        const radius = Math.hypot(dx, dy);
        const angle = Math.atan2(dy, dx);
        const ring = 0.5 + 0.5 * Math.sin(radius * 0.105 - time * 0.00055 + angle * 2);
        const sizeOfDot = 0.42 + 1.72 * Math.pow(ring, 2.2);
        const phase = (0.5 + 0.5 * Math.sin(angle * 1.3 + time * 0.0002 + (x / width) * 2 + (y / height) * 1.5)) % 1;
        ctx.globalAlpha = 0.34 + 0.56 * ring;
        ctx.fillStyle = ramp[Math.floor(phase * ramp.length) % ramp.length];
        ctx.beginPath();
        ctx.arc(x, y, sizeOfDot, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    ctx.globalAlpha = 1;
  };

  draw(performance.now());
  window.addEventListener("resize", () => draw(performance.now()));
  window.setInterval(() => {
    if (!motion.paused && visible) draw(performance.now());
  }, 40);
}

function setupHeroMeanings() {
  const cards = Array.from(document.querySelectorAll(".meaning"));
  const stage = document.querySelector(".hero-stage");
  if (!cards.length) return;
  let visible = true;
  let index = 0;
  trackVisibility(stage, (value) => {
    visible = value;
  });
  const apply = () => {
    cards.forEach((card, cardIndex) => card.classList.toggle("is-active", cardIndex === index));
  };
  apply();
  window.setInterval(() => {
    if (motion.paused || !visible) return;
    index = (index + 1) % cards.length;
    apply();
  }, 3200);
}

const REVISIONS = [
  {
    definition: "reversible",
    meta: "atlas · 14:02",
    uses: 6,
    token: "202612231402 · 202612231406",
  },
  {
    definition: "no data loss",
    meta: "other · 14:08",
    uses: 9,
    token: "202612231402 · 202612231408",
  },
  {
    definition: "covered by tests",
    meta: "you · 14:11",
    uses: 11,
    token: "202612231402 · 202612231411",
  },
  {
    definition: "reversible and no data loss",
    meta: "you · 14:12",
    uses: 14,
    token: "202612231402 · 202612231412",
  },
];

function setupWordDemo() {
  const definition = document.getElementById("word-definition");
  const revisions = document.getElementById("word-revisions");
  const bars = document.getElementById("word-bars");
  const uses = document.getElementById("word-uses");
  const timelineUses = document.getElementById("timeline-uses");
  const token = document.getElementById("word-token");
  if (!definition || !revisions || !bars || !uses || !token) return;

  const heights = [1, 1, 2, 1, 3, 1, 0, 2, 1, 1, 4, 1, 2, 0, 1, 3, 1, 1, 2, 1, 0, 1, 4, 1, 2, 1, 0, 1, 2, 1];
  bars.replaceChildren();
  for (const height of heights) {
    const bar = element("span", "bar");
    bar.style.height = `${Math.max(3, height * 12)}px`;
    if (height > 0) bar.classList.add("is-on");
    bars.append(bar);
  }

  revisions.replaceChildren();
  for (let index = 0; index < REVISIONS.length; index += 1) {
    const row = element("div", "revision-row");
    row.append(
      element("span", "rev-index", String(index + 1).padStart(2, "0")),
      element("span", "rev-text", REVISIONS[index].definition),
      element("span", "rev-meta", REVISIONS[index].meta),
    );
    revisions.append(row);
  }

  let current = 3;
  const show = (index, animate = true) => {
    current = index;
    const item = REVISIONS[index];
    const apply = () => {
      definition.textContent = item.definition;
      uses.textContent = `${item.uses} uses`;
      if (timelineUses) timelineUses.textContent = `${item.uses} uses`;
      token.textContent = item.token;
      Array.from(revisions.children).forEach((row, rowIndex) => {
        row.classList.toggle("is-current", rowIndex === index);
      });
    };
    if (animate) {
      definition.classList.add("is-changing");
      window.setTimeout(() => {
        apply();
        definition.classList.remove("is-changing");
      }, 140);
    } else {
      apply();
    }
  };

  let visible = true;
  trackVisibility(revisions.closest(".ledger"), (value) => {
    visible = value;
  });
  show(current, false);
  window.setInterval(() => {
    if (motion.paused || !visible) return;
    show((current + 1) % REVISIONS.length);
  }, 4300);
}

const MAP_STEPS = [
  { cols: 1, rows: 1, label: "1 × 1 · one word" },
  { cols: 1, rows: 2, label: "1 × 2 · two words" },
  { cols: 2, rows: 2, label: "2 × 2 · four words" },
  { cols: 3, rows: 2, label: "3 × 2 · six words" },
  { cols: 3, rows: 3, label: "3 × 3 · nine words" },
  { cols: 4, rows: 3, label: "4 × 3 · twelve words" },
  { cols: 4, rows: 4, label: "4 × 4 · sixteen words" },
];

const MAP_PALETTE = {
  text: "rgba(244, 237, 228, 1)",
  textSoft: "rgba(244, 237, 228, 0.72)",
  line: "rgba(244, 237, 228, 0.14)",
  lineStrong: "rgba(244, 237, 228, 0.24)",
  plate: "rgba(5, 4, 9, 0.42)",
  highlight: ["rgba(255, 122, 69, 0.46)", "rgba(155, 107, 255, 0.44)", "rgba(62, 224, 200, 0.38)"],
};

function drawPlate(ctx, width, height, cols, rows, highlights, offset = 0) {
  const marginX = Math.max(14, width * 0.045);
  const marginY = Math.max(14, height * 0.04);
  const plateX = marginX;
  const plateY = marginY;
  const plateW = width - marginX * 2;
  const plateH = height - marginY * 2;
  const pad = Math.max(9, plateW * 0.022);
  const cellW = (plateW - pad * 2) / cols;
  const cellH = (plateH - pad * 2) / rows;

  ctx.save();
  ctx.fillStyle = MAP_PALETTE.plate;
  ctx.fillRect(plateX, plateY, plateW, plateH);
  ctx.strokeStyle = MAP_PALETTE.lineStrong;
  ctx.lineWidth = 1;
  ctx.strokeRect(plateX + 0.5, plateY + 0.5, plateW - 1, plateH - 1);

  ctx.save();
  ctx.beginPath();
  ctx.rect(plateX + pad, plateY + pad, plateW - pad * 2, plateH - pad * 2);
  ctx.clip();

  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      const x = plateX + pad + col * cellW;
      const y = plateY + pad + row * cellH;
      const index = row * cols + col;
      const word = MAP_WORDS[(index + offset * 3) % MAP_WORDS.length];
      const highlighted = highlights.has(index);

      if (highlighted) {
        ctx.fillStyle = MAP_PALETTE.highlight[index % MAP_PALETTE.highlight.length];
      } else {
        ctx.fillStyle = index % 4 === 0 ? "rgba(244, 237, 228, 0.025)" : "transparent";
      }
      ctx.fillRect(x, y, cellW, cellH);

      ctx.strokeStyle = MAP_PALETTE.line;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x + cellW, y);
      ctx.lineTo(x + cellW, y + cellH);
      ctx.moveTo(x, y + cellH);
      ctx.lineTo(x + cellW, y + cellH);
      ctx.stroke();

      ctx.fillStyle = highlighted ? "rgba(244, 237, 228, 0.92)" : "rgba(244, 237, 228, 0.30)";
      ctx.beginPath();
      ctx.arc(x + cellW / 2, y + cellH * 0.25, 1.7, 0, Math.PI * 2);
      ctx.fill();

      let fontSize = Math.max(9, Math.min(20, cellW * 0.26));
      ctx.font = `400 ${fontSize}px "Libre Caslon Display", Georgia, serif`;
      while (ctx.measureText(word).width > cellW - 12 && fontSize > 7) {
        fontSize -= 1;
        ctx.font = `400 ${fontSize}px "Libre Caslon Display", Georgia, serif`;
      }
      ctx.fillStyle = highlighted ? MAP_PALETTE.text : MAP_PALETTE.textSoft;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(word, x + cellW / 2, y + cellH * 0.62);
    }
  }
  ctx.restore();
  ctx.restore();
}

function setupMapDemo() {
  const canvas = document.getElementById("map-demo");
  const caption = document.getElementById("map-caption");
  if (!canvas || !caption) return;
  let step = motion.paused ? MAP_STEPS.length - 1 : 4;
  let visible = true;
  trackVisibility(canvas, (value) => {
    visible = value;
  });

  const draw = () => {
    const size = fitCanvas(canvas);
    if (!size) return;
    const { ctx, width, height } = size;
    const current = MAP_STEPS[step];
    ctx.clearRect(0, 0, width, height);
    const count = current.cols * current.rows;
    const highlights = new Set(
      Array.from({ length: Math.max(1, Math.floor(count / 5)) }, (_, index) => (index * 5 + 1) % count),
    );
    drawPlate(ctx, width, height, current.cols, current.rows, highlights, step);
    caption.textContent = current.label;
  };

  draw();
  document.fonts?.ready?.then(draw);
  window.addEventListener("resize", draw);
  window.setInterval(() => {
    if (motion.paused || !visible) return;
    step = step >= MAP_STEPS.length - 1 ? 4 : step + 1;
    draw();
  }, 2600);
}

const MESH_MODES = {
  private: {
    label: "private context",
    status: "no shared event",
    steps: [
      { lane: "you", actor: "you · request", text: "“Make the migration safe.”", seq: "", atlas: 0, other: 0 },
      { lane: "atlas", actor: "atlas · private note", text: "safe = reversible", seq: "", atlas: 0, other: 0 },
      { lane: "other", actor: "other · private note", text: "safe = no data loss", seq: "", atlas: 0, other: 0 },
    ],
  },
  recorded: {
    label: "language feed",
    status: "synced",
    steps: [
      { lane: "you", actor: "you · request", text: "“Make the migration safe.”", seq: "", atlas: 0, other: 0 },
      { lane: "atlas", actor: "atlas · sense.created", text: "safe — reversible", seq: "412", atlas: 412, other: 0 },
      { lane: "other", actor: "other · write", text: "409 language_sync_required — cursor 0, latest 412", seq: "", atlas: 412, other: 0, gate: true },
      { lane: "other", actor: "other · sync", text: "reads the delta; sees reversible", seq: "412", atlas: 412, other: 412 },
      { lane: "other", actor: "other · act.challenge", text: "“Reversible, or no data loss?”", seq: "413", atlas: 412, other: 413 },
      { lane: "atlas", actor: "atlas · act.confirm", text: "“Both. Reversible and no data loss.”", seq: "414", atlas: 414, other: 413 },
    ],
  },
};

function setupMeshDemo() {
  const shell = document.getElementById("mesh-shell");
  const events = document.getElementById("feed-events");
  const status = document.getElementById("feed-status");
  const feedLabel = document.getElementById("feed-label");
  const cursorAtlas = document.getElementById("cursor-atlas");
  const cursorOther = document.getElementById("cursor-other");
  if (!shell || !events || !status || !feedLabel || !cursorAtlas || !cursorOther) return;

  const buttons = Array.from(document.querySelectorAll("[data-mesh-mode]"));
  const laneEls = new Map(
    Array.from(document.querySelectorAll(".lane")).map((lane) => [lane.dataset.lane, lane]),
  );
  let mode = "recorded";
  let index = 0;
  let visible = true;
  trackVisibility(shell, (value) => {
    visible = value;
  });

  const render = () => {
    const model = MESH_MODES[mode];
    const lastStep = motion.paused ? model.steps.length - 1 : index;
    const upto = Math.min(lastStep + 1, model.steps.length);
    const current = model.steps[upto - 1];

    events.replaceChildren();
    model.steps.slice(0, upto).forEach((item) => {
      const row = element("li", `feed-event${item.gate ? " is-gate" : ""}`);
      row.append(
        element("span", "event-seq", item.seq ? `#${item.seq}` : "—"),
        element(
          "span",
          "event-body",
        ),
      );
      const body = row.lastElementChild;
      body.append(
        element("span", "event-actor", item.actor),
        element("span", "event-text", item.text),
      );
      events.append(row);
    });

    cursorAtlas.textContent = `cursor ${current.atlas}`;
    cursorOther.textContent = `cursor ${current.other}`;
    feedLabel.textContent = model.label;
    status.textContent = mode === "private" ? model.status : current.gate ? "blocked" : model.status;
    status.classList.toggle("is-blocked", mode === "private" || Boolean(current.gate));
    shell.dataset.mode = mode;

    laneEls.forEach((lane, key) => {
      lane.classList.toggle("is-active", key === current.lane);
      lane.classList.toggle("is-blocked", Boolean(current.gate) && key === current.lane);
    });

    buttons.forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.meshMode === mode));
    });
  };

  buttons.forEach((button) => {
    button.addEventListener("click", () => {
      const next = button.dataset.meshMode;
      if (next === mode) return;
      mode = next;
      index = 0;
      render();
    });
  });

  render();
  window.setInterval(() => {
    if (motion.paused || !visible) return;
    const steps = MESH_MODES[mode].steps.length;
    index = (index + 1) % steps;
    render();
  }, 2500);
}

function init() {
  setupMotion();
  setupNav();
  setupCopy();
  setupHeroField();
  setupHeroMeanings();
  setupWordDemo();
  setupMapDemo();
  setupMeshDemo();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
