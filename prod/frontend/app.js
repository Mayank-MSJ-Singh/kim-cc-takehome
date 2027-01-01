(() => {
  const API_BASE = (window.API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

  const chatEl = document.getElementById("chat");
  const welcomeEl = document.getElementById("welcome");
  const formEl = document.getElementById("ask-form");
  const inputEl = document.getElementById("question-input");
  const sendBtn = document.getElementById("send-btn");
  const clearBtn = document.getElementById("clear-btn");
  const statusPill = document.getElementById("status-pill");
  const statusText = document.getElementById("status-text");

  let busy = false;

  function scrollToBottom() {
    chatEl.scrollTop = chatEl.scrollHeight;
  }

  function formatLatency(ms) {
    if (typeof ms !== "number") return "";
    return ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${Math.round(ms)}ms`;
  }

  function addUserMessage(text) {
    if (welcomeEl) welcomeEl.style.display = "none";
    const wrap = document.createElement("div");
    wrap.className = "msg user";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    wrap.appendChild(bubble);
    chatEl.appendChild(wrap);
    scrollToBottom();
  }

  function addTypingIndicator() {
    const wrap = document.createElement("div");
    wrap.className = "msg assistant";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.innerHTML = '<div class="typing" aria-label="Thinking"><span></span><span></span><span></span></div>';
    wrap.appendChild(bubble);
    chatEl.appendChild(wrap);
    scrollToBottom();
    return wrap;
  }

  function createStreamingAssistantMessage() {
    const wrap = document.createElement("div");
    wrap.className = "msg assistant";

    const bubble = document.createElement("div");
    bubble.className = "bubble";

    const answerEl = document.createElement("div");
    answerEl.className = "answer-text";
    bubble.appendChild(answerEl);

    wrap.appendChild(bubble);
    chatEl.appendChild(wrap);
    scrollToBottom();
    return { wrap, bubble, answerEl };
  }

  function appendQuotesAndMeta(wrap, bubble, answerEl, data) {
    answerEl.textContent = data.answer || answerEl.textContent || "No answer returned.";

    const quotes = Array.isArray(data.quotes) ? data.quotes : [];
    if (quotes.length > 0) {
      const details = document.createElement("details");
      details.className = "quotes-box";
      details.open = true;

      const summary = document.createElement("summary");
      summary.textContent = `${quotes.length} verified exact quote${quotes.length === 1 ? "" : "s"}`;
      details.appendChild(summary);

      for (const q of quotes) {
        const card = document.createElement("div");
        card.className = "quote-card";

        const head = document.createElement("div");
        head.className = "quote-head";

        const qver = document.createElement("span");
        qver.className = "qver";
        qver.textContent = q.version || "";

        const qfile = document.createElement("span");
        qfile.textContent = q.file || "";

        head.appendChild(qver);
        head.appendChild(qfile);

        const pre = document.createElement("pre");
        pre.textContent = q.text || "";

        card.appendChild(head);
        card.appendChild(pre);
        details.appendChild(card);
      }
      bubble.appendChild(details);
    }

    const meta = document.createElement("div");
    meta.className = "meta-row";

    for (const v of Array.isArray(data.versions) ? data.versions : []) {
      const b = document.createElement("span");
      b.className = "badge ver";
      b.textContent = v;
      meta.appendChild(b);
    }

    if (data.abstained) {
      const b = document.createElement("span");
      b.className = "badge abstain";
      b.textContent = data.weak_match ? "abstained (not in index)" : "abstained";
      meta.appendChild(b);
    }

    if (data.cached) {
      const b = document.createElement("span");
      b.className = "badge cached";
      if (data.cache_layer === "l2_semantic" && typeof data.cache_similarity === "number") {
        b.textContent = `L2 semantic (${data.cache_similarity.toFixed(2)})`;
      } else {
        b.textContent = "L1 exact cache";
      }
      meta.appendChild(b);
    }

    const lat = formatLatency(data.latency_ms);
    if (lat) {
      const span = document.createElement("span");
      span.textContent = lat;
      meta.appendChild(span);
    }

    if (data.model) {
      const span = document.createElement("span");
      span.textContent = `• ${data.model}`;
      meta.appendChild(span);
    }

    wrap.appendChild(meta);
    scrollToBottom();
  }

  function addAssistantMessage(data) {
    const { wrap, bubble, answerEl } = createStreamingAssistantMessage();
    appendQuotesAndMeta(wrap, bubble, answerEl, data);
  }

  function addErrorMessage(msg) {
    const wrap = document.createElement("div");
    wrap.className = "msg assistant error";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = msg;
    wrap.appendChild(bubble);
    chatEl.appendChild(wrap);
    scrollToBottom();
  }

  async function checkHealth() {
    try {
      const res = await fetch(`${API_BASE}/health`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.status === "ok") {
        statusPill.className = "status-pill ok";
        statusText.textContent = `Online • ${data.model || "ready"}`;
      } else {
        statusPill.className = "status-pill err";
        statusText.textContent = "Qdrant degraded";
      }
    } catch (_err) {
      statusPill.className = "status-pill err";
      statusText.textContent = "API offline";
    }
  }

  async function askQuestion(question) {
    const q = question.trim();
    if (!q || busy) return;
    busy = true;
    sendBtn.disabled = true;
    inputEl.value = "";

    addUserMessage(q);
    let typing = addTypingIndicator();
    let streamMsg = null;

    try {
      const res = await fetch(`${API_BASE}/ask/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ question: q }),
      });

      if (!res.ok || !res.body) {
        if (typing) typing.remove();
        let detail = `HTTP ${res.status}`;
        try {
          const errBody = await res.json();
          if (errBody.detail) detail = errBody.detail;
        } catch (_ignore) {}
        addErrorMessage(`Request failed: ${detail}`);
        return;
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let gotDone = false;

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";

        for (const block of blocks) {
          let eventName = "message";
          let dataLine = "";
          for (const rawLine of block.split("\n")) {
            if (rawLine.startsWith("event:")) {
              eventName = rawLine.slice(6).trim();
            } else if (rawLine.startsWith("data:")) {
              dataLine += rawLine.slice(5).trim();
            }
          }
          if (!dataLine) continue;
          let payload;
          try {
            payload = JSON.parse(dataLine);
          } catch (_ignore) {
            continue;
          }

          if (eventName === "token") {
            if (typing) {
              typing.remove();
              typing = null;
            }
            if (!streamMsg) {
              streamMsg = createStreamingAssistantMessage();
            }
            streamMsg.answerEl.textContent += payload.text || "";
            scrollToBottom();
          } else if (eventName === "done") {
            gotDone = true;
            if (typing) {
              typing.remove();
              typing = null;
            }
            if (!streamMsg) {
              streamMsg = createStreamingAssistantMessage();
            }
            appendQuotesAndMeta(streamMsg.wrap, streamMsg.bubble, streamMsg.answerEl, payload);
          } else if (eventName === "error") {
            if (typing) {
              typing.remove();
              typing = null;
            }
            addErrorMessage(`Request failed: ${payload.detail || "Streaming error"}`);
            return;
          }
        }
      }

      if (!gotDone && typing) {
        typing.remove();
        addErrorMessage("Stream closed before completion.");
      }
    } catch (_err) {
      if (typing) typing.remove();
      addErrorMessage(`Could not reach backend at ${API_BASE}. Check that the API is running and CORS is enabled.`);
    } finally {
      busy = false;
      sendBtn.disabled = false;
      inputEl.focus();
    }
  }

  formEl.addEventListener("submit", (e) => {
    e.preventDefault();
    askQuestion(inputEl.value);
  });

  clearBtn.addEventListener("click", () => {
    const msgs = chatEl.querySelectorAll(".msg");
    msgs.forEach((m) => m.remove());
    if (welcomeEl) welcomeEl.style.display = "";
    inputEl.focus();
  });

  document.querySelectorAll(".starter").forEach((btn) => {
    btn.addEventListener("click", () => {
      askQuestion(btn.dataset.q || btn.textContent);
    });
  });

  checkHealth();
})();
