/* ATWIN companion. The eye ratios are the Vector-face expression set used by
 * the ATWIN pet: height, width and tilt are the basic authored motions; blink
 * and gaze are the two looped motions. The eyes are deliberately flat: the
 * scan lines are an SVG pattern, not a gradient or a glow. */
(function () {
  "use strict";

  const EYE_EXPRESSIONS = {
    idle: { sx: 1, sy: 1, rot: 0 },
    focus: { sx: 1.04, sy: 0.80, rot: 0 },
    load: { sx: 1.06, sy: 0.74, rot: 0 },
    thinking: { sx: 0.94, sy: 0.62, rot: 2 },
    talking: { sx: 1.02, sy: 0.92, rot: 0 },
    happy: { sx: 1.02, sy: 0.90, rot: 0 },
  };
  const SECTION_PROMPTS = {
    top: "Ask me how the repo works",
    problem: "Why do agents guess?",
    grid: "Want to see a word move?",
    semantics: "Do I need RDF?",
    slang: "Try your own shorthand.",
    install: "How do I run it locally?",
  };

  function initCompanion() {
    const companion = document.getElementById("atwin-companion");
    const launcher = document.getElementById("atwin-launcher");
    const bubble = document.getElementById("atwin-bubble");
    const chat = document.getElementById("atwin-chat");
    const messages = document.getElementById("atwin-messages");
    const form = document.getElementById("atwin-form");
    const input = document.getElementById("atwin-input");
    const send = document.getElementById("atwin-send");
    const status = document.getElementById("atwin-status");
    const closeButton = document.getElementById("atwin-close");
    if (!companion || !launcher || !chat || !messages || !form || !input || !send || !status || !closeButton) {
      return;
    }

    const motion = window.atwinMotion || {
      paused: window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
      listeners: new Set(),
    };
    let chatOpen = false;
    let busy = false;
    let history = [];
    let blinkTimer = 0;
    let closeTimer = 0;
    let gazeFrame = 0;
    let scrollFrame = 0;

    function setExpression(name) {
      const expression = EYE_EXPRESSIONS[name] || EYE_EXPRESSIONS.idle;
      companion.dataset.state = name in EYE_EXPRESSIONS ? name : "idle";
      companion.style.setProperty("--atwin-eye-sx", String(expression.sx));
      companion.style.setProperty("--atwin-eye-sy", String(expression.sy));
      companion.style.setProperty("--atwin-eye-rot", `${expression.rot}deg`);
    }

    function setStatus(text) {
      status.textContent = text || "";
    }

    function scrollMessages() {
      messages.scrollTop = messages.scrollHeight;
    }

    function appendMessage(role, text) {
      const node = document.createElement("div");
      node.className = `atwin-message atwin-message-${role}`;
      node.textContent = text;
      messages.append(node);
      scrollMessages();
      return node;
    }

    function setBusy(nextBusy) {
      busy = nextBusy;
      input.disabled = busy;
      send.disabled = busy;
      chat.setAttribute("aria-busy", String(busy));
    }

    function scheduleBlink() {
      window.clearTimeout(blinkTimer);
      if (motion.paused) return;
      blinkTimer = window.setTimeout(() => {
        if (motion.paused || document.hidden) {
          scheduleBlink();
          return;
        }
        companion.classList.add("is-blinking");
        window.setTimeout(() => companion.classList.remove("is-blinking"), 130);
        scheduleBlink();
      }, 3600 + Math.random() * 3200);
    }

    function applyMotion(paused) {
      companion.classList.toggle("is-motion-paused", paused);
      if (paused) {
        window.clearTimeout(blinkTimer);
        companion.classList.remove("is-blinking");
        companion.style.setProperty("--atwin-gaze-x", "0");
        companion.style.setProperty("--atwin-gaze-y", "0");
      } else {
        scheduleBlink();
      }
    }

    function openChat() {
      if (chatOpen) return;
      chatOpen = true;
      window.clearTimeout(closeTimer);
      chat.hidden = false;
      window.requestAnimationFrame(() => chat.classList.add("is-open"));
      launcher.setAttribute("aria-expanded", "true");
      companion.classList.add("is-chat-open");
      document.body.classList.add("atwin-chat-open");
      setExpression("focus");
      window.setTimeout(() => input.focus(), 40);
    }

    function closeChat() {
      if (!chatOpen) return;
      chatOpen = false;
      chat.classList.remove("is-open");
      launcher.setAttribute("aria-expanded", "false");
      companion.classList.remove("is-chat-open");
      document.body.classList.remove("atwin-chat-open");
      setExpression("idle");
      closeTimer = window.setTimeout(() => {
        if (!chatOpen) chat.hidden = true;
      }, 230);
      launcher.focus();
    }

    function statusExpression(text) {
      if (/loading|opening/i.test(text)) return "load";
      if (/thinking/i.test(text)) return "focus";
      return "focus";
    }

    function receiveStatus(text) {
      setStatus(text);
      setExpression(statusExpression(text));
    }

    async function ask(question) {
      if (busy) return;
      const promptText = question.trim();
      if (!promptText) return;

      input.value = "";
      input.style.height = "auto";
      appendMessage("user", promptText);
      history.push({ role: "user", content: promptText });
      const assistantNode = appendMessage("assistant", "…");
      setBusy(true);
      setStatus("Looking through the repository…");
      setExpression("thinking");

      let result;
      try {
        if (!window.AtwinLLM || typeof window.AtwinLLM.answer !== "function") {
          throw new Error("guide_not_loaded");
        }
        result = await window.AtwinLLM.answer(promptText, {
          history: history.slice(0, -1),
          onStatus: receiveStatus,
        });
      } catch (error) {
        console.error("ATWIN companion could not answer", error);
        result = {
          answer: "ATWIN could not start the repo guide in this tab. Reload the page and try again.",
          mode: "error",
        };
      }

      const answer = result && typeof result.answer === "string" && result.answer.trim()
        ? result.answer.trim()
        : "I could not answer that from the repository docs.";
      assistantNode.textContent = answer;
      if (result && result.mode === "excerpts") {
        assistantNode.classList.add("is-degraded");
        setStatus(
          result.reason === "ungrounded"
            ? "The local answer was not grounded. Showing the closest repository excerpts."
            : "Local model unavailable. Showing the closest repository excerpts."
        );
      } else if (result && result.mode === "error") {
        setStatus("The repository index could not load.");
      } else if (result && result.mode === "none") {
        setStatus("No matching section found.");
      } else {
        setStatus("");
      }

      history.push({ role: "assistant", content: answer });
      history = history.slice(-8);
      setBusy(false);
      setExpression("talking");
      window.setTimeout(() => {
        if (!busy) setExpression("happy");
      }, 500);
      window.setTimeout(() => {
        if (!busy) setExpression(chatOpen ? "focus" : "idle");
      }, 1700);
      scrollMessages();
      input.focus();
    }

    launcher.addEventListener("click", () => {
      if (chatOpen) closeChat();
      else openChat();
    });
    closeButton.addEventListener("click", closeChat);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && chatOpen) closeChat();
    });

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      ask(input.value);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    input.addEventListener("input", () => {
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
    });
    document.querySelectorAll("[data-atwin-question]").forEach((button) => {
      button.addEventListener("click", () => {
        if (busy) return;
        input.value = button.getAttribute("data-atwin-question") || "";
        form.requestSubmit();
      });
    });

    function setupGaze() {
      if (!window.requestAnimationFrame) return;
      const eyes = companion.querySelector(".atwin-eyes");
      if (!eyes) return;
      document.addEventListener(
        "pointermove",
        (event) => {
          if (motion.paused || gazeFrame) return;
          gazeFrame = window.requestAnimationFrame(() => {
            gazeFrame = 0;
            const rect = eyes.getBoundingClientRect();
            if (!rect.width || !rect.height) return;
            const cx = rect.left + rect.width / 2;
            const cy = rect.top + rect.height / 2;
            const x = (event.clientX - cx) / Math.max(window.innerWidth * 0.38, 220);
            const y = (event.clientY - cy) / Math.max(window.innerHeight * 0.48, 220);
            companion.style.setProperty("--atwin-gaze-x", String(Math.max(-1, Math.min(1, x)).toFixed(2)));
            companion.style.setProperty("--atwin-gaze-y", String(Math.max(-1, Math.min(1, y)).toFixed(2)));
          });
        },
        { passive: true }
      );
    }

    function setupScroll() {
      const sections = ["top", "problem", "grid", "semantics", "slang", "install"];
      const update = () => {
        scrollFrame = 0;
        const max = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
        const progress = Math.max(0, Math.min(1, window.scrollY / max));
        companion.style.setProperty("--atwin-scroll", progress.toFixed(3));
        let current = "top";
        for (const id of sections) {
          const section = document.getElementById(id);
          if (section && section.getBoundingClientRect().top <= window.innerHeight * 0.38) current = id;
        }
        if (bubble) bubble.textContent = SECTION_PROMPTS[current] || SECTION_PROMPTS.top;
      };
      window.addEventListener(
        "scroll",
        () => {
          if (scrollFrame) return;
          scrollFrame = window.requestAnimationFrame(update);
        },
        { passive: true }
      );
      update();
    }

    if (window.atwinMotion && window.atwinMotion.listeners) {
      window.atwinMotion.listeners.add(applyMotion);
    }
    applyMotion(Boolean(motion.paused));
    setExpression("idle");
    setupGaze();
    setupScroll();
    scheduleBlink();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initCompanion);
  } else {
    initCompanion();
  }
})();
