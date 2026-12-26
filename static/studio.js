/* ==========================================================================
   GuruMantra Studio v2 — Tutor, Practice Lab, Prism Judge & Analytics (studio.js)
   ========================================================================== */

(() => {
  "use strict";

  const GM = window.GM;
  if (!GM) return;
  const { $, state, escapeHtml, showToast, apiGet, apiPost, apiDelete, speakText, burstConfetti, switchWorkspace, refreshOverview, selectTrack } = GM;

  let mediaRecorder = null;
  let mediaStream = null;
  let recordedChunks = [];
  let recordTimerId = null;
  let recordSeconds = 0;

  // -------------------------------------------------------------------------
  // Workspace 4: Persistent Socratic Tutor
  // -------------------------------------------------------------------------
  function renderTutor() {
    const feed = $("chatFeed");
    const t = state.activeTrack;
    if (!feed || !t) return;
    $("tutorTrackName").textContent = `${t.icon} ${t.name}`;

    const msgs = t.tutor_messages || [];
    if (!msgs.length) {
      feed.innerHTML = `<div class="chat-bubble mentor"><div class="bubble-meta"><span>GuruMantra · Socratic Guide</span></div><p>Ask me anything about <strong>${escapeHtml(t.name)}</strong>! I'll coach you with playful hints instead of spoilers.</p></div>`;
      return;
    }

    feed.innerHTML = msgs
      .map((m, idx) => {
        const isUser = m.role === "user";
        return `
          <div class="chat-bubble ${isUser ? "user" : "mentor"}">
            <div class="bubble-meta">
              <span>${isUser ? "You" : "GuruMantra"}</span>
              ${isUser ? "" : `<button type="button" class="hear-reply-btn" data-hear-msg="${idx}">🔊 Hear Mentor</button>`}
            </div>
            <p class="indic-text">${escapeHtml(m.content)}</p>
          </div>`;
      })
      .join("");
    feed.scrollTop = feed.scrollHeight;

    feed.querySelectorAll("[data-hear-msg]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const m = msgs[Number(btn.dataset.hearMsg)];
        if (m) speakText(m.content, "en-IN", btn);
      });
    });

    const lastMentor = [...msgs].reverse().find((m) => m.role === "assistant" && m.hint_chips?.length);
    if (lastMentor) renderHintChips(lastMentor.hint_chips);
  }

  function renderHintChips(chips) {
    const wrap = $("hintChips");
    if (!wrap || !chips?.length) return;
    wrap.innerHTML = chips
      .slice(0, 4)
      .map((c) => `<button type="button" class="hint-chip" data-msg="${escapeHtml(c)}">${escapeHtml(c)}</button>`)
      .join("");
    wrap.querySelectorAll(".hint-chip").forEach((b) =>
      b.addEventListener("click", () => sendTutorMessage(b.dataset.msg))
    );
  }

  async function sendTutorMessage(text) {
    const msg = (text || "").trim();
    if (!msg || !state.activeTrack) return;
    const btn = $("tutorSendBtn");
    btn.disabled = true;
    $("tutorInput").value = "";

    state.activeTrack.tutor_messages = state.activeTrack.tutor_messages || [];
    state.activeTrack.tutor_messages.push({ role: "user", content: msg });
    renderTutor();

    try {
      const res = await apiPost("/api/tutor", {
        skill: state.activeTrack.name,
        track_id: state.activeTrack.id,
        user_message: msg,
        native_language: state.nativeLanguage,
      });
      state.activeTrack.tutor_messages.push({
        role: "assistant",
        content: res.reply,
        hint_chips: res.hint_chips || [],
      });
      $("tutorContextBadge").textContent = `FTS5: ${res.context_used || 0} hits`;
      renderTutor();
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      btn.disabled = false;
    }
  }

  // -------------------------------------------------------------------------
  // Workspace 5: Practice Lab + Sarvam Prism Judge
  // -------------------------------------------------------------------------
  function syncPracticeContext() {
    const n = state.activeNode;
    const les = state.activeLesson;
    $("drillQuestionText").textContent =
      les?.drill_question || (n ? `Explain "${n.title}" in your own words and give one quick example.` : "Load a lesson first!");
    if (n?.key_phrase && !$("expectedPhraseInput").value.trim()) {
      $("expectedPhraseInput").value = n.key_phrase;
    }
    if (n?.title && !$("feynmanConceptInput").value.trim()) {
      $("feynmanConceptInput").value = n.title;
    }
    populateFeynmanTrackSelect();
  }

  function populateFeynmanTrackSelect() {
    const sel = $("feynmanOtherTrackSelect");
    if (!sel) return;
    const curId = state.activeTrack?.id;
    const options = state.tracks.filter((t) => t.id !== curId);
    const list = options.length ? options : state.tracks;
    sel.innerHTML = list
      .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.icon)} ${escapeHtml(t.name)}</option>`)
      .join("");
  }

  function renderPrism(prism, note, isFallback) {
    const wrap = $("prismBars");
    const noteEl = $("prismNote");
    if (!wrap) return;
    if (noteEl) noteEl.textContent = note || (isFallback ? "Calibrated fallback probabilities" : "Live Sarvam Prism calibrated probabilities");
    if (!prism || !Object.keys(prism).length) return;

    const labels = {
      ready_next_lesson: "Ready for Next Lesson",
      study_prescription: "Study Prescription",
      fluency_tier: "Fluency Tier",
    };

    wrap.innerHTML = Object.entries(prism)
      .map(([qid, obj]) => {
        const ans = obj.answer;
        const probs = obj.probabilities || {};
        const verdictClass = ans === true ? "yes" : ans === false ? "no" : "";
        const verdictLabel = ans === true ? "READY ✓" : ans === false ? "PRACTICE MORE" : String(ans || "").replace(/_/g, " ");
        const rows = Object.entries(probs)
          .sort((a, b) => Number(b[1]) - Number(a[1]))
          .map(([k, v]) => {
            const pct = Math.max(2, Math.min(100, Math.round(Number(v) * 100)));
            return `
              <div class="prob-row">
                <span>${escapeHtml(k.replace(/_/g, " "))}</span>
                <div class="prob-track"><div class="prob-fill" style="width:${pct}%"></div></div>
                <span>${Math.round(Number(v) * 100)}%</span>
              </div>`;
          })
          .join("");
        return `
          <div class="prism-block">
            <div class="prism-block-head">
              <span class="prism-qname">${escapeHtml(labels[qid] || qid)}</span>
              <span class="prism-verdict ${verdictClass}">${escapeHtml(verdictLabel)}</span>
            </div>
            ${rows}
          </div>`;
      })
      .join("");
  }

  async function runGradeAnswer() {
    const answer = $("practiceAnswerInput").value.trim();
    if (!answer) return showToast("Write a short answer first!", "err");
    if (!state.activeTrack) return;
    const btn = $("gradeBtn");
    btn.disabled = true;
    btn.textContent = "Grading + Prism…";
    try {
      const res = await apiPost("/api/grade", {
        skill: state.activeTrack.name,
        question: $("drillQuestionText").textContent,
        answer,
        track_id: state.activeTrack.id,
        node_id: state.activeNode?.id || null,
      });
      $("gradeFeedback").hidden = false;
      $("gradeScoreValue").textContent = res.score_0_100;
      $("gradeXpBadge").textContent = `+${res.xp_earned} XP`;
      $("gradeStrengths").textContent = res.strengths;
      $("gradeImprovement").textContent = res.improvement;
      $("gradeModelAnswer").textContent = res.model_answer || "Nice work!";
      renderPrism(res.prism, res.prism_note, res.prism_fallback);
      if (res.score_0_100 >= 75) burstConfetti(52);
      showToast(`+${res.xp_earned} XP earned!`, "xp");
      await refreshOverview(true);
      await selectTrack(state.activeTrack.id, res.unlocked_node_id || state.activeNode?.id);
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "⚡ Grade + Run Prism Judge";
    }
  }

  async function runFeynman() {
    const concept = $("feynmanConceptInput").value.trim();
    const otherId = $("feynmanOtherTrackSelect").value;
    const explanation = $("feynmanExplanationInput").value.trim();
    if (!concept || !otherId || !explanation) {
      return showToast("Fill in the concept, bridge track, and explanation.", "err");
    }
    const btn = $("feynmanBtn");
    btn.disabled = true;
    btn.textContent = "Judging Bridge…";
    try {
      const res = await apiPost("/api/feynman", {
        track_id: state.activeTrack.id,
        other_track_id: otherId,
        concept,
        explanation,
      });
      $("feynmanFeedback").hidden = false;
      $("feynmanScoreValue").textContent = res.score_0_100;
      $("feynmanXpBadge").textContent = `+${res.xp_earned} XP`;
      $("feynmanBridgeTitle").textContent = res.bridge_title;
      $("feynmanStrengths").textContent = res.strengths;
      $("feynmanGap").textContent = res.gap;
      $("feynmanRefined").textContent = res.refined_bridge;
      renderPrism(res.prism, res.prism_note, res.prism_fallback);
      burstConfetti(60);
      showToast(`+${res.xp_earned} XP · Cross-Skill Bridge scored!`, "xp");
      refreshOverview(true);
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "🔥 Judge My Bridge (+XP)";
    }
  }

  async function submitVoiceBlob(blob, filename) {
    $("micStatusTitle").textContent = "Transcribing with Saaras v4…";
    const fd = new FormData();
    fd.append("file", blob, filename || "drill.webm");
    fd.append("expected_text", $("expectedPhraseInput").value.trim());
    fd.append("language_code", $("sttLangSelect").value);
    fd.append("track_id", state.activeTrack?.id || "");
    fd.append("node_id", state.activeNode?.id || "");
    try {
      const resp = await fetch("/api/speak-check", { method: "POST", body: fd });
      const res = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(res.detail || "Voice check failed");
      $("speakFeedback").hidden = false;
      $("speakScoreValue").textContent = res.match_score;
      $("speakXpBadge").textContent = `+${res.xp_earned} XP`;
      $("speakTranscript").textContent = res.transcript || "(silence)";
      $("speakCoachText").textContent = res.feedback;

      const pills = [];
      (res.matched_words || []).forEach((w) => pills.push(`<span class="wp hit">✓ ${escapeHtml(w)}</span>`));
      (res.missing_words || []).forEach((w) => pills.push(`<span class="wp miss">× ${escapeHtml(w)}</span>`));
      $("wordMatchPills").innerHTML = pills.join("");

      renderPrism(res.prism, res.prism_note, res.prism_fallback);
      if (res.match_score >= 70) burstConfetti(45);
      showToast(`+${res.xp_earned} XP · Speaking drill logged!`, "xp");
      refreshOverview(true);
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      $("micStatusTitle").textContent = "Tap the mic and speak clearly";
    }
  }

  async function toggleMicRecording() {
    const btn = $("micBtn");
    if (mediaRecorder && mediaRecorder.state === "recording") {
      mediaRecorder.stop();
      btn.classList.remove("recording");
      clearInterval(recordTimerId);
      $("recordTimer").hidden = true;
      return;
    }
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      recordedChunks = [];
      mediaRecorder = new MediaRecorder(mediaStream);
      mediaRecorder.ondataavailable = (e) => { if (e.data.size > 0) recordedChunks.push(e.data); };
      mediaRecorder.onstop = () => {
        mediaStream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(recordedChunks, { type: mediaRecorder.mimeType || "audio/webm" });
        submitVoiceBlob(blob, "speaking.webm");
      };
      mediaRecorder.start();
      btn.classList.add("recording");
      recordSeconds = 0;
      $("recordTimer").hidden = false;
      $("recordTimer").textContent = "0:00";
      $("micStatusTitle").textContent = "Listening… tap again to check!";
      recordTimerId = setInterval(() => {
        recordSeconds++;
        const m = Math.floor(recordSeconds / 60);
        const s = String(recordSeconds % 60).padStart(2, "0");
        $("recordTimer").textContent = `${m}:${s}`;
      }, 1000);
    } catch {
      showToast("Mic access unavailable — you can also upload an audio file!", "err");
    }
  }

  // -------------------------------------------------------------------------
  // Workspace 6: Academy Trophy Room & Analytics
  // -------------------------------------------------------------------------
  async function loadAnalytics() {
    try {
      const data = await apiGet("/api/analytics");
      const s = data.summary;
      $("kpiGrid").innerHTML = [
        ["Total XP", `⚡ ${s.total_xp}`],
        ["Academy Level", `Lvl ${s.level}`],
        ["Daily Streak", `🔥 ${s.streak}d`],
        ["Study Time", `${s.total_minutes} min`],
        ["Avg Score", `${s.avg_score}%`],
        ["Vocab Mastered", `${s.vocab_mastered}/${s.vocab_total}`],
        ["Audio Cached", `🎧 ${s.audio_cached}`],
      ]
        .map(([lbl, val]) => `<div class="kpi-tile"><span class="kpi-label">${lbl}</span><strong class="kpi-value">${val}</strong></div>`)
        .join("");

      $("heatmapGrid").innerHTML = (data.heatmap || [])
        .map((c) => `<div class="hm-cell ${c.level ? `l${c.level}` : ""}" title="${c.date}: ${c.xp} XP (${c.minutes} min)"></div>`)
        .join("");

      renderXpChart(data.xp_curve || []);

      const circ = 2 * Math.PI * 30;
      $("masteryRingsGrid").innerHTML = (data.skill_rings || [])
        .map((r) => {
          const off = circ * (1 - r.mastery_pct / 100);
          return `
            <div class="ring-card">
              <svg viewBox="0 0 76 76">
                <circle cx="38" cy="38" r="30" fill="none" stroke="var(--line)" stroke-width="8"/>
                <circle cx="38" cy="38" r="30" fill="none" stroke="${escapeHtml(r.color)}" stroke-width="8" stroke-linecap="round"
                  stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 38 38)"/>
                <text x="38" y="43" text-anchor="middle" fill="var(--ink)" font-family="Fredoka,sans-serif" font-size="14" font-weight="700">${r.mastery_pct}%</text>
              </svg>
              <strong>${escapeHtml(r.icon)} ${escapeHtml(r.name)}</strong>
              <small>${r.completed_nodes}/${r.total_nodes} stops · ${r.xp} XP</small>
            </div>`;
        })
        .join("");

      const attempts = data.recent_attempts || [];
      $("recentAttemptsList").innerHTML = attempts.length
        ? attempts
            .map(
              (a) => `
              <div class="attempt-item">
                <div>
                  <div class="att-meta">${escapeHtml(a.track_icon)} ${escapeHtml(a.track_name)} · ${escapeHtml(a.mode.toUpperCase())} · +${a.xp_earned} XP</div>
                  <div class="att-q">${escapeHtml(a.question)}</div>
                </div>
                <span class="att-score">${a.score}%</span>
              </div>`
            )
            .join("")
        : `<p class="muted-small">No practice attempts yet — try the Practice Lab!</p>`;
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  function renderXpChart(points) {
    const wrap = $("xpChartWrap");
    if (!wrap || !points.length) return;
    const w = 420;
    const h = 155;
    const pad = 16;
    const maxY = Math.max(100, ...points.map((p) => p.cumulative_xp));
    const minY = Math.min(...points.map((p) => p.cumulative_xp));
    const span = Math.max(1, maxY - minY);
    $("xpCurveTotal").textContent = `${maxY} XP`;

    const coords = points.map((p, i) => {
      const x = pad + (i / Math.max(1, points.length - 1)) * (w - pad * 2);
      const y = h - pad - ((p.cumulative_xp - minY) / span) * (h - pad * 2);
      return [x, y];
    });
    const linePath = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    const areaPath = `${linePath} L${coords[coords.length - 1][0].toFixed(1)},${h - pad} L${coords[0][0].toFixed(1)},${h - pad} Z`;

    wrap.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
        <defs>
          <linearGradient id="xpGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#4F46E5" stop-opacity="0.38"/>
            <stop offset="100%" stop-color="#4F46E5" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <path d="${areaPath}" fill="url(#xpGrad)"/>
        <path d="${linePath}" fill="none" stroke="#4F46E5" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>`;
  }

  // -------------------------------------------------------------------------
  // Event Binding
  // -------------------------------------------------------------------------
  function bindStudioEvents() {
    $("tutorForm")?.addEventListener("submit", (e) => {
      e.preventDefault();
      sendTutorMessage($("tutorInput").value);
    });
    document.querySelectorAll("#hintChips .hint-chip").forEach((b) =>
      b.addEventListener("click", () => sendTutorMessage(b.dataset.msg))
    );
    $("clearChatBtn")?.addEventListener("click", async () => {
      if (!state.activeTrack) return;
      try {
        await apiDelete(`/api/tracks/${encodeURIComponent(state.activeTrack.id)}/tutor`);
        state.activeTrack.tutor_messages = [];
        renderTutor();
        showToast("Tutor conversation cleared.");
      } catch (err) {
        showToast(err.message, "err");
      }
    });
    $("tutorLaunchFeynmanBtn")?.addEventListener("click", () => {
      switchWorkspace("practice");
      document.querySelector('.lab-tab[data-tab="feynman"]')?.click();
    });
    $("tutorBackToLessonBtn")?.addEventListener("click", () => switchWorkspace("lesson"));

    // Practice Lab tabs
    document.querySelectorAll(".lab-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        document.querySelectorAll(".lab-tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        const name = tab.dataset.tab;
        $("paneWrite").classList.toggle("active", name === "write");
        $("paneSpeak").classList.toggle("active", name === "speak");
        $("paneFeynman").classList.toggle("active", name === "feynman");
      });
    });

    $("gradeBtn")?.addEventListener("click", runGradeAnswer);
    $("feynmanBtn")?.addEventListener("click", runFeynman);
    $("micBtn")?.addEventListener("click", toggleMicRecording);
    $("audioFileInput")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) submitVoiceBlob(f, f.name);
      e.target.value = "";
    });
    $("playTargetPhraseBtn")?.addEventListener("click", (e) => {
      speakText($("expectedPhraseInput").value.trim(), $("sttLangSelect").value, e.currentTarget);
    });
    $("useNativeTargetBtn")?.addEventListener("click", () => {
      if (state.localized.native) $("expectedPhraseInput").value = state.localized.native;
      else showToast("Translate a phrase in the Micro-Lesson Studio first.");
    });

    // Exports
    $("exportMdBtn")?.addEventListener("click", () => {
      if (state.activeTrack) window.location.href = `/api/export/markdown/${encodeURIComponent(state.activeTrack.id)}`;
    });
    $("exportAnkiBtn")?.addEventListener("click", () => {
      if (state.activeTrack) window.location.href = `/api/export/anki/${encodeURIComponent(state.activeTrack.id)}`;
    });
  }

  window.GMStudio = { renderTutor, syncPracticeContext, populateFeynmanTrackSelect, loadAnalytics };
  bindStudioEvents();
})();
