/* GuruMantra Studio v2 — Shonen Manga FX Engine (zero backend coupling) */
(() => {
  'use strict';

  const MANGA_SFX = [
    { match: /grade|check|submit|feynman/i, text: 'CRITICAL HIT!', cls: 'sakura' },
    { match: /generate|roadmap|lesson|start/i, text: 'ARC UNLOCKED!', cls: 'cobalt' },
    { match: /speak|hear|play|listen/i, text: 'ECHO! ♪', cls: 'jade' },
    { match: /easy|good|master/i, text: 'SUGOI! +XP', cls: 'jade' },
    { match: /again|hint/i, text: 'RETRY!', cls: '' },
    { match: /save|add|create/i, text: 'EQUIPPED!', cls: 'cobalt' },
    { match: /translate|localize/i, text: 'DECODED!', cls: '' },
  ];

  let combo = 0;

  function spawnSfx(x, y, text, cls = '') {
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const el = document.createElement('div');
    el.className = `manga-sfx-pop ${cls}`;
    el.textContent = text;
    el.style.left = `${Math.max(90, Math.min(window.innerWidth - 90, x))}px`;
    el.style.top = `${Math.max(70, Math.min(window.innerHeight - 60, y))}px`;
    el.style.setProperty('--rot', `${(Math.random() * 16 - 8).toFixed(1)}deg`);
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 980);
  }

  function injectArcBanner() {
    const main = document.querySelector('main.container');
    if (!main || document.getElementById('mangaArcBanner')) return;
    const banner = document.createElement('section');
    banner.id = 'mangaArcBanner';
    banner.className = 'manga-arc-banner';
    banner.innerHTML = `
      <div class="arc-left">
        <div class="arc-badge">CH.<br/>#04</div>
        <div>
          <div class="arc-title">TRAINING ARC: MASTER ANY SKILL!</div>
          <div class="arc-sub">Speak with Saaras · Listen via Bulbul · Level up with Sarvam Prism Judge</div>
        </div>
      </div>
      <div class="combo-pill">
        <strong id="mangaComboVal">COMBO ×1</strong>
        <span id="mangaRankLabel">DOJO APPRENTICE</span>
      </div>
    `;
    main.prepend(banner);
  }

  function syncRank() {
    const xpEl = document.getElementById('xpValue');
    const rankEl = document.getElementById('mangaRankLabel');
    if (!xpEl || !rankEl) return;
    const xp = parseInt((xpEl.textContent || '0').replace(/[^\d]/g, ''), 10) || 0;
    const ranks = [
      'DOJO APPRENTICE', 'SCROLL SEEKER', 'CODE SHINOBI',
      'BHASHA WARRIOR', 'MENTOR DISCIPLE', 'GRAND GURU',
    ];
    rankEl.textContent = ranks[Math.min(ranks.length - 1, Math.floor(xp / 250))];
  }

  function bumpCombo(x, y) {
    combo = Math.min(99, combo + 1);
    const el = document.getElementById('mangaComboVal');
    if (el) el.textContent = `COMBO ×${combo}`;
    if (combo > 0 && combo % 5 === 0) {
      spawnSfx(x, y - 40, `LEVEL UP! ×${combo}`, 'sakura');
    }
  }

  function wireMangaFx() {
    document.addEventListener('click', (e) => {
      const btn = e.target.closest('button');
      if (!btn || btn.classList.contains('ws-tab') || btn.id === 'themeToggleBtn') return;
      const label = `${btn.id} ${btn.className} ${btn.textContent}`;
      const hit = MANGA_SFX.find((s) => s.match.test(label));
      if (hit) {
        spawnSfx(e.clientX || window.innerWidth / 2, e.clientY || 190, hit.text, hit.cls);
        bumpCombo(e.clientX || window.innerWidth / 2, e.clientY || 190);
      }
    });

    const xpEl = document.getElementById('xpValue');
    if (xpEl) {
      new MutationObserver(syncRank).observe(xpEl, { childList: true, characterData: true, subtree: true });
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    injectArcBanner();
    syncRank();
    wireMangaFx();
  });
})();
