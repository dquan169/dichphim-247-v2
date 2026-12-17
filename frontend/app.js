/* Dịch Phim Live · dquan169-dichphim (Giáng Sinh 2027 & Tết Đinh Mùi 2027) */
(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const LANGS = { vi: "Tiếng Việt", en: "English", zh: "中文", ja: "日本語", ko: "한국어", th: "ไทย", id: "Bahasa Indonesia", fr: "Français", es: "Español" };
  const DEFAULTS = {
    voice: "auto", female_voice: "hoaimy", male_voice: "namminh", ai_voice: "ai_review", dub_style: "natural",
    dub_speed: 1.0,
    audio_mode: "separate", chunk_seconds: "15",
    target_lang: "vi", sub_mode: "both", sub_size: "100",
    dub_vol: 120, orig_vol: 35, vol_v2: true,
    theme: "tet2027", fx: true,
  };
  const NEED_SEGMENTS = 1;
  const ACTIVE_JOB_KEY = "dpl-active-job";
  const HISTORY_KEY_PREFIX = "dpl-history-v2:";
  const AUTH_KEY = "dpl-auth";
  const ADMIN_TOKEN_KEY = "dpl-admin-token";

  // Xoá sạch kho API công khai cũ trên trình duyệt khách (từ bản mới chỉ chủ sở hữu mới được cấu hình API)
  try {
    localStorage.removeItem("dpl-vault");
    localStorage.removeItem("dpl-api-base");
  } catch { /* ignore */ }

  let adminToken = "";
  try { adminToken = sessionStorage.getItem(ADMIN_TOKEN_KEY) || ""; } catch { /* ignore */ }
  function saveAdminToken(tok) {
    adminToken = String(tok || "").trim();
    try {
      if (adminToken) sessionStorage.setItem(ADMIN_TOKEN_KEY, adminToken);
      else sessionStorage.removeItem(ADMIN_TOKEN_KEY);
    } catch { /* ignore */ }
  }
  function adminHeaders(extra = {}) {
    const h = { ...extra };
    if (adminToken) h["X-Admin-Token"] = adminToken;
    return h;
  }

  let authProviders = { google: false, facebook: false };

  let auth = { token: "", user: null };
  try {
    const rawAuth = JSON.parse(localStorage.getItem(AUTH_KEY) || "{}");
    if (rawAuth && typeof rawAuth === "object" && rawAuth.token && rawAuth.user) {
      auth = { token: String(rawAuth.token), user: rawAuth.user };
    }
  } catch { /* ignore */ }
  function saveAuth() {
    try {
      if (auth.token && auth.user) localStorage.setItem(AUTH_KEY, JSON.stringify(auth));
      else localStorage.removeItem(AUTH_KEY);
    } catch { /* ignore */ }
  }
  function authHeaders(extra = {}) {
    const h = { ...extra };
    if (auth.token) h["Authorization"] = `Bearer ${auth.token}`;
    return h;
  }

  let apiBase = "";
  let backendOnline = false;
  let healthRetryTimer = null;
  const api = (path) => `${apiBase}${path}`;

  async function fetchBackendJson() {
    try {
      const r = await fetch(`./backend.json?t=${Date.now()}`, { cache: "no-store" });
      if (r.ok) {
        const d = await r.json();
        if (d && d.api) return String(d.api).trim().replace(/\/+$/, "");
      }
    } catch { /* ignore */ }
    return "";
  }

  async function resolveApiBase() {
    if (location.hostname.endsWith(".hf.space")) {
      const cfg = await fetchBackendJson();
      if (cfg) {
        apiBase = cfg;
        return apiBase;
      }
    }
    apiBase = "";
    return apiBase;
  }

  const el = {
    brand: $("#brand-link"), brandSeasonMark: $("#brand-season-mark"),
    seasonBadge: $("#season-badge"), heroLead: $("#hero-lead"), footGreeting: $("#foot-greeting"),
    hero: $("#hero"), watch: $("#watch"), form: $("#url-form"), input: $("#url-input"), submit: $("#submit-btn"),
    notice: $("#config-notice"), hint: $("#settings-hint"), sys: $("#sys-status"), newBtn: $("#new-btn"),
    openLoginBtn: $("#open-login-btn"), topbarLoginLabel: $("#topbar-login-label"),
    recentStrip: $("#recent-strip"), recentCards: $("#recent-cards"), openHistoryFromHero: $("#open-history-from-hero"),
    video: $("#video"), ytHost: $("#yt-player-host"), player: $("#player-wrap"), subOrig: $("#sub-orig"), subTr: $("#sub-tr"), subs: $("#sub-overlay"),
    status: $("#player-status"), statusTitle: $("#status-title"), statusDetail: $("#status-detail"),
    statusSpinner: $("#status-spinner"), statusProgress: $("#status-progress"), statusBar: $("#status-bar"),
    playBtn: $("#play-btn"), resumeJobBtn: $("#resume-job-btn"), retryBtn: $("#retry-btn"),
    errCookiesBtn: $("#error-cookies-btn"), statusHomeBtn: $("#status-home-btn"),
    audioUnlockBtn: $("#audio-unlock-btn"),
    fsRotateBtn: $("#fs-rotate-btn"), fsRotateLabel: $("#fs-rotate-label"),
    fsBtn: $("#fs-btn"), fsIconEnter: $("#fs-icon-enter"), fsIconExit: $("#fs-icon-exit"), fsBtnLabel: $("#fs-btn-label"),
    toolbarFsBtn: $("#toolbar-fs-btn"), toolbarFsLabel: $("#toolbar-fs-label"),
    fsMixerBtn: $("#fs-mixer-btn"), fsMixerPop: $("#fs-mixer-pop"),
    fsDubVol: $("#fs-dub-vol"), fsDubVal: $("#fs-dub-val"), fsOrigVol: $("#fs-orig-vol"), fsOrigVal: $("#fs-orig-val"),
    fsDubSpeed: $("#fs-dub-speed"), fsDubSpeedVal: $("#fs-dub-speed-val"),
    dubVol: $("#dub-vol"), dubVolVal: $("#dub-vol-val"), dubMuteBtn: $("#dub-mute-btn"),
    origVol: $("#orig-vol"), origVolVal: $("#orig-vol-val"), origMuteBtn: $("#orig-mute-btn"),
    title: $("#video-title"), sub: $("#video-sub"), download: $("#download-btn"), stop: $("#stop-btn"),
    size: $("#sub-size"), transcript: $("#transcript"), cueCount: $("#cue-count"), autoscroll: $("#autoscroll"),
    logs: $("#logs"), statDone: $("#stat-done"), statSpeed: $("#stat-speed"), statBuffer: $("#stat-buffer"),
    lang: $("#target-lang"),
    femaleVoice: $("#female-voice"), maleVoice: $("#male-voice"), aiVoice: $("#ai-voice"),
    fieldFemale: $("#field-female-voice"), fieldMale: $("#field-male-voice"), fieldAi: $("#field-ai-voice"),
    fieldStyle: $("#field-style"), fieldDubSpeed: $("#field-dub-speed"),
    dubSpeed: $("#dub-speed"), dubSpeedVal: $("#dub-speed-val"),
    previewFemaleBtn: $("#preview-female-btn"), previewMaleBtn: $("#preview-male-btn"), previewAiBtn: $("#preview-ai-btn"),
    watchVoiceBar: $("#watch-voice-bar"), liveVoiceStatus: $("#live-voice-status"),
    watchFemaleVoice: $("#watch-female-voice"), watchMaleVoice: $("#watch-male-voice"),
    watchAiVoice: $("#watch-ai-voice"), watchDubStyle: $("#watch-dub-style"),
    watchDubSpeed: $("#watch-dub-speed"), watchDubSpeedVal: $("#watch-dub-speed-val"),
    wslotFemale: $("#wslot-female"), wslotMale: $("#wslot-male"), wslotAi: $("#wslot-ai"),
    wslotStyle: $("#wslot-style"), wslotSpeed: $("#wslot-speed"),
    fxToggleBtn: $("#fx-toggle-btn"), fxToggleLabel: $("#fx-toggle-label"),
    festiveCanvas: $("#festive-canvas"),
    menuBtn: $("#menu-btn"), menuUserDot: $("#menu-user-dot"),
    drawerBackdrop: $("#drawer-backdrop"), drawer: $("#side-drawer"), closeDrawerBtn: $("#close-drawer-btn"),
    drawerAvatar: $("#drawer-avatar"), drawerUserName: $("#drawer-user-name"), drawerUserSub: $("#drawer-user-sub"),
    historyCountBadge: $("#history-count-badge"), historyScopeNote: $("#history-scope-note"),
    historyList: $("#history-list"), clearHistoryBtn: $("#clear-history-btn"),
    accountLoggedIn: $("#account-logged-in"), accountGuestBox: $("#account-guest-box"),
    profileAvatarLg: $("#profile-avatar-lg"), profileDisplayName: $("#profile-display-name"),
    profileProviderPill: $("#profile-provider-pill"), profileUsername: $("#profile-username"),
    logoutBtn: $("#logout-btn"),
    oauthGoogleBtn: $("#oauth-google-btn"), oauthFacebookBtn: $("#oauth-facebook-btn"), oauthHint: $("#oauth-hint"),
    authModeRegister: $("#auth-mode-register"), authModeLogin: $("#auth-mode-login"),
    authForm: $("#auth-form"), authDisplayWrap: $("#auth-display-wrap"),
    authDisplayName: $("#auth-display-name"), authUsername: $("#auth-username"), authPassword: $("#auth-password"),
    authMsg: $("#auth-msg"), authSubmitBtn: $("#auth-submit-btn"), useGuestBtn: $("#use-guest-btn"),
    drawerOpenConfigBtn: $("#drawer-open-config-btn"),
    modal: $("#config-modal"), closeCfg: $("#close-config-btn"),
    adminGateForm: $("#admin-gate-form"), adminPwInput: $("#admin-password-input"),
    adminLoginMsg: $("#admin-login-msg"), adminUnlockBtn: $("#admin-unlock-btn"),
    cancelAdminGateBtn: $("#cancel-admin-gate-btn"), adminLogoutBtn: $("#admin-logout-btn"),
    adminSaveMsg: $("#admin-save-msg"),
    cfgForm: $("#config-form"), cancelCfg: $("#cancel-config-btn"), saveCfg: $("#save-config-btn"),
    cfgKey: $("#cfg-gemini-key"), cfgModel: $("#cfg-gemini-model"), cfgKeyBadge: $("#cfg-key-badge"),
    cfgGoogleId: $("#cfg-google-id"), cfgGoogleSecret: $("#cfg-google-secret"),
    cfgGoogleBadge: $("#cfg-google-badge"), cfgGoogleRedirect: $("#cfg-google-redirect"),
    cfgFbId: $("#cfg-fb-id"), cfgFbSecret: $("#cfg-fb-secret"),
    cfgFbBadge: $("#cfg-fb-badge"), cfgFbRedirect: $("#cfg-fb-redirect"),
    cfgNewAdminPw: $("#cfg-new-admin-pw"), cfgAdminPwBadge: $("#cfg-admin-pw-badge"),
    clearKeyBtn: $("#clear-key-btn"), cfgCookiesText: $("#cfg-cookies-text"),
    cfgCookiesFile: $("#cfg-cookies-file"), cfgCookiesBadge: $("#cfg-cookies-badge"), clearCookiesBtn: $("#clear-cookies-btn"),
  };

  // ---------------- settings ----------------
  let settings = { ...DEFAULTS };
  let rawSavedSettings = {};
  try {
    rawSavedSettings = JSON.parse(localStorage.getItem("dpl-settings") || "{}");
    if (rawSavedSettings && typeof rawSavedSettings === "object") Object.assign(settings, rawSavedSettings);
  } catch { /* ignore */ }
  // Nâng cấp tự động cân bằng âm lượng từ bản cũ (gốc 80% > thuyết minh 100%) sang bản mới (thuyết minh 120% nổi rõ hơn gốc 35%)
  if (!rawSavedSettings.vol_v2) {
    if (!Number.isFinite(+rawSavedSettings.orig_vol) || +rawSavedSettings.orig_vol >= 60) settings.orig_vol = 35;
    if (!Number.isFinite(+rawSavedSettings.dub_vol) || +rawSavedSettings.dub_vol <= 105) settings.dub_vol = 120;
    settings.vol_v2 = true;
  }
  settings.dub_vol = Number.isFinite(+settings.dub_vol) ? Math.max(0, Math.min(200, +settings.dub_vol)) : 120;
  settings.orig_vol = Number.isFinite(+settings.orig_vol) ? Math.max(0, Math.min(100, +settings.orig_vol)) : 35;
  settings.dub_speed = Number.isFinite(+settings.dub_speed)
    ? Math.round(Math.max(0.75, Math.min(1.50, +settings.dub_speed)) * 100) / 100
    : 1.0;
  if (!["auto", "female", "male", "ai", "off"].includes(settings.voice)) settings.voice = "auto";
  if (!settings.ai_voice) settings.ai_voice = "ai_review";
  if (settings.theme === "noel") settings.theme = "noel2027";
  else if (settings.theme === "festive" || settings.theme === "tet") settings.theme = "tet2027";
  if (!["noel2027", "tet2027"].includes(settings.theme)) settings.theme = "tet2027";
  settings.fx = settings.fx !== false;
  const save = () => { try { localStorage.setItem("dpl-settings", JSON.stringify(settings)); } catch { /* ignore */ } };

  // ---------------- 2 chủ đề lung linh hoàn toàn mới: Giáng Sinh 2027 & Tết 2027 ----------------
  const THEME_COPY = {
    noel2027: {
      brandSub: "Giáng Sinh An Lành 2027",
      badge: "❄ Giáng Sinh An Lành 2027 · Mùa Phim Đêm Đông ❄",
      lead: "Rạp phim AI đêm Giáng Sinh 2027 — xem mượt mọi nền tảng YouTube, Facebook, Bilibili, TikTok, Douyin với phụ đề song ngữ, giọng Nam, Nữ và bộ giọng AI CapCut trực tiếp.",
      footer: "Chúc Mừng Giáng Sinh An Lành 2027",
      docTitle: "Dịch Phim Live · Giáng Sinh 2027",
    },
    tet2027: {
      brandSub: "Xuân Đinh Mùi 2027",
      badge: "✦ Chúc Mừng Xuân Đinh Mùi 2027 · Rạp Phim Khai Xuân ✦",
      lead: "Rạp phim AI mùa Xuân Đinh Mùi 2027 — xem mượt mọi nền tảng YouTube, Facebook, Bilibili, TikTok, Douyin với phụ đề song ngữ, giọng Nam, Nữ và bộ giọng AI CapCut trực tiếp.",
      footer: "Chúc Mừng Năm Mới · Xuân Đinh Mùi 2027",
      docTitle: "Dịch Phim Live · Tết Đinh Mùi 2027",
    },
  };

  function applyTheme() {
    document.documentElement.setAttribute("data-theme", settings.theme);
    document.body.classList.toggle("fx-off", !settings.fx);
    document.querySelectorAll(".theme-chip").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.themeVal === settings.theme));
    });
    const copy = THEME_COPY[settings.theme] || THEME_COPY.tet2027;
    if (el.brandSeasonMark) el.brandSeasonMark.textContent = copy.brandSub;
    if (el.seasonBadge) el.seasonBadge.textContent = copy.badge;
    if (el.heroLead) el.heroLead.textContent = copy.lead;
    if (el.footGreeting) el.footGreeting.textContent = copy.footer;
    if (!job) document.title = copy.docTitle;
    el.fxToggleBtn.setAttribute("aria-pressed", String(settings.fx));
    el.fxToggleLabel.textContent = settings.fx ? "Hiệu ứng" : "Đã tắt";
  }

  document.querySelectorAll(".theme-chip").forEach((b) => {
    b.addEventListener("click", () => {
      settings.theme = b.dataset.themeVal === "noel2027" ? "noel2027" : "tet2027";
      save();
      applyTheme();
      resetFestiveParticles();
    });
  });

  el.fxToggleBtn.addEventListener("click", () => {
    settings.fx = !settings.fx;
    save();
    applyTheme();
  });

  // Canvas hiệu ứng riêng cho từng chủ đề: tuyết pha lê 6 cánh + sao (Noel 2027) vs hoa mai 5 cánh + hoa đào + pháo hoa ánh kim (Tết 2027)
  const fxCtx = el.festiveCanvas ? el.festiveCanvas.getContext("2d") : null;
  let fxParticles = [];
  let fxSparks = [];
  let fxW = 0, fxH = 0, lastBurstAt = 0;

  function resizeFestiveCanvas() {
    if (!el.festiveCanvas) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    fxW = window.innerWidth;
    fxH = window.innerHeight;
    el.festiveCanvas.width = Math.floor(fxW * dpr);
    el.festiveCanvas.height = Math.floor(fxH * dpr);
    if (fxCtx) fxCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function spawnParticle(randomY = false) {
    const isNoel = settings.theme === "noel2027";
    if (isNoel) {
      const crystal = Math.random() < 0.42;
      return {
        kind: crystal ? "crystal" : "bokeh",
        color: crystal
          ? `rgba(220, 246, 255, ${(0.35 + Math.random() * 0.45).toFixed(2)})`
          : (Math.random() < 0.55
            ? `rgba(248, 218, 120, ${(0.28 + Math.random() * 0.38).toFixed(2)})`
            : `rgba(128, 234, 255, ${(0.24 + Math.random() * 0.34).toFixed(2)})`),
        x: Math.random() * (fxW || 1200),
        y: randomY ? Math.random() * (fxH || 800) : -18,
        r: crystal ? (4.0 + Math.random() * 4.5) : (1.6 + Math.random() * 2.8),
        vy: 0.35 + Math.random() * 0.72,
        vx: -0.25 + Math.random() * 0.5,
        phase: Math.random() * Math.PI * 2,
        spin: (Math.random() - 0.5) * 0.022,
        angle: Math.random() * Math.PI * 2,
      };
    }
    // Tết 2027: hoa mai vàng 5 cánh + cánh đào hồng + ánh kim lấp lánh
    const roll = Math.random();
    const kind = roll < 0.34 ? "mai" : roll < 0.72 ? "petal" : "gold";
    return {
      kind,
      color: kind === "mai"
        ? `rgba(255, 212, 78, ${(0.45 + Math.random() * 0.40).toFixed(2)})`
        : kind === "petal"
          ? `rgba(255, 146, 174, ${(0.36 + Math.random() * 0.38).toFixed(2)})`
          : `rgba(255, 226, 128, ${(0.35 + Math.random() * 0.45).toFixed(2)})`,
      x: Math.random() * (fxW || 1200),
      y: randomY ? Math.random() * (fxH || 800) : -18,
      r: kind === "mai" ? (4.4 + Math.random() * 3.4) : kind === "petal" ? (3.5 + Math.random() * 3.0) : (1.5 + Math.random() * 2.1),
      vy: 0.38 + Math.random() * 0.78,
      vx: -0.32 + Math.random() * 0.64,
      phase: Math.random() * Math.PI * 2,
      spin: (Math.random() - 0.5) * 0.032,
      angle: Math.random() * Math.PI * 2,
    };
  }

  function spawnTetFirework() {
    const cx = (0.14 + Math.random() * 0.72) * (fxW || 1200);
    const cy = (0.08 + Math.random() * 0.28) * (fxH || 800);
    const hue = Math.random() < 0.65 ? 44 : 348;
    const n = 16;
    for (let k = 0; k < n; k++) {
      const a = (Math.PI * 2 * k) / n + (Math.random() - 0.5) * 0.18;
      const sp = 0.7 + Math.random() * 1.6;
      fxSparks.push({
        x: cx, y: cy, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp,
        life: 1.0, decay: 0.015 + Math.random() * 0.01, hue,
      });
    }
  }

  function resetFestiveParticles() {
    const count = window.innerWidth < 720 ? 22 : 42;
    fxParticles = Array.from({ length: count }, () => spawnParticle(true));
    fxSparks = [];
  }

  function drawSnowCrystal(ctx, r) {
    ctx.lineWidth = 1.1;
    ctx.beginPath();
    for (let k = 0; k < 3; k++) {
      const a = (k * Math.PI) / 3;
      const dx = Math.cos(a) * r, dy = Math.sin(a) * r;
      ctx.moveTo(-dx, -dy); ctx.lineTo(dx, dy);
    }
    ctx.stroke();
  }

  function drawMaiBlossom(ctx, r) {
    const pr = r * 0.44;
    const d = r * 0.52;
    for (let k = 0; k < 5; k++) {
      const a = (k * Math.PI * 2) / 5;
      ctx.beginPath();
      ctx.arc(Math.cos(a) * d, Math.sin(a) * d, pr, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = "rgba(220, 42, 58, 0.8)";
    ctx.beginPath();
    ctx.arc(0, 0, r * 0.26, 0, Math.PI * 2);
    ctx.fill();
  }

  let lastFxFrame = 0;
  let fxWasPausedForVideo = false;
  function stepFestiveCanvas(now = 0) {
    if (!fxCtx || !settings.fx || document.hidden || isAnyFs()) return;
    if (!el.watch.hidden && started && isPlayerPlaying()) {
      if (!fxWasPausedForVideo) {
        fxCtx.clearRect(0, 0, fxW, fxH);
        fxWasPausedForVideo = true;
      }
      return;
    }
    fxWasPausedForVideo = false;
    const minInterval = window.innerWidth < 760 ? 34 : 20;
    if (now - lastFxFrame < minInterval) return;
    lastFxFrame = now;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    fxCtx.clearRect(0, 0, fxW, fxH);

    for (let i = 0; i < fxParticles.length; i++) {
      const p = fxParticles[i];
      p.phase += 0.016;
      p.y += p.vy;
      p.x += p.vx + Math.sin(p.phase) * 0.4;
      p.angle += p.spin;
      if (p.y > fxH + 22 || p.x < -28 || p.x > fxW + 28) {
        fxParticles[i] = spawnParticle(false);
        continue;
      }
      fxCtx.save();
      fxCtx.translate(p.x, p.y);
      fxCtx.rotate(p.angle);
      fxCtx.fillStyle = p.color;
      fxCtx.strokeStyle = p.color;
      if (p.kind === "crystal") {
        drawSnowCrystal(fxCtx, p.r);
      } else if (p.kind === "mai") {
        drawMaiBlossom(fxCtx, p.r);
      } else if (p.kind === "petal") {
        fxCtx.beginPath();
        fxCtx.ellipse(0, 0, p.r, p.r * 0.56, 0, 0, Math.PI * 2);
        fxCtx.fill();
      } else {
        fxCtx.beginPath();
        fxCtx.arc(0, 0, p.r, 0, Math.PI * 2);
        fxCtx.fill();
      }
      fxCtx.restore();
    }

    // Pháo hoa ánh kim nhẹ nhàng cho chủ đề Tết 2027
    if (settings.theme === "tet2027" && el.watch.hidden) {
      if (now - lastBurstAt > 3600) {
        lastBurstAt = now;
        spawnTetFirework();
      }
      for (let i = fxSparks.length - 1; i >= 0; i--) {
        const s = fxSparks[i];
        s.x += s.vx; s.y += s.vy; s.vy += 0.018; s.vx *= 0.985;
        s.life -= s.decay;
        if (s.life <= 0) { fxSparks.splice(i, 1); continue; }
        fxCtx.fillStyle = `hsla(${s.hue}, 100%, 68%, ${(s.life * 0.62).toFixed(2)})`;
        fxCtx.beginPath();
        fxCtx.arc(s.x, s.y, 1.8 * s.life + 0.6, 0, Math.PI * 2);
        fxCtx.fill();
      }
    }
  }
  window.addEventListener("resize", () => {
    resizeFestiveCanvas();
    resetFestiveParticles();
    if (el.player.classList.contains("fs-rotated")) syncRotatedDimensions();
  }, { passive: true });

  // ---------------- job, YouTube IFrame Player API & dual-audio state ----------------
  let job = null, cues = [], hls = null, pollTimer = null, started = false, lastCueKey = null, activeIdx = -1;
  let lastStatus = null;
  let pendingSeekTime = 0;
  let recoveryItem = null;
  let dubMuted = false, origMuted = false;
  let jobOrigOverride = null;
  let playerReadyTimer = null;

  // YouTube official IFrame Player API state
  let ytPlayer = null, ytReady = false, ytPlaying = false, ytApiPromise = null;

  let audioCtx = null, mediaElSource = null, origGain = null, dubGain = null, masterScale = null;
  let usingNativeHls = false, mediaTapReady = false;
  const voiceBuffers = new Map();       // segIdx -> AudioBuffer (GIỮ NGUYÊN đang phát khi tải giọng mới, không bao giờ ghi đè bằng "loading"!)
  const voiceBufferKeys = new Map();    // segIdx -> stemKey (vf|ver) đã gắn vào voiceBuffers
  const voiceDecodedCache = new Map();  // stemKey -> AudioBuffer (cache RAM đổi qua lại giữa các giọng 0ms!)
  const bgBuffers = new Map();          // segIdx -> AudioBuffer
  const loadingStems = new Set();       // tập các stemKey đang tải
  let activeVoiceNode = null, activeVoiceSeg = -1, activeVoiceKey = "", activeVoiceCtxStart = 0, activeVoiceVideoAnchor = 0;
  let activeBgNode = null, activeBgSeg = -1;
  let lastDriftResyncAt = 0;

  let previewAudio = null, previewBtnActive = null;

  let nativeTrack = null;
  try {
    nativeTrack = el.video.addTextTrack("subtitles", "Dịch Phim Live", "vi");
    nativeTrack.mode = "disabled";
  } catch { /* ignore */ }

  function syncWatchingClass() {
    document.body.classList.toggle("watching-playing", Boolean(!el.watch.hidden && started && isPlayerPlaying()));
  }

  // Unified playback helpers (cho cả chế độ HLS <video> lẫn YouTube IFrame chính thức!)
  const isYtMode = () => Boolean(job && job.player_mode === "youtube" && job.youtube_id);
  function getPlayerTime() {
    if (isYtMode()) {
      try { return (ytPlayer && ytReady && typeof ytPlayer.getCurrentTime === "function") ? (Number(ytPlayer.getCurrentTime()) || 0) : 0; } catch { return 0; }
    }
    return Number(el.video.currentTime) || 0;
  }
  function isPlayerPlaying() {
    if (isYtMode()) return Boolean(ytPlayer && ytReady && ytPlaying);
    return !el.video.paused && !el.video.seeking && !el.video.ended && el.video.readyState >= 2;
  }
  function getPlayerRate() {
    if (isYtMode()) {
      try { return (ytPlayer && ytReady && typeof ytPlayer.getPlaybackRate === "function") ? (Number(ytPlayer.getPlaybackRate()) || 1) : 1; } catch { return 1; }
    }
    return el.video.playbackRate || 1;
  }
  function playMedia() {
    ensureAudioContext(true);
    if (isYtMode()) {
      try { if (ytPlayer && ytReady) ytPlayer.playVideo(); } catch { /* ignore */ }
      return Promise.resolve();
    }
    return el.video.play();
  }
  function pauseMedia() {
    if (isYtMode()) {
      try { if (ytPlayer && ytReady) ytPlayer.pauseVideo(); } catch { /* ignore */ }
      return;
    }
    el.video.pause();
  }
  function seekMedia(t) {
    const clamped = Math.max(0, Number(t) || 0);
    if (isYtMode()) {
      try { if (ytPlayer && ytReady) ytPlayer.seekTo(clamped, true); } catch { /* ignore */ }
      prefetchAudioStems();
      syncDualAudio(true);
      return;
    }
    el.video.currentTime = clamped;
  }

  function loadYouTubeApi() {
    if (window.YT && window.YT.Player) return Promise.resolve(window.YT);
    if (ytApiPromise) return ytApiPromise;
    ytApiPromise = new Promise((resolve) => {
      const prev = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => {
        if (typeof prev === "function") try { prev(); } catch { /* ignore */ }
        resolve(window.YT);
      };
      const tag = document.createElement("script");
      tag.src = "https://www.youtube.com/iframe_api";
      tag.async = true;
      document.head.appendChild(tag);
    });
    return ytApiPromise;
  }

  function destroyYtPlayer() {
    ytReady = false;
    ytPlaying = false;
    if (ytPlayer) {
      try { ytPlayer.destroy(); } catch { /* ignore */ }
      ytPlayer = null;
    }
    el.ytHost.innerHTML = "";
    el.ytHost.hidden = true;
    el.video.hidden = false;
  }

  // ---------------- Lịch sử xem tách riêng tuyệt đối theo từng IP (Khách) & từng Tài khoản ----------------
  function historyStorageKey() {
    if (auth && auth.token && auth.user && auth.user.username) {
      return `${HISTORY_KEY_PREFIX}u:${auth.user.username}`;
    }
    return `${HISTORY_KEY_PREFIX}ip-guest`;
  }

  let historyItems = [];
  function loadLocalHistoryBucket() {
    historyItems = [];
    try {
      const rawH = JSON.parse(localStorage.getItem(historyStorageKey()) || "[]");
      if (Array.isArray(rawH)) historyItems = rawH;
    } catch { historyItems = []; }
  }
  loadLocalHistoryBucket();

  function saveLocalHistory() {
    try { localStorage.setItem(historyStorageKey(), JSON.stringify(historyItems.slice(0, 60))); } catch { /* ignore */ }
  }

  function updateHistoryScopeLabel(labelText = null) {
    if (!el.historyScopeNote) return;
    if (labelText) {
      el.historyScopeNote.textContent = labelText;
      return;
    }
    if (auth && auth.token && auth.user) {
      const p = auth.user.provider === "google" ? "Google" : (auth.user.provider === "facebook" ? "Facebook" : "tài khoản");
      el.historyScopeNote.textContent = `Lịch sử riêng của ${p} @${auth.user.username}`;
    } else {
      el.historyScopeNote.textContent = "Lịch sử riêng theo IP thiết bị hiện tại";
    }
  }

  function loadActiveJobSnapshot() {
    try {
      const raw = JSON.parse(localStorage.getItem(ACTIVE_JOB_KEY) || "null");
      if (raw && raw.url && raw.id) return raw;
    } catch { /* ignore */ }
    return null;
  }

  function persistActiveJob(forceServerSync = false) {
    if (!job || !job.id) return;
    const curTime = started ? getPlayerTime() : (pendingSeekTime || 0);
    const info = job.info || {};
    const entry = {
      id: job.id,
      job_id: job.id,
      url: job.url,
      title: info.title && info.title !== "Đang lấy thông tin…" ? info.title : (findHistoryEntry(job.id, job.url)?.title || info.title || job.url),
      thumbnail: info.thumbnail || findHistoryEntry(job.id, job.url)?.thumbnail || null,
      extractor: info.extractor || findHistoryEntry(job.id, job.url)?.extractor || "Web",
      language: job.language || null,
      target_lang: (job.options && job.options.target_lang) || settings.target_lang,
      duration: info.duration || null,
      published_duration: Number(job.published_duration || 0),
      last_time: Number(Math.max(0, curTime).toFixed(1)),
      cue_count: cues.length || Number(job.cue_count || 0),
      options: job.options || null,
      updated_at: Date.now() / 1000,
    };
    try { localStorage.setItem(ACTIVE_JOB_KEY, JSON.stringify(entry)); } catch { /* ignore */ }
    upsertLocalHistory(entry);
    if (forceServerSync) syncHistoryEntryToServer(entry);
  }

  function clearActiveJobSnapshot() {
    try { localStorage.removeItem(ACTIVE_JOB_KEY); } catch { /* ignore */ }
  }

  function findHistoryEntry(id, url) {
    return historyItems.find((x) => (id && (x.id === id || x.job_id === id)) || (url && x.url === url)) || null;
  }

  function upsertLocalHistory(entry) {
    if (!entry || !entry.url) return;
    const keyId = entry.id || entry.job_id || "";
    const existing = findHistoryEntry(keyId, entry.url);
    const merged = {
      ...(existing || {}),
      ...entry,
      title: (entry.title && entry.title !== "Đang lấy thông tin…") ? entry.title : ((existing && existing.title) || entry.title || entry.url),
      thumbnail: entry.thumbnail || (existing && existing.thumbnail) || null,
      last_time: Math.max(0, Number(entry.last_time ?? (existing && existing.last_time) ?? 0)),
      published_duration: Math.max(Number(entry.published_duration || 0), Number((existing && existing.published_duration) || 0)),
      updated_at: Number(entry.updated_at || (Date.now() / 1000)),
    };
    historyItems = [
      merged,
      ...historyItems.filter((x) => !((keyId && (x.id === keyId || x.job_id === keyId)) || x.url === entry.url)),
    ].slice(0, 60);
    saveLocalHistory();
    renderHistoryUi();
  }

  let lastServerHistoryPush = 0;
  async function syncHistoryEntryToServer(entry, force = false) {
    if (!backendOnline || !entry || !entry.url) return;
    const now = Date.now();
    if (!force && now - lastServerHistoryPush < 5500) return;
    lastServerHistoryPush = now;
    try {
      const r = await fetch(api("/api/history"), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          id: entry.id || entry.job_id || "",
          job_id: entry.job_id || entry.id || "",
          url: entry.url,
          title: entry.title || "Video",
          thumbnail: entry.thumbnail || null,
          extractor: entry.extractor || "Web",
          language: entry.language || null,
          target_lang: entry.target_lang || "vi",
          duration: entry.duration || null,
          published_duration: Number(entry.published_duration || 0),
          last_time: Number(entry.last_time || 0),
          cue_count: Number(entry.cue_count || 0),
          updated_at: entry.updated_at || (Date.now() / 1000),
        }),
      });
      if (r.ok) {
        const d = await r.json().catch(() => null);
        if (d && d.scope_label) updateHistoryScopeLabel(d.scope_label);
      }
    } catch { /* giữ chắc chắn trong localStorage */ }
  }

  async function refreshHistoryFromServer() {
    updateHistoryScopeLabel();
    if (!backendOnline) { renderHistoryUi(); return; }
    try {
      const r = await fetch(api("/api/history"), { headers: authHeaders(), cache: "no-store" });
      if (!r.ok) return;
      const d = await r.json();
      if (d.scope_label) updateHistoryScopeLabel(d.scope_label);
      const remote = Array.isArray(d.items) ? d.items : [];
      // Máy chủ quản lý rạch ròi theo từng IP (Khách) hoặc từng Tài khoản → thay thẳng theo dữ liệu máy chủ
      historyItems = remote
        .filter((it) => it && it.url)
        .sort((a, b) => Number(b.updated_at || 0) - Number(a.updated_at || 0))
        .slice(0, 60);
      saveLocalHistory();
      renderHistoryUi();
    } catch { renderHistoryUi(); }
  }

  async function deleteHistoryItem(item) {
    const id = item.id || item.job_id || "";
    historyItems = historyItems.filter((x) => !((id && (x.id === id || x.job_id === id)) || x.url === item.url));
    saveLocalHistory();
    renderHistoryUi();
    if (backendOnline && id) {
      fetch(api(`/api/history/${encodeURIComponent(id)}`), { method: "DELETE", headers: authHeaders() }).catch(() => {});
    }
  }

  async function clearAllHistory() {
    historyItems = [];
    saveLocalHistory();
    renderHistoryUi();
    if (backendOnline) {
      fetch(api("/api/history"), { method: "DELETE", headers: authHeaders() }).catch(() => {});
    }
  }

  async function resumeHistoryItem(item) {
    if (!item || !item.url) return;
    closeDrawer();
    ensureAudioContext(true);
    const targetId = item.job_id || item.id;
    const seekTo = Number(item.last_time || 0);
    await resolveApiBase();
    if (targetId && /^[a-f0-9]{10}$/.test(targetId)) {
      try {
        const r = await fetch(api(`/api/jobs/${targetId}`), { cache: "no-store" });
        if (r.ok) {
          const d = await r.json();
          openJob(d, { resumeTime: seekTo });
          return;
        }
      } catch { /* fallback tạo phiên mới */ }
    }
    el.input.value = item.url;
    await createJob(item.url, { resumeTime: seekTo });
  }

  function relTime(tsSec) {
    if (!tsSec) return "";
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - tsSec));
    if (diff < 60) return "Vừa xong";
    if (diff < 3600) return `${Math.floor(diff / 60)} phút trước`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} giờ trước`;
    return new Date(tsSec * 1000).toLocaleDateString("vi-VN");
  }

  function renderHistoryUi() {
    el.historyCountBadge.textContent = String(historyItems.length);
    el.clearHistoryBtn.hidden = historyItems.length === 0;

    if (!historyItems.length) {
      el.historyList.innerHTML = '<li class="history-empty">Chưa có lịch sử xem. Hãy dán một link phim để bắt đầu dịch!</li>';
    } else {
      const frag = document.createDocumentFragment();
      for (const item of historyItems) {
        const li = document.createElement("li");
        li.className = "history-item";

        let thumbEl;
        if (item.thumbnail) {
          thumbEl = document.createElement("img");
          thumbEl.className = "history-thumb";
          thumbEl.src = item.thumbnail;
          thumbEl.alt = "";
          thumbEl.loading = "lazy";
        } else {
          thumbEl = document.createElement("div");
          thumbEl.className = "history-thumb";
          thumbEl.textContent = (item.extractor || "HD").slice(0, 4).toUpperCase();
        }
        thumbEl.addEventListener("click", () => resumeHistoryItem(item));

        const main = document.createElement("div");
        main.className = "history-main";

        const t = document.createElement("p");
        t.className = "history-title";
        t.textContent = item.title || item.url;
        t.title = item.title || item.url;
        t.addEventListener("click", () => resumeHistoryItem(item));

        const meta = document.createElement("div");
        meta.className = "history-meta";
        const bits = [
          item.extractor || "Web",
          item.last_time > 2 ? `Đã xem ${fmt(item.last_time)}` : (item.published_duration > 0 ? `Đã dịch ${fmt(item.published_duration)}` : null),
          relTime(item.updated_at),
        ].filter(Boolean);
        meta.textContent = bits.join(" · ");

        const actions = document.createElement("div");
        actions.className = "history-actions";

        const playBtn = document.createElement("button");
        playBtn.type = "button";
        playBtn.className = "history-resume";
        playBtn.textContent = item.last_time > 2 ? `Xem tiếp (${fmt(item.last_time)})` : "Mở & Dịch lại";
        playBtn.addEventListener("click", () => resumeHistoryItem(item));

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "history-del";
        delBtn.title = "Xoá khỏi lịch sử";
        delBtn.setAttribute("aria-label", "Xoá mục lịch sử");
        delBtn.textContent = "✕";
        delBtn.addEventListener("click", (e) => { e.stopPropagation(); deleteHistoryItem(item); });

        actions.append(playBtn, delBtn);
        main.append(t, meta, actions);
        li.append(thumbEl, main);
        frag.append(li);
      }
      el.historyList.replaceChildren(frag);
    }

    if (!historyItems.length) {
      el.recentStrip.hidden = true;
    } else {
      el.recentStrip.hidden = false;
      const frag = document.createDocumentFragment();
      for (const item of historyItems.slice(0, 3)) {
        const card = document.createElement("button");
        card.type = "button";
        card.className = "recent-card";
        card.addEventListener("click", () => resumeHistoryItem(item));

        if (item.thumbnail) {
          const img = document.createElement("img");
          img.className = "recent-thumb";
          img.src = item.thumbnail;
          img.alt = "";
          img.loading = "lazy";
          card.append(img);
        } else {
          const box = document.createElement("span");
          box.className = "recent-thumb";
          box.textContent = (item.extractor || "HD").slice(0, 3).toUpperCase();
          card.append(box);
        }
        const info = document.createElement("span");
        info.className = "recent-info";
        const tt = document.createElement("span");
        tt.className = "recent-title";
        tt.textContent = item.title || item.url;
        const mm = document.createElement("span");
        mm.className = "recent-meta";
        mm.textContent = [item.extractor || "Web", item.last_time > 2 ? `Tới ${fmt(item.last_time)}` : relTime(item.updated_at)].filter(Boolean).join(" · ");
        info.append(tt, mm);
        card.append(info);
        frag.append(card);
      }
      el.recentCards.replaceChildren(frag);
    }
  }

  el.clearHistoryBtn.addEventListener("click", clearAllHistory);
  el.openHistoryFromHero.addEventListener("click", () => openDrawer("history"));

  // ---------------- Ngăn kéo Menu 3 gạch bên phải (Tài khoản · Lịch sử · Tác giả) ----------------
  let activeDrawerTab = "history";
  let authMode = "register";

  function setDrawerTab(tab) {
    activeDrawerTab = tab;
    document.querySelectorAll("[data-dtab]").forEach((btn) => {
      btn.setAttribute("aria-selected", String(btn.dataset.dtab === tab));
    });
    $("#dpanel-history").hidden = tab !== "history";
    $("#dpanel-account").hidden = tab !== "account";
    $("#dpanel-author").hidden = tab !== "author";
  }

  function openDrawer(tab = null) {
    if (isAnyFs()) exitAllFs();
    if (tab) setDrawerTab(tab);
    el.drawerBackdrop.hidden = false;
    el.drawer.hidden = false;
    el.drawer.setAttribute("aria-hidden", "false");
    el.menuBtn.setAttribute("aria-expanded", "true");
    document.body.classList.add("drawer-open");
    if (activeDrawerTab === "history") refreshHistoryFromServer();
  }

  function closeDrawer() {
    el.drawerBackdrop.hidden = true;
    el.drawer.hidden = true;
    el.drawer.setAttribute("aria-hidden", "true");
    el.menuBtn.setAttribute("aria-expanded", "false");
    document.body.classList.remove("drawer-open");
  }

  el.openLoginBtn?.addEventListener("click", () => {
    openDrawer("account");
  });
  el.menuBtn.addEventListener("click", () => {
    if (el.drawer.hidden) openDrawer(); else closeDrawer();
  });
  el.closeDrawerBtn.addEventListener("click", closeDrawer);
  el.drawerBackdrop.addEventListener("click", closeDrawer);
  document.querySelectorAll("[data-dtab]").forEach((btn) => {
    btn.addEventListener("click", () => setDrawerTab(btn.dataset.dtab));
  });
  el.drawerOpenConfigBtn.addEventListener("click", () => {
    closeDrawer();
    openConfigModal();
  });

  // ---------------- Cổng đăng nhập dquan169-dichphim (Google · Facebook · Tài khoản · Khách) ----------------
  function setAvatarContent(node, initial, avatarUrl) {
    if (!node) return;
    if (avatarUrl && /^https?:\/\//i.test(avatarUrl)) {
      const img = document.createElement("img");
      img.src = avatarUrl;
      img.alt = "";
      img.referrerPolicy = "no-referrer";
      img.onerror = () => { node.textContent = initial; };
      node.replaceChildren(img);
    } else {
      node.textContent = initial;
    }
  }

  function renderAuthUi() {
    const authed = Boolean(auth.token && auth.user);
    const name = authed ? (auth.user.display_name || auth.user.username) : "Chế độ Khách";
    const initial = (authed ? name.trim().charAt(0) : "K").toUpperCase();
    const avatarUrl = authed ? (auth.user.avatar || "") : "";
    const prov = authed ? (auth.user.provider || "local") : "";

    setAvatarContent(el.menuUserDot, initial, avatarUrl);
    el.menuUserDot.classList.toggle("authed", authed);
    setAvatarContent(el.drawerAvatar, initial, avatarUrl);
    el.drawerAvatar.classList.toggle("authed", authed);
    el.drawerUserName.textContent = name;
    el.drawerUserSub.textContent = authed
      ? `@${auth.user.username} · Lịch sử tài khoản riêng`
      : "Khách · Lịch sử lưu riêng theo IP";

    if (el.topbarLoginLabel) {
      el.topbarLoginLabel.textContent = authed ? name.split(" ")[0].slice(0, 14) : "Đăng nhập";
    }

    el.accountLoggedIn.hidden = !authed;
    el.accountGuestBox.hidden = authed;
    if (authed) {
      setAvatarContent(el.profileAvatarLg, initial, avatarUrl);
      el.profileDisplayName.textContent = name;
      el.profileUsername.textContent = `@${auth.user.username}`;
      if (el.profileProviderPill) {
        if (prov === "google" || prov === "facebook") {
          el.profileProviderPill.textContent = prov === "google" ? "Google" : "Facebook";
          el.profileProviderPill.classList.toggle("google", prov === "google");
          el.profileProviderPill.hidden = false;
        } else {
          el.profileProviderPill.hidden = true;
        }
      }
    }
    updateHistoryScopeLabel();
  }

  function switchHistoryBucket() {
    loadLocalHistoryBucket();
    updateHistoryScopeLabel();
    renderHistoryUi();
    return refreshHistoryFromServer();
  }

  function setAuthMode(mode) {
    authMode = mode === "login" ? "login" : "register";
    el.authModeRegister.setAttribute("aria-selected", String(authMode === "register"));
    el.authModeLogin.setAttribute("aria-selected", String(authMode === "login"));
    el.authDisplayWrap.hidden = authMode !== "register";
    el.authSubmitBtn.textContent = authMode === "register" ? "Tạo tài khoản mới" : "Đăng nhập";
    el.authPassword.setAttribute("autocomplete", authMode === "register" ? "new-password" : "current-password");
    el.authMsg.hidden = true;
  }

  function showAuthMsg(text, ok = false) {
    el.authMsg.textContent = text;
    el.authMsg.classList.toggle("ok", ok);
    el.authMsg.hidden = false;
  }

  function showOAuthHint(text) {
    if (!el.oauthHint) return;
    if (!text) { el.oauthHint.hidden = true; return; }
    el.oauthHint.textContent = text;
    el.oauthHint.hidden = false;
  }

  async function startOAuthLogin(provider) {
    showOAuthHint("");
    el.authMsg.hidden = true;
    await resolveApiBase();
    if (!backendOnline) {
      showOAuthHint("Đang kết nối lại máy chủ đăng nhập. Vui lòng thử lại sau vài giây.");
      return;
    }
    if (!authProviders[provider]) {
      const pname = provider === "google" ? "Google" : "Facebook";
      showOAuthHint(`Đăng nhập ${pname} đang chờ chủ web kích hoạt trong mục Quản trị. Bạn có thể tạo tài khoản nhanh bên dưới ngay lập tức!`);
      return;
    }
    const cleanReturn = `${location.origin}${location.pathname}${location.search}`;
    location.href = api(`/api/auth/oauth/${provider}/start?return_to=${encodeURIComponent(cleanReturn)}`);
  }

  el.oauthGoogleBtn?.addEventListener("click", () => startOAuthLogin("google"));
  el.oauthFacebookBtn?.addEventListener("click", () => startOAuthLogin("facebook"));

  async function handleOAuthReturn() {
    const rawHash = (location.hash || "").replace(/^#/, "");
    if (!rawHash) return false;
    if (rawHash === "login") {
      try { history.replaceState(null, "", location.pathname + location.search); } catch { /* ignore */ }
      openDrawer("account");
      return true;
    }
    if (rawHash === "admin") {
      try { history.replaceState(null, "", location.pathname + location.search); } catch { /* ignore */ }
      await openConfigModal();
      return true;
    }
    if (!rawHash.includes("oauth_token=") && !rawHash.includes("oauth_error=")) return false;
    const params = new URLSearchParams(rawHash);
    const tok = params.get("oauth_token");
    const err = params.get("oauth_error");
    const prov = params.get("oauth_provider") || "";
    try { history.replaceState(null, "", location.pathname + location.search); } catch { /* ignore */ }

    if (err) {
      openDrawer("account");
      showOAuthHint(err);
      return true;
    }
    if (tok) {
      try {
        await resolveApiBase();
        const r = await fetch(api("/api/auth/me"), {
          headers: { Authorization: `Bearer ${tok}` },
          cache: "no-store",
        });
        if (r.ok) {
          const d = await r.json();
          if (d.authenticated && d.user) {
            auth = { token: tok, user: d.user };
            saveAuth();
            renderAuthUi();
            await switchHistoryBucket();
            openDrawer("account");
            const lbl = prov === "google" ? "Google" : (prov === "facebook" ? "Facebook" : "tài khoản");
            showAuthMsg(`Đã đăng nhập thành công bằng ${lbl}!`, true);
            return true;
          }
        }
      } catch { /* ignore */ }
      openDrawer("account");
      showOAuthHint("Không hoàn tất được phiên đăng nhập. Vui lòng thử lại.");
      return true;
    }
    return false;
  }

  el.authModeRegister.addEventListener("click", () => setAuthMode("register"));
  el.authModeLogin.addEventListener("click", () => setAuthMode("login"));

  el.authForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    el.authMsg.hidden = true;
    showOAuthHint("");
    el.authSubmitBtn.disabled = true;
    try {
      await resolveApiBase();
      const endpoint = authMode === "register" ? "/api/auth/register" : "/api/auth/login";
      const payload = {
        username: el.authUsername.value.trim(),
        password: el.authPassword.value,
      };
      if (authMode === "register") payload.display_name = el.authDisplayName.value.trim();

      const res = await fetch(api(endpoint), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Không thể xác thực tài khoản");

      auth = { token: data.token, user: data.user };
      saveAuth();
      el.authPassword.value = "";
      renderAuthUi();
      showAuthMsg(authMode === "register" ? "Đã tạo tài khoản và đăng nhập thành công!" : "Đăng nhập thành công!", true);
      await switchHistoryBucket();
    } catch (err) {
      const msg = /Failed to fetch|NetworkError/i.test(String(err.message || err))
        ? "Chưa kết nối được máy chủ tài khoản. Bạn vẫn có thể tiếp tục ở chế độ Khách ngay bây giờ."
        : (err.message || "Có lỗi xảy ra");
      showAuthMsg(msg, false);
    } finally {
      el.authSubmitBtn.disabled = false;
    }
  });

  el.useGuestBtn.addEventListener("click", () => {
    auth = { token: "", user: null };
    saveAuth();
    renderAuthUi();
    switchHistoryBucket();
    closeDrawer();
  });

  el.logoutBtn.addEventListener("click", () => {
    auth = { token: "", user: null };
    saveAuth();
    renderAuthUi();
    switchHistoryBucket();
  });

  async function verifySavedAuth() {
    if (!auth.token || !backendOnline) return;
    try {
      const r = await fetch(api("/api/auth/me"), { headers: authHeaders(), cache: "no-store" });
      if (!r.ok) return;
      const d = await r.json();
      if (d.authenticated && d.user) {
        auth.user = d.user;
        saveAuth();
      } else {
        auth = { token: "", user: null };
        saveAuth();
        loadLocalHistoryBucket();
      }
      renderAuthUi();
    } catch { /* giữ nguyên trạng thái */ }
  }

  // ---------------- volume mixer ----------------
  function effectiveOrigVol() {
    return jobOrigOverride !== null ? jobOrigOverride : Number(settings.orig_vol);
  }

  function effectiveDubVol() {
    if (job && job.options && job.options.voice === "off") return 0;
    return Number(settings.dub_vol);
  }

  function renderVolumeUi() {
    const voiceOff = Boolean(job && job.options && job.options.voice === "off");
    const dVal = effectiveDubVol();
    const oVal = effectiveOrigVol();
    const dShown = dubMuted || voiceOff ? 0 : dVal;
    const oShown = origMuted ? 0 : oVal;

    el.dubVol.disabled = voiceOff;
    el.fsDubVol.disabled = voiceOff;
    el.dubMuteBtn.disabled = voiceOff;

    el.dubVol.value = String(dVal);
    el.fsDubVol.value = String(dVal);
    el.origVol.value = String(oVal);
    el.fsOrigVol.value = String(oVal);

    const dLabel = voiceOff ? "Tắt" : `${dShown}%`;
    const oLabel = `${oShown}%`;
    el.dubVolVal.textContent = dLabel;
    el.fsDubVal.textContent = dLabel;
    el.origVolVal.textContent = oLabel;
    el.fsOrigVal.textContent = oLabel;

    el.dubMuteBtn.classList.toggle("muted", dubMuted || voiceOff || dVal === 0);
    el.origMuteBtn.classList.toggle("muted", origMuted || oVal === 0);
    applyAudioGains();
  }

  function updateAudioUnlockBanner() {
    const needUnlock = Boolean(
      job && job.dual_audio && started && isPlayerPlaying() &&
      audioCtx && audioCtx.state === "suspended" &&
      job.options && job.options.voice !== "off"
    );
    el.audioUnlockBtn.hidden = !needUnlock;
  }

  const IS_IOS = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  let dubCompressor = null;

  // Đường cong cảm nhận tai người (logarit/lũy thừa) để mỗi nấc kéo âm lượng đều thay đổi rõ rệt & mượt mà
  function origPerceptualGain(pct) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    if (p <= 0) return 0;
    return Math.pow(p / 100, 1.85);
  }
  function dubPerceptualGain(pct) {
    const p = Math.max(0, Math.min(200, Number(pct) || 0));
    if (p <= 0) return 0;
    // Khuếch đại thuyết minh qua limiter mềm để 100% đã to rõ hơn tiếng gốc và kéo lên 150-200% tăng lực rõ rệt không rè
    return Math.pow(p / 100, 1.35) * 1.65;
  }

  function setGainSmooth(param, target) {
    if (!audioCtx || !param) return;
    const val = Number.isFinite(target) ? Math.max(0, target) : 0;
    if (audioCtx.state === "running") {
      const now = audioCtx.currentTime;
      try {
        param.cancelScheduledValues(now);
        param.setValueAtTime(param.value, now);
        param.linearRampToValueAtTime(val, now + 0.025);
      } catch {
        param.value = val;
      }
    } else {
      param.value = val;
    }
  }

  function ensureAudioContext(fromGesture = false) {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!audioCtx) {
      try {
        audioCtx = new Ctx();
        origGain = audioCtx.createGain();
        dubGain = audioCtx.createGain();
        masterScale = audioCtx.createGain();
        origGain.connect(audioCtx.destination);
        if (typeof audioCtx.createDynamicsCompressor === "function") {
          dubCompressor = audioCtx.createDynamicsCompressor();
          dubCompressor.threshold.value = -14;
          dubCompressor.knee.value = 12;
          dubCompressor.ratio.value = 4.5;
          dubCompressor.attack.value = 0.003;
          dubCompressor.release.value = 0.12;
          dubGain.connect(dubCompressor);
          dubCompressor.connect(masterScale);
        } else {
          dubGain.connect(masterScale);
        }
        masterScale.connect(audioCtx.destination);
      } catch {
        audioCtx = null;
        return null;
      }
    }
    // KHÔNG gắn createMediaElementSource(el.video) để tránh trình duyệt đóng băng đồng hồ <video> ở 0:00 khi AudioContext tạm treo.
    // Desktop/Android (hls.js) điều chỉnh âm lượng gốc trực tiếp qua el.video.volume; iOS Safari (Native HLS) dùng kênh bg_*.mp3 qua origGain.
    mediaTapReady = false;
    if (fromGesture && audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().then(() => { updateAudioUnlockBanner(); applyAudioGains(); syncDualAudio(true); }).catch(() => {});
    }
    applyAudioGains();
    updateAudioUnlockBanner();
    return audioCtx;
  }

  function applyAudioGains() {
    const voiceOff = Boolean(job && job.options && job.options.voice === "off");
    const origPct = origMuted ? 0 : effectiveOrigVol();
    const dubPct = (dubMuted || voiceOff) ? 0 : effectiveDubVol();
    const oGain = origPerceptualGain(origPct);
    const dGain = dubPerceptualGain(dubPct);

    if (audioCtx && origGain && dubGain && masterScale) {
      setGainSmooth(origGain.gain, oGain);
      setGainSmooth(dubGain.gain, dGain);
      setGainSmooth(masterScale.gain, 1);
    }
    if (isYtMode() && ytPlayer && ytReady) {
      try {
        const ytVol = Math.round(Math.max(0, Math.min(100, oGain * 100)));
        if (origPct <= 0 || (IS_IOS && origPct <= 20)) {
          ytPlayer.mute();
        } else {
          ytPlayer.unMute();
          ytPlayer.setVolume(Math.max(1, ytVol));
        }
      } catch { /* ignore */ }
    } else if (usingNativeHls) {
      // Trên iOS Safari Native HLS: nếu kênh nền WebAudio bg đang chạy thì luôn tắt tiếng phần cứng <video> để origGain điều khiển mượt 0–100%;
      // nếu bg chưa kịp tải, tắt ngay <video> khi kéo xuống thấp để không bị tiếng gốc dội to 100%!
      if (activeBgNode) {
        el.video.muted = true;
      } else {
        el.video.muted = origMuted || origPct <= 15;
      }
    } else {
      try {
        el.video.volume = Math.max(0, Math.min(1, oGain));
        el.video.muted = origMuted || origPct <= 0;
      } catch { /* iOS read-only */ }
    }
  }

  function onDubInput(val) {
    ensureAudioContext(true);
    settings.dub_vol = Math.max(0, Math.min(200, Number(val)));
    if (settings.dub_vol > 0) dubMuted = false;
    save();
    renderVolumeUi();
    syncDualAudio(false);
  }

  function onOrigInput(val) {
    ensureAudioContext(true);
    jobOrigOverride = null;
    settings.orig_vol = Math.max(0, Math.min(100, Number(val)));
    if (settings.orig_vol > 0) origMuted = false;
    save();
    renderVolumeUi();
    syncDualAudio(false);
  }

  for (const evName of ["input", "change"]) {
    el.dubVol.addEventListener(evName, () => onDubInput(el.dubVol.value));
    el.fsDubVol.addEventListener(evName, () => onDubInput(el.fsDubVol.value));
    el.origVol.addEventListener(evName, () => onOrigInput(el.origVol.value));
    el.fsOrigVol.addEventListener(evName, () => onOrigInput(el.fsOrigVol.value));
  }

  el.dubMuteBtn.addEventListener("click", () => {
    ensureAudioContext(true);
    if (!dubMuted && Number(settings.dub_vol) === 0) settings.dub_vol = 120;
    else dubMuted = !dubMuted;
    save();
    renderVolumeUi();
  });

  el.origMuteBtn.addEventListener("click", () => {
    ensureAudioContext(true);
    if (!origMuted && effectiveOrigVol() === 0) {
      jobOrigOverride = null;
      if (Number(settings.orig_vol) === 0) settings.orig_vol = 35;
    } else {
      origMuted = !origMuted;
    }
    save();
    renderVolumeUi();
  });

  el.audioUnlockBtn.addEventListener("click", () => {
    ensureAudioContext(true);
    updateAudioUnlockBanner();
    syncDualAudio(true);
  });

  // Không gắn listener volumechange ngược vào applyAudioGains để tránh vòng lặp ghi đè GainNode khi kéo thanh âm lượng

  const unlockOnGesture = () => {
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().then(() => { updateAudioUnlockBanner(); syncDualAudio(true); }).catch(() => {});
    }
  };
  window.addEventListener("pointerdown", unlockOnGesture, { passive: true });
  window.addEventListener("keydown", unlockOnGesture, { passive: true });

  function closeFsMixer() {
    el.fsMixerPop.hidden = true;
    el.fsMixerBtn.setAttribute("aria-expanded", "false");
    el.player.classList.remove("mixer-open");
  }
  el.fsMixerBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    ensureAudioContext(true);
    const open = el.fsMixerPop.hidden;
    el.fsMixerPop.hidden = !open;
    el.fsMixerBtn.setAttribute("aria-expanded", String(open));
    el.player.classList.toggle("mixer-open", open);
  });
  el.fsMixerPop.addEventListener("click", (e) => e.stopPropagation());
  document.addEventListener("click", () => { if (!el.fsMixerPop.hidden) closeFsMixer(); });

  // ---------------- nghe thử giọng thuyết minh ----------------
  let previewBlobUrl = null;
  function stopVoicePreview() {
    if (previewAudio) {
      try { previewAudio.pause(); previewAudio.currentTime = 0; } catch { /* ignore */ }
      previewAudio = null;
    }
    if (previewBlobUrl) {
      try { URL.revokeObjectURL(previewBlobUrl); } catch { /* ignore */ }
      previewBlobUrl = null;
    }
    if (previewBtnActive) {
      previewBtnActive.classList.remove("playing");
      previewBtnActive.querySelector("span").textContent = "Nghe thử";
      previewBtnActive = null;
    }
  }

  async function playVoicePreview(presetId, btn) {
    if (previewBtnActive === btn) { stopVoicePreview(); return; }
    stopVoicePreview();
    await resolveApiBase();
    btn.classList.add("playing");
    btn.querySelector("span").textContent = "Đang tải…";
    previewBtnActive = btn;
    const spd = Number(settings.dub_speed || 1.0).toFixed(2);
    const url = api(`/api/voice-preview?preset=${encodeURIComponent(presetId)}&style=${encodeURIComponent(settings.dub_style)}&speed=${encodeURIComponent(spd)}`);
    let blob = null;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const r = await fetch(url, { cache: "force-cache" });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        blob = await r.blob();
        if (blob.size > 500) break;
      } catch {
        await new Promise((res) => setTimeout(res, 450));
      }
    }
    if (previewBtnActive !== btn) return;
    if (!blob || blob.size <= 500) {
      stopVoicePreview();
      showNotice("<span>Chưa tải được mẫu giọng nghe thử. Bạn vẫn có thể chọn giọng, hệ thống sẽ áp dụng ngay khi dịch phim.</span>");
      return;
    }
    previewBlobUrl = URL.createObjectURL(blob);
    const a = new Audio(previewBlobUrl);
    previewAudio = a;
    btn.querySelector("span").textContent = "Đang phát…";
    a.addEventListener("ended", stopVoicePreview);
    a.addEventListener("error", stopVoicePreview);
    a.play().catch(stopVoicePreview);
  }

  el.previewFemaleBtn.addEventListener("click", () => playVoicePreview(el.femaleVoice.value, el.previewFemaleBtn));
  el.previewMaleBtn.addEventListener("click", () => playVoicePreview(el.maleVoice.value, el.previewMaleBtn));
  el.previewAiBtn.addEventListener("click", () => playVoicePreview(el.aiVoice.value, el.previewAiBtn));

  function updateDownloadLink() {
    if (!job) return;
    const bi = settings.sub_mode === "both" ? "?bilingual=true" : "";
    el.download.href = api(`/api/jobs/${job.id}/subtitles.srt${bi}`);
  }

  function selectedOptionText(sel) {
    const raw = sel?.options?.[sel.selectedIndex]?.textContent?.trim() || "";
    if (!raw) return "";
    const parts = raw.split("·").map((s) => s.trim()).filter(Boolean);
    if (parts.length >= 2 && /^(CapCut|AI)$/i.test(parts[0])) {
      return `${parts[0]} · ${parts[1].replace(/\s*\([^)]*\)\s*$/, "").trim()}`;
    }
    return parts[0] || raw;
  }

  function populateVoiceSelect(sel, list, useShort, currentVal, fallbackVal) {
    if (!sel || !Array.isArray(list) || !list.length) return currentVal;
    const prev = currentVal || sel.value;
    sel.innerHTML = "";
    for (const item of list) {
      if (!item || !item.id) continue;
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = (useShort && item.short_label) ? item.short_label : (item.label || item.id);
      sel.append(opt);
    }
    const valid = list.some((i) => i.id === prev) ? prev : (list.some((i) => i.id === fallbackVal) ? fallbackVal : list[0].id);
    sel.value = valid;
    return valid;
  }

  function syncVoiceCatalog(catalog) {
    if (!catalog || typeof catalog !== "object") return;
    if (Array.isArray(catalog.female) && catalog.female.length) {
      settings.female_voice = populateVoiceSelect(el.femaleVoice, catalog.female, false, settings.female_voice, "hoaimy");
      populateVoiceSelect(el.watchFemaleVoice, catalog.female, true, (job?.options?.female_voice) || settings.female_voice, "hoaimy");
    }
    if (Array.isArray(catalog.male) && catalog.male.length) {
      settings.male_voice = populateVoiceSelect(el.maleVoice, catalog.male, false, settings.male_voice, "namminh");
      populateVoiceSelect(el.watchMaleVoice, catalog.male, true, (job?.options?.male_voice) || settings.male_voice, "namminh");
    }
    if (Array.isArray(catalog.ai) && catalog.ai.length) {
      settings.ai_voice = populateVoiceSelect(el.aiVoice, catalog.ai, false, settings.ai_voice, "ai_review");
      populateVoiceSelect(el.watchAiVoice, catalog.ai, true, (job?.options?.ai_voice) || settings.ai_voice, "ai_review");
    }
    renderSettings();
    if (!el.watch.hidden) syncWatchVoiceUi();
  }

  function renderSettings() {
    document.querySelectorAll(".seg[data-name]").forEach((seg) => {
      const v = String(settings[seg.dataset.name]);
      seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.value === v)));
    });
    el.lang.value = settings.target_lang;
    el.femaleVoice.value = settings.female_voice;
    el.maleVoice.value = settings.male_voice;
    el.aiVoice.value = settings.ai_voice;
    el.size.value = settings.sub_size;
    el.player.style.setProperty("--sub-scale", settings.sub_size / 100);

    const isVi = settings.target_lang === "vi";
    const voiceOff = settings.voice === "off";
    const isAi = settings.voice === "ai";
    const femaleActive = !voiceOff && !isAi && isVi && (settings.voice === "auto" || settings.voice === "female");
    const maleActive = !voiceOff && !isAi && isVi && (settings.voice === "auto" || settings.voice === "male");
    const aiActive = !voiceOff && isAi;

    el.femaleVoice.disabled = !femaleActive;
    el.previewFemaleBtn.disabled = !femaleActive;
    el.fieldFemale.classList.toggle("is-dimmed", !femaleActive);

    el.maleVoice.disabled = !maleActive;
    el.previewMaleBtn.disabled = !maleActive;
    el.fieldMale.classList.toggle("is-dimmed", !maleActive);

    el.aiVoice.disabled = !aiActive;
    el.previewAiBtn.disabled = !aiActive;
    el.fieldAi.classList.toggle("is-dimmed", !aiActive);

    el.fieldStyle.classList.toggle("is-dimmed", voiceOff);
    document.querySelectorAll('[data-name="dub_style"] button').forEach((b) => { b.disabled = voiceOff; });
    document.querySelectorAll('[data-name="audio_mode"] button').forEach((b) => {
      b.disabled = voiceOff || b.dataset.locked === "1";
    });

    const spd = Math.round(Math.max(0.75, Math.min(1.50, Number(settings.dub_speed || 1.0))) * 100) / 100;
    settings.dub_speed = spd;
    if (el.dubSpeed) {
      el.dubSpeed.value = spd.toFixed(2);
      el.dubSpeed.disabled = voiceOff;
    }
    if (el.dubSpeedVal) el.dubSpeedVal.textContent = formatDubSpeed(spd);
    if (el.fieldDubSpeed) el.fieldDubSpeed.classList.toggle("is-dimmed", voiceOff);
    document.querySelectorAll("[data-speed-val]").forEach((b) => {
      b.disabled = voiceOff;
      b.setAttribute("aria-pressed", String(Math.abs(Number(b.dataset.speedVal) - spd) < 0.01));
    });

    if (voiceOff) {
      el.hint.textContent = "Giữ nguyên 100% âm thanh gốc, chỉ hiển thị phụ đề song ngữ trực tiếp.";
    } else {
      const fName = selectedOptionText(el.femaleVoice);
      const mName = selectedOptionText(el.maleVoice);
      const aiName = selectedOptionText(el.aiVoice);
      const styleNames = { natural: "theo nhịp & cảm xúc lời gốc", cinema: "phong cách phim rạp trầm ấm", lively: "nhịp sôi động / anime" };
      const pairTxt = isAi
        ? `Thuyết minh ${aiName.startsWith("CapCut") ? aiName : `Tiếng AI (${aiName})`}`
        : !isVi
          ? `Thuyết minh ${LANGS[settings.target_lang] || settings.target_lang}`
          : settings.voice === "auto"
            ? `Kết hợp Nữ (${fName}) + Nam (${mName}) theo từng nhân vật`
            : settings.voice === "female"
              ? `Toàn bộ giọng Nữ (${fName})`
              : `Toàn bộ giọng Nam (${mName})`;
      const modeTxt = settings.audio_mode === "separate"
        ? "tách nhạc nền AI Demucs"
        : settings.audio_mode === "duck" ? "giảm nhỏ tiếng gốc" : "tắt mặc định tiếng gốc";
      const spdTxt = Math.abs(spd - 1.0) >= 0.02 ? ` · tốc độ ${spd.toFixed(2)}x` : "";
      el.hint.textContent = `${pairTxt}${spdTxt} · ${styleNames[settings.dub_style] || styleNames.natural} · ${modeTxt}.`;
    }
    updateDownloadLink();
    renderVolumeUi();
  }

  function formatDubSpeed(v) {
    const s = Math.round(Math.max(0.75, Math.min(1.50, Number(v || 1.0))) * 100) / 100;
    const tag = s <= 0.80 ? "Rất chậm" : s < 0.96 ? "Chậm" : s <= 1.04 ? "Chuẩn" : s <= 1.20 ? "Nhanh" : s <= 1.35 ? "Rất nhanh" : "Siêu nhanh";
    return `${s.toFixed(2)}x · ${tag}`;
  }

  function applyHomeDubSpeed(rawVal) {
    const spd = Math.round(Math.max(0.75, Math.min(1.50, Number(rawVal || 1.0))) * 100) / 100;
    settings.dub_speed = spd;
    save();
    renderSettings();
  }

  document.querySelectorAll(".seg[data-name]").forEach((seg) => {
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b || b.disabled) return;
      settings[seg.dataset.name] = b.dataset.value;
      save(); renderSettings();
      if (seg.dataset.name === "sub_mode") {
        lastCueKey = null;
        rebuildNativeTrack();
      }
    });
    seg.addEventListener("keydown", (e) => {
      if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      const btns = [...seg.querySelectorAll("button:not(:disabled)")];
      const i = btns.findIndex((b) => b.getAttribute("aria-checked") === "true");
      const n = btns[(i + (e.key === "ArrowRight" ? 1 : -1) + btns.length) % btns.length];
      n.click(); n.focus(); e.preventDefault();
    });
  });
  el.lang.addEventListener("change", () => { settings.target_lang = el.lang.value; save(); renderSettings(); });
  el.femaleVoice.addEventListener("change", () => { settings.female_voice = el.femaleVoice.value; save(); renderSettings(); });
  el.maleVoice.addEventListener("change", () => { settings.male_voice = el.maleVoice.value; save(); renderSettings(); });
  el.aiVoice.addEventListener("change", () => { settings.ai_voice = el.aiVoice.value; save(); renderSettings(); });
  el.dubSpeed?.addEventListener("input", () => applyHomeDubSpeed(el.dubSpeed.value));
  el.dubSpeed?.addEventListener("change", () => applyHomeDubSpeed(el.dubSpeed.value));
  document.querySelectorAll("[data-speed-val]").forEach((btn) => {
    btn.addEventListener("click", () => applyHomeDubSpeed(btn.dataset.speedVal));
  });
  el.size.addEventListener("input", () => { settings.sub_size = el.size.value; save(); renderSettings(); });

  // ---------------- Đổi giọng thuyết minh, tốc độ & Tiếng AI trực tiếp trong lúc đang xem ----------------
  let liveVoiceBusy = false;

  function voiceSummaryText(opts) {
    if (!opts) return "Sẵn sàng";
    if (opts.voice === "off") return "Chỉ phụ đề (đã tắt tiếng thuyết minh)";
    const spd = Math.round(Math.max(0.75, Math.min(1.50, Number(opts.dub_speed ?? settings.dub_speed ?? 1.0))) * 100) / 100;
    const spdSuffix = Math.abs(spd - 1.0) >= 0.02 ? ` · ${spd.toFixed(2)}x` : "";
    if (opts.voice === "ai") {
      const lbl = selectedOptionText(el.watchAiVoice);
      return `${lbl.startsWith("CapCut") ? lbl : `Tiếng AI · ${lbl}`}${spdSuffix}`;
    }
    if (opts.voice === "female") return `Giọng Nữ · ${selectedOptionText(el.watchFemaleVoice)}${spdSuffix}`;
    if (opts.voice === "male") return `Giọng Nam · ${selectedOptionText(el.watchMaleVoice)}${spdSuffix}`;
    return `Nam & Nữ · ${selectedOptionText(el.watchFemaleVoice)} + ${selectedOptionText(el.watchMaleVoice)}${spdSuffix}`;
  }

  function syncWatchVoiceUi(statusText = null, stateClass = "") {
    const opts = (job && job.options) ? job.options : settings;
    const v = opts.voice || "auto";
    const spd = Math.round(Math.max(0.75, Math.min(1.50, Number(opts.dub_speed ?? settings.dub_speed ?? 1.0))) * 100) / 100;
    document.querySelectorAll('[data-watch-seg="voice"] button').forEach((b) => {
      b.setAttribute("aria-checked", String(b.dataset.value === v));
    });
    el.watchFemaleVoice.value = opts.female_voice || settings.female_voice;
    el.watchMaleVoice.value = opts.male_voice || settings.male_voice;
    el.watchAiVoice.value = opts.ai_voice || settings.ai_voice || "ai_review";
    el.watchDubStyle.value = opts.dub_style || settings.dub_style || "natural";
    if (el.watchDubSpeed) el.watchDubSpeed.value = spd.toFixed(2);
    if (el.watchDubSpeedVal) el.watchDubSpeedVal.textContent = formatDubSpeed(spd);
    if (el.fsDubSpeed) el.fsDubSpeed.value = spd.toFixed(2);
    if (el.fsDubSpeedVal) el.fsDubSpeedVal.textContent = `${spd.toFixed(2)}x`;

    const isVi = (opts.target_lang || settings.target_lang) === "vi";
    const voiceOff = v === "off";
    const isAi = v === "ai";
    const fOn = !voiceOff && !isAi && isVi && (v === "auto" || v === "female");
    const mOn = !voiceOff && !isAi && isVi && (v === "auto" || v === "male");
    const aiOn = !voiceOff && isAi;

    el.watchFemaleVoice.disabled = !fOn;
    el.wslotFemale.classList.toggle("is-dimmed", !fOn);
    el.watchMaleVoice.disabled = !mOn;
    el.wslotMale.classList.toggle("is-dimmed", !mOn);
    el.watchAiVoice.disabled = !aiOn;
    el.wslotAi.classList.toggle("is-dimmed", !aiOn);
    el.watchDubStyle.disabled = voiceOff;
    el.wslotStyle.classList.toggle("is-dimmed", voiceOff);
    if (el.watchDubSpeed) el.watchDubSpeed.disabled = voiceOff;
    if (el.fsDubSpeed) el.fsDubSpeed.disabled = voiceOff;
    if (el.wslotSpeed) el.wslotSpeed.classList.toggle("is-dimmed", voiceOff);
    document.querySelectorAll("[data-watch-speed]").forEach((b) => {
      b.disabled = voiceOff;
      b.setAttribute("aria-pressed", String(Math.abs(Number(b.dataset.watchSpeed) - spd) < 0.01));
    });

    el.liveVoiceStatus.classList.remove("working", "ok");
    if (statusText) {
      el.liveVoiceStatus.textContent = statusText;
      if (stateClass) el.liveVoiceStatus.classList.add(stateClass);
    } else if (job && job.redubbing) {
      el.liveVoiceStatus.textContent = "Đang tổng hợp giọng mới…";
      el.liveVoiceStatus.classList.add("working");
    } else {
      el.liveVoiceStatus.textContent = voiceSummaryText(opts);
      el.liveVoiceStatus.classList.add("ok");
    }
  }

  let voiceReqSeq = 0;
  let voiceDebounceTimer = null;

  function applyLiveVoiceChange(partial) {
    ensureAudioContext(true);
    if (partial.dub_speed !== undefined) {
      partial.dub_speed = Math.round(Math.max(0.75, Math.min(1.50, Number(partial.dub_speed || 1.0))) * 100) / 100;
    }
    Object.assign(settings, partial);
    save();
    renderSettings();

    if (!job || !job.id) {
      syncWatchVoiceUi();
      return;
    }

    job.options = { ...(job.options || {}), ...partial };
    if (job.options.voice === "off") {
      stopVoiceNode();
      if (jobOrigOverride === 0) jobOrigOverride = 100;
    } else {
      if (jobOrigOverride === 100 && settings.audio_mode !== "separate") {
        jobOrigOverride = null;
      }
      syncDualAudio(true);
    }
    renderVolumeUi();
    syncWatchVoiceUi(job.options.voice === "off" ? "Đã tắt giọng thuyết minh · chỉ hiện phụ đề" : "Đang cập nhật giọng & tốc độ…", job.options.voice === "off" ? "ok" : "working");

    const seq = ++voiceReqSeq;
    const reqJobId = job.id;
    clearTimeout(voiceDebounceTimer);
    voiceDebounceTimer = setTimeout(async () => {
      if (!job || job.id !== reqJobId || seq !== voiceReqSeq) return;
      liveVoiceBusy = true;
      try {
        const payload = {
          voice: job.options.voice,
          female_voice: job.options.female_voice,
          male_voice: job.options.male_voice,
          ai_voice: job.options.ai_voice || settings.ai_voice,
          dub_style: job.options.dub_style || settings.dub_style,
          dub_speed: Number(job.options.dub_speed ?? settings.dub_speed ?? 1.0),
          current_time: started ? getPlayerTime() : 0,
        };
        const postVoice = async () => {
          const ctl = typeof AbortController !== "undefined" ? new AbortController() : null;
          const tid = ctl ? setTimeout(() => ctl.abort(), 9000) : null;
          try {
            return await fetch(api(`/api/jobs/${reqJobId}/voice`), {
              method: "POST",
              headers: authHeaders({ "Content-Type": "application/json" }),
              body: JSON.stringify(payload),
              signal: ctl ? ctl.signal : undefined,
            });
          } finally {
            if (tid) clearTimeout(tid);
          }
        };
        let res;
        try {
          res = await postVoice();
          if (res.status >= 500) throw new Error(`HTTP ${res.status}`);
        } catch (firstErr) {
          if (location.hostname.endsWith(".hf.space")) {
            await resolveApiBase();
            res = await postVoice();
          } else {
            throw firstErr;
          }
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const d = await res.json();
        if (!job || job.id !== reqJobId || seq !== voiceReqSeq) return;
        update(d);
        if (job.options.voice === "off") {
          syncWatchVoiceUi("Đã tắt giọng thuyết minh · chỉ hiện phụ đề", "ok");
        } else if (d.redubbing) {
          syncWatchVoiceUi("Đang lồng giọng mới (giữ tiếng cũ không bị ngắt)…", "working");
          clearTimeout(pollTimer);
          pollTimer = setTimeout(poll, 550);
        } else {
          syncWatchVoiceUi(`Đã đổi tức thì: ${voiceSummaryText(job.options)}`, "ok");
          prefetchAudioStems();
          syncDualAudio(true);
        }
        persistActiveJob(false);
      } catch {
        if (seq === voiceReqSeq) {
          syncWatchVoiceUi("Đã lưu lựa chọn (sẽ áp dụng ở đoạn kế tiếp)", "");
        }
      } finally {
        if (seq === voiceReqSeq) liveVoiceBusy = false;
      }
    }, 220);
  }

  document.querySelector('[data-watch-seg="voice"]')?.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || b.disabled) return;
    applyLiveVoiceChange({ voice: b.dataset.value });
  });
  el.watchFemaleVoice.addEventListener("change", () => applyLiveVoiceChange({ female_voice: el.watchFemaleVoice.value }));
  el.watchMaleVoice.addEventListener("change", () => applyLiveVoiceChange({ male_voice: el.watchMaleVoice.value }));
  el.watchAiVoice.addEventListener("change", () => applyLiveVoiceChange({ ai_voice: el.watchAiVoice.value }));
  el.watchDubStyle.addEventListener("change", () => applyLiveVoiceChange({ dub_style: el.watchDubStyle.value }));
  const onWatchSpeedInput = (val) => {
    const spd = Math.round(Math.max(0.75, Math.min(1.50, Number(val || 1.0))) * 100) / 100;
    if (el.watchDubSpeed) el.watchDubSpeed.value = spd.toFixed(2);
    if (el.watchDubSpeedVal) el.watchDubSpeedVal.textContent = formatDubSpeed(spd);
    if (el.fsDubSpeed) el.fsDubSpeed.value = spd.toFixed(2);
    if (el.fsDubSpeedVal) el.fsDubSpeedVal.textContent = `${spd.toFixed(2)}x`;
  };
  el.watchDubSpeed?.addEventListener("input", () => onWatchSpeedInput(el.watchDubSpeed.value));
  el.watchDubSpeed?.addEventListener("change", () => applyLiveVoiceChange({ dub_speed: el.watchDubSpeed.value }));
  el.fsDubSpeed?.addEventListener("input", () => onWatchSpeedInput(el.fsDubSpeed.value));
  el.fsDubSpeed?.addEventListener("change", () => applyLiveVoiceChange({ dub_speed: el.fsDubSpeed.value }));
  document.querySelectorAll("[data-watch-speed]").forEach((btn) => {
    btn.addEventListener("click", () => applyLiveVoiceChange({ dub_speed: btn.dataset.watchSpeed }));
  });

  document.querySelectorAll(".sample-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      ensureAudioContext(true);
      el.input.value = chip.dataset.url;
      createJob(chip.dataset.url);
    });
  });

  // ---------------- health & Khu vực Quản trị Chủ sở hữu (chỉ Nguyễn Đình Quân mới mở khoá được) ----------------
  function chipEl(state, label, title) {
    const s = document.createElement("span");
    s.className = state; s.title = title;
    s.innerHTML = "<i></i>"; s.append(label);
    return s;
  }

  function scheduleHealthRetry() {
    clearTimeout(healthRetryTimer);
    if (!backendOnline) {
      healthRetryTimer = setTimeout(async () => {
        await resolveApiBase();
        loadHealth();
      }, 5000);
    }
  }

  async function fetchHealthAt(base) {
    const ctl = typeof AbortController !== "undefined" ? new AbortController() : null;
    const tid = ctl ? setTimeout(() => ctl.abort(), 9000) : null;
    try {
      const r = await fetch(`${base}/api/health`, { cache: "no-store", signal: ctl ? ctl.signal : undefined });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return await r.json();
    } finally {
      if (tid) clearTimeout(tid);
    }
  }

  async function loadHealth() {
    try {
      let h;
      try {
        h = await fetchHealthAt(apiBase);
      } catch (firstErr) {
        if (location.hostname.endsWith(".hf.space")) {
          const fresh = await fetchBackendJson();
          if (fresh && fresh !== apiBase) {
            apiBase = fresh;
            h = await fetchHealthAt(apiBase);
          } else {
            throw firstErr;
          }
        } else {
          throw firstErr;
        }
      }
      backendOnline = true;
      clearTimeout(healthRetryTimer);

      authProviders = h.auth_providers || h.settings?.auth_providers || { google: false, facebook: false };
      const hasGemini = Boolean(h.gemini || (h.settings && h.settings.has_gemini_key));

      el.sys.innerHTML = "";
      if (hasGemini) {
        el.sys.append(chipEl("on", "Gemini AI", "Hệ thống AI trực tuyến · Đã bảo mật trên máy chủ"));
      } else if (h.whisper) {
        el.sys.append(chipEl("standby", "Whisper AI", "Chế độ nhận dạng giọng nói tự động"));
      } else {
        el.sys.append(chipEl("off", "Đang bảo trì", "Hệ thống AI tạm thời bảo trì"));
      }
      el.sys.append(chipEl(h.demucs ? "on" : "off", "Tách giọng AI", h.demucs ? "Demucs sẵn sàng" : "Giảm nhỏ tiếng gốc"));

      if (!hasGemini && !h.whisper) {
        showNotice("<span>Máy chủ AI đang bảo trì ngắn hạn. Vui lòng thử lại sau ít phút.</span>");
      } else {
        el.notice.hidden = true;
      }

      if (!h.demucs) {
        const b = $("#audio-separate"); b.disabled = true; b.dataset.locked = "1"; b.title = "Máy chủ dùng chế độ giảm nhỏ tiếng gốc siêu nhanh";
        if (settings.audio_mode === "separate") settings.audio_mode = "duck";
        renderSettings();
      }
      if (h.voices) syncVoiceCatalog(h.voices);
      await verifySavedAuth();
      refreshHistoryFromServer();
    } catch {
      backendOnline = false;
      el.sys.innerHTML = "";
      el.sys.append(chipEl("standby", "Đang đánh thức máy chủ AI…", "Tự động kết nối lại sau mỗi 5 giây"));
      showNotice(
        '<span>Máy chủ <b>dquan169-dichphim</b> đang khởi động lại (thường mất 10–30 giây nếu vừa nghỉ), hệ thống tự kết nối lại sau 5 giây.</span>' +
        '<button type="button" class="link-btn" id="notice-retry-btn">Kết nối lại ngay</button>'
      );
      $("#notice-retry-btn")?.addEventListener("click", async () => {
        await resolveApiBase();
        loadHealth();
      });
      scheduleHealthRetry();
    }
  }

  function showNotice(html) { el.notice.innerHTML = html; el.notice.hidden = false; }

  function showAdminMsg(node, text, ok = false) {
    if (!node) return;
    if (!text) { node.hidden = true; return; }
    node.textContent = text;
    node.classList.toggle("ok", ok);
    node.hidden = false;
  }

  function setAdminModalUnlocked(unlocked) {
    if (el.adminGateForm) el.adminGateForm.hidden = Boolean(unlocked);
    if (el.cfgForm) el.cfgForm.hidden = !unlocked;
    showAdminMsg(el.adminLoginMsg, "");
    showAdminMsg(el.adminSaveMsg, "");
  }

  function populateAdminSettings(pub) {
    if (!pub) return;
    el.cfgModel.value = pub.model || "gemini-3.5-flash-lite";
    if (pub.has_gemini_key) {
      el.cfgKeyBadge.textContent = `Đã bảo mật trên máy chủ (${pub.masked_key || "••••"})`;
      el.cfgKeyBadge.classList.add("active");
    } else {
      el.cfgKeyBadge.textContent = "Chưa gắn key";
      el.cfgKeyBadge.classList.remove("active");
    }
    if (pub.has_cookies) {
      el.cfgCookiesBadge.textContent = `Đã nạp (${pub.cookies_lines} dòng)`;
      el.cfgCookiesBadge.classList.add("active");
    } else {
      el.cfgCookiesBadge.textContent = "Chưa có";
      el.cfgCookiesBadge.classList.remove("active");
    }
    if (el.cfgAdminPwBadge) {
      el.cfgAdminPwBadge.textContent = pub.has_custom_admin_password ? "Đã đặt mật khẩu riêng" : "Đang dùng khoá mặc định";
      el.cfgAdminPwBadge.classList.toggle("active", Boolean(pub.has_custom_admin_password));
    }
    const oa = pub.oauth || {};
    if (el.cfgGoogleId) el.cfgGoogleId.value = oa.google_client_id || "";
    if (el.cfgGoogleSecret) el.cfgGoogleSecret.value = "";
    if (el.cfgGoogleBadge) {
      el.cfgGoogleBadge.textContent = oa.google_enabled ? "Đã bật Google" : "Chưa kích hoạt";
      el.cfgGoogleBadge.classList.toggle("active", Boolean(oa.google_enabled));
    }
    if (el.cfgGoogleRedirect && oa.google_redirect_uri) el.cfgGoogleRedirect.textContent = oa.google_redirect_uri;

    if (el.cfgFbId) el.cfgFbId.value = oa.facebook_app_id || "";
    if (el.cfgFbSecret) el.cfgFbSecret.value = "";
    if (el.cfgFbBadge) {
      el.cfgFbBadge.textContent = oa.facebook_enabled ? "Đã bật Facebook" : "Chưa kích hoạt";
      el.cfgFbBadge.classList.toggle("active", Boolean(oa.facebook_enabled));
    }
    if (el.cfgFbRedirect && oa.facebook_redirect_uri) el.cfgFbRedirect.textContent = oa.facebook_redirect_uri;
  }

  async function openConfigModal() {
    el.cfgKey.value = "";
    el.cfgCookiesText.value = "";
    if (el.cfgNewAdminPw) el.cfgNewAdminPw.value = "";
    if (el.adminPwInput) el.adminPwInput.value = "";
    setAdminModalUnlocked(false);

    if (adminToken) {
      try {
        await resolveApiBase();
        const r = await fetch(api("/api/admin/settings"), {
          headers: adminHeaders(),
          cache: "no-store",
        });
        if (r.ok) {
          populateAdminSettings(await r.json());
          setAdminModalUnlocked(true);
        } else {
          saveAdminToken("");
        }
      } catch { /* giữ trạng thái khoá */ }
    }
    el.modal.showModal();
  }

  el.errCookiesBtn?.setAttribute("hidden", "");
  el.closeCfg.addEventListener("click", () => el.modal.close());
  el.cancelCfg.addEventListener("click", () => el.modal.close());
  el.cancelAdminGateBtn?.addEventListener("click", () => el.modal.close());
  el.modal.addEventListener("click", (e) => { if (e.target === el.modal) el.modal.close(); });

  el.adminGateForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const pw = (el.adminPwInput?.value || "").trim();
    if (!pw) return;
    showAdminMsg(el.adminLoginMsg, "");
    el.adminUnlockBtn.disabled = true;
    try {
      await resolveApiBase();
      const res = await fetch(api("/api/admin/login"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: pw }),
      });
      if (res.status === 404) {
        throw new Error("Máy chủ Render chưa cập nhật bản mới (v2027p). Hãy bấm đồng bộ Render trước.");
      }
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.detail || "Sai mật khẩu quản trị chủ web.");
      saveAdminToken(d.admin_token);
      el.adminPwInput.value = "";
      populateAdminSettings(d.settings);
      setAdminModalUnlocked(true);
    } catch (err) {
      showAdminMsg(err.message || "Không mở khoá được quyền Quản trị.", false);
    } finally {
      el.adminUnlockBtn.disabled = false;
    }
  });

  el.adminLogoutBtn?.addEventListener("click", () => {
    saveAdminToken("");
    setAdminModalUnlocked(false);
  });

  el.cfgCookiesFile.addEventListener("change", async () => {
    const f = el.cfgCookiesFile.files?.[0];
    if (!f) return;
    el.cfgCookiesText.value = await f.text();
  });

  async function postAdminSettings(payload) {
    await resolveApiBase();
    const res = await fetch(api("/api/admin/settings"), {
      method: "POST",
      headers: adminHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    });
    if (res.status === 403) {
      saveAdminToken("");
      setAdminModalUnlocked(false);
      throw new Error("Phiên quản trị đã hết hạn. Vui lòng mở khoá lại.");
    }
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.detail || "Không lưu được cấu hình Quản trị.");
    populateAdminSettings(d);
    await loadHealth();
    return d;
  }

  el.clearKeyBtn.addEventListener("click", async () => {
    try {
      await postAdminSettings({ gemini_api_key: "" });
      showAdminMsg(el.adminSaveMsg, "Đã xoá key tuỳ chỉnh (quay về biến môi trường máy chủ).", true);
    } catch (err) {
      showAdminMsg(el.adminSaveMsg, err.message, false);
    }
  });

  el.clearCookiesBtn.addEventListener("click", async () => {
    el.cfgCookiesText.value = "";
    try {
      await postAdminSettings({ cookies_text: "" });
      showAdminMsg(el.adminSaveMsg, "Đã xoá cookies.", true);
    } catch (err) {
      showAdminMsg(el.adminSaveMsg, err.message, false);
    }
  });

  el.cfgForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    showAdminMsg(el.adminSaveMsg, "");
    el.saveCfg.disabled = true;
    try {
      const payload = { gemini_model: el.cfgModel.value };
      const newKey = el.cfgKey.value.trim();
      const newCookies = el.cfgCookiesText.value.trim();
      const gId = el.cfgGoogleId ? el.cfgGoogleId.value.trim() : "";
      const gSec = el.cfgGoogleSecret ? el.cfgGoogleSecret.value.trim() : "";
      const fId = el.cfgFbId ? el.cfgFbId.value.trim() : "";
      const fSec = el.cfgFbSecret ? el.cfgFbSecret.value.trim() : "";
      const newPw = el.cfgNewAdminPw ? el.cfgNewAdminPw.value.trim() : "";

      if (newKey) payload.gemini_api_key = newKey;
      if (newCookies) payload.cookies_text = newCookies;
      if (el.cfgGoogleId) payload.google_client_id = gId;
      if (gSec) payload.google_client_secret = gSec;
      if (el.cfgFbId) payload.facebook_app_id = fId;
      if (fSec) payload.facebook_app_secret = fSec;
      if (newPw) payload.new_admin_password = newPw;

      await postAdminSettings(payload);
      el.cfgKey.value = "";
      el.cfgCookiesText.value = "";
      if (el.cfgGoogleSecret) el.cfgGoogleSecret.value = "";
      if (el.cfgFbSecret) el.cfgFbSecret.value = "";
      if (el.cfgNewAdminPw) el.cfgNewAdminPw.value = "";
      showAdminMsg(el.adminSaveMsg, "Đã lưu cấu hình Quản trị an toàn lên máy chủ!", true);
    } catch (err) {
      showAdminMsg(el.adminSaveMsg, err.message || "Không thể lưu cấu hình.", false);
    } finally {
      el.saveCfg.disabled = false;
    }
  });

  // ---------------- job lifecycle ----------------
  el.form.addEventListener("submit", async (e) => {
    e.preventDefault();
    ensureAudioContext(true);
    el.input.blur();
    await createJob(el.input.value.trim());
  });

  async function createJob(rawUrl, opts = {}) {
    const m = String(rawUrl || "").match(/https?:\/\/[^\s<>"'】\]）)]+/i);
    const url = m ? m[0].replace(/[.,;!?]+$/, "") : String(rawUrl || "").trim();
    if (!/^https?:\/\//i.test(url)) { shake(); el.input.focus(); return; }
    stopVoicePreview();
    el.input.value = url;
    el.submit.disabled = true; el.submit.querySelector(".btn-label").textContent = "Đang gửi…";
    try {
      await resolveApiBase();
      const body = {
        url,
        target_lang: settings.target_lang,
        voice: settings.voice,
        female_voice: settings.female_voice,
        male_voice: settings.male_voice,
        ai_voice: settings.ai_voice,
        dub_style: settings.dub_style,
        dub_speed: Number(settings.dub_speed || 1.0),
        audio_mode: settings.audio_mode,
        chunk_seconds: Number(settings.chunk_seconds),
        engine: "auto",
      };

      const postJob = () => fetch(api("/api/jobs"), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(body),
      });

      let res = null;
      let lastErr = null;
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          res = await postJob();
          if (res.status >= 500) throw new Error(`HTTP ${res.status}`);
          lastErr = null;
          break;
        } catch (err) {
          lastErr = err;
          if (attempt >= 2) throw err;
          if (location.hostname.endsWith(".hf.space")) {
            await resolveApiBase();
          }
          await new Promise((r) => setTimeout(r, attempt === 0 ? 1500 : 2800));
        }
      }
      if (lastErr || !res) throw lastErr || new Error("Failed to fetch");
      let data;
      try {
        data = await res.json();
      } catch {
        throw new Error(`HTTP ${res.status || 502}`);
      }
      if (!res.ok) throw new Error(data.detail || "Không tạo được phiên dịch");
      backendOnline = true;
      el.notice.hidden = true;
      openJob(data, { resumeTime: Number(opts.resumeTime || 0) });
    } catch (err) {
      const msg = err && /Failed to fetch|NetworkError|Load failed|HTTP 5\d\d/i.test(String(err.message || err))
        ? "Máy chủ xử lý video AI đang khởi động lại, vui lòng đợi 5–10 giây rồi bấm Dịch ngay lại."
        : (err.message || "Không tạo được phiên dịch");
      if (!el.watch.hidden) {
        setStatus({ title: "Chưa kết nối được máy chủ AI", detail: msg, error: true, retry: true, showCfg: false, showHome: true });
      } else {
        showNotice(`<span>${escapeHtml(msg)}</span><button type="button" class="link-btn" id="err-notice-retry">Thử lại</button>`);
        $("#err-notice-retry")?.addEventListener("click", () => { el.notice.hidden = true; loadHealth(); });
        shake();
      }
      scheduleHealthRetry();
    } finally {
      el.submit.disabled = false; el.submit.querySelector(".btn-label").textContent = "Dịch ngay";
    }
  }

  let pollInFlight = false;
  let seenCueKeys = new Set();

  function openJob(data, { resumeTime = 0 } = {}) {
    resetPlayer();
    recoveryItem = null;
    job = data; cues = []; seenCueKeys = new Set(); started = false; activeIdx = -1; lastStatus = null;
    pendingSeekTime = Number(resumeTime || 0);
    pollInFlight = false;
    dubMuted = false; origMuted = false;
    if (data.options && data.options.voice === "off") jobOrigOverride = 100;
    else if (data.options && data.options.audio_mode === "mute") jobOrigOverride = 0;
    else if (data.player_mode === "youtube" || (data.options && data.options.audio_mode === "duck")) jobOrigOverride = Math.min(Number(settings.orig_vol), 35);
    else jobOrigOverride = null;

    history.replaceState(null, "", `#job=${data.id}`);
    el.hero.hidden = true; el.watch.hidden = false; el.newBtn.hidden = false;
    el.transcript.innerHTML = '<li class="empty">Lời thoại sẽ xuất hiện ở đây khi các đoạn đầu tiên được dịch xong.</li>';
    el.logs.innerHTML = ""; el.stop.disabled = false; el.stop.textContent = "Dừng dịch";
    updateDownloadLink();
    renderVolumeUi();
    syncWatchVoiceUi();
    setStatus({ title: "Đang lấy link video…", detail: "Đang kết nối tới nền tảng", progress: null });
    update(data);
    persistActiveJob(true);
    window.scrollTo({ top: 0, behavior: "smooth" });
    poll();
  }

  function openRecoveryView(saved) {
    resetPlayer();
    recoveryItem = saved;
    job = null;
    el.hero.hidden = true; el.watch.hidden = false; el.newBtn.hidden = false;
    el.title.textContent = saved.title || saved.url;
    document.title = `${saved.title || "Khôi phục video"} · Dịch Phim Live`;
    el.sub.textContent = [saved.extractor || "Web", saved.last_time > 2 ? `Mốc đã xem: ${fmt(saved.last_time)}` : "Sẵn sàng dịch lại"].join(" · ");
    el.stop.disabled = true; el.stop.textContent = "Chờ dịch tiếp";
    syncWatchVoiceUi("Chọn giọng sẵn sàng", "");
    setStatus({
      title: saved.title || "Video đang xem trước đó",
      detail: "Máy chủ vừa khởi động lại nên phiên cũ không còn trong bộ nhớ tạm. Bấm «Dịch tiếp video này» để tiếp tục ngay mà không cần dán lại link.",
      resume: true,
      showHome: true,
      thumb: saved.thumbnail,
    });
  }

  async function poll() {
    clearTimeout(pollTimer);
    if (!job || pollInFlight) return;
    pollInFlight = true;
    const reqJobId = job.id;
    try {
      const res = await fetch(api(`/api/jobs/${reqJobId}?since=${cues.length}`), { cache: "no-store" });
      if (!job || job.id !== reqJobId) return;
      if (res.status === 404) {
        if (!started && job.url) {
          const snap = loadActiveJobSnapshot() || { id: job.id, url: job.url, title: job.info?.title || job.url, thumbnail: job.info?.thumbnail, last_time: pendingSeekTime };
          openRecoveryView(snap);
        }
        return;
      }
      if (res.status >= 502 && res.status <= 504) throw new Error(`HTTP ${res.status}`);
      if (res.ok) update(await res.json());
    } catch {
      if (location.hostname.endsWith(".hf.space")) resolveApiBase(true).catch(() => {});
    } finally {
      pollInFlight = false;
    }
    if (job && job.id === reqJobId && (["resolving", "processing"].includes(job.status) || job.redubbing)) {
      pollTimer = setTimeout(poll, job.redubbing ? 600 : 1400);
    }
  }

  function unlockPlayableCues(publishedDur) {
    el.transcript.querySelectorAll("li.locked").forEach((li) => {
      const c = cues[+li.dataset.i];
      if (c && c.start <= publishedDur) li.classList.remove("locked");
    });
  }

  function update(d) {
    const id = job && job.id;
    if (!id || d.id !== id) return;
    const prevTitle = job.info && job.info.title;
    const prevMode = job.player_mode;
    job = d;
    if (d.player_mode === "youtube" && prevMode !== "youtube" && d.options && d.options.voice !== "off" && jobOrigOverride === null) {
      jobOrigOverride = Math.min(Number(settings.orig_vol), 35);
      renderVolumeUi();
    }

    if (d.cues && d.cues.length) {
      let added = false;
      for (const c of d.cues) {
        const k = `${c.start}|${c.end}|${c.text}`;
        if (!seenCueKeys.has(k)) {
          seenCueKeys.add(k);
          cues.push(c);
          added = true;
        }
      }
      if (added) {
        cues.sort((a, b) => a.start - b.start);
        renderTranscript();
        rebuildNativeTrack();
      } else {
        unlockPlayableCues(d.published_duration || 0);
      }
    } else {
      unlockPlayableCues(d.published_duration || 0);
    }

    prefetchAudioStems();
    if (!liveVoiceBusy) syncWatchVoiceUi();

    const info = d.info || {};
    el.title.textContent = info.title || "Đang lấy thông tin…";
    document.title = info.title ? `${info.title} · Dịch Phim Live` : "Dịch Phim Live";
    if (info.thumbnail && !el.video.poster) el.video.poster = info.thumbnail;
    if (info.title && info.title !== prevTitle) persistActiveJob(true);

    el.sub.innerHTML = "";
    if (info.is_live) { const t = document.createElement("span"); t.className = "live-tag"; t.textContent = "LIVE"; el.sub.append(t); }
    const engineLabel = d.player_mode === "youtube" ? "YouTube HD · Gemini AI" : (d.engine === "gemini" ? "Gemini AI" : "Whisper AI");
    const voiceBadge = d.options.voice === "ai"
      ? "Tiếng AI"
      : d.options.voice === "off"
        ? "Chỉ phụ đề"
        : d.demucs ? "Tách giọng Demucs" : d.options.audio_mode === "mute" ? "Tắt tiếng gốc" : "Giảm nhỏ tiếng gốc";
    const parts = [
      info.extractor,
      `${d.language || "Đang nhận diện ngôn ngữ"} → ${LANGS[d.options.target_lang] || d.options.target_lang}`,
      engineLabel,
      voiceBadge,
    ];
    el.sub.append(parts.filter(Boolean).join(" · "));

    el.statDone.textContent = fmt(d.published_duration);
    if (d.speed != null) {
      el.statSpeed.textContent = `${d.speed.toFixed(1)}×`;
      el.statSpeed.classList.toggle("slow", d.speed < 1 && d.status === "processing");
      el.statSpeed.title = d.speed >= 1 ? "Xử lý nhanh hơn thời gian thực" : "Xử lý chậm hơn thời gian thực, video có thể chờ thêm đệm";
    }
    renderLogs(d.logs || []);

    if (d.status === "error") {
      const needsAuth = /cookies|đăng nhập|bot|API_KEY/i.test(d.error || "");
      setStatus({ title: "Không dịch được video này", detail: d.error, error: true, retry: true, showCfg: needsAuth, showHome: true });
      return finishControls();
    }
    if (!started) {
      if (d.published >= Math.min(NEED_SEGMENTS, d.segments_total || NEED_SEGMENTS) || (d.published > 0 && d.status !== "processing")) {
        startPlayer();
      } else if (d.status === "resolving") {
        setStatus({ title: "Đang lấy link video…", detail: "Đang kết nối tới nền tảng gốc", progress: null });
      } else if (d.status === "processing") {
        const total = d.segments_total ? `/${d.segments_total}` : "";
        setStatus({
          title: d.player_mode === "youtube"
            ? "Đang dịch trực tiếp YouTube bằng Gemini AI…"
            : (d.segments_received ? "Đang dịch và lồng tiếng những đoạn đầu…" : "Đang nhận luồng video…"),
          detail: d.segments_received
            ? `Đã xong ${d.segments_done}${total} đoạn. Video sẽ tự phát ngay khi ${Math.min(NEED_SEGMENTS, d.segments_total || NEED_SEGMENTS)} đoạn đầu sẵn sàng.`
            : "Đang tải luồng trực tiếp và cắt thành từng phân đoạn",
          progress: d.segments_received ? (d.published + 0.45 * Math.max(0, d.segments_received - d.published)) / NEED_SEGMENTS : null,
          thumb: info.thumbnail,
        });
      } else if (d.published === 0) {
        setStatus({ title: "Không nhận được nội dung", detail: "Luồng video kết thúc trước khi có đoạn nào được xử lý.", error: true, retry: true, showHome: true });
      }
    }
    if (d.status !== lastStatus && ["done", "stopped"].includes(d.status)) {
      finishControls();
      persistActiveJob(true);
      if (started && !el.status.classList.contains("error") && el.playBtn.hidden) hideStatus();
    }
    lastStatus = d.status;
    if (d.warning && d.status === "processing" && !started) el.statusDetail.textContent += ` (Cảnh báo: ${d.warning.slice(0, 160)})`;
  }

  function finishControls() {
    if (!job) return;
    el.stop.disabled = true;
    el.stop.textContent = job.status === "done" ? "Đã dịch xong" : job.status === "stopped" ? "Đã dừng" : "Đã dừng do lỗi";
  }

  // ---------------- dual-audio buffer prefetch & sample-locked playback ----------------
  function findAudioSegmentIndex(segs, t) {
    if (!segs || !segs.length) return -1;
    for (let k = 0; k < segs.length; k++) {
      const s = segs[k];
      const nextStart = k + 1 < segs.length ? segs[k + 1].start : s.start + s.dur + 0.25;
      if (t >= s.start - 0.05 && t < nextStart) return k;
    }
    return t < segs[0].start ? 0 : -1;
  }

  function voiceStemKey(seg) {
    const vf = seg.vf || `voice_${String(seg.i).padStart(5, "0")}.mp3`;
    return `${vf}|${Number(seg.v || 1)}`;
  }

  function putVoiceCache(key, buf) {
    voiceDecodedCache.set(key, buf);
    if (voiceDecodedCache.size > 28) {
      const oldest = voiceDecodedCache.keys().next().value;
      if (oldest && oldest !== key) voiceDecodedCache.delete(oldest);
    }
  }

  function fetchStemBuffer(jobId, kind, segIdx, map, version = 1, voiceFile = "", attempt = 0) {
    const isVoice = kind === "voice";
    const pad = String(segIdx).padStart(5, "0");
    const fname = isVoice ? (voiceFile || `voice_${pad}.mp3`) : `bg_${pad}.mp3`;
    const stemKey = isVoice ? `${fname}|${version}` : `bg:${segIdx}`;

    if (isVoice && voiceDecodedCache.has(stemKey)) {
      const cached = voiceDecodedCache.get(stemKey);
      if (voiceBufferKeys.get(segIdx) !== stemKey || map.get(segIdx) !== cached) {
        map.set(segIdx, cached);
        voiceBufferKeys.set(segIdx, stemKey);
        syncDualAudio(false);
      }
      return;
    }
    if (attempt === 0) {
      if (loadingStems.has(stemKey)) return;
      if (isVoice && voiceBufferKeys.get(segIdx) === stemKey && map.get(segIdx) instanceof AudioBuffer) return;
      if (!isVoice && map.get(segIdx) instanceof AudioBuffer) return;
    }

    const ctx = ensureAudioContext(false);
    if (!ctx) return;
    loadingStems.add(stemKey);
    const hasSigName = isVoice && /^voice_\d{5}_[a-f0-9]{6,16}\.mp3$/.test(fname);
    const qs = (isVoice && !hasSigName) ? `?v=${encodeURIComponent(version)}` : "";
    fetch(api(`/media/${jobId}/${fname}${qs}`), (isVoice && !hasSigName) ? { cache: "no-store" } : undefined)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.arrayBuffer(); })
      .then((ab) => ctx.decodeAudioData(ab))
      .then((buf) => {
        loadingStems.delete(stemKey);
        if (!job || job.id !== jobId) return;
        if (isVoice) {
          putVoiceCache(stemKey, buf);
          const curSeg = (job.segments_audio || []).find((x) => x.i === segIdx);
          if (curSeg && voiceStemKey(curSeg) !== stemKey) return;
          map.set(segIdx, buf);
          voiceBufferKeys.set(segIdx, stemKey);
          syncDualAudio(false);
        } else {
          map.set(segIdx, buf);
          syncDualAudio(false);
        }
      })
      .catch(() => {
        loadingStems.delete(stemKey);
        if (!job || job.id !== jobId) return;
        if (attempt < 2) {
          setTimeout(() => fetchStemBuffer(jobId, kind, segIdx, map, version, voiceFile, attempt + 1), 700 * (attempt + 1));
        }
      });
  }

  function prefetchAudioStems() {
    if (!job || !job.dual_audio || !Array.isArray(job.segments_audio) || !job.segments_audio.length) return;
    const segs = job.segments_audio;
    const t = started ? getPlayerTime() : 0;
    const curK = Math.max(0, findAudioSegmentIndex(segs, t));
    const voiceEnabled = job.options && job.options.voice !== "off";

    for (let k = curK; k <= Math.min(segs.length - 1, curK + 3); k++) {
      const s = segs[k];
      const ver = Number(s.v || 1);
      if (voiceEnabled && s.voice) {
        const key = voiceStemKey(s);
        if (voiceBufferKeys.get(s.i) !== key || !(voiceBuffers.get(s.i) instanceof AudioBuffer)) {
          fetchStemBuffer(job.id, "voice", s.i, voiceBuffers, ver, s.vf || "");
        }
      }
      if (usingNativeHls && !isYtMode() && !(bgBuffers.get(s.i) instanceof AudioBuffer)) {
        fetchStemBuffer(job.id, "bg", s.i, bgBuffers, 1);
      }
    }

    if (curK > 5) {
      const minKeep = segs[curK - 4].i;
      for (const key of voiceBuffers.keys()) {
        if (key < minKeep) { voiceBuffers.delete(key); voiceBufferKeys.delete(key); }
      }
      for (const key of bgBuffers.keys()) if (key < minKeep) bgBuffers.delete(key);
    }
  }

  function stopVoiceNode() {
    if (activeVoiceNode) {
      const n = activeVoiceNode;
      activeVoiceNode = null;
      activeVoiceSeg = -1;
      activeVoiceKey = "";
      try { n.onended = null; n.stop(); n.disconnect(); } catch { /* ignore */ }
    }
  }

  function stopBgNode() {
    if (activeBgNode) {
      const b = activeBgNode;
      activeBgNode = null;
      activeBgSeg = -1;
      try { b.onended = null; b.stop(); b.disconnect(); } catch { /* ignore */ }
    }
  }

  function stopStemNodes() {
    stopVoiceNode();
    stopBgNode();
  }

  function syncDualAudio(force = false) {
    updateAudioUnlockBanner();
    syncWatchingClass();
    if (!job || !job.dual_audio || !started || !audioCtx || audioCtx.state !== "running") {
      stopStemNodes();
      return;
    }
    if (!isPlayerPlaying()) {
      stopStemNodes();
      return;
    }
    const segs = job.segments_audio || [];
    const t = getPlayerTime();
    const k = findAudioSegmentIndex(segs, t);
    if (k < 0) {
      stopStemNodes();
      return;
    }
    const segMeta = segs[k];
    const rate = getPlayerRate();
    const voiceEnabled = job.options && job.options.voice !== "off" && segMeta.voice;
    const offset = Math.max(0, t - segMeta.start);
    const nowPerf = performance.now();

    // --- Kênh giọng thuyết minh (đổi giọng mượt mà, chỉ thay thế khi buffer mới sẵn sàng) ---
    if (!voiceEnabled) {
      stopVoiceNode();
    } else {
      const wantedKey = voiceStemKey(segMeta);
      const loadedKey = voiceBufferKeys.get(segMeta.i) || "";
      const vBuf = voiceBuffers.get(segMeta.i);
      if (loadedKey !== wantedKey) {
        fetchStemBuffer(job.id, "voice", segMeta.i, voiceBuffers, Number(segMeta.v || 1), segMeta.vf || "");
      }
      const driftLim = isYtMode() ? 0.28 : 0.22;
      const hwLat = Math.min(0.14, Math.max(0, Number(audioCtx.outputLatency || audioCtx.baseLatency || 0)));
      const expectedT = activeVoiceVideoAnchor + (audioCtx.currentTime - activeVoiceCtxStart) * rate;
      const drifted = activeVoiceNode && Math.abs(expectedT - t) > driftLim && (nowPerf - lastDriftResyncAt > 1500);
      const keySwapped = Boolean(loadedKey && activeVoiceKey !== loadedKey);
      const needVoiceRestart = force || !activeVoiceNode || activeVoiceSeg !== segMeta.i || keySwapped || drifted;

      const voiceOffset = Math.max(0, offset + hwLat);
      if (needVoiceRestart && vBuf instanceof AudioBuffer && voiceOffset < vBuf.duration - 0.03) {
        if (drifted) lastDriftResyncAt = nowPerf;
        stopVoiceNode();
        const src = audioCtx.createBufferSource();
        src.buffer = vBuf;
        src.playbackRate.value = rate;
        src.connect(dubGain);
        src.start(0, voiceOffset);
        activeVoiceNode = src;
        activeVoiceSeg = segMeta.i;
        activeVoiceKey = loadedKey;
        activeVoiceCtxStart = audioCtx.currentTime;
        activeVoiceVideoAnchor = t;
        src.onended = () => {
          if (activeVoiceNode === src) {
            activeVoiceNode = null;
            activeVoiceSeg = -1;
            activeVoiceKey = "";
            syncDualAudio(true);
          }
        };
      }
    }

    // --- Kênh âm thanh gốc/nhạc nền riêng cho iOS Safari (Native HLS) ---
    if (usingNativeHls && !isYtMode()) {
      const needBgRestart = force || !activeBgNode || activeBgSeg !== segMeta.i;
      if (needBgRestart) {
        const bBuf = bgBuffers.get(segMeta.i);
        const bgOffset = Math.max(0, offset + Math.min(0.14, Math.max(0, Number(audioCtx.outputLatency || audioCtx.baseLatency || 0))));
        if (bBuf instanceof AudioBuffer && bgOffset < bBuf.duration - 0.03) {
          el.video.muted = true;
          stopBgNode();
          const bSrc = audioCtx.createBufferSource();
          bSrc.buffer = bBuf;
          bSrc.playbackRate.value = rate;
          bSrc.connect(origGain);
          bSrc.start(0, bgOffset);
          activeBgNode = bSrc;
          activeBgSeg = segMeta.i;
          bSrc.onended = () => {
            if (activeBgNode === bSrc) {
              activeBgNode = null;
              activeBgSeg = -1;
              syncDualAudio(true);
            }
          };
        } else if (!bBuf) {
          // Tắt tiếng <video> nếu người dùng kéo nhỏ âm thanh gốc trong lúc bg_XXXXX.mp3 đang tải để không bị dội tiếng gốc 100%
          el.video.muted = origMuted || effectiveOrigVol() <= 15;
          fetchStemBuffer(job.id, "bg", segMeta.i, bgBuffers, 1);
        }
      }
    }
  }

  // ---------------- player (HLS video + YouTube HD chính thức) ----------------
  function applyPendingSeekIfReady() {
    if (!job || pendingSeekTime <= 1.2) return;
    const maxSeek = Math.max(0, (job.published_duration || 0) - 0.8);
    if (isYtMode() || maxSeek > 1.5) {
      const target = isYtMode() ? pendingSeekTime : Math.min(pendingSeekTime, maxSeek);
      seekMedia(target);
      if (isYtMode() || pendingSeekTime <= maxSeek + 1.0) pendingSeekTime = 0;
    }
  }

  function showReadyToPlayPrompt() {
    if (!job || !started || isPlayerPlaying() || el.status.classList.contains("error")) return;
    setStatus({
      title: "Đã sẵn sàng phát!",
      detail: "Chạm «Bắt đầu xem» để phát video cùng phụ đề và thuyết minh tiếng Việt.",
      play: true,
      thumb: job && job.info && job.info.thumbnail,
    });
  }

  function startYouTubePlayer() {
    el.video.hidden = true;
    el.ytHost.hidden = false;
    ensureAudioContext(false);
    prefetchAudioStems();
    const jobId = job.id;
    const vid = job.youtube_id;
    const startSec = pendingSeekTime > 1.2 ? Math.floor(pendingSeekTime) : 0;
    pendingSeekTime = 0;

    // Gắn rõ referrerpolicy="strict-origin-when-cross-origin" để tránh lỗi YouTube Error 153 trên mọi trình duyệt
    const iframe = document.createElement("iframe");
    iframe.id = "yt-iframe-target";
    iframe.allow = "autoplay; encrypted-media; picture-in-picture";
    iframe.referrerPolicy = "strict-origin-when-cross-origin";
    iframe.setAttribute("allowfullscreen", "");
    const qs = new URLSearchParams({
      enablejsapi: "1",
      playsinline: "1",
      rel: "0",
      modestbranding: "1",
      fs: "0",
      iv_load_policy: "3",
      cc_load_policy: "0",
      start: String(startSec),
      origin: location.origin,
    });
    iframe.src = `https://www.youtube.com/embed/${encodeURIComponent(vid)}?${qs.toString()}`;
    el.ytHost.replaceChildren(iframe);
    hideStatus();

    loadYouTubeApi().then((YT) => {
      if (!job || job.id !== jobId) return;
      ytPlayer = new YT.Player("yt-iframe-target", {
        events: {
          onReady: (ev) => {
            if (!job || job.id !== jobId) return;
            ytReady = true;
            applyAudioGains();
            hideStatus();
            try { ev.target.playVideo(); } catch { /* người dùng chạm nút Play trên trình phát YouTube */ }
          },
          onStateChange: (ev) => {
            if (!job || job.id !== jobId) return;
            const st = ev.data;
            if (st === YT.PlayerState.PLAYING) {
              ytPlaying = true;
              hideStatus();
              syncWatchingClass();
              ensureAudioContext(false);
              if (audioCtx && audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
              applyAudioGains();
              prefetchAudioStems();
              syncDualAudio(true);
            } else {
              ytPlaying = false;
              stopStemNodes();
              syncWatchingClass();
              updateAudioUnlockBanner();
              if (st === YT.PlayerState.PAUSED || st === YT.PlayerState.ENDED) persistActiveJob(true);
            }
          },
          onError: (ev) => {
            if (!job || job.id !== jobId) return;
            const code = ev && ev.data;
            if (code === 101 || code === 150) {
              setStatus({
                title: "Video YouTube này bị chủ kênh tắt phát nhúng",
                detail: "Bản dịch lời thoại và thuyết minh đã sẵn sàng bên cạnh. Để tải trực tiếp luồng gốc của video bản quyền này, hãy dán cookies.txt trong «Cấu hình & API».",
                error: true, showCfg: true, showHome: true,
              });
            }
          },
        },
      });
    });
  }

  function startPlayer() {
    started = true;
    clearTimeout(playerReadyTimer);
    if (isYtMode()) {
      startYouTubePlayer();
      return;
    }

    el.ytHost.hidden = true;
    el.video.hidden = false;
    const src = api(job.playlist);
    const isLive = !!(job.info && job.info.is_live);
    const canHlsJs = Boolean(window.Hls && Hls.isSupported());
    usingNativeHls = !canHlsJs && Boolean(el.video.canPlayType("application/vnd.apple.mpegurl"));

    // Chỉ gắn crossorigin="anonymous" cho hls.js (Chrome/Edge/Firefox).
    // Trên iOS Safari (Native HLS), bỏ crossorigin để AVPlayer không bị kẹt xoay vòng với luồng cross-origin!
    if (canHlsJs) {
      el.video.crossOrigin = "anonymous";
    } else {
      el.video.removeAttribute("crossorigin");
    }

    ensureAudioContext(false);
    prefetchAudioStems();

    const startPos = isLive ? -1 : (pendingSeekTime > 1.2 && pendingSeekTime < (job.published_duration || 0) - 0.8 ? pendingSeekTime : 0);

    if (canHlsJs) {
      let manifestParsed = false;
      hls = new Hls({
        startPosition: startPos, liveSyncDurationCount: 2, maxBufferLength: 60, backBufferLength: 180,
        manifestLoadingMaxRetry: 10, levelLoadingMaxRetry: 10, fragLoadingMaxRetry: 10,
      });
      hls.loadSource(src);
      hls.attachMedia(el.video);
      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        manifestParsed = true;
        clearTimeout(playerReadyTimer);
        applyPendingSeekIfReady();
        tryPlay();
      });
      hls.on(Hls.Events.ERROR, (_, data) => {
        if (!data.fatal) return;
        if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
          setTimeout(() => {
            if (!hls) return;
            if (!manifestParsed || data.details === Hls.ErrorDetails.MANIFEST_LOAD_ERROR || data.details === Hls.ErrorDetails.MANIFEST_LOAD_TIMEOUT) {
              hls.loadSource(src);
            } else {
              hls.startLoad();
            }
          }, 1200);
        } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
          hls.recoverMediaError();
        }
      });
      playerReadyTimer = setTimeout(showReadyToPlayPrompt, 4200);
    } else if (usingNativeHls) {
      const jobId = job.id;
      let fired = false;
      const onNativeReady = () => {
        if (fired || !job || job.id !== jobId) return;
        fired = true;
        clearTimeout(playerReadyTimer);
        applyPendingSeekIfReady();
        tryPlay();
      };
      el.video.src = src;
      el.video.load();
      el.video.addEventListener("loadedmetadata", onNativeReady, { once: true });
      el.video.addEventListener("canplay", onNativeReady, { once: true });
      // iOS Safari thường chờ người dùng chạm mới nạp metadata → sau 2.2s hiện ngay nút «Bắt đầu xem» thay vì xoay tròn mãi!
      playerReadyTimer = setTimeout(showReadyToPlayPrompt, 2200);
    } else {
      setStatus({ title: "Trình duyệt không hỗ trợ phát HLS", detail: "Hãy dùng Chrome, Edge, Firefox hoặc Safari bản mới.", error: true, showHome: true });
    }
  }

  function tryPlay() {
    clearTimeout(playerReadyTimer);
    if (audioCtx && audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
    let settled = false;
    const failSafe = setTimeout(() => {
      if (!settled) {
        settled = true;
        showReadyToPlayPrompt();
      }
    }, 2400);
    try {
      const p = el.video.play();
      if (p && typeof p.then === "function") {
        p.then(() => {
          if (settled) return;
          settled = true;
          clearTimeout(failSafe);
          hideStatus();
          syncWatchingClass();
          syncDualAudio(true);
        }).catch(() => {
          if (settled) return;
          settled = true;
          clearTimeout(failSafe);
          showReadyToPlayPrompt();
        });
      } else {
        settled = true;
        clearTimeout(failSafe);
        hideStatus();
        syncWatchingClass();
        syncDualAudio(true);
      }
    } catch {
      settled = true;
      clearTimeout(failSafe);
      showReadyToPlayPrompt();
    }
  }

  el.playBtn.addEventListener("click", () => {
    clearTimeout(playerReadyTimer);
    hideStatus();
    ensureAudioContext(true);
    if (usingNativeHls && job && (!el.video.src || el.video.readyState === 0)) {
      el.video.src = api(job.playlist);
      el.video.load();
    }
    applyPendingSeekIfReady();
    playMedia().then(() => { syncWatchingClass(); syncDualAudio(true); }).catch(() => {
      // Thử phát ở chế độ tắt tiếng gốc tạm thời nếu trình duyệt chặn autoplay, vẫn giữ tiếng thuyết minh WebAudio
      if (!isYtMode() && !usingNativeHls) {
        try {
          el.video.muted = true;
          el.video.play().then(() => { syncWatchingClass(); syncDualAudio(true); }).catch(() => {});
        } catch { /* người dùng bấm nút Play trực tiếp trên thanh video */ }
      }
    });
  });
  el.resumeJobBtn.addEventListener("click", () => {
    const src = recoveryItem || loadActiveJobSnapshot();
    if (src && src.url) {
      ensureAudioContext(true);
      createJob(src.url, { resumeTime: Number(src.last_time || 0) });
    }
  });
  el.retryBtn.addEventListener("click", () => {
    if (job) { ensureAudioContext(true); el.input.value = job.url; createJob(job.url); }
  });
  el.statusHomeBtn.addEventListener("click", goHome);

  el.video.addEventListener("playing", () => {
    clearTimeout(playerReadyTimer);
    hideStatus();
    syncWatchingClass();
    if (audioCtx && audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
    prefetchAudioStems();
    syncDualAudio(true);
  });
  el.video.addEventListener("pause", () => {
    stopStemNodes();
    syncWatchingClass();
    updateAudioUnlockBanner();
    persistActiveJob(true);
  });
  el.video.addEventListener("seeking", stopStemNodes);
  el.video.addEventListener("seeked", () => {
    prefetchAudioStems();
    syncDualAudio(true);
    persistActiveJob(false);
  });
  el.video.addEventListener("ratechange", () => syncDualAudio(true));
  el.video.addEventListener("ended", () => { stopStemNodes(); syncWatchingClass(); persistActiveJob(true); });
  el.video.addEventListener("error", () => {
    if (!job || !started || isYtMode()) return;
    if (usingNativeHls && el.video.src) {
      // Tự thử nạp lại luồng HLS 1 lần nếu Safari vừa gặp lỗi tạm thời
      if (!el.video.dataset.retried) {
        el.video.dataset.retried = "1";
        setTimeout(() => {
          if (!job || !started) return;
          el.video.src = api(job.playlist);
          el.video.load();
          showReadyToPlayPrompt();
        }, 900);
      } else {
        showReadyToPlayPrompt();
      }
    }
  });
  el.video.addEventListener("timeupdate", () => {
    if (!el.video.paused && el.video.readyState >= 2 && el.playBtn.hidden && !el.status.classList.contains("error")) {
      hideStatus();
    }
  });
  el.video.addEventListener("waiting", () => {
    stopStemNodes();
    if (!job || !started || isYtMode()) return;
    const ahead = job.published_duration - el.video.currentTime;
    if (ahead < 1.5 && ["processing", "resolving"].includes(job.status)) {
      setStatus({ title: "Đang chờ AI hoàn tất đoạn kế tiếp…", detail: "Video sẽ tự phát tiếp ngay khi đoạn tiếp theo ghép xong âm thanh.", progress: null });
    }
  });

  window.addEventListener("pagehide", () => persistActiveJob(false));
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") persistActiveJob(true);
  });

  function setStatus({ title, detail = "", progress, error = false, retry = false, play = false, resume = false, showCfg = false, showHome = false, thumb }) {
    el.status.classList.remove("gone");
    el.status.classList.toggle("error", error);
    el.statusTitle.textContent = title;
    el.statusDetail.textContent = detail || "";
    el.statusSpinner.hidden = error || play || resume;
    el.statusProgress.hidden = error || play || resume || progress === undefined;
    el.statusProgress.classList.toggle("indeterminate", progress === null);
    if (typeof progress === "number") el.statusBar.style.width = `${Math.max(5, Math.min(100, progress * 100))}%`;
    el.playBtn.hidden = !play;
    el.resumeJobBtn.hidden = !resume;
    el.retryBtn.hidden = !retry;
    el.errCookiesBtn.hidden = true;
    el.statusHomeBtn.hidden = !showHome;
    if (thumb) {
      el.status.classList.add("thumb");
      el.status.style.backgroundImage = `linear-gradient(hsl(0 0% 4% / .78), hsl(0 0% 2% / .92)), url("${thumb.replace(/"/g, "%22")}")`;
    }
  }
  function hideStatus() { el.status.classList.add("gone"); }

  function resetPlayer() {
    clearTimeout(playerReadyTimer);
    clearTimeout(voiceDebounceTimer);
    voiceReqSeq++;
    stopStemNodes();
    voiceBuffers.clear();
    voiceBufferKeys.clear();
    voiceDecodedCache.clear();
    bgBuffers.clear();
    loadingStems.clear();
    lastDriftResyncAt = 0;
    destroyYtPlayer();
    document.body.classList.remove("watching-playing");
    el.audioUnlockBtn.hidden = true;
    if (hls) { hls.destroy(); hls = null; }
    if (usingNativeHls) { el.video.muted = false; usingNativeHls = false; }
    exitPseudoFs();
    closeFsMixer();
    delete el.video.dataset.retried;
    el.video.pause(); el.video.removeAttribute("src"); el.video.removeAttribute("poster"); el.video.load();
    el.status.classList.remove("thumb"); el.status.style.backgroundImage = "";
    el.subOrig.textContent = ""; el.subTr.textContent = ""; lastCueKey = null;
    clearNativeTrack();
  }

  async function goHome() {
    clearTimeout(pollTimer);
    if (isAnyFs()) await exitAllFs();
    if (job) persistActiveJob(true);
    clearActiveJobSnapshot();
    if (job && ["resolving", "processing"].includes(job.status)) fetch(api(`/api/jobs/${job.id}/stop`), { method: "POST" }).catch(() => {});
    job = null; recoveryItem = null; resetPlayer();
    history.replaceState(null, "", location.pathname);
    const copy = THEME_COPY[settings.theme] || THEME_COPY.tet2027;
    document.title = copy.docTitle;
    el.watch.hidden = true; el.hero.hidden = false; el.newBtn.hidden = true;
    renderHistoryUi();
    loadHealth();
  }
  el.newBtn.addEventListener("click", goHome);
  el.brand.addEventListener("click", (e) => {
    if (!el.watch.hidden) { e.preventDefault(); goHome(); }
  });
  el.stop.addEventListener("click", async () => {
    if (!job) return;
    el.stop.disabled = true; el.stop.textContent = "Đang dừng…";
    await fetch(api(`/api/jobs/${job.id}/stop`), { method: "POST" }).catch(() => {});
    setTimeout(poll, 350);
  });

  // ---------------- toàn màn hình chuẩn tỷ lệ (không phóng to quá mức, hỗ trợ xoay ngang iPhone) ----------------
  let nativeFsJoined = false;
  let nativeFsEnteredAt = 0;
  const getNativeFsEl = () => document.fullscreenElement || document.webkitFullscreenElement || document.msFullscreenElement || null;
  const isPseudoFs = () => el.player.classList.contains("pseudo-fs");
  const isVideoOnlyFs = () => Boolean(el.video.webkitDisplayingFullscreen || getNativeFsEl() === el.video);
  const isAnyFs = () => Boolean(getNativeFsEl() || isPseudoFs() || el.video.webkitDisplayingFullscreen);

  let ctlTimer;
  function revealControls(ms = 2200) {
    el.player.classList.add("controls-visible");
    clearTimeout(ctlTimer);
    ctlTimer = setTimeout(() => {
      if (!el.player.classList.contains("mixer-open")) {
        el.player.classList.remove("controls-visible");
      }
    }, ms);
  }

  function syncRotatedDimensions() {
    const vw = window.visualViewport ? window.visualViewport.width : window.innerWidth;
    const vh = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    el.player.style.setProperty("--fs-rot-w", `${Math.round(vh)}px`);
    el.player.style.setProperty("--fs-rot-h", `${Math.round(vw)}px`);
  }

  function setFsRotated(on) {
    if (on) {
      syncRotatedDimensions();
      el.player.classList.add("fs-rotated");
      el.fsRotateLabel.textContent = "Xoay dọc";
    } else {
      el.player.classList.remove("fs-rotated");
      el.player.style.removeProperty("--fs-rot-w");
      el.player.style.removeProperty("--fs-rot-h");
      el.fsRotateLabel.textContent = "Xoay ngang";
    }
  }

  el.fsRotateBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    setFsRotated(!el.player.classList.contains("fs-rotated"));
    revealControls(1800);
  });

  function enterPseudoFs() {
    closeDrawer();
    try { document.activeElement?.blur?.(); } catch { /* ignore */ }
    window.scrollTo(0, 0);
    el.player.classList.add("pseudo-fs");
    document.documentElement.classList.add("fs-lock");
    document.body.classList.add("fs-lock");
    updateFsUi();
    revealControls(1500);
  }

  function exitPseudoFs() {
    nativeFsJoined = false;
    nativeFsEnteredAt = 0;
    clearTimeout(ctlTimer);
    setFsRotated(false);
    el.player.classList.remove("pseudo-fs", "controls-visible");
    document.documentElement.classList.remove("fs-lock");
    document.body.classList.remove("fs-lock");
    updateFsUi();
  }

  async function exitAllFs() {
    nativeFsJoined = false;
    nativeFsEnteredAt = 0;
    try {
      if (document.fullscreenElement && document.exitFullscreen) await document.exitFullscreen();
      else if (document.webkitFullscreenElement && document.webkitExitFullscreen) document.webkitExitFullscreen();
    } catch { /* ignore */ }
    try {
      if (el.video.webkitDisplayingFullscreen && el.video.webkitExitFullscreen) el.video.webkitExitFullscreen();
    } catch { /* ignore */ }
    if (isPseudoFs()) exitPseudoFs();
    try { screen.orientation?.unlock?.(); } catch { /* ignore */ }
    updateFsUi();
  }

  function toggleFs() {
    ensureAudioContext(true);
    closeFsMixer();
    closeDrawer();
    try { window.getSelection?.()?.removeAllRanges?.(); } catch { /* ignore */ }
    if (isAnyFs()) {
      exitAllFs();
      return;
    }

    enterPseudoFs();

    const fsEnabled = document.fullscreenEnabled !== false && document.webkitFullscreenEnabled !== false;
    const req = fsEnabled && (el.player.requestFullscreen || el.player.webkitRequestFullscreen || el.player.msRequestFullscreen);
    if (req) {
      try {
        const p = req.call(el.player);
        if (p && typeof p.then === "function") {
          p.then(() => {
            if (getNativeFsEl()) {
              nativeFsJoined = true;
              nativeFsEnteredAt = performance.now();
            }
            updateFsUi();
          }).catch(() => {});
        }
      } catch { /* giữ nguyên chế độ toàn màn hình thuần khiết */ }
    }
    try { screen.orientation?.lock?.("landscape")?.catch?.(() => {}); } catch { /* ignore */ }
  }

  function onNativeFsChange() {
    const cur = getNativeFsEl();
    if (cur) {
      nativeFsJoined = true;
      nativeFsEnteredAt = performance.now();
    } else if (nativeFsJoined && isPseudoFs()) {
      const dwell = performance.now() - nativeFsEnteredAt;
      nativeFsJoined = false;
      if (dwell >= 750) {
        exitPseudoFs();
        try { screen.orientation?.unlock?.(); } catch { /* ignore */ }
        return;
      }
    }
    updateFsUi();
  }

  function updateFsUi() {
    const active = isAnyFs();
    el.fsIconEnter.hidden = active;
    el.fsIconExit.hidden = !active;
    const label = active ? "Thu nhỏ" : "Toàn màn hình";
    el.fsBtnLabel.textContent = label;
    el.fsBtn.setAttribute("aria-label", active ? "Thoát toàn màn hình (Esc)" : "Toàn màn hình (F)");
    el.fsBtn.title = active ? "Thoát toàn màn hình (Esc / F)" : "Toàn màn hình (F)";
    el.toolbarFsLabel.textContent = active ? "Thoát toàn màn hình" : "Toàn màn hình";
    const showRotate = active && isPseudoFs() && window.innerWidth <= 900 && (window.innerHeight > window.innerWidth || el.player.classList.contains("fs-rotated"));
    el.fsRotateBtn.hidden = !showRotate;
    syncNativeTrackMode();
  }

  function clearNativeTrack() {
    if (!nativeTrack || !nativeTrack.cues) return;
    while (nativeTrack.cues.length > 0) nativeTrack.removeCue(nativeTrack.cues[0]);
  }

  function rebuildNativeTrack() {
    if (!nativeTrack) return;
    const CueCtor = window.VTTCue || window.TextTrackCue;
    if (!CueCtor) return;
    clearNativeTrack();
    const m = settings.sub_mode;
    if (m === "off") { syncNativeTrackMode(); return; }
    for (const c of cues) {
      const lines = [];
      if ((m === "both" || m === "tr") && c.tr) lines.push(c.tr);
      if ((m === "both" || m === "orig") && c.text) lines.push(c.text);
      if (!lines.length) continue;
      try {
        nativeTrack.addCue(new CueCtor(c.start, Math.max(c.start + 0.3, c.end), lines.join("\n")));
      } catch { /* ignore */ }
    }
    syncNativeTrackMode();
  }

  function syncNativeTrackMode() {
    const vidOnly = isVideoOnlyFs();
    el.subs.hidden = vidOnly;
    if (nativeTrack) {
      nativeTrack.mode = (vidOnly && settings.sub_mode !== "off") ? "showing" : "disabled";
    }
  }

  el.fsBtn.addEventListener("click", toggleFs);
  el.toolbarFsBtn.addEventListener("click", toggleFs);
  el.video.addEventListener("dblclick", (e) => { e.preventDefault(); toggleFs(); });
  document.addEventListener("fullscreenchange", onNativeFsChange);
  document.addEventListener("webkitfullscreenchange", onNativeFsChange);
  el.video.addEventListener("webkitbeginfullscreen", updateFsUi);
  el.video.addEventListener("webkitendfullscreen", () => { updateFsUi(); syncDualAudio(true); });

  el.player.addEventListener("mousemove", () => revealControls(2200));
  el.player.addEventListener("touchstart", () => revealControls(2500), { passive: true });
  el.player.addEventListener("mouseleave", () => {
    if (isAnyFs() && !el.player.classList.contains("mixer-open")) {
      clearTimeout(ctlTimer);
      el.player.classList.remove("controls-visible");
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !el.drawer.hidden) {
      e.preventDefault();
      closeDrawer();
      return;
    }
    if (el.watch.hidden || el.modal.open || !el.drawer.hidden) return;
    if (e.key === "Escape" && isPseudoFs()) {
      e.preventDefault();
      exitPseudoFs();
      return;
    }
    if (["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(document.activeElement?.tagName)) return;
    if (e.code === "Space") {
      e.preventDefault();
      ensureAudioContext(true);
      if (isPlayerPlaying()) pauseMedia(); else playMedia().catch(() => {});
    } else if (e.key === "f" || e.key === "F") {
      e.preventDefault(); toggleFs();
    } else if (e.key === "s" || e.key === "S") {
      e.preventDefault();
      const order = ["both", "tr", "orig", "off"];
      settings.sub_mode = order[(order.indexOf(settings.sub_mode) + 1) % order.length];
      save(); renderSettings(); lastCueKey = null; rebuildNativeTrack();
    } else if (e.key === "ArrowLeft" && started) {
      seekMedia(Math.max(0, getPlayerTime() - 5));
    } else if (e.key === "ArrowRight" && started && job) {
      const cap = isYtMode() ? (job.info?.duration || job.published_duration || 9999) : Math.max(0, job.published_duration - 0.5);
      seekMedia(Math.min(cap, getPlayerTime() + 5));
    }
  });

  // ---------------- phụ đề & lời thoại ----------------
  function findCue(t) {
    let lo = 0, hi = cues.length - 1, ans = -1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (cues[m].start <= t) { ans = m; lo = m + 1; } else hi = m - 1; }
    return ans >= 0 && t <= cues[ans].end + 0.35 ? ans : -1;
  }

  function setLine(p, text) {
    p.textContent = "";
    if (text) { const s = document.createElement("span"); s.textContent = text; p.append(s); }
  }

  let lastBufferUpdate = 0, lastAudioSyncCheck = 0, lastHistoryTick = 0;
  function tick(now) {
    stepFestiveCanvas(now);
    if (job && started) {
      const t = getPlayerTime();
      const i = findCue(t);
      const key = `${i}|${settings.sub_mode}`;
      if (key !== lastCueKey) {
        lastCueKey = key;
        const c = cues[i];
        const m = settings.sub_mode;
        setLine(el.subTr, c && (m === "both" || m === "tr") ? c.tr : "");
        setLine(el.subOrig, c && (m === "both" || m === "orig") ? c.text : "");
        el.subs.classList.remove("fade"); void el.subs.offsetWidth; el.subs.classList.add("fade");
        highlight(i);
      }
      if (now - lastAudioSyncCheck > 120) {
        lastAudioSyncCheck = now;
        syncDualAudio(false);
      }
      if (now - lastBufferUpdate > 600) {
        lastBufferUpdate = now;
        el.statBuffer.textContent = fmt(Math.max(0, job.published_duration - t));
        prefetchAudioStems();
      }
      if (now - lastHistoryTick > 3000 && isPlayerPlaying()) {
        lastHistoryTick = now;
        persistActiveJob(true);
      }
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);

  function renderTranscript() {
    const frag = document.createDocumentFragment();
    const published = job ? job.published_duration : 0;
    cues.forEach((c, i) => {
      const li = document.createElement("li");
      li.dataset.i = i;
      if (!isYtMode() && c.start > published) li.classList.add("locked");
      const time = document.createElement("time"); time.textContent = fmt(c.start);
      const body = document.createElement("div");
      const tr = document.createElement("span"); tr.className = "tr"; tr.textContent = c.tr;
      const og = document.createElement("span"); og.className = "og"; og.textContent = c.text;
      body.append(tr, og); li.append(time, body); frag.append(li);
    });
    el.transcript.replaceChildren(frag);
    el.cueCount.textContent = cues.length ? `· ${cues.length} câu` : "";
    activeIdx = -1; lastCueKey = null;
  }

  el.transcript.addEventListener("click", (e) => {
    const li = e.target.closest("li[data-i]");
    if (!li || !started) return;
    const c = cues[+li.dataset.i];
    if (!isYtMode() && c.start > job.published_duration) return;
    ensureAudioContext(true);
    seekMedia(c.start + 0.01);
    playMedia().catch(() => {});
  });

  function highlight(i) {
    if (i === activeIdx) return;
    el.transcript.querySelector("li.active")?.classList.remove("active");
    activeIdx = i;
    if (i < 0) return;
    const li = el.transcript.querySelector(`li[data-i="${i}"]`);
    if (!li) return;
    li.classList.add("active");
    if (el.autoscroll.checked) {
      const box = el.transcript;
      box.scrollTo({ top: li.offsetTop - box.clientHeight / 2 + li.clientHeight / 2 });
    }
  }

  function renderLogs(logs) {
    el.logs.replaceChildren(...logs.slice().reverse().map((l) => {
      const li = document.createElement("li");
      li.textContent = `${new Date(l.t * 1000).toLocaleTimeString("vi-VN", { hour12: false })}  ${l.msg}`;
      return li;
    }));
  }

  // ---------------- utils ----------------
  function fmt(s) {
    s = Math.max(0, Math.floor(s || 0));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = String(s % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${x}` : `${m}:${x}`;
  }
  function escapeHtml(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
  function shake() { el.form.classList.remove("shake"); void el.form.offsetWidth; el.form.classList.add("shake"); }

  // ---------------- khởi động & tự khôi phục video đang dịch khi tải lại trang ----------------
  async function restoreSessionOnBoot() {
    const hashMatch = location.hash.match(/job=([a-f0-9]{10})/);
    const saved = loadActiveJobSnapshot();
    const targetId = hashMatch ? hashMatch[1] : (saved && saved.id && (Date.now() / 1000 - Number(saved.updated_at || 0) < 86400) ? saved.id : null);
    if (!targetId) return;

    const resumeTime = (saved && saved.id === targetId) ? Number(saved.last_time || 0) : 0;
    try {
      const r = await fetch(api(`/api/jobs/${targetId}`), { cache: "no-store" });
      if (r.ok) {
        const d = await r.json();
        openJob(d, { resumeTime });
        return;
      }
    } catch { /* xử lý dự phòng bên dưới */ }

    const fallback = (saved && saved.id === targetId) ? saved : findHistoryEntry(targetId, null);
    if (fallback && fallback.url) {
      openRecoveryView(fallback);
    }
  }

  applyTheme();
  resizeFestiveCanvas();
  resetFestiveParticles();
  renderAuthUi();
  setAuthMode("register");
  renderHistoryUi();
  renderSettings();

  window.addEventListener("hashchange", () => {
    if (location.hash === "#login" || location.hash === "#admin") {
      handleOAuthReturn();
      return;
    }
    const m = location.hash.match(/job=([a-f0-9]{10})/);
    if (m && (!job || job.id !== m[1])) restoreSessionOnBoot();
  });

  let lastResumeCheckAt = 0;
  function refreshConnectionOnResume() {
    const now = Date.now();
    if (now - lastResumeCheckAt < 5000) return;
    lastResumeCheckAt = now;
    resolveApiBase().then(() => loadHealth());
  }
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshConnectionOnResume();
  });
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) refreshConnectionOnResume();
  });
  window.addEventListener("online", refreshConnectionOnResume);

  resolveApiBase().then(async () => {
    await handleOAuthReturn();
    loadHealth();
    await restoreSessionOnBoot();
  });
})();
