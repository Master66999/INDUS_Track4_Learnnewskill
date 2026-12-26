/* ==========================================================================
   GuruMantra Studio v2 — Core Academy OS (app.js)
   Tracks, SVG Roadmap, Micro-Lesson Studio, Mayura/Bulbul, SM-2 Flip Deck,
   ⌘K FTS5 Command Palette, Theme Toggle & XP Confetti
   ========================================================================== */

(() => {
  "use strict";

  const THEME_KEY = "gurumantra_theme_v2";
  const LANG_NAMES = {
    "en-IN": "English", "hi-IN": "Hindi", "ta-IN": "Tamil", "te-IN": "Telugu",
    "kn-IN": "Kannada", "ml-IN": "Malayalam", "bn-IN": "Bengali",
    "mr-IN": "Marathi", "gu-IN": "Gujarati", "pa-IN": "Punjabi", "od-IN": "Odia",
  };

  const state = {
    overview: null,
    tracks: [],
    activeTrack: null,
    activeNode: null,
    activeLesson: null,
    slideIndex: 0,
    lessonViewMode: "slides",
    activeWs: "tracks",
    nativeLanguage: "hi-IN",
    speaker: "priya",
    pace: 0.95,
    localized: { native: "", roman: "", lang: "hi-IN" },
    vocabCards: [],
    vocabIndex: 0,
    vocabFilter: "track",
    currentAudio: null,
    activeSpeakBtn: null,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(message, kind = "info") {
    const stack = $("toastStack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s ease";
      setTimeout(() => el.remove(), 260);
    }, 3200);
  }

  async function apiGet(path) {
    const res = await fetch(path);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.error || `Request failed (${res.status})`);
    return data;
  }

  async function apiPost(path, payload) {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.error || `Request failed (${res.status})`);
    return data;
  }

  async function apiDelete(path) {
    const res = await fetch(path, { method: "DELETE" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.error || `Request failed (${res.status})`);
    return data;
  }

  // -------------------------------------------------------------------------
  // XP Confetti Burst
  // -------------------------------------------------------------------------
  function burstConfetti(count = 46) {
    const canvas = $("confettiCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
    const colors = ["#4F46E5", "#0D9488", "#F59E0B", "#EC4899", "#8B5CF6", "#FDE047"];
    const parts = Array.from({ length: count }, () => ({
      x: canvas.width * (0.25 + Math.random() * 0.5),
      y: canvas.height * 0.3,
      vx: (Math.random() - 0.5) * 11,
      vy: -6 - Math.random() * 8,
      size: 6 + Math.random() * 6,
      rot: Math.random() * Math.PI * 2,
      vr: (Math.random() - 0.5) * 0.25,
      color: colors[Math.floor(Math.random() * colors.length)],
      life: 1,
    }));

    function frame() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      let alive = 0;
      for (const p of parts) {
        p.x += p.vx;
        p.y += p.vy;
        p.vy += 0.32;
        p.rot += p.vr;
        p.life -= 0.016;
        if (p.life <= 0) continue;
        alive++;
        ctx.save();
        ctx.globalAlpha = p.life;
        ctx.translate(p.x, p.y);
        ctx.rotate(p.rot);
        ctx.fillStyle = p.color;
        ctx.fillRect(-p.size / 2, -p.size / 2, p.size, p.size * 0.65);
        ctx.restore();
      }
      if (alive > 0) requestAnimationFrame(frame);
      else ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
    requestAnimationFrame(frame);
  }

  // -------------------------------------------------------------------------
  // Theme Toggle (Lavender Day / Midnight Academy)
  // -------------------------------------------------------------------------
  function applyTheme(theme) {
    const t = theme === "midnight" ? "midnight" : "lavender";
    document.documentElement.setAttribute("data-theme", t);
    localStorage.setItem(THEME_KEY, t);
    const icon = $("themeIcon");
    if (icon) icon.textContent = t === "midnight" ? "Light" : "Dark";
  }

  function initTheme() {
    applyTheme(localStorage.getItem(THEME_KEY) || "lavender");
    $("themeToggleBtn")?.addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme");
      applyTheme(cur === "midnight" ? "lavender" : "midnight");
    });
  }

  // -------------------------------------------------------------------------
  // Bulbul v3 Cached Audio Player
  // -------------------------------------------------------------------------
  function stopAudio() {
    if (state.currentAudio) {
      state.currentAudio.pause();
      state.currentAudio = null;
    }
    if (state.activeSpeakBtn) {
      state.activeSpeakBtn.dataset.speaking = "false";
      state.activeSpeakBtn = null;
    }
  }

  async function speakText(text, langCode, btnEl) {
    const clean = (text || "").trim();
    if (!clean) {
      showToast("Nothing to play yet!", "err");
      return;
    }
    if (btnEl && state.activeSpeakBtn === btnEl) {
      stopAudio();
      return;
    }
    stopAudio();
    if (btnEl) {
      state.activeSpeakBtn = btnEl;
      btnEl.dataset.speaking = "true";
    }
    try {
      const lang = langCode || state.nativeLanguage || "hi-IN";
      const res = await apiPost("/api/speak", {
        text: clean,
        language_code: lang,
        speaker: state.speaker,
        pace: state.pace,
      });
      const mime = res.mime_type || "audio/mpeg";
      const audio = new Audio(`data:${mime};base64,${res.audio_base64}`);
      audio.playbackRate = state.pace || 0.95;
      state.currentAudio = audio;
      const cacheNote = $("audioCacheNote");
      if (cacheNote) {
        cacheNote.textContent = res.cache_hit
          ? " Instant replay from SQLite audio_cache!"
          : " Synthesized via Bulbul v3 & saved to SQLite cache.";
      }
      audio.onended = stopAudio;
      audio.onerror = () => {
        stopAudio();
        showToast("Audio playback failed.", "err");
      };
      await audio.play();
      refreshOverview(true);
    } catch (err) {
      stopAudio();
      showToast(err.message, "err");
    }
  }

  // -------------------------------------------------------------------------
  // Workspace Switching & HUD Sync
  // -------------------------------------------------------------------------
  function switchWorkspace(ws) {
    state.activeWs = ws;
    document.querySelectorAll(".ws-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.ws === ws);
    });
    document.querySelectorAll(".workspace").forEach((s) => {
      s.classList.toggle("active", s.id === `ws-${ws}`);
    });
    if (ws === "vocab") loadVocabDeck();
    if (ws === "analytics" && window.GMStudio?.loadAnalytics) window.GMStudio.loadAnalytics();
    if (ws === "tutor" && window.GMStudio?.renderTutor) window.GMStudio.renderTutor();
    if (ws === "practice" && window.GMStudio?.syncPracticeContext) window.GMStudio.syncPracticeContext();
  }

  function renderHud() {
    const ov = state.overview;
    if (!ov) return;
    const s = ov.stats;
    $("levelBadge").textContent = `Lvl ${s.level}`;
    $("xpValue").textContent = s.total_xp;
    $("xpFill").style.width = `${s.level_pct}%`;
    $("streakCount").textContent = s.streak;
    $("atsCacheBadge").textContent = ` ${s.audio_cached} cached`;

    const dueBadge = $("dueVocabBadge");
    if (dueBadge) {
      dueBadge.textContent = s.due_vocab;
      dueBadge.hidden = s.due_vocab <= 0;
    }

    if (state.activeTrack) {
      const t = state.activeTrack;
      $("atsIcon").textContent = t.icon || "";
      $("atsLevel").textContent = t.level || "Beginner";
      $("atsName").textContent = t.name;
      $("atsProgress").textContent = `${t.completed_nodes} / ${t.total_nodes} Stops`;
      $("atsXp").textContent = `${t.xp} XP`;
      const mdLink = $("quickExportMd");
      if (mdLink) mdLink.href = `/api/export/markdown/${encodeURIComponent(t.id)}`;
    }
  }

  async function refreshOverview(quiet = false) {
    try {
      const ov = await apiGet("/api/overview");
      state.overview = ov;
      state.tracks = ov.tracks || [];
      renderHud();
      if (!quiet) {
        renderTracksGrid();
        window.GMStudio?.populateFeynmanTrackSelect?.();
      }
    } catch (err) {
      if (!quiet) showToast(err.message, "err");
    }
  }

  async function checkHealth() {
    const pill = $("apiStatus");
    const txt = $("apiStatusText");
    try {
      const h = await apiGet("/api/health");
      if (h.configured) {
        pill.classList.remove("offline");
        txt.textContent = "Sarvam Ready";
      } else {
        pill.classList.add("offline");
        txt.textContent = "No API Key";
      }
    } catch {
      pill.classList.add("offline");
      txt.textContent = "Offline";
    }
  }

  // -------------------------------------------------------------------------
  // Workspace 1: Skill Tracks & SVG Stepping-Stone Roadmap
  // -------------------------------------------------------------------------
  function renderTracksGrid() {
    const grid = $("tracksGrid");
    if (!grid) return;
    if (!state.tracks.length) {
      grid.innerHTML = `<p class="muted-small">No tracks yet — click "+ New Custom Skill" to build one!</p>`;
      return;
    }
    grid.innerHTML = state.tracks
      .map((t) => {
        const isActive = state.activeTrack?.id === t.id;
        return `
          <div class="track-card ${isActive ? "active" : ""}" data-track-id="${escapeHtml(t.id)}">
            <div class="tc-top">
              <div class="tc-icon" style="border-color:${escapeHtml(t.color)}">${escapeHtml(t.icon)}</div>
              <div class="tc-actions">
                <span class="tc-level">${escapeHtml(t.level)}</span>
                <button type="button" class="tc-del" data-del-track="${escapeHtml(t.id)}" title="Delete track"></button>
              </div>
            </div>
            <h3 class="tc-title">${escapeHtml(t.name)}</h3>
            <p class="tc-desc">${escapeHtml(t.description || "Bite-sized multilingual skill roadmap.")}</p>
            <div class="tc-meter"><div class="tc-meter-fill" style="width:${t.mastery_pct}%;background:${escapeHtml(t.color)}"></div></div>
            <div class="tc-foot">
              <span>${t.completed_nodes}/${t.total_nodes} stops · ${t.mastery_pct}%</span>
              <span> ${t.xp} XP</span>
            </div>
          </div>`;
      })
      .join("");

    grid.querySelectorAll(".track-card").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("[data-del-track]")) return;
        selectTrack(card.dataset.trackId);
      });
    });

    grid.querySelectorAll("[data-del-track]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const tid = btn.dataset.delTrack;
        if (!confirm("Delete this skill track and its flashcards?")) return;
        try {
          await apiDelete(`/api/tracks/${encodeURIComponent(tid)}`);
          showToast("Track removed.");
          await refreshOverview();
          if (state.activeTrack?.id === tid) {
            state.activeTrack = null;
            if (state.tracks[0]) await selectTrack(state.tracks[0].id);
          }
        } catch (err) {
          showToast(err.message, "err");
        }
      });
    });
  }

  async function selectTrack(trackId, preferredNodeId = null) {
    try {
      const detail = await apiGet(`/api/tracks/${encodeURIComponent(trackId)}`);
      state.activeTrack = detail;
      const nodes = detail.nodes || [];
      let chosen = preferredNodeId ? nodes.find((n) => n.id === preferredNodeId) : null;
      if (!chosen) chosen = nodes.find((n) => n.status === "active") || nodes[0] || null;
      state.activeNode = chosen;
      state.activeLesson = chosen?.lesson && chosen.lesson.hook ? chosen.lesson : null;
      state.slideIndex = 0;

      renderTracksGrid();
      renderRoadmap();
      renderLessonView();
      renderHud();
      window.GMStudio?.renderTutor?.();
      window.GMStudio?.syncPracticeContext?.();
      window.GMStudio?.populateFeynmanTrackSelect?.();
      if (state.activeWs === "vocab") loadVocabDeck();
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  function renderRoadmap() {
    const t = state.activeTrack;
    if (!t) return;
    const nodes = t.nodes || [];
    $("roadmapTitle").textContent = `${t.icon} ${t.name} — ${nodes.length || 7}-Step Roadmap`;
    $("roadmapProgress").textContent = `${t.completed_nodes} / ${t.total_nodes} completed`;

    const pathEl = $("roadProgressPath");
    if (pathEl && pathEl.getTotalLength) {
      const len = pathEl.getTotalLength();
      const pct = t.total_nodes ? Math.min(1, t.completed_nodes / t.total_nodes) : 0;
      pathEl.style.strokeDasharray = `${len}`;
      pathEl.style.strokeDashoffset = `${len * (1 - pct)}`;
    }

    const wrap = $("roadmapNodes");
    wrap.innerHTML = nodes
      .map((n) => {
        const selected = state.activeNode?.id === n.id;
        const symbol = n.status === "completed" ? "✓" : n.order_num;
        return `
          <button type="button" class="road-node ${n.status} ${selected ? "selected" : ""}" data-node-id="${escapeHtml(n.id)}">
            <span class="node-disc">${symbol}</span>
            <span class="node-label">${escapeHtml(n.title)}</span>
          </button>`;
      })
      .join("");

    wrap.querySelectorAll(".road-node").forEach((btn) => {
      btn.addEventListener("click", () => selectNode(btn.dataset.nodeId));
    });

    const n = state.activeNode;
    if (n) {
      $("activeNodeKicker").textContent = `Stop ${n.order_num} of ${nodes.length} · ~${n.minutes} min · ${n.status.toUpperCase()}`;
      $("activeNodeTitle").textContent = n.title;
      $("activeNodeGoal").textContent = n.goal;
      const kpChip = $("activeKeyPhraseChip");
      if (n.key_phrase) {
        kpChip.hidden = false;
        $("activeKeyPhrase").textContent = n.key_phrase;
      } else {
        kpChip.hidden = true;
      }
      const mc = $("markCompleteBtn");
      mc.textContent = n.status === "completed" ? " Completed!" : " Complete (+35 XP)";
      mc.disabled = n.status === "completed";
    }
  }

  function selectNode(nodeId) {
    const nodes = state.activeTrack?.nodes || [];
    const found = nodes.find((n) => n.id === nodeId);
    if (!found) return;
    state.activeNode = found;
    state.activeLesson = found.lesson && found.lesson.hook ? found.lesson : null;
    state.slideIndex = 0;
    renderRoadmap();
    renderLessonView();
    window.GMStudio?.syncPracticeContext?.();
  }

  async function completeActiveNode() {
    if (!state.activeTrack || !state.activeNode) return;
    try {
      const res = await apiPost(
        `/api/tracks/${encodeURIComponent(state.activeTrack.id)}/nodes/${encodeURIComponent(state.activeNode.id)}/complete`,
        {}
      );
      if (res.awarded_xp > 0) {
        burstConfetti(55);
        showToast(`+${res.awarded_xp} XP · Stop mastered!`, "xp");
      }
      await refreshOverview(true);
      await selectTrack(state.activeTrack.id, res.unlocked_node_id || state.activeNode.id);
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  // -------------------------------------------------------------------------
  // Workspace 2: Micro-Lesson Studio & Mayura Translate/Transliterate
  // -------------------------------------------------------------------------
  function renderLessonNodeStrip() {
    const strip = $("lessonNodePicker");
    if (!strip || !state.activeTrack) return;
    strip.innerHTML = (state.activeTrack.nodes || [])
      .map((n) => {
        const active = state.activeNode?.id === n.id;
        return `<button type="button" class="mini-node-chip ${active ? "active" : ""} ${n.status === "completed" ? "completed" : ""}" data-lchip="${escapeHtml(n.id)}">${n.order_num}. ${escapeHtml(n.title)}</button>`;
      })
      .join("");
    strip.querySelectorAll("[data-lchip]").forEach((b) => {
      b.addEventListener("click", () => {
        selectNode(b.dataset.lchip);
        if (!state.activeLesson) generateLesson(false);
      });
    });
  }

  function getLessonSlides(les) {
    if (!les) return [];
    if (Array.isArray(les.slides) && les.slides.length) return les.slides;
    const terms = (les.key_terms || []).map((t) => `• ${t.term} — ${t.meaning}`).join("\n");
    return [
      { type: "hook", badge: "Slide 1 · The Spark", title: state.activeNode?.title || "Concept", body: les.hook || "", highlight: "" },
      { type: "concept", badge: "Slide 2 · Core Concept", title: "How It Works", body: les.explanation || "", highlight: "" },
      { type: "analogy", badge: "Slide 3 · Mental Model", title: "Everyday Analogy", body: les.analogy || "", highlight: "" },
      { type: "example", badge: "Slide 4 · Worked Example", title: "See It in Action", body: "Walk through this concrete example:", highlight: les.example || "" },
      { type: "check", badge: "Slide 5 · Quick Check", title: "Active Recall Pause", body: les.drill_question || "", check_question: les.drill_question || "", check_answer: les.example || les.explanation || "" },
      { type: "summary", badge: "Slide 6 · Key Takeaways", title: "Lock It In", body: terms || "Save key terms to your SM-2 deck or jump to Practice!", highlight: "Next: Test your fluency in Practice & Sarvam Prism!" },
    ];
  }

  function renderSlideDeck() {
    const deck = $("lessonSlideDeck");
    const fullCard = $("lessonFullCard");
    const les = state.activeLesson;
    if (!deck || !fullCard) return;

    const showSlides = Boolean(les) && state.lessonViewMode === "slides";
    deck.hidden = !showSlides;
    fullCard.hidden = showSlides;
    $("viewSlidesBtn")?.classList.toggle("active", state.lessonViewMode === "slides");
    $("viewCardBtn")?.classList.toggle("active", state.lessonViewMode === "card");
    if (!showSlides) return;

    const slides = getLessonSlides(les);
    if (!slides.length) {
      deck.hidden = true;
      fullCard.hidden = false;
      return;
    }
    state.slideIndex = Math.max(0, Math.min(state.slideIndex, slides.length - 1));
    const s = slides[state.slideIndex];

    const pct = Math.round(((state.slideIndex + 1) / slides.length) * 100);
    $("slideProgressFill").style.width = `${pct}%`;
    $("slideCounter").textContent = `${state.slideIndex + 1} / ${slides.length}`;
    $("slideBadge").textContent = s.badge || `Slide ${state.slideIndex + 1}`;
    $("slideTitle").textContent = s.title || state.activeNode?.title || "";
    $("slideBody").textContent = s.body || "";

    const hl = $("slideHighlight");
    if (s.highlight) {
      hl.hidden = false;
      hl.textContent = s.highlight;
    } else {
      hl.hidden = true;
      hl.textContent = "";
    }

    const chkBox = $("slideCheckBox");
    const chkAns = $("slideCheckAnswer");
    if (s.type === "check" && (s.check_answer || s.check_question)) {
      chkBox.hidden = false;
      chkAns.hidden = true;
      chkAns.textContent = s.check_answer || "";
      $("revealSlideAnswerBtn").textContent = " Reveal Answer";
    } else {
      chkBox.hidden = true;
    }

    $("prevSlideBtn").disabled = state.slideIndex === 0;
    $("nextSlideBtn").disabled = state.slideIndex >= slides.length - 1;

    const dotsWrap = $("slideDots");
    dotsWrap.innerHTML = slides
      .map((sl, idx) => `<button type="button" class="slide-dot ${idx === state.slideIndex ? "active" : ""}" data-sidx="${idx}">${idx + 1}. ${escapeHtml((sl.title || "Slide").slice(0, 18))}</button>`)
      .join("");
    dotsWrap.querySelectorAll("[data-sidx]").forEach((b) => {
      b.addEventListener("click", () => {
        state.slideIndex = Number(b.dataset.sidx);
        renderSlideDeck();
      });
    });
  }

  function renderLessonView() {
    renderLessonNodeStrip();
    const n = state.activeNode;
    const les = state.activeLesson;
    $("lessonTitle").textContent = n ? n.title : "Concept Card";

    if (!les) {
      $("lessonSlideDeck").hidden = true;
      $("lessonFullCard").hidden = false;
      $("lessonHook").textContent = n
        ? `Ready for "${n.title}"? Tap "Fresh Lesson" to craft a 6-slide interactive micro-lesson with Sarvam 105B!`
        : "Pick a stepping stone to load your lesson.";
      $("lessonExplanation").textContent = n ? n.goal : "";
      $("analogyBox").hidden = true;
      $("exampleBox").hidden = true;
      $("keyTermsSection").hidden = true;
      return;
    }

    renderSlideDeck();

    $("lessonHook").textContent = les.hook || "";
    $("lessonExplanation").textContent = les.explanation || "";
    const analogyBox = $("analogyBox");
    analogyBox.hidden = !les.analogy;
    $("lessonAnalogy").textContent = les.analogy || "";

    const exBox = $("exampleBox");
    exBox.hidden = !les.example;
    $("lessonExample").textContent = les.example || "";

    const ktSec = $("keyTermsSection");
    const grid = $("keyTermsGrid");
    const terms = les.key_terms || [];
    ktSec.hidden = !terms.length;
    grid.innerHTML = terms
      .map(
        (kt, idx) => `
        <div class="kt-card">
          <strong class="indic-text">${escapeHtml(kt.term)}</strong>
          <p>${escapeHtml(kt.meaning)}</p>
          <div class="kt-btns">
            <button type="button" class="kt-mini-btn" data-loc-idx="${idx}"> Translate</button>
            <button type="button" class="kt-mini-btn save" data-save-idx="${idx}">＋ Deck</button>
          </div>
        </div>`
      )
      .join("");

    grid.querySelectorAll("[data-loc-idx]").forEach((b) => {
      b.addEventListener("click", () => {
        const kt = terms[Number(b.dataset.locIdx)];
        if (!kt) return;
        $("localizeInput").value = kt.term;
        runLocalize(kt.term);
      });
    });

    grid.querySelectorAll("[data-save-idx]").forEach((b) => {
      b.addEventListener("click", async () => {
        const kt = terms[Number(b.dataset.saveIdx)];
        if (!kt || !state.activeTrack) return;
        b.disabled = true;
        b.textContent = "Saving…";
        try {
          await apiPost("/api/vocab", {
            track_id: state.activeTrack.id,
            term: kt.term,
            meaning: kt.meaning || kt.term,
            auto_localize: true,
            target_language_code: state.nativeLanguage,
          });
          b.textContent = " Saved";
          showToast(`Saved "${kt.term}" to SM-2 Vocab Deck!`, "xp");
          refreshOverview(true);
        } catch (err) {
          b.disabled = false;
          b.textContent = "＋ Deck";
          showToast(err.message, "err");
        }
      });
    });

    if (n?.key_phrase) {
      $("localizeInput").value = n.key_phrase;
    }
  }

  async function generateLesson(force = true) {
    if (!state.activeTrack || !state.activeNode) return;
    if (!force && state.activeLesson) return;
    $("lessonLoading").hidden = false;
    $("lessonContent").hidden = true;
    try {
      const res = await apiPost("/api/lesson", {
        skill: state.activeTrack.name,
        topic: state.activeNode.title,
        level: state.activeTrack.level,
        native_language: state.nativeLanguage,
        node_id: state.activeNode.id,
      });
      state.activeLesson = res;
      state.activeNode.lesson = res;
      renderLessonView();
      window.GMStudio?.syncPracticeContext?.();
      showToast("Fresh micro-lesson saved to SQLite!");
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      $("lessonLoading").hidden = true;
      $("lessonContent").hidden = false;
    }
  }

  function updateLangBadges() {
    const label = LANG_NAMES[state.nativeLanguage] || "Hindi";
    $("localizeLangBadge").textContent = `${label} · ${state.nativeLanguage}`;
    $("nativeScriptLabel").textContent = label;
    $("sttLangSelect").value = state.nativeLanguage;
  }

  async function runLocalize(overrideText) {
    const text = (overrideText ?? $("localizeInput").value).trim();
    if (!text) {
      showToast("Type a phrase or click a key term first.", "err");
      return;
    }
    const btn = $("localizeBtn");
    btn.disabled = true;
    btn.textContent = "Translating…";
    try {
      const res = await apiPost("/api/localize", {
        text,
        target_language_code: state.nativeLanguage,
      });
      state.localized = {
        native: res.translated_text,
        roman: res.transliterated_text,
        lang: res.target_language_code,
      };
      $("localizedNativeText").textContent = res.translated_text;
      $("localizedRomanText").textContent = res.transliterated_text;
      const note = $("localizeNote");
      if (res.warnings?.length) {
        note.hidden = false;
        note.textContent = res.warnings.join(" · ");
      } else {
        note.hidden = true;
      }
      showToast(`Translated & transliterated into ${res.target_language_name}!`);
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = " Translate & Transliterate";
    }
  }

  // -------------------------------------------------------------------------
  // Workspace 3: Vocab SM-2 3D Flip Deck
  // -------------------------------------------------------------------------
  async function loadVocabDeck() {
    try {
      const f = $("vocabFilterSelect")?.value || "track";
      state.vocabFilter = f;
      let url = "/api/vocab";
      if (f === "track" && state.activeTrack) url += `?track_id=${encodeURIComponent(state.activeTrack.id)}`;
      if (f === "due") url += "?due_only=true";
      const data = await apiGet(url);
      state.vocabCards = data.cards || [];
      if (state.vocabIndex >= state.vocabCards.length) state.vocabIndex = 0;
      renderFlipCard();
      renderVocabTable();
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  function renderFlipCard() {
    const cardEl = $("flipCard");
    cardEl?.classList.remove("flipped");
    const cards = state.vocabCards;
    $("deckCounter").textContent = cards.length ? `${state.vocabIndex + 1} / ${cards.length}` : "0 / 0";
    if (!cards.length) {
      $("cardTrackTag").textContent = "Empty Deck";
      $("cardFrontTerm").textContent = "All caught up! ";
      $("cardFrontRoman").textContent = "Add a card on the right or save key terms from a lesson.";
      $("cardBackMeaning").textContent = "—";
      $("cardBackNative").textContent = "";
      $("cardBackUsage").textContent = "";
      $("cardSm2Meta").textContent = "";
      return;
    }
    const c = cards[state.vocabIndex];
    $("cardTrackTag").textContent = `${c.track_icon || ""} ${c.track_name || "Skill"}`;
    $("cardFrontTerm").textContent = c.term;
    $("cardFrontRoman").textContent = c.transliteration || (c.is_due ? "Due for recall!" : `Next review in ${c.interval_days}d`);
    $("cardBackMeaning").textContent = c.meaning;
    $("cardBackNative").textContent = c.native_script && c.native_script !== c.term ? c.native_script : "";
    $("cardBackUsage").textContent = c.example_usage ? `“${c.example_usage}”` : "";
    $("cardSm2Meta").textContent = `Ease ${Number(c.ease).toFixed(2)} · Interval ${c.interval_days}d · Reps ${c.repetitions}`;
  }

  function renderVocabTable() {
    const body = $("vocabTableBody");
    $("deckListSummary").textContent = `${state.vocabCards.length} cards`;
    body.innerHTML = state.vocabCards
      .map(
        (c) => `
        <tr>
          <td><strong class="indic-text">${escapeHtml(c.term)}</strong></td>
          <td>${escapeHtml(c.meaning)}</td>
          <td><span class="indic-text">${escapeHtml(c.native_script || "—")}</span><br><small class="muted-small">${escapeHtml(c.transliteration || "")}</small></td>
          <td><code>${c.interval_days}d</code></td>
          <td><span class="due-pill ${c.is_due ? "" : "ok"}">${c.is_due ? "Due" : c.due_at.slice(5, 10)}</span></td>
          <td><button type="button" class="tc-del" data-del-voc="${escapeHtml(c.id)}" title="Delete card"></button></td>
        </tr>`
      )
      .join("");

    body.querySelectorAll("[data-del-voc]").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await apiDelete(`/api/vocab/${encodeURIComponent(b.dataset.delVoc)}`);
          showToast("Card removed.");
          loadVocabDeck();
          refreshOverview(true);
        } catch (err) {
          showToast(err.message, "err");
        }
      });
    });
  }

  async function rateCurrentCard(quality) {
    const c = state.vocabCards[state.vocabIndex];
    if (!c) return;
    try {
      const res = await apiPost(`/api/vocab/${encodeURIComponent(c.id)}/review`, { quality });
      showToast(`+${res.xp_earned} XP · Next review in ${res.next_interval_days}d`, "xp");
      state.vocabCards[state.vocabIndex] = res.card;
      state.vocabIndex = (state.vocabIndex + 1) % state.vocabCards.length;
      renderFlipCard();
      renderVocabTable();
      refreshOverview(true);
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  // -------------------------------------------------------------------------
  // ⌘K Command Palette (FTS5 Search)
  // -------------------------------------------------------------------------
  let cmdTimer = null;
  function openCmd() {
    $("cmdModal").hidden = false;
    const inp = $("cmdSearchInput");
    inp.value = "";
    renderCmdResults([]);
    setTimeout(() => inp.focus(), 40);
  }
  function closeCmd() { $("cmdModal").hidden = true; }

  function renderCmdResults(results) {
    const box = $("cmdResults");
    if (!results.length && !$("cmdSearchInput").value.trim()) {
      const quick = [
        { title: "Go to Tracks & Roadmap", ws: "tracks", type: "jump" },
        { title: "Open Micro-Lesson Studio", ws: "lesson", type: "jump" },
        { title: "Review SM-2 Vocab Flip Deck", ws: "vocab", type: "jump" },
        { title: "Chat with Socratic Tutor", ws: "tutor", type: "jump" },
        { title: "Practice Lab & Sarvam Prism Judge", ws: "practice", type: "jump" },
        { title: "Trophy Room & Analytics", ws: "analytics", type: "jump" },
      ];
      box.innerHTML = quick
        .map((q) => `<button type="button" class="cmd-item" data-jump-ws="${q.ws}"><span>${q.title}</span><span class="cmd-item-type">${q.type}</span></button>`)
        .join("");
      box.querySelectorAll("[data-jump-ws]").forEach((b) =>
        b.addEventListener("click", () => {
          closeCmd();
          switchWorkspace(b.dataset.jumpWs);
        })
      );
      return;
    }
    if (!results.length) {
      box.innerHTML = `<div class="muted-small" style="padding:14px;text-align:center;">No matching tracks, lessons, vocab, or tutor messages.</div>`;
      return;
    }
    box.innerHTML = results
      .map(
        (r) => `
        <button type="button" class="cmd-item" data-res-track="${escapeHtml(r.track_id)}" data-res-type="${escapeHtml(r.entity_type)}" data-res-id="${escapeHtml(r.entity_id)}">
          <div><strong>${escapeHtml(r.title)}</strong> <small class="muted-small">· ${escapeHtml(r.track_name)}</small><br><small>${r.snippet}</small></div>
          <span class="cmd-item-type">${escapeHtml(r.entity_type)}</span>
        </button>`
      )
      .join("");
    box.querySelectorAll(".cmd-item").forEach((b) =>
      b.addEventListener("click", async () => {
        closeCmd();
        const tid = b.dataset.resTrack;
        const type = b.dataset.resType;
        const eid = b.dataset.resId;
        await selectTrack(tid, type === "lesson" ? eid : null);
        if (type === "vocab") switchWorkspace("vocab");
        else if (type === "tutor") switchWorkspace("tutor");
        else if (type === "lesson") switchWorkspace("lesson");
        else switchWorkspace("tracks");
      })
    );
  }

  // -------------------------------------------------------------------------
  // Wire Global Controls & Startup
  // -------------------------------------------------------------------------
  function bindEvents() {
    document.querySelectorAll(".ws-tab").forEach((b) =>
      b.addEventListener("click", () => switchWorkspace(b.dataset.ws))
    );
    $("brandHome")?.addEventListener("click", () => switchWorkspace("tracks"));

    $("nativeLangSelect")?.addEventListener("change", (e) => {
      state.nativeLanguage = e.target.value;
      updateLangBadges();
    });
    $("speakerSelect")?.addEventListener("change", (e) => { state.speaker = e.target.value; });
    $("paceSlider")?.addEventListener("input", (e) => {
      state.pace = parseFloat(e.target.value);
      $("paceValue").textContent = `${state.pace.toFixed(2)}×`;
    });

    // Roadmap actions
    $("jumpToLessonBtn")?.addEventListener("click", () => {
      switchWorkspace("lesson");
      if (!state.activeLesson) generateLesson(false);
    });
    $("markCompleteBtn")?.addEventListener("click", completeActiveNode);
    $("regenRoadmapBtn")?.addEventListener("click", async () => {
      if (!state.activeTrack) return;
      const btn = $("regenRoadmapBtn");
      btn.disabled = true;
      btn.textContent = "Generating…";
      try {
        await apiPost("/api/roadmap", {
          skill: state.activeTrack.name,
          level: state.activeTrack.level,
          native_language: state.nativeLanguage,
          track_id: state.activeTrack.id,
          save: true,
        });
        showToast("Fresh 7-step roadmap generated & saved!", "xp");
        await refreshOverview(true);
        await selectTrack(state.activeTrack.id);
      } catch (err) {
        showToast(err.message, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "↻ AI Refresh Path";
      }
    });

    // New Custom Skill Modal
    $("openNewTrackBtn")?.addEventListener("click", () => { $("newTrackModal").hidden = false; });
    $("closeNewTrackModal")?.addEventListener("click", () => { $("newTrackModal").hidden = true; });
    $("newTrackForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = $("createTrackSubmitBtn");
      btn.disabled = true;
      btn.textContent = " Building AI Roadmap…";
      try {
        const res = await apiPost("/api/roadmap", {
          skill: $("newSkillName").value.trim(),
          icon: $("newSkillIcon").value.trim() || "SK",
          level: $("newSkillLevel").value,
          native_language: $("newSkillLang").value,
          color: $("newSkillColor").value,
          save: true,
        });
        $("newTrackModal").hidden = true;
        $("newTrackForm").reset();
        burstConfetti(48);
        showToast(`Created "${res.skill}" with ${(res.nodes || []).length || 7} AI stepping stones!`, "xp");
        await refreshOverview();
        if (res.track?.id) await selectTrack(res.track.id);
      } catch (err) {
        showToast(err.message, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = " Generate 7-Step AI Roadmap & Save";
      }
    });

    // Micro-Lesson & Slide Deck & Localize
    $("viewSlidesBtn")?.addEventListener("click", () => {
      state.lessonViewMode = "slides";
      renderSlideDeck();
    });
    $("viewCardBtn")?.addEventListener("click", () => {
      state.lessonViewMode = "card";
      renderSlideDeck();
    });
    $("prevSlideBtn")?.addEventListener("click", () => {
      if (state.slideIndex > 0) {
        state.slideIndex -= 1;
        renderSlideDeck();
      }
    });
    $("nextSlideBtn")?.addEventListener("click", () => {
      const slides = getLessonSlides(state.activeLesson);
      if (state.slideIndex < slides.length - 1) {
        state.slideIndex += 1;
        renderSlideDeck();
      }
    });
    $("revealSlideAnswerBtn")?.addEventListener("click", () => {
      const ans = $("slideCheckAnswer");
      if (!ans) return;
      ans.hidden = !ans.hidden;
      $("revealSlideAnswerBtn").textContent = ans.hidden ? " Reveal Answer" : " Hide Answer";
    });
    $("speakSlideBtn")?.addEventListener("click", (e) => {
      const slides = getLessonSlides(state.activeLesson);
      const s = slides[state.slideIndex];
      if (!s) return;
      const text = [s.title, s.body, s.highlight].filter(Boolean).join(". ");
      speakText(text, "en-IN", e.currentTarget);
    });
    $("translateSlideBtn")?.addEventListener("click", () => {
      const slides = getLessonSlides(state.activeLesson);
      const s = slides[state.slideIndex];
      if (!s) return;
      const text = [s.title, s.body].filter(Boolean).join(" — ");
      $("localizeInput").value = text;
      runLocalize(text);
    });
    $("reloadLessonBtn")?.addEventListener("click", () => generateLesson(true));
    $("speakLessonBtn")?.addEventListener("click", (e) => {
      const txt = state.activeLesson
        ? `${state.activeLesson.hook} ${state.activeLesson.explanation}`
        : $("lessonExplanation").textContent;
      speakText(txt, "en-IN", e.currentTarget);
    });
    $("localizeBtn")?.addEventListener("click", () => runLocalize());
    $("localizeLessonBtn")?.addEventListener("click", () => {
      const hook = state.activeLesson?.hook || state.activeNode?.key_phrase || "";
      $("localizeInput").value = hook;
      if (hook) runLocalize(hook);
    });
    $("speakNativeBtn")?.addEventListener("click", (e) => {
      speakText(state.localized.native || $("localizedNativeText").textContent, state.nativeLanguage, e.currentTarget);
    });
    $("hearPronunciationBtn")?.addEventListener("click", (e) => {
      speakText(state.localized.native || $("localizeInput").value || state.activeNode?.key_phrase, state.nativeLanguage, e.currentTarget);
    });
    $("lessonToPracticeBtn")?.addEventListener("click", () => switchWorkspace("practice"));
    $("lessonToTutorBtn")?.addEventListener("click", () => switchWorkspace("tutor"));

    // Vocab Deck
    $("vocabFilterSelect")?.addEventListener("change", loadVocabDeck);
    $("flipCard")?.addEventListener("click", (e) => {
      if (e.target.closest("#cardSpeakFrontBtn")) return;
      $("flipCard").classList.toggle("flipped");
    });
    $("cardSpeakFrontBtn")?.addEventListener("click", (e) => {
      e.stopPropagation();
      const c = state.vocabCards[state.vocabIndex];
      if (c) speakText(c.native_script || c.term, state.nativeLanguage, e.currentTarget);
    });
    document.querySelectorAll(".sm2-btn").forEach((b) =>
      b.addEventListener("click", () => rateCurrentCard(Number(b.dataset.q)))
    );
    $("addVocabForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.activeTrack) return;
      try {
        await apiPost("/api/vocab", {
          track_id: state.activeTrack.id,
          term: $("vocabTermInput").value.trim(),
          meaning: $("vocabMeaningInput").value.trim(),
          native_script: $("vocabNativeInput").value.trim(),
          transliteration: $("vocabRomanInput").value.trim(),
          example_usage: $("vocabUsageInput").value.trim(),
          auto_localize: $("vocabAutoLocalize").checked,
          target_language_code: state.nativeLanguage,
        });
        $("addVocabForm").reset();
        $("vocabAutoLocalize").checked = true;
        showToast("Added to SM-2 Vocab Deck!", "xp");
        await loadVocabDeck();
        refreshOverview(true);
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    // Beginner Tutorial Modal
    const TUTORIAL_KEY = "gurumantra_tutorial_done";
    const TUTORIAL_STEPS = [
      {
        badge: "Step 1 of 4 · Tracks & Roadmap",
        title: "Pick Any Skill Track & Step",
        desc: "Every skill track and all 7 stepping stones are unlocked so you can explore freely at your own pace.",
        points: [
          "Click any track card (Spoken Hindi, Python, System Design, Personal Finance, Spoken Tamil, Applied AI) or create your own with + New Custom Skill.",
          "Click any numbered step on the roadmap and press Open Lesson to jump straight in.",
        ],
      },
      {
        badge: "Step 2 of 4 · Micro-Lesson Studio",
        title: "Learn with 6-Slide Lessons & Audio",
        desc: "Each lesson is broken into 6 short slides: Spark, Core Concept, Analogy, Worked Example, Quick Check, and Key Takeaways.",
        points: [
          "Use Prev / Next or Left / Right arrow keys to move through slides, or switch to Full Card anytime.",
          "Use Translate & Transliterate on the right to read in your language and hear natural pronunciation.",
        ],
      },
      {
        badge: "Step 3 of 4 · Vocab, Tutor & Practice",
        title: "Practice, Flashcards & Socratic Tutor",
        desc: "Lock in what you learn using three simple practice tools in the top tabs.",
        points: [
          "Vocab SM-2: Press Space to flip a flashcard and 1–4 to rate how well you remembered it.",
          "Socratic Tutor & Practice: Ask for gentle hints, answer quick drills, or test your speaking.",
        ],
      },
      {
        badge: "Step 4 of 4 · Search & Progress",
        title: "Track Your XP & Search Anything",
        desc: "Stay consistent with daily streaks, XP levels, and instant search across the whole academy.",
        points: [
          "Press Ctrl+K (or Cmd+K) anytime to search tracks, lessons, flashcards, and tutor notes.",
          "Need a refresher later? Click Guide in the top bar anytime to reopen this walkthrough.",
        ],
      },
    ];
    let tutorialStep = 0;

    function renderTutorialStep() {
      const s = TUTORIAL_STEPS[tutorialStep];
      if (!s) return;
      $("tutorialStepBadge").textContent = s.badge;
      $("tutorialTitle").textContent = s.title;
      $("tutorialDesc").textContent = s.desc;
      $("tutorialPoints").innerHTML = s.points.map((pt) => `<li>${escapeHtml(pt)}</li>`).join("");
      $("tutorialProgressFill").style.width = `${Math.round(((tutorialStep + 1) / TUTORIAL_STEPS.length) * 100)}%`;
      $("tutorialPrevBtn").disabled = tutorialStep === 0;
      $("tutorialNextBtn").textContent = tutorialStep === TUTORIAL_STEPS.length - 1 ? "Got it, Start Learning" : "Next →";

      const dots = $("tutorialDots");
      dots.innerHTML = TUTORIAL_STEPS.map((_, idx) => `<button type="button" class="tutorial-dot ${idx === tutorialStep ? "active" : ""}" data-tidx="${idx}">Step ${idx + 1}</button>`).join("");
      dots.querySelectorAll("[data-tidx]").forEach((b) => {
        b.addEventListener("click", () => {
          tutorialStep = Number(b.dataset.tidx);
          renderTutorialStep();
        });
      });
    }

    function openTutorial(startStep = 0) {
      tutorialStep = startStep;
      renderTutorialStep();
      $("tutorialModal").hidden = false;
    }

    function closeTutorial() {
      $("tutorialModal").hidden = true;
      localStorage.setItem(TUTORIAL_KEY, "1");
    }

    $("openTutorialBtn")?.addEventListener("click", () => openTutorial(0));
    $("closeTutorialModal")?.addEventListener("click", closeTutorial);
    $("tutorialSkipBtn")?.addEventListener("click", closeTutorial);
    $("tutorialModal")?.addEventListener("click", (e) => { if (e.target.id === "tutorialModal") closeTutorial(); });
    $("tutorialPrevBtn")?.addEventListener("click", () => {
      if (tutorialStep > 0) {
        tutorialStep -= 1;
        renderTutorialStep();
      }
    });
    $("tutorialNextBtn")?.addEventListener("click", () => {
      if (tutorialStep < TUTORIAL_STEPS.length - 1) {
        tutorialStep += 1;
        renderTutorialStep();
      } else {
        closeTutorial();
      }
    });
    if (!localStorage.getItem(TUTORIAL_KEY)) {
      openTutorial(0);
    }

    // Command Palette
    $("openCmdBtn")?.addEventListener("click", openCmd);
    $("cmdModal")?.addEventListener("click", (e) => { if (e.target.id === "cmdModal") closeCmd(); });
    $("cmdSearchInput")?.addEventListener("input", (e) => {
      clearTimeout(cmdTimer);
      const q = e.target.value.trim();
      cmdTimer = setTimeout(async () => {
        if (!q) return renderCmdResults([]);
        try {
          const res = await apiGet(`/api/search?q=${encodeURIComponent(q)}`);
          renderCmdResults(res.results || []);
        } catch {
          renderCmdResults([]);
        }
      }, 150);
    });

    // Keyboard shortcuts
    document.addEventListener("keydown", (e) => {
      const tag = (e.target.tagName || "").toLowerCase();
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openCmd();
        return;
      }
      if (e.key === "Escape") {
        closeCmd();
        $("newTrackModal").hidden = true;
        $("tutorialModal").hidden = true;
        return;
      }
      if (state.activeWs === "vocab" && tag !== "input" && tag !== "textarea" && tag !== "select") {
        if (e.code === "Space") {
          e.preventDefault();
          $("flipCard")?.classList.toggle("flipped");
        } else if (["1", "2", "3", "4"].includes(e.key)) {
          rateCurrentCard(Number(e.key));
        }
      } else if (state.activeWs === "lesson" && state.lessonViewMode === "slides" && tag !== "input" && tag !== "textarea" && tag !== "select") {
        if (e.key === "ArrowLeft" && state.slideIndex > 0) {
          state.slideIndex -= 1;
          renderSlideDeck();
        } else if (e.key === "ArrowRight") {
          const slides = getLessonSlides(state.activeLesson);
          if (state.slideIndex < slides.length - 1) {
            state.slideIndex += 1;
            renderSlideDeck();
          }
        }
      }
    });
  }

  // Expose shared bridge for studio.js
  window.GM = {
    state, $, escapeHtml, showToast, apiGet, apiPost, apiDelete,
    speakText, burstConfetti, switchWorkspace, refreshOverview, selectTrack, updateLangBadges,
  };

  async function boot() {
    initTheme();
    updateLangBadges();
    bindEvents();
    checkHealth();
    await refreshOverview();
    if (state.tracks.length) {
      await selectTrack(state.tracks[0].id);
    }
  }

  boot();
})();
