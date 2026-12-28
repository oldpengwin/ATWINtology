/* ATWIN's in-tab guide: local repo retrieval + a small browser model.
 *
 * The repo index is static. The model runs in this tab after a one-time
 * download; the question is not sent to an API and no key is shipped. WebGPU
 * gets the 360M model, and browsers without it load the same weights on the
 * CPU. If the model cannot load or the answer does not match the retrieved
 * repository text, the guide shows those excerpts instead.
 */
(function () {
  "use strict";

  const TRANSFORMERS_URL = "https://cdn.jsdelivr.net/npm/@huggingface/transformers@4.3.2";
  const GPU_MODEL = {
    id: "HuggingFaceTB/SmolLM2-360M-Instruct",
    dtype: "q4f16",
    device: "webgpu",
    label: "SmolLM2-360M",
    gpu: true,
  };
  const CPU_MODEL = {
    id: "HuggingFaceTB/SmolLM2-360M-Instruct",
    dtype: "q4",
    device: "wasm",
    label: "SmolLM2-360M",
    gpu: false,
  };
  const SYSTEM_PROMPT = [
    "You are ATWIN, the small vector-eyed guide on the ATWINtology website.",
    "Answer the visitor's question about the ATWINtology repository using only the REFERENCE EXCERPTS.",
    "Answer directly in one to three short sentences.",
    "Do not start with 'The reference text' and do not mention the excerpts.",
    "Spell the product ATWINtology exactly.",
    "For a yes/no question, begin with Yes or No exactly as the excerpts state it, then add the reason from the excerpts. Never answer with only Yes or No.",
    "Use only facts stated in the excerpts; do not invent features, commands, numbers, or file names.",
    "If the excerpts do not answer the question, say so plainly and name the nearest documented topic.",
    "Do not output links, citations, or markdown code fences.",
  ].join(" ");

  const STOP_WORDS = new Set(
    "a an and are as at be been by can could did do does for from has have how i if in into is it its me my of on or our so that the their them there these they this to was we were what when where which who why will with would you your".split(" ")
  );
  const SYNONYMS = {
    lane: ["lanes"],
    lanes: ["lane"],
    agent: ["agents"],
    agents: ["agent"],
    model: ["models"],
    models: ["model"],
    term: ["terms"],
    terms: ["term"],
    sense: ["senses"],
    senses: ["sense"],
    revision: ["revisions"],
    revisions: ["revision"],
    define: ["definition", "definitions"],
    definition: ["define", "definitions"],
    semantics: ["rdf", "ontology", "shacl", "owl", "semantic", "meaning"],
    semantic: ["rdf", "ontology", "shacl", "owl", "meaning"],
    meaning: ["semantic", "semantics"],
    ontology: ["rdf", "semantics", "shacl", "owl"],
    rdf: ["rdflib", "ontology", "semantics", "shacl", "owl"],
    shacl: ["pyshacl"],
    owl: ["owl-rl"],
    install: ["quickstart", "setup", "agent"],
    quickstart: ["install", "run", "setup"],
    run: ["install", "local"],
    setup: ["install", "agent"],
    handoff: ["resume", "checkpoint"],
    resume: ["handoff", "checkpoint"],
    checkpoint: ["handoff", "resume"],
    gate: ["409", "sync"],
    sync: ["409", "cursor", "gate", "feed"],
    "409": ["sync", "gate", "cursor"],
    cursor: ["409", "sync", "feed", "language", "stale"],
    feed: ["cursor", "sync", "409", "language"],
    old: ["stale", "outdated"],
    stale: ["old", "outdated"],
    outdated: ["stale", "old"],
    write: ["writes", "writing"],
    writes: ["write", "writing"],
    writing: ["write", "writes"],
    repo: ["repository"],
    repository: ["repo"],
    claude: ["mcp", "cursor", "codex", "opencode", "install"],
    cursor: ["mcp", "claude", "codex", "opencode", "install"],
    codex: ["mcp", "claude", "cursor", "opencode", "install"],
    opencode: ["mcp", "claude", "cursor", "codex", "install"],
    mcp: ["claude", "cursor", "codex", "opencode", "stdio"],
    taxonomy: ["class", "classes", "grid"],
    class: ["taxonomy", "classes"],
    classes: ["taxonomy", "class"],
    contention: ["cooldown", "term_contention"],
    cooldown: ["contention"],
    clarify: ["clarification", "duplicate"],
    clarification: ["duplicate", "clarify"],
    duplicate: ["clarification", "clarify"],
  };
  const FAQ_ROUTES = [
    {
      pattern: /\b(what (does|do) (it|atwintology|this) do|what is atwintology)\b/i,
      title: "What is ATWINtology?",
    },
    {
      pattern: /\b(install|setup|set up|configure|claude code|codex|opencode)\b/i,
      title: "How do I install an agent?",
    },
    {
      pattern: /\b(lane|lanes|human lane|agent lane|write lane)\b/i,
      title: "What are lanes?",
    },
    {
      pattern: /\b(rdf|rdfs|owl|shacl|sparql|ontology|ontologies|semantic|semantics|meaning layer)\b/i,
      title: "Do I need RDF?",
    },
    {
      pattern: /\b(409|sync|stale|cursor|language_sync_required|language feed)\b/i,
      title: "How does the 409 gate work?",
    },
    {
      pattern: /\b(handoff|resume|checkpoint|continuation)\b/i,
      title: "How does handoff work?",
    },
    {
      pattern: /\b(guess|guessing|private definitions?|operational definitions?|passive docs?|opt-in wikis?)\b/i,
      title: "Why do agents guess?",
    },
  ];

  let knowledgePromise = null;
  let index = null;
  let libraryPromise = null;
  let library = null;
  let engine = null;
  let tokenizer = null;
  let modelLabel = "";
  let enginePromise = null;

  const noop = () => {};
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

  function tokenize(value) {
    return (String(value || "").toLowerCase().match(/[a-z0-9][a-z0-9_-]*/g) || []).filter(
      (token) => token.length > 1 && !STOP_WORDS.has(token)
    );
  }

  function queryTokens(question) {
    const expanded = [];
    for (const token of tokenize(question)) {
      expanded.push(token);
      const synonyms = SYNONYMS[token];
      if (synonyms) expanded.push(...synonyms);
    }
    return [...new Set(expanded)];
  }

  function buildIndex(payload) {
    const chunks = Array.isArray(payload.chunks)
      ? payload.chunks.filter(
          (chunk) => chunk && typeof chunk.text === "string" && chunk.text.trim()
        )
      : [];
    const df = new Map();
    const docs = chunks.map((chunk, position) => {
      const textTokens = tokenize(chunk.title + " " + chunk.text);
      const titleTokens = new Set(tokenize(chunk.title));
      const tf = new Map();
      for (const token of textTokens) tf.set(token, (tf.get(token) || 0) + 1);
      for (const token of new Set(textTokens)) df.set(token, (df.get(token) || 0) + 1);
      return {
        ...chunk,
        position,
        tf,
        titleTokens,
        textLower: String(chunk.text).toLowerCase(),
        titleLower: String(chunk.title).toLowerCase().replace(/[^a-z0-9]+/g, " ").trim(),
      };
    });
    return { docs, df };
  }

  function retrieveFromIndex(source, question, count = 3) {
    const qTokens = queryTokens(question);
    const docs = source && Array.isArray(source.docs) ? source.docs : [];
    if (!docs.length) return [];
    if (!qTokens.length) return docs.slice(0, count);
    const total = docs.length;
    const normalizedQuestion = String(question || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
    const score = (doc) => {
      let result = 0;
      for (const token of qTokens) {
        const df = source.df.get(token) || 0;
        const idf = Math.log(1 + (total + 1) / (df + 1));
        if (doc.titleTokens.has(token)) result += idf * 2.4;
        const tf = doc.tf.get(token) || 0;
        if (tf) result += idf * (1 + Math.log(1 + tf));
      }
      if (normalizedQuestion.length > 5) {
        if (doc.titleLower === normalizedQuestion) result += 12;
        if (doc.textLower.replace(/[^a-z0-9]+/g, " ").includes(normalizedQuestion)) result += 2;
      }
      if (doc.source === "Overview") result *= 1.35;
      return result;
    };
    const ranked = docs
      .map((doc) => ({ doc, score: score(doc) }))
      .filter((entry) => entry.score > 0)
      .sort((a, b) => b.score - a.score || a.doc.position - b.doc.position);
    if (!ranked.length) return [];
    if (ranked[0].doc.titleLower === normalizedQuestion) return [ranked[0].doc];
    const faqRoute = FAQ_ROUTES.find((route) => route.pattern.test(question));
    if (faqRoute) {
      const routeTitle = faqRoute.title.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
      const faq = docs.find((doc) => doc.titleLower === routeTitle);
      if (faq) {
        return [
          faq,
          ...ranked
            .filter((entry) => entry.doc !== faq)
            .slice(0, count - 1)
            .map((entry) => entry.doc),
        ];
      }
    }
    return ranked.slice(0, count).map((entry) => entry.doc);
  }

  async function ensureKnowledge() {
    if (index) return index;
    if (!knowledgePromise) {
      knowledgePromise = (async () => {
        const response = await fetch("knowledge.json", { cache: "no-cache" });
        if (!response.ok) throw new Error("knowledge_unavailable");
        const payload = await response.json();
        index = buildIndex(payload);
        return index;
      })().catch((error) => {
        knowledgePromise = null;
        throw error;
      });
    }
    return knowledgePromise;
  }

  async function hasUsableWebGPU() {
    if (!("gpu" in navigator)) return false;
    try {
      const adapter = await navigator.gpu.requestAdapter();
      return Boolean(adapter);
    } catch {
      return false;
    }
  }

  function progressText(spec, event, onStatus) {
    if (!event || event.status !== "progress" || !event.total) return;
    const percent = clamp(Math.round((event.loaded / event.total) * 100), 0, 100);
    const megabytes = Math.round(event.total / 1048576);
    onStatus(
      `Loading ${spec.label} for this browser — ${percent}% of ~${megabytes} MB (first time only)`
    );
  }

  async function loadLibrary() {
    if (library) return library;
    if (!libraryPromise) {
      libraryPromise = import(TRANSFORMERS_URL)
        .then((module) => {
          library = module;
          if (module.env) {
            module.env.allowLocalModels = false;
            module.env.useBrowserCache = true;
            if (module.env.backends && module.env.backends.onnx && module.env.backends.onnx.wasm) {
              module.env.backends.onnx.wasm.numThreads = 1;
            }
          }
          return module;
        })
        .catch((error) => {
          libraryPromise = null;
          throw error;
        });
    }
    return libraryPromise;
  }

  async function loadEngine(onStatus) {
    if (engine) return;
    if (enginePromise) return enginePromise;
    const update = typeof onStatus === "function" ? onStatus : noop;
    enginePromise = (async () => {
      const module = await loadLibrary();
      const gpu = await hasUsableWebGPU();
      const candidates = gpu ? [GPU_MODEL, CPU_MODEL] : [CPU_MODEL];
      let lastError = null;
      for (const spec of candidates) {
        try {
          update(`Opening the local model (${spec.label})…`);
          const pipe = await module.pipeline("text-generation", spec.id, {
            device: spec.device,
            dtype: spec.dtype,
            progress_callback: (event) => progressText(spec, event, update),
          });
          let tok = pipe && pipe.tokenizer;
          if (!tok || typeof tok.apply_chat_template !== "function") {
            tok = await module.AutoTokenizer.from_pretrained(spec.id);
          }
          engine = pipe;
          tokenizer = tok;
          modelLabel = spec.label;
          return;
        } catch (error) {
          lastError = error;
          if (spec.gpu) {
            update("WebGPU is not usable here; loading the CPU version of the model…");
          }
        }
      }
      throw lastError || new Error("model_unavailable");
    })().catch((error) => {
      enginePromise = null;
      throw error;
    });
    return enginePromise;
  }

  function cleanAnswer(value) {
    return String(value || "")
      .replace(/<\|[^|>]+\|>/g, " ")
      .replace(/^\s*(ATWIN|Assistant|Answer)\s*:\s*/i, "")
      .trim()
      .slice(0, 2000);
  }

  function shortAnswer(value) {
    const text = cleanAnswer(value)
      .replace(/\bAtwinitology\b|\bAtwinTology\b|\batwintology\b/g, "ATWINtology")
      .replace(/^\s*(the reference text|the excerpts?)\s+(says?|describes?|states?)\s+(that\s+)?/i, "");
    const sentences = text.split(/(?<=[.!?])\s+/).filter(Boolean);
    const seen = new Set();
    const kept = [];
    for (const sentence of sentences) {
      const key = sentence.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
      if (!key || seen.has(key)) continue;
      seen.add(key);
      kept.push(sentence);
      if (kept.length === 3) break;
    }
    return (kept.length ? kept : [text]).join(" ").trim().slice(0, 700);
  }

  function groundedIn(text, chunks) {
    const source = new Set(tokenize(chunks.map((chunk) => `${chunk.title} ${chunk.text}`).join(" ")));
    const answer = tokenize(text);
    if (!answer.length) return false;
    return answer.filter((token) => source.has(token)).length / answer.length >= 0.9;
  }

  function looksLikePromptEcho(text, chunks) {
    if (/REFERENCE EXCERPTS/i.test(text)) return true;
    if (/(?:^|\n)\s*\[\d+\]\s/.test(text)) return true;
    const lower = text.toLowerCase();
    let titles = 0;
    for (const chunk of chunks) {
      const title = String(chunk.title || "").toLowerCase().trim();
      if (title && lower.includes(title)) titles += 1;
    }
    return titles >= 2;
  }

  function contradictsYesNo(question, text, chunks) {
    const actual = (text.trim().match(/^(yes|no)\b/i) || [])[0];
    if (!/^(do|does|did|is|are|can|should|will|would|have|has|need)\b/i.test(question.trim())) {
      return Boolean(actual);
    }
    const source = String(chunks[0] && chunks[0].text ? chunks[0].text : "").trim();
    const expected = source.match(/^(yes|no)\b/i);
    return Boolean(expected && actual && expected[0].toLowerCase() !== actual.toLowerCase());
  }

  function fallbackAnswer(chunks, reason = "unavailable") {
    const pieces = chunks.slice(0, 2).map((chunk) => {
      const text = String(chunk.text || "").replace(/\s+/g, " ").trim();
      return text.length > 620 ? text.slice(0, 620).replace(/\s+\S*$/, "") + "…" : text;
    });
    const lead = reason === "ungrounded"
      ? "ATWIN's local answer did not match the repository text closely enough, so here are the closest repository excerpts:"
      : "ATWIN's local model could not load in this browser, so here are the closest repository excerpts:";
    return [lead, ...pieces].join("\n\n");
  }

  function messageList(question, chunks, history) {
    const references = chunks
      .map((chunk, position) => `[${position + 1}] ${chunk.title}\n${chunk.text}`)
      .join("\n\n");
    const messages = [{ role: "system", content: SYSTEM_PROMPT }];
    for (const item of (Array.isArray(history) ? history : []).slice(-4)) {
      const role = item && (item.role === "user" || item.role === "assistant") ? item.role : null;
      const content = item && typeof item.content === "string" ? item.content.trim().slice(0, 900) : "";
      if (role && content) messages.push({ role, content });
    }
    messages.push({
      role: "user",
      content: `REFERENCE EXCERPTS (use only these):\n${references}\n\nQUESTION: ${question}`,
    });
    return messages;
  }

  async function answer(question, options = {}) {
    const promptText = String(question || "").trim().slice(0, 500);
    const onStatus = typeof options.onStatus === "function" ? options.onStatus : noop;
    if (!promptText) return { answer: "Ask me about the repository.", mode: "empty" };
    onStatus("Looking through the repository…");
    let source;
    try {
      source = await ensureKnowledge();
    } catch (error) {
      console.error("ATWIN knowledge failed", error);
      return {
        answer: "The repository index could not load from this site. Reload the page and try again.",
        mode: "error",
      };
    }
    const chunks = retrieveFromIndex(source, promptText, 3);
    if (!chunks.length) {
      return {
        answer: "I could not find a matching section in this repository's docs. Try a more specific word, such as sync, handoff, lane, taxonomy, or RDF.",
        mode: "none",
      };
    }
    const normalizedQuestion = promptText.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
    if (chunks.length === 1 && chunks[0].titleLower === normalizedQuestion) {
      const exact = shortAnswer(chunks[0].text);
      if (exact) return { answer: exact, mode: "exact" };
    }
    const routedFaq = FAQ_ROUTES.find((route) => route.pattern.test(promptText));
    if (routedFaq && chunks[0] && chunks[0].source === "Overview") {
      const routeTitle = routedFaq.title.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
      if (chunks[0].titleLower === routeTitle) {
        const routed = shortAnswer(chunks[0].text);
        if (routed) return { answer: routed, mode: "faq" };
      }
    }
    let generated;
    try {
      await loadEngine(onStatus);
      if (!engine) throw new Error("model_unavailable");
      onStatus("Thinking…");
      const output = await engine(messageList(promptText, chunks, options.history), {
        max_new_tokens: 150,
        do_sample: true,
        temperature: 0.3,
        top_p: 0.9,
        repetition_penalty: 1.1,
      });
      const item = Array.isArray(output) ? output[0] : output;
      generated = Array.isArray(item && item.generated_text)
        ? (item.generated_text[item.generated_text.length - 1] || {}).content || ""
        : String(item && item.generated_text ? item.generated_text : "");
    } catch (error) {
      console.error("ATWIN local model failed", error);
      onStatus("");
      return { answer: fallbackAnswer(chunks), mode: "excerpts", reason: "unavailable" };
    }
    const text = shortAnswer(generated);
    if (
      !text ||
      !groundedIn(text, chunks) ||
      contradictsYesNo(promptText, text, chunks) ||
      looksLikePromptEcho(text, chunks)
    ) {
      return { answer: fallbackAnswer(chunks, "ungrounded"), mode: "excerpts", reason: "ungrounded" };
    }
    return { answer: text, mode: "llm", model: modelLabel };
  }

  window.AtwinLLM = {
    answer,
    retrieve: async (question, count = 3) => {
      const source = await ensureKnowledge();
      return retrieveFromIndex(source, question, count).map((chunk) => ({
        id: chunk.id,
        title: chunk.title,
        text: chunk.text,
      }));
    },
  };
})();
