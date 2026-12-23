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
    if (window.innerWidth > 820) setOpen(false);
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

function setupTwoRuns() {
  const root = document.getElementById("two-runs");
  if (!root) return;
  const rows = Array.from(root.querySelectorAll("[data-run-step]"));
  if (!rows.length) return;
  let step = motion.paused ? 6 : 1;
  let visible = true;
  trackVisibility(root, (value) => {
    visible = value;
  });

  const apply = () => {
    rows.forEach((row) => {
      row.classList.toggle("is-live", Number(row.dataset.runStep) === step);
    });
  };

  apply();
  window.setInterval(() => {
    if (motion.paused || !visible) return;
    step = step >= 6 ? 1 : step + 1;
    apply();
  }, 2400);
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
    const row = element("div", `revision-row${index === REVISIONS.length - 1 ? " is-current" : ""}`);
    row.append(
      element("span", "rev-index", String(index + 1).padStart(2, "0")),
      element("span", "rev-text", REVISIONS[index].definition),
      element("span", "rev-meta", REVISIONS[index].meta),
    );
    revisions.append(row);
  }

  const current = REVISIONS[REVISIONS.length - 1];
  definition.textContent = current.definition;
  uses.textContent = `${current.uses} uses`;
  if (timelineUses) timelineUses.textContent = `${current.uses} uses`;
  token.textContent = current.token;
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

const MAP_PALETTE = {
  text: "rgba(244, 241, 234, 1)",
  textSoft: "rgba(244, 241, 234, 0.68)",
  line: "rgba(244, 241, 234, 0.13)",
  lineStrong: "rgba(244, 241, 234, 0.22)",
  plate: "rgba(8, 9, 10, 0.5)",
  highlight: ["rgba(255, 122, 69, 0.42)", "rgba(155, 107, 255, 0.4)", "rgba(62, 224, 200, 0.34)"],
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
        ctx.fillStyle = index % 4 === 0 ? "rgba(244, 241, 234, 0.025)" : "transparent";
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

      ctx.fillStyle = highlighted ? "rgba(244, 241, 234, 0.92)" : "rgba(244, 241, 234, 0.28)";
      ctx.beginPath();
      ctx.arc(x + cellW / 2, y + cellH * 0.25, 1.6, 0, Math.PI * 2);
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

function init() {
  setupMotion();
  setupNav();
  setupCopy();
  setupTwoRuns();
  setupWordDemo();
  setupMapDemo();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
