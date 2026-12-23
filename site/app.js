const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const MAP_WORDS = [
  "rigorous", "trace", "handoff", "scope", "backlog", "tunnel", "context", "consent",
  "consensus", "memory", "meaning", "promise", "review", "ship", "collate", "surface",
  "sense", "use", "time", "judgment", "agent", "human", "evidence", "tone",
  "tempo", "trust", "signal", "noise", "shape", "drift", "pass", "read",
  "write", "keep", "revise", "draft", "hold", "span", "guard", "landing",
  "circle", "open", "close", "narrow", "broad", "plain", "strange", "keep",
  "ask", "answer", "wait", "move", "settle", "begin", "again", "near",
  "far", "shared", "private", "common", "own", "other", "same", "new",
];

const palette = {
  paper: "#f8f1e5",
  paperDeep: "#f0e6d8",
  ink: "#0d1f17",
  inkSoft: "#3e5146",
  rule: "#d2c5b2",
  ruleSoft: "#e2d7c5",
  signal: "#d9f36b",
  coral: "#e89780",
  violet: "#b7a4c9",
  forest: "#0e251c",
};

function canvasContext(canvas) {
  const rect = canvas.getBoundingClientRect();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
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

function drawPlate(ctx, width, height, cols, rows, highlights, offset = 0) {
  const marginX = Math.max(14, width * 0.045);
  const marginY = Math.max(14, height * 0.035);
  const plateX = marginX;
  const plateY = marginY;
  const plateW = width - marginX * 2;
  const plateH = height - marginY * 2;
  const pad = Math.max(9, plateW * 0.022);
  const cellW = (plateW - pad * 2) / cols;
  const cellH = (plateH - pad * 2) / rows;

  ctx.save();
  ctx.translate(width / 2, height / 2);
  ctx.rotate(-0.012);
  ctx.translate(-width / 2, -height / 2);

  ctx.fillStyle = "rgba(13, 31, 23, 0.10)";
  ctx.fillRect(plateX + 7, plateY + 12, plateW, plateH);
  ctx.fillStyle = palette.paper;
  ctx.fillRect(plateX, plateY, plateW, plateH);
  ctx.strokeStyle = palette.rule;
  ctx.lineWidth = 1;
  ctx.strokeRect(plateX + 0.5, plateY + 0.5, plateW - 1, plateH - 1);

  ctx.save();
  ctx.beginPath();
  ctx.rect(plateX + pad, plateY + pad, plateW - pad * 2, plateH - pad * 2);
  ctx.clip();

  for (let row = 0; row < rows; row++) {
    for (let col = 0; col < cols; col++) {
      const x = plateX + pad + col * cellW;
      const y = plateY + pad + row * cellH;
      const index = row * cols + col;
      const word = MAP_WORDS[(index + offset * 3) % MAP_WORDS.length];
      const token = (col * 7 + row * 11 + offset) % 13;
      if (highlights.has(index)) {
        ctx.fillStyle = palette.signal;
      } else if (token === 0) {
        ctx.fillStyle = "rgba(183, 164, 201, 0.34)";
      } else if (token === 1) {
        ctx.fillStyle = "rgba(232, 151, 128, 0.24)";
      } else {
        ctx.fillStyle = index % 3 === 0 ? "rgba(217, 243, 107, 0.10)" : "transparent";
      }
      ctx.fillRect(x, y, cellW, cellH);

      ctx.strokeStyle = palette.ruleSoft;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x + cellW, y);
      ctx.lineTo(x + cellW, y + cellH);
      ctx.moveTo(x, y + cellH);
      ctx.lineTo(x + cellW, y + cellH);
      ctx.stroke();

      if (index % 17 === 3) continue;
      let fontSize = Math.max(8, Math.min(14, cellW * 0.29));
      ctx.font = `400 ${fontSize}px "Libre Caslon Display", Georgia, serif`;
      while (ctx.measureText(word).width > cellW - 11 && fontSize > 7) {
        fontSize -= 1;
        ctx.font = `400 ${fontSize}px "Libre Caslon Display", Georgia, serif`;
      }
      ctx.fillStyle = highlights.has(index) ? palette.ink : palette.inkSoft;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(word, x + cellW / 2, y + cellH / 2);
    }
  }
  ctx.restore();
  ctx.restore();
}

function setupHeroMap() {
  const canvas = document.getElementById("hero-map");
  if (!canvas) return;
  const draw = () => {
    const { ctx, width, height } = canvasContext(canvas);
    ctx.clearRect(0, 0, width, height);
    const highlights = new Set([1, 7, 14, 22, 29, 35]);
    drawPlate(ctx, width, height, 6, 6, highlights);
  };
  draw();
  window.addEventListener("resize", draw);
  if (!reducedMotion) {
    let tick = 0;
    window.setInterval(() => {
      tick += 1;
      const highlights = new Set([1, 7, 14, 22, 29, 35].map((n) => (n + tick * 5) % 36));
      const { ctx, width, height } = canvasContext(canvas);
      ctx.clearRect(0, 0, width, height);
      drawPlate(ctx, width, height, 6, 6, highlights);
    }, 4200);
  }
}

const REVISIONS = [
  { text: "thorough, verifiable and repeatable", meta: "human · 12:04", uses: 11 },
  { text: "careful enough to trust", meta: "atlas-4b · 16:18", uses: 14 },
  { text: "checked by a second reader", meta: "human · 09:01", uses: 14 },
];

function setupWordDemo() {
  const definition = document.getElementById("word-definition");
  const revisions = document.getElementById("word-revisions");
  const bars = document.getElementById("word-bars");
  const uses = document.getElementById("word-uses");
  const token = document.getElementById("word-token");
  if (!definition || !revisions || !bars || !uses) return;

  const heights = [1, 1, 2, 1, 3, 1, 0, 2, 1, 1, 4, 1, 2, 0, 1, 3, 1, 1, 2, 1, 0, 1, 4, 1, 2, 1, 0, 1, 2, 1];
  bars.innerHTML = "";
  for (const height of heights) {
    const bar = document.createElement("span");
    bar.style.height = `${Math.max(3, height * 12)}px`;
    if (height > 0) bar.classList.add("has-use");
    bar.style.animationDelay = `${Math.random() * 0.2}s`;
    bars.append(bar);
  }

  revisions.innerHTML = "";
  for (let index = 0; index < REVISIONS.length; index++) {
    const row = document.createElement("div");
    row.className = "revision-row";
    row.innerHTML = `<span class="rev-index">0${index + 1}</span><span class="rev-text">${REVISIONS[index].text}</span><span class="rev-meta">${REVISIONS[index].meta}</span>`;
    revisions.append(row);
  }

  let current = 1;
  const show = (index) => {
    current = index;
    definition.textContent = REVISIONS[index].text;
    definition.classList.remove("is-changing");
    void definition.offsetWidth;
    definition.classList.add("is-changing");
    uses.textContent = String(REVISIONS[index].uses);
    token.textContent = ["202612221402 · 202612221438 · 202612230801", "202612221402 · 202612221438 · 202612230916", "202612221402 · 202612221438 · 202612230941"][index];
    Array.from(revisions.children).forEach((row, rowIndex) => {
      row.classList.toggle("is-current", rowIndex === index);
      row.style.opacity = rowIndex === index ? "1" : "0.72";
    });
  };
  show(reducedMotion ? 1 : 1);
  if (!reducedMotion) {
    window.setInterval(() => show((current + 1) % REVISIONS.length), 4300);
  }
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

function setupMapDemo() {
  const canvas = document.getElementById("map-demo");
  const caption = document.getElementById("map-caption");
  if (!canvas || !caption) return;
  let step = reducedMotion ? MAP_STEPS.length - 1 : 4;
  const draw = () => {
    const { ctx, width, height } = canvasContext(canvas);
    const current = MAP_STEPS[step];
    ctx.clearRect(0, 0, width, height);
    const count = current.cols * current.rows;
    const highlights = new Set(Array.from({ length: Math.max(1, Math.floor(count / 5)) }, (_, i) => (i * 5 + 1) % count));
    drawPlate(ctx, width, height, current.cols, current.rows, highlights, step);
    caption.textContent = current.label;
  };
  draw();
  window.addEventListener("resize", draw);
  if (!reducedMotion) {
    window.setInterval(() => {
      step = step >= MAP_STEPS.length - 1 ? 4 : step + 1;
      draw();
    }, 2600);
  }
}

const MESH_STEPS = [
  { lane: "human", actor: "human · define", text: "“Use tunnel for a private channel between agents.”", seq: "", a: 0, b: 0, status: "synced" },
  { lane: "a", actor: "atlas-4b · sense.created", text: "tunnel — a private channel between agents", seq: "412", a: 412, b: 0, status: "synced" },
  { lane: "b", actor: "other-4b · write", text: "409 language_sync_required — cursor 0, latest 412", seq: "", a: 412, b: 0, status: "blocked", gate: true },
  { lane: "b", actor: "other-4b · sync", text: "reads the delta; sees the new sense", seq: "412", a: 412, b: 412, status: "synced" },
  { lane: "b", actor: "other-4b · act.challenge", text: "“Which tunnel do you mean?”", seq: "413", a: 412, b: 413, status: "synced" },
  { lane: "a", actor: "atlas-4b · act.confirm", text: "“A private channel the person cannot see.”", seq: "414", a: 414, b: 413, status: "synced" },
];

function setupMeshDemo() {
  const events = document.getElementById("feed-events");
  const status = document.getElementById("feed-status");
  const cursorA = document.getElementById("cursor-a");
  const cursorB = document.getElementById("cursor-b");
  if (!events || !status || !cursorA || !cursorB) return;

  const laneEls = new Map(
    Array.from(document.querySelectorAll(".lane")).map((el) => [el.dataset.lane, el])
  );

  const render = (index) => {
    events.innerHTML = "";
    const upto = reducedMotion ? MESH_STEPS.length : index + 1;
    MESH_STEPS.slice(0, upto).forEach((item, row) => {
      const li = document.createElement("li");
      li.className = `feed-event${item.gate ? " is-gate" : ""}${reducedMotion || row < upto - 1 ? " is-visible" : ""}`;
      li.innerHTML = `<span class="event-seq">${item.seq ? `#${item.seq}` : "—"}</span><span class="event-body"><span class="event-actor">${item.actor}</span><span class="event-text">${item.text}</span></span>`;
      events.append(li);
      if (!reducedMotion && row === upto - 1) {
        window.requestAnimationFrame(() => li.classList.add("is-visible"));
      }
    });
    const current = MESH_STEPS[upto - 1];
    cursorA.textContent = `cursor ${current.a}`;
    cursorB.textContent = `cursor ${current.b}`;
    status.textContent = current.status;
    status.classList.toggle("is-blocked", Boolean(current.gate));
    laneEls.forEach((el, key) => {
      el.classList.toggle("is-active", key === current.lane);
      el.classList.toggle("is-blocked", Boolean(current.gate) && key === "b");
    });
    events.scrollTop = events.scrollHeight;
  };

  render(reducedMotion ? MESH_STEPS.length - 1 : 0);
  if (!reducedMotion) {
    let index = 1;
    window.setInterval(() => {
      if (index >= MESH_STEPS.length) {
        index = 0;
        render(index);
        index = 1;
        return;
      }
      render(index);
      index += 1;
    }, 2500);
  }
}

function init() {
  setupHeroMap();
  setupWordDemo();
  setupMapDemo();
  setupMeshDemo();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
