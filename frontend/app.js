/* Quân Học Giỏi · dquan169-dichphim (3 Giao Diện: Mặc Định Mới · Tết 2027 Việt Nam · Giáng Sinh Hoạt Hoạ) */
(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const LANGS = { vi: "Tiếng Việt", en: "English", zh: "中文", ja: "日本語", ko: "한국어", th: "ไทย", id: "Bahasa Indonesia", fr: "Français", es: "Español" };
  const TRANS_STYLES = {
    cinema: "Điện ảnh chuẩn rạp",
    historical: "Cổ trang · Kiếm hiệp",
    modern: "Hiện đại · Đời thường",
    drama: "Kịch tính · Hành động",
    anime: "Anime · Hoạt hình",
    review: "Thuyết minh · Review",
  };
  const IS_MOBILE_DEVICE = Boolean(
    (window.matchMedia && (window.matchMedia("(pointer: coarse)").matches || window.matchMedia("(hover: none)").matches))
    || window.innerWidth <= 900
  );
  // 00:00 ngày 01/01/2027 (giờ Việt Nam UTC+7): tự động đặt giao diện Tết Nguyên Đán 2027 làm mặc định & xoá hẳn giao diện Giáng Sinh
  const TET_AUTO_LAUNCH_MS = Date.parse("2027-01-01T00:00:00+07:00");
  const PREVIEW_CLOCK_OFFSET_MS = (() => {
    try {
      const p = new URLSearchParams(location.search).get("preview_date");
      if (p && /^\d{4}-\d{2}-\d{2}/.test(p)) {
        const ms = Date.parse(p.length === 10 ? `${p}T00:00:00+07:00` : p);
        if (Number.isFinite(ms)) return ms - Date.now();
      }
    } catch { /* ignore */ }
    return 0;
  })();
  const getEffectiveNowMs = () => Date.now() + PREVIEW_CLOCK_OFFSET_MS;
  const isTet2027EraActive = () => getEffectiveNowMs() >= TET_AUTO_LAUNCH_MS;
  const getDefaultThemeName = () => (isTet2027EraActive() ? "tet2027" : "noel2027");
  const getAllowedThemes = () => (isTet2027EraActive() ? ["tet2027", "default"] : ["default", "tet2027", "noel2027"]);

  const DEFAULTS = {
    voice: "auto", female_voice: "hoaimy", male_voice: "namminh", ai_voice: "ai_review", dub_style: "natural",
    dub_speed: 1.0, trans_style: "cinema",
    audio_mode: "separate", chunk_seconds: "10", chunk_v2: true,
    target_lang: "vi", sub_mode: "tr", sub_size: "100",
    dub_vol: 130, orig_speech_vol: 0, orig_vol: 100, vol_v2: true, vol_v3: true, vol_v4: true, sub_v2: true,
    theme: getDefaultThemeName(), theme_v3: true, theme_v4: true, fx: true, eco: false,
  };
  const NEED_SEGMENTS = 1;
  const ACTIVE_JOB_KEY = "dpl-active-job";
  const ACTIVE_JOB_COOKIE = "dpl_active_job_v1";
  const HISTORY_KEY_PREFIX = "dpl-history-v2:";
  const AUTH_KEY = "dpl-auth";
  const AUTH_COOKIE = "dpl_auth_v1";
  const ADMIN_TOKEN_KEY = "dpl-admin-token";

  function readCookieJson(name) {
    try {
      const m = document.cookie.match(new RegExp(`(?:^|;\\s*)${name}=([^;]*)`));
      if (m && m[1]) return JSON.parse(decodeURIComponent(m[1]));
    } catch { /* ignore */ }
    return null;
  }
  function writeCookieJson(name, obj, days = 365) {
    try {
      const val = encodeURIComponent(JSON.stringify(obj));
      if (val.length > 3600) return;
      const secure = location.protocol === "https:" ? "; Secure" : "";
      document.cookie = `${name}=${val}; path=/; max-age=${days * 86400}; SameSite=Lax${secure}`;
    } catch { /* ignore */ }
  }
  function clearCookie(name) {
    try {
      const secure = location.protocol === "https:" ? "; Secure" : "";
      document.cookie = `${name}=; path=/; max-age=0; SameSite=Lax${secure}`;
    } catch { /* ignore */ }
  }

  // Xoá sạch kho API công khai cũ & cache URL backend khỏi localStorage (luôn đọc mới từ backend.json để không lệch môi trường)
  try {
    localStorage.removeItem("dpl-vault");
    localStorage.removeItem("dpl-api-base");
    localStorage.removeItem("dichphim_api_base");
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
    let rawAuth = null;
    try { rawAuth = JSON.parse(localStorage.getItem(AUTH_KEY) || "null"); } catch { rawAuth = null; }
    if (!rawAuth || !rawAuth.token || !rawAuth.user) {
      const ck = readCookieJson(AUTH_COOKIE);
      if (ck && ck.token && ck.user) rawAuth = ck;
    }
    if (rawAuth && typeof rawAuth === "object" && rawAuth.token && rawAuth.user) {
      auth = { token: String(rawAuth.token), user: rawAuth.user };
      try { localStorage.setItem(AUTH_KEY, JSON.stringify(auth)); } catch { /* ignore */ }
      writeCookieJson(AUTH_COOKIE, auth, 365);
    }
  } catch { /* ignore */ }
  function saveAuth() {
    try {
      if (auth.token && auth.user) {
        localStorage.setItem(AUTH_KEY, JSON.stringify(auth));
        writeCookieJson(AUTH_COOKIE, auth, 365);
      } else {
        localStorage.removeItem(AUTH_KEY);
        clearCookie(AUTH_COOKIE);
      }
    } catch { /* ignore */ }
  }
  function authHeaders(extra = {}) {
    const h = { ...extra };
    if (auth.token) h["Authorization"] = `Bearer ${auth.token}`;
    return h;
  }

  const DEFAULT_HF_API_BASE = "https://dichphim-live.onrender.com";
  const isHfStaticHost = () => location.hostname.endsWith(".hf.space");
  // KHÔNG lưu cache địa chỉ backend vào localStorage: luôn đọc trực tiếp từ ./backend.json (chỉ nhớ ngắn hạn 30s trong RAM)
  let apiBase = isHfStaticHost() ? DEFAULT_HF_API_BASE : "";
  let apiBaseResolvedAt = 0;
  let apiBasePromise = null;
  let backendOnline = false;
  let byteplusTtsReady = false;
  let maxUploadMb = 500;
  let uploadInFlight = false;
  let healthRetryTimer = null;
  const api = (path) => `${apiBase}${path}`;

  function isRealBackend404(res) {
    if (!res || res.status !== 404) return false;
    if (isHfStaticHost() && !apiBase) return false;
    const ctype = String((res.headers && res.headers.get("content-type")) || "").toLowerCase();
    return ctype.includes("application/json");
  }

  async function fetchBackendJson() {
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    const t = ctrl ? setTimeout(() => { try { ctrl.abort(); } catch { /* ignore */ } }, 5000) : null;
    try {
      const r = await fetch(`./backend.json?t=${Date.now()}`, {
        cache: "no-store",
        signal: ctrl ? ctrl.signal : undefined,
      });
      if (r.ok) {
        const d = await r.json();
        const url = d && d.api ? String(d.api).trim().replace(/\/+$/, "") : "";
        if (/^https?:\/\//i.test(url)) return url;
      }
    } catch { /* ignore */ } finally {
      if (t) clearTimeout(t);
    }
    return "";
  }

  async function resolveApiBase(forceRefresh = false) {
    if (!isHfStaticHost()) {
      apiBase = "";
      return apiBase;
    }
    if (!forceRefresh && apiBase && apiBaseResolvedAt > 0 && (Date.now() - apiBaseResolvedAt) < 30000) {
      return apiBase;
    }
    if (apiBasePromise) return apiBasePromise;
    apiBasePromise = (async () => {
      const cfg = await fetchBackendJson();
      if (cfg) {
        apiBase = cfg;
        apiBaseResolvedAt = Date.now();
      } else if (!apiBase) {
        apiBase = DEFAULT_HF_API_BASE;
      }
      return apiBase;
    })().finally(() => {
      apiBasePromise = null;
    });
    return apiBasePromise;
  }

  const el = {
    brand: $("#brand-link"), brandSeasonMark: $("#brand-season-mark"),
    seasonBadge: $("#season-badge"), heroTitle: $("#hero-title"), heroLead: $("#hero-lead"), footGreeting: $("#foot-greeting"),
    santaSleigh: $("#santa-sleigh"), reindeerParade: $("#reindeer-parade"), santaClimber: $("#santa-climber"),
    tetLionParade: $("#tet-lion-parade"), drawerThemeRow: $("#drawer-theme-row"),
    themeTetBtn: $("#theme-tet2027"), themeNoelBtn: $("#theme-noel2027"), themeScheduleNote: $("#theme-schedule-note"),
    funStrip: $("#fun-strip"), funIcon: $("#fun-icon"), funCountdown: $("#fun-countdown"),
    funActionBtn: $("#fun-action-btn"), funActionLabel: $("#fun-action-label"), funToast: $("#fun-toast"),
    pasteUrlBtn: $("#paste-url-btn"), pasteUrlLabel: $("#paste-url-label"),
    scanWebBtn: $("#scan-web-btn"), scanWebLabel: $("#scan-web-label"), pillAnyWeb: $("#pill-any-web"),
    uploadInput: $("#upload-file-input"), uploadBtn: $("#upload-file-btn"), uploadLabel: $("#upload-file-label"),
    uploadDropbar: $("#upload-dropbar"), uploadMaxMb: $("#upload-max-mb"),
    uploadProgWrap: $("#upload-progress-wrap"), uploadProgBar: $("#upload-progress-bar"), uploadProgText: $("#upload-progress-text"),
    uploadPandaMover: $("#upload-panda-mover"),
    hero: $("#hero"), watch: $("#watch"), form: $("#url-form"), input: $("#url-input"), submit: $("#submit-btn"),
    notice: $("#config-notice"), hint: $("#settings-hint"), sys: $("#sys-status"), newBtn: $("#new-btn"),
    openLoginBtn: $("#open-login-btn"), topbarLoginLabel: $("#topbar-login-label"),
    recentStrip: $("#recent-strip"), recentCards: $("#recent-cards"), openHistoryFromHero: $("#open-history-from-hero"),
    video: $("#video"), ytHost: $("#yt-player-host"), player: $("#player-wrap"), subOrig: $("#sub-orig"), subTr: $("#sub-tr"), subs: $("#sub-overlay"),
    status: $("#player-status"), statusTitle: $("#status-title"), statusDetail: $("#status-detail"),
    statusSpinner: $("#status-spinner"), statusProgress: $("#status-progress"), statusBar: $("#status-bar"),
    statusPandaMover: $("#status-panda-mover"),
    playBtn: $("#play-btn"), resumeJobBtn: $("#resume-job-btn"), retryBtn: $("#retry-btn"),
    errScanBtn: $("#error-scan-btn"), errUploadBtn: $("#error-upload-btn"), errCookiesBtn: $("#error-cookies-btn"), statusHomeBtn: $("#status-home-btn"),
    bufferWaitPill: $("#buffer-wait-pill"), bufferWaitText: $("#buffer-wait-text"),
    fsRotateBtn: $("#fs-rotate-btn"), fsRotateLabel: $("#fs-rotate-label"),
    fsFillBtn: $("#fs-fill-btn"), fsFillLabel: $("#fs-fill-label"),
    fsBtn: $("#fs-btn"), fsIconEnter: $("#fs-icon-enter"), fsIconExit: $("#fs-icon-exit"), fsBtnLabel: $("#fs-btn-label"),
    toolbarFsBtn: $("#toolbar-fs-btn"), toolbarFsLabel: $("#toolbar-fs-label"),
    fsMixerBtn: $("#fs-mixer-btn"), fsMixerPop: $("#fs-mixer-pop"),
    fsDubVol: $("#fs-dub-vol"), fsDubVal: $("#fs-dub-val"),
    fsSpeechRow: $("#fs-speech-row"), fsOrigSpeechVol: $("#fs-orig-speech-vol"), fsOrigSpeechVal: $("#fs-orig-speech-val"),
    fsOrigVol: $("#fs-orig-vol"), fsOrigVal: $("#fs-orig-val"),
    fsDubSpeed: $("#fs-dub-speed"), fsDubSpeedVal: $("#fs-dub-speed-val"),
    dubVol: $("#dub-vol"), dubVolVal: $("#dub-vol-val"), dubMuteBtn: $("#dub-mute-btn"),
    origSpeechControl: $("#orig-speech-control"), origSpeechVol: $("#orig-speech-vol"), origSpeechVolVal: $("#orig-speech-vol-val"), origSpeechMuteBtn: $("#orig-speech-mute-btn"),
    origVol: $("#orig-vol"), origVolVal: $("#orig-vol-val"), origMuteBtn: $("#orig-mute-btn"),
    title: $("#video-title"), sub: $("#video-sub"), download: $("#download-btn"), restartStartBtn: $("#restart-start-btn"), stop: $("#stop-btn"),
    size: $("#sub-size"), transcript: $("#transcript"), cueCount: $("#cue-count"), autoscroll: $("#autoscroll"),
    logs: $("#logs"), statDone: $("#stat-done"), statSpeed: $("#stat-speed"), statBuffer: $("#stat-buffer"),
    lang: $("#target-lang"),
    transStyle: $("#trans-style"),
    femaleVoice: $("#female-voice"), maleVoice: $("#male-voice"), aiVoice: $("#ai-voice"),
    fieldFemale: $("#field-female-voice"), fieldMale: $("#field-male-voice"), fieldAi: $("#field-ai-voice"),
    fieldStyle: $("#field-style"), fieldDubSpeed: $("#field-dub-speed"),
    dubSpeed: $("#dub-speed"), dubSpeedVal: $("#dub-speed-val"),
    previewFemaleBtn: $("#preview-female-btn"), previewMaleBtn: $("#preview-male-btn"), previewAiBtn: $("#preview-ai-btn"),
    watchVoiceBar: $("#watch-voice-bar"), liveVoiceStatus: $("#live-voice-status"),
    watchFemaleVoice: $("#watch-female-voice"), watchMaleVoice: $("#watch-male-voice"),
    watchAiVoice: $("#watch-ai-voice"), watchDubStyle: $("#watch-dub-style"), watchTransStyle: $("#watch-trans-style"),
    watchDubSpeed: $("#watch-dub-speed"), watchDubSpeedVal: $("#watch-dub-speed-val"),
    wslotFemale: $("#wslot-female"), wslotMale: $("#wslot-male"), wslotAi: $("#wslot-ai"),
    wslotStyle: $("#wslot-style"), wslotTransStyle: $("#wslot-trans-style"), wslotSpeed: $("#wslot-speed"),
    fxToggleBtn: $("#fx-toggle-btn"), fxToggleLabel: $("#fx-toggle-label"),
    ecoToggleBtn: $("#eco-toggle-btn"), ecoToggleLabel: $("#eco-toggle-label"),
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
    cfgGeminiPoolNote: $("#cfg-gemini-pool-note"), cfgGeminiKeyList: $("#cfg-gemini-key-list"),
    cfgGeminiAppend: $("#cfg-gemini-append"),
    cfgGroqKey: $("#cfg-groq-key"), cfgGroqBadge: $("#cfg-groq-badge"),
    cfgGroqWhisper: $("#cfg-groq-whisper-model"), cfgGroqLlm: $("#cfg-groq-llm-model"),
    cfgGroqPoolNote: $("#cfg-groq-pool-note"), cfgGroqKeyList: $("#cfg-groq-key-list"),
    cfgGroqAppend: $("#cfg-groq-append"), clearGroqBtn: $("#clear-groq-btn"),
    aiPoolSummary: $("#ai-pool-summary"), testAiKeysBtn: $("#test-ai-keys-btn"),
    resetAiCdBtn: $("#reset-ai-cd-btn"), refreshAiPoolBtn: $("#refresh-ai-pool-btn"),
    cfgBpBadge: $("#cfg-bp-badge"), cfgBpKey: $("#cfg-bp-key"), cfgBpAppId: $("#cfg-bp-appid"),
    cfgBpAccess: $("#cfg-bp-access"), cfgBpEndpoint: $("#cfg-bp-endpoint"), cfgBpResource: $("#cfg-bp-resource"),
    clearBpBtn: $("#clear-bp-btn"),
    cfgGoogleId: $("#cfg-google-id"), cfgGoogleSecret: $("#cfg-google-secret"),
    cfgGoogleBadge: $("#cfg-google-badge"), cfgGoogleRedirect: $("#cfg-google-redirect"),
    cfgFbId: $("#cfg-fb-id"), cfgFbSecret: $("#cfg-fb-secret"),
    cfgFbBadge: $("#cfg-fb-badge"), cfgFbRedirect: $("#cfg-fb-redirect"),
    cfgNewAdminPw: $("#cfg-new-admin-pw"), cfgAdminPwBadge: $("#cfg-admin-pw-badge"),
    clearKeyBtn: $("#clear-key-btn"), cfgCookiesText: $("#cfg-cookies-text"),
    cfgCookiesFile: $("#cfg-cookies-file"), cfgCookiesBadge: $("#cfg-cookies-badge"), clearCookiesBtn: $("#clear-cookies-btn"),
    wgModal: $("#web-grab-modal"), wgCloseBtn: $("#close-web-grab-btn"), wgCloseFootBtn: $("#wg-close-foot-btn"),
    wgTabScan: $("#wg-tab-scan"), wgTabBm: $("#wg-tab-bm"),
    wgPanelScan: $("#wg-panel-scan"), wgPanelBm: $("#wg-panel-bm"),
    wgForm: $("#wg-scan-form"), wgUrlInput: $("#wg-url-input"), wgSubmitBtn: $("#wg-scan-submit"), wgSubmitLabel: $("#wg-scan-submit-label"),
    wgAdvanced: $("#wg-advanced"), wgRefererInput: $("#wg-referer-input"), wgDirectGoBtn: $("#wg-direct-go-btn"),
    wgStatus: $("#wg-status"), wgSpinner: $("#wg-spinner"), wgStatusText: $("#wg-status-text"),
    wgResults: $("#wg-results"), wgPageThumb: $("#wg-page-thumb"), wgPageTitle: $("#wg-page-title"),
    wgPageSub: $("#wg-page-sub"), wgPageCount: $("#wg-page-count"), wgList: $("#wg-list"),
    wgWarning: $("#wg-warning"), wgWarningText: $("#wg-warning-text"),
    wgSwitchBmBtn: $("#wg-switch-bm-btn"), wgUploadFallbackBtn: $("#wg-upload-fallback-btn"),
    wgBookmarkletLink: $("#wg-bookmarklet-link"), wgCopyBmBtn: $("#wg-copy-bm-btn"),
    samplesGrid: $("#samples-grid"), samplesDailyBadge: $("#samples-daily-badge"),
  };

  // ---------------- settings (lọc theo whitelist + có version & TTL hết hạn, tuyệt đối không lưu config API) ----------------
  const SETTINGS_KEY = "dpl-settings";
  const SETTINGS_SCHEMA_VERSION = 5;
  const SETTINGS_TTL_MS = 30 * 86400 * 1000;
  const SETTINGS_WHITELIST = new Set([
    "voice", "female_voice", "male_voice", "ai_voice", "dub_style", "dub_speed", "trans_style",
    "audio_mode", "chunk_seconds", "target_lang", "sub_mode", "sub_size",
    "dub_vol", "orig_speech_vol", "orig_vol", "theme", "fx", "eco",
    "vol_v2", "vol_v3", "vol_v4", "sub_v2", "chunk_v2", "theme_v3", "theme_v4", "tet2027_auto_v1",
  ]);
  function pickWhitelistedSettings(src) {
    const out = {};
    if (!src || typeof src !== "object") return out;
    for (const k of Object.keys(src)) {
      if (SETTINGS_WHITELIST.has(k)) out[k] = src[k];
    }
    return out;
  }
  let settings = { ...DEFAULTS };
  let rawSavedSettings = {};
  try {
    const parsed = JSON.parse(localStorage.getItem(SETTINGS_KEY) || "null");
    if (parsed && typeof parsed === "object") {
      if (parsed._v === SETTINGS_SCHEMA_VERSION && Number.isFinite(parsed._ts) && (Date.now() - parsed._ts) <= SETTINGS_TTL_MS && parsed.data && typeof parsed.data === "object") {
        rawSavedSettings = pickWhitelistedSettings(parsed.data);
      } else if (!("_v" in parsed) && !("_ts" in parsed)) {
        // Di chuyển nhẹ cài đặt giao diện cũ sang định dạng mới có whitelist + version + timestamp (bỏ sạch trường lạ)
        rawSavedSettings = pickWhitelistedSettings(parsed);
      } else {
        // Hết hạn TTL hoặc lệch version → xoá cache cũ để nạp lại mặc định mới
        localStorage.removeItem(SETTINGS_KEY);
      }
      Object.assign(settings, rawSavedSettings);
    }
  } catch { /* ignore */ }
  // Nâng cấp tự động sang bộ trộn 3 kênh độc lập (thuyết minh 130%, giọng nói gốc tách riêng 0%, âm thanh nền & nhạc hát gốc giữ nguyên 100%)
  if (!rawSavedSettings.vol_v4) {
    settings.orig_vol = 100;
    settings.orig_speech_vol = 0;
    if (!Number.isFinite(+rawSavedSettings.dub_vol) || +rawSavedSettings.dub_vol === 135 || +rawSavedSettings.dub_vol <= 125) {
      settings.dub_vol = 130;
    }
    if (!rawSavedSettings.audio_mode || rawSavedSettings.audio_mode === "duck") {
      settings.audio_mode = "separate";
    }
    settings.vol_v2 = true;
    settings.vol_v3 = true;
    settings.vol_v4 = true;
  }
  if (!rawSavedSettings.sub_v2) {
    if (!rawSavedSettings.sub_mode || rawSavedSettings.sub_mode === "both") settings.sub_mode = "tr";
    settings.sub_v2 = true;
  }
  // Nâng cấp 1 lần sang giao diện Giáng Sinh mặc định trước ngày 01/01/2027
  if (!isTet2027EraActive() && !rawSavedSettings.theme_v4) {
    settings.theme = "noel2027";
    settings.theme_v3 = true;
    settings.theme_v4 = true;
  }
  // Nâng cấp 1 lần sang đoạn 10s để khởi phát nhanh nhất
  if (!rawSavedSettings.chunk_v2) {
    if (!rawSavedSettings.chunk_seconds || String(rawSavedSettings.chunk_seconds) === "15") settings.chunk_seconds = "10";
    settings.chunk_v2 = true;
  }
  settings.dub_vol = Number.isFinite(+settings.dub_vol) ? Math.max(0, Math.min(200, +settings.dub_vol)) : 130;
  settings.orig_speech_vol = Number.isFinite(+settings.orig_speech_vol) ? Math.max(0, Math.min(100, +settings.orig_speech_vol)) : 0;
  settings.orig_vol = Number.isFinite(+settings.orig_vol) ? Math.max(0, Math.min(100, +settings.orig_vol)) : 100;
  settings.dub_speed = Number.isFinite(+settings.dub_speed)
    ? Math.round(Math.max(0.75, Math.min(1.50, +settings.dub_speed)) * 100) / 100
    : 1.0;
  if (!["auto", "female", "male", "ai", "off"].includes(settings.voice)) settings.voice = "auto";
  if (!settings.ai_voice) settings.ai_voice = "ai_review";
  if (settings.theme === "noel") settings.theme = "noel2027";
  else if (settings.theme === "festive" || settings.theme === "tet") settings.theme = "tet2027";

  // Từ 00:00 ngày 01/01/2027 (giờ VN): tự động cài giao diện Tết Nguyên Đán 2027 làm mặc định & loại bỏ hoàn toàn giao diện Giáng Sinh
  if (isTet2027EraActive()) {
    if (!rawSavedSettings.tet2027_auto_v1 || settings.theme === "noel2027") {
      settings.theme = "tet2027";
      settings.tet2027_auto_v1 = true;
    }
  }
  // Cho phép xem trước nhanh qua tham số ?theme=tet2027 hoặc ?theme=default
  try {
    const urlTheme = new URLSearchParams(location.search).get("theme");
    if (urlTheme && getAllowedThemes().includes(urlTheme)) {
      settings.theme = urlTheme;
    }
  } catch { /* ignore */ }
  if (!getAllowedThemes().includes(settings.theme)) {
    settings.theme = getDefaultThemeName();
  }
  settings.fx = settings.fx !== false;
  settings.eco = Boolean(settings.eco);
  const save = () => {
    try {
      localStorage.setItem(SETTINGS_KEY, JSON.stringify({
        _v: SETTINGS_SCHEMA_VERSION,
        _ts: Date.now(),
        data: pickWhitelistedSettings(settings),
      }));
    } catch { /* ignore */ }
  };
  if (isTet2027EraActive() && !rawSavedSettings.tet2027_auto_v1) {
    settings.tet2027_auto_v1 = true;
    save();
  }

  // ---------------- Giao diện web: Tết Nguyên Đán Đinh Mùi 2027 · Mặc định Rạp Phim (Giáng Sinh tự xoá từ 01/01/2027) ----------------
  const THEME_COPY = {
    default: {
      brandSub: "Rạp Phim AI · 2027",
      badge: "Rạp Phim AI Thế Hệ Mới · 41 Giọng CapCut AI & Khớp Khẩu Hình",
      heroTitleHtml: "Dán link phim.<br>Thưởng thức ngay bằng tiếng Việt.",
      lead: "Xem mượt mọi nền tảng YouTube, Bilibili, Facebook, TikTok, Douyin và mọi trang web khác với 41 giọng dịch CapCut AI + 13 giọng Nam/Nữ khớp khẩu hình, giữ nguyên 100% nhạc nền & đoạn hát gốc.",
      footer: "Quân Học Giỏi · Rạp Phim AI Thế Hệ Mới 2027",
      docTitle: "Quân Học Giỏi · dquan169-dichphim – Phụ đề & Thuyết minh AI trực tiếp",
      funIcon: "🎬",
      funBtn: "🎲 Gợi ý phim ngẫu nhiên",
    },
    tet2027: {
      brandSub: "Tết Nguyên Đán · Đinh Mùi 2027",
      badge: "🧧 Chúc Mừng Năm Mới · Xuân Đinh Mùi 2027 · Vạn Sự Như Ý 🏮",
      heroTitleHtml: "Khai xuân xem phim.<br>Đón Tết Đinh Mùi 2027 rực rỡ.",
      lead: "Chào Xuân Đinh Mùi 2027 trong không gian sơn mài đỏ son dát vàng, Hoa Mai miền Nam, Hoa Đào miền Bắc, Múa Lân & pháo hoa khai xuân — dán link bất kỳ trang web nào để thưởng thức phụ đề & 41 giọng thuyết minh CapCut AI mượt mà.",
      footer: "Chúc Mừng Năm Mới · Xuân Đinh Mùi 2027 · An Khang Thịnh Vượng · Vạn Sự Như Ý",
      docTitle: "Quân Học Giỏi · Tết Nguyên Đán Đinh Mùi 2027 – Dịch Phim AI Trực Tiếp",
      funIcon: "🧧",
      funBtn: "🧧 Rút Lì Xì & Đốt Pháo Hoa 2027",
    },
    noel2027: {
      brandSub: "Giáng Sinh Diệu Kỳ",
      badge: "🎄 Mùa Giáng Sinh An Lành · Đêm Phim Tuyết Rơi Diệu Kỳ ❄",
      heroTitleHtml: "Đêm Noel ấm áp.<br>Bật phim hay, dịch mượt tức thì.",
      lead: "Hòa mình vào không khí Giáng Sinh hoạt hoạ sinh động cùng Ông Già Noel cưỡi tuần lộc Rudolph, cây thông lấp lánh và người tuyết vẫy chào — dịch & thuyết minh trực tiếp mọi nền tảng video.",
      footer: "Chúc Mừng Giáng Sinh An Lành & Ấm Áp",
      docTitle: "Quân Học Giỏi · Giáng Sinh Hoạt Hoạ Sinh Động",
      funIcon: "🎅",
      funBtn: "🎁 Mở Quà & Gọi Ông Già Noel",
    },
  };

  const DEFAULT_HIGHLIGHTS = [
    "41 giọng dịch CapCut AI + 13 giọng Nam/Nữ · Khớp khẩu hình lời gốc · Đổi giọng tức thì",
    "Tự động bỏ qua nhạc hát nền · Chỉ tách giọng nói, giữ nguyên 100% âm thanh nền gốc",
    "Quét & lấy video từ mọi trang web ngoài, YouTube, Bilibili, Facebook, TikTok, Douyin & 1.000+ trang",
    "Mẹo nhỏ: Chạm vào khoảng trống trên trang để bắn tia sáng tương tác ✦",
  ];
  const TET_WISHES = [
    "🧧 Quẻ Đầu Xuân Đinh Mùi 2027: Vạn Sự Như Ý · Tiền Vào Như Nước · Xem Phim Cả Năm Không Lo Đợi!",
    "🌸 Lộc Hoa Đào Miền Bắc: Chúc bạn năm mới học giỏi, làm đâu thắng đó, sự nghiệp thăng hoa rực rỡ!",
    "🌼 Lộc Hoa Mai Vàng Miền Nam: Gia đình sum vầy, sức khoẻ dồi dào, bình an hạnh phúc suốt 365 ngày!",
    "🦁 Trống Hội Múa Lân Khai Xuân: Xua tan âu lo năm cũ, rước trọn tài lộc & niềm vui vào nhà năm 2027!",
    "🎇 Quẻ Đại Cát Đinh Mùi: Gặp toàn phim hay, đường truyền siêu mượt, mọi dự định 2027 đều thành công!",
    "🏮 Bao Lì Xì An Khang: Tân Niên Bình An · Tài Lộc Đầy Nhà · Nụ Cười Luôn Nở Trên Môi!",
    "🥟 Quẻ Bánh Chưng Xanh: Ấm no trọn vẹn, tình duyên nở rộ, bạn bè tri kỷ sum họp bên nhau!",
    "🪙 Lộc Kim Nguyên Bảo: Công việc hanh thông, ví tiền căng phồng, may mắn gõ cửa mỗi ngày!",
    "✨ Lộc Khai Xuân 2027: Một năm bứt phá ngoạn mục — mở mắt thấy may mắn, mở máy thấy toàn điều vui!",
    "🎊 Quẻ Hoàng Kim: Tấn Tài Tấn Lộc · Phúc Lộc Thọ Toàn · Mọi ước mơ 2027 đều hoá hiện thực!",
    "🍊 Quẻ Mâm Ngũ Quả: Cầu Được Ước Thấy · Đủ Đầy Viên Mãn · Cả năm rộn rã tiếng cười!",
    "🎬 Vé Rạp Xuân 2027: Chúc bạn cùng gia đình những tối đầu xuân ấm áp bên những bộ phim thật hay!",
  ];
  const NOEL_GIFTS = [
    "🎁 Hộp Quà Từ Ông Già Noel: Chúc bạn một mùa Giáng Sinh ấm áp, bình an và ngập tràn tiếng cười!",
    "🦌 Rudolph Mũi Đỏ Vừa Bay Qua: Gửi tặng bạn 1 vé xem phim AI không giới hạn giữa đêm đông lung linh!",
    "⛄ Quà Của Người Tuyết: Chúc mọi điều ước đêm Noel của bạn sớm trở thành hiện thực tuyệt vời!",
    "🔔 Tiếng Chuông Ngân Vang: Đêm nay thời tiết có thể lạnh, nhưng bật một bộ phim hay sẽ thấy thật ấm lòng!",
    "⭐ Ngôi Sao Đỉnh Cây Thông: Mang đến cho bạn may mắn, năng lượng tích cực và thật nhiều niềm vui mới!",
    "🍬 Gậy Kẹo Ngọt Ngào: Chúc bạn cùng người thương có một mùa lễ hội ngọt ngào và đáng nhớ nhất!",
  ];
  let RANDOM_PICKS = [
    {
      title: "Ngõ Vạn Gia · Tập 1: Một Sợi Mì, Ba Trăm Dặm (Bilibili)",
      url: "https://www.bilibili.com/video/BV1XDUJzSEvg",
      thumbnail: "./assets/samples/bili-vangia.webp?v=2027bg",
      extractor: "Bilibili",
      voice: "auto", ai_voice: "ai_review",
      note: "Hoạt hình Trung siêu cuốn — thử chế độ Nam & Nữ tự phân vai!",
    },
    {
      title: "Điệp Viên 327: Nhiệm Vụ Tiệm Cắt Tóc (YouTube)",
      url: "https://www.youtube.com/watch?v=mN0zPOpADL4",
      thumbnail: "./assets/samples/yt-agent327.webp?v=2027bg",
      extractor: "YouTube",
      voice: "auto", ai_voice: "ai_review",
      note: "Phim hành động hài 3D cực mượt — dịch phim ảnh siêu tự nhiên!",
    },
    {
      title: "Review Phim: Ngày Kinh Hoàng · The Day After Tomorrow (Douyin)",
      url: "https://www.douyin.com/video/7457561378014989577",
      thumbnail: "./assets/samples/dy-dayafter.webp?v=2027bg",
      extractor: "Douyin",
      voice: "ai", ai_voice: "ai_review",
      note: "Thử ngay giọng CapCut Review Phim Hot chuẩn điện ảnh!",
    },
    {
      title: "Kiểu Tóc Phim Thần Tượng 2000 Biến Đâu Mất Rồi? (Bilibili)",
      url: "https://www.bilibili.com/video/BV1hFUszFEfo",
      thumbnail: "./assets/samples/bili-phim2000.webp?v=2027bg",
      extractor: "Bilibili",
      voice: "female", ai_voice: "capcut_sweet",
      note: "Bình luận phim siêu thú vị — hợp giọng Nữ Hoài My truyền cảm!",
    },
    {
      title: "Sprite Fright · Hoạt Hình Kinh Dị Hài 80s (YouTube)",
      url: "https://www.youtube.com/watch?v=_cMxraX_5RE",
      thumbnail: "./assets/samples/yt-sprite.webp?v=2027bg",
      extractor: "YouTube",
      voice: "auto", ai_voice: "ai_review",
      note: "Thoại tiếng Anh dồn dập — thuyết minh khớp khẩu hình từng nhân vật!",
    },
    {
      title: "Review Phim Sci-Fi: Con Đường Tử Thần Vũ Trụ (Douyin)",
      url: "https://www.douyin.com/video/7531345827143470378",
      thumbnail: "./assets/samples/dy-space.webp?v=2027bg",
      extractor: "Douyin",
      voice: "ai", ai_voice: "ai_review",
      note: "Khoa học viễn tưởng gay cấn — nghe giọng review cực đã tai!",
    },
  ];
  let lastFunIdx = -1;
  let santaAutoTimer = null;
  let santaFlyKickTimer = null;
  let santaDropTimers = [];
  let santaFlightTurn = 0;
  let tetParadeKickTimer = null;
  let tetParadeAutoTimer = null;
  let noelPurged = false;

  function clearSantaDropTimers() {
    while (santaDropTimers.length) clearTimeout(santaDropTimers.pop());
  }

  function clearNoelCameos() {
    clearSantaDropTimers();
    if (el.santaSleigh) el.santaSleigh.classList.remove("is-flying");
    if (el.reindeerParade) el.reindeerParade.classList.remove("is-flying");
    if (el.santaClimber) el.santaClimber.classList.remove("is-climbing-up", "is-climbing-down");
  }

  function clearTetCameos() {
    if (el.tetLionParade) el.tetLionParade.classList.remove("is-parading");
  }

  function triggerTetLionParade() {
    if (!el.tetLionParade || settings.theme !== "tet2027" || !settings.fx || settings.eco || !el.watch.hidden) return;
    clearTetCameos();
    void el.tetLionParade.offsetWidth;
    el.tetLionParade.classList.add("is-parading");
  }

  function purgeNoelThemeForever() {
    if (noelPurged) return;
    noelPurged = true;
    document.documentElement.setAttribute("data-era", "tet2027");
    clearTimeout(santaFlyKickTimer);
    clearInterval(santaAutoTimer);
    clearNoelCameos();
    document.querySelectorAll(".decor-noel, .scene-noel, .ornament-noel, .santa-hat-badge, [data-theme-val='noel2027'], #theme-noel2027").forEach((node) => {
      try { node.remove(); } catch { /* ignore */ }
    });
    el.santaSleigh = null;
    el.reindeerParade = null;
    el.santaClimber = null;
    el.themeNoelBtn = null;
    if (el.drawerThemeRow) {
      el.drawerThemeRow.classList.add("is-two-col");
      el.drawerThemeRow.setAttribute("aria-label", "Chọn giao diện trang web");
    }
    if (el.themeTetBtn) el.themeTetBtn.textContent = "🧧 Tết Đinh Mùi 2027";
    if (el.themeScheduleNote) el.themeScheduleNote.remove();
  }

  function triggerSantaFlight() {
    if (isTet2027EraActive() || !el.santaSleigh || settings.theme !== "noel2027" || !settings.fx || settings.eco || !el.watch.hidden) return;
    clearNoelCameos();
    void el.santaSleigh.offsetWidth;
    el.santaSleigh.classList.add("is-flying");
    // Chỉ thả nhẹ 2 hộp quà nhiều kiểu dọc đường bay cho tinh tế, không gây rối mắt
    const dropSpecs = [
      { delay: 3600, fracX: 0.34 },
      { delay: 7400, fracX: 0.68 },
    ];
    for (const d of dropSpecs) {
      santaDropTimers.push(setTimeout(() => {
        if (!document.hidden && settings.theme === "noel2027" && settings.fx && !settings.eco && el.watch.hidden && typeof spawnFallingGift === "function") {
          const w = fxW || window.innerWidth || 1000;
          spawnFallingGift(w * d.fracX + (Math.random() - 0.5) * 30, 118);
        }
      }, d.delay));
    }
  }

  function triggerReindeerParade() {
    if (isTet2027EraActive() || !el.reindeerParade || settings.theme !== "noel2027" || !settings.fx || settings.eco || !el.watch.hidden) return;
    clearNoelCameos();
    void el.reindeerParade.offsetWidth;
    el.reindeerParade.classList.add("is-flying");
  }

  function triggerSantaClimb(direction = "up") {
    if (isTet2027EraActive() || !el.santaClimber || settings.theme !== "noel2027" || !settings.fx || settings.eco || !el.watch.hidden) return;
    clearNoelCameos();
    void el.santaClimber.offsetWidth;
    el.santaClimber.classList.add(direction === "down" ? "is-climbing-down" : "is-climbing-up");
  }

  function triggerNextNoelCameo() {
    if (isTet2027EraActive()) return;
    const step = santaFlightTurn % 4;
    santaFlightTurn++;
    if (step === 0) triggerSantaFlight();
    else if (step === 1) triggerSantaClimb("up");
    else if (step === 2) triggerReindeerParade();
    else triggerSantaClimb("down");
  }

  function pad2(n) { return String(Math.max(0, Math.floor(n))).padStart(2, "0"); }

  function updateThemeScheduleNote() {
    if (!el.themeScheduleNote || isTet2027EraActive()) return;
    const remMs = TET_AUTO_LAUNCH_MS - getEffectiveNowMs();
    if (remMs <= 0) return;
    const days = Math.floor(remMs / 86400000);
    const hrs = Math.floor((remMs % 86400000) / 3600000);
    const eta = days > 0 ? `còn ${days} ngày ${hrs} giờ` : `còn ${Math.max(1, hrs)} giờ`;
    el.themeScheduleNote.innerHTML = `🗓 <b>Tết Nguyên Đán 2027</b> đã thiết kế sẵn — tự động cài mặc định &amp; xoá Giáng Sinh lúc <b>00:00 · 01/01/2027</b> (${eta}).`;
  }

  function updateFunCountdown() {
    if (!el.funCountdown || !el.watch.hidden) return;
    const now = getEffectiveNowMs();
    if (settings.theme === "tet2027") {
      // Mùng 1 Tết Nguyên Đán Đinh Mùi 2027 = 06/02/2027 (giờ Việt Nam UTC+7)
      const tetMs = new Date("2027-02-06T00:00:00+07:00").getTime();
      const diff = tetMs - now;
      if (diff > 0) {
        const totalSec = Math.floor(diff / 1000);
        const days = Math.floor(totalSec / 86400);
        const hrs = Math.floor((totalSec % 86400) / 3600);
        const mins = Math.floor((totalSec % 3600) / 60);
        const secs = totalSec % 60;
        el.funCountdown.textContent = `Đếm ngược Giao Thừa Tết Đinh Mùi 2027: Còn ${days} ngày ${pad2(hrs)}g ${pad2(mins)}p ${pad2(secs)}s (Mùng 1 · 06/02/2027)`;
      } else {
        const daysSince = Math.floor(-diff / 86400000);
        el.funCountdown.textContent = daysSince < 10
          ? `Mùng ${daysSince + 1} Tết Nguyên Đán Đinh Mùi 2027! Chúc bạn năm mới An Khang Thịnh Vượng!`
          : "Xuân Đinh Mùi 2027 Rực Rỡ · An Khang Thịnh Vượng · Vạn Sự Như Ý";
      }
      return;
    }
    if (settings.theme === "noel2027" && !isTet2027EraActive()) {
      const dNow = new Date(now);
      const yr = dNow.getFullYear();
      let noelMs = new Date(`${yr}-12-25T00:00:00+07:00`).getTime();
      const diffThisYear = noelMs - now;
      if (diffThisYear <= 0 && diffThisYear > -2 * 86400000) {
        el.funCountdown.textContent = "🎄 Giáng Sinh Đã Tới Rồi! Chúc Bạn Đêm Noel Thật Lung Linh & Ấm Áp!";
        return;
      }
      if (diffThisYear <= -2 * 86400000) {
        noelMs = new Date(`${yr + 1}-12-25T00:00:00+07:00`).getTime();
      }
      const totalSec = Math.max(0, Math.floor((noelMs - now) / 1000));
      const days = Math.floor(totalSec / 86400);
      const hrs = Math.floor((totalSec % 86400) / 3600);
      const mins = Math.floor((totalSec % 3600) / 60);
      const secs = totalSec % 60;
      el.funCountdown.textContent = `Đếm ngược đêm Giáng Sinh: Còn ${days} ngày ${pad2(hrs)}g ${pad2(mins)}p ${pad2(secs)}s · Ông Già Noel đang chuẩn bị quà!`;
      return;
    }
    const idx = Math.floor(now / 6000) % DEFAULT_HIGHLIGHTS.length;
    el.funCountdown.textContent = DEFAULT_HIGHLIGHTS[idx];
  }

  function syncEcoUi() {
    const on = Boolean(settings.eco);
    document.body.classList.toggle("eco-mode", on);
    if (el.ecoToggleBtn) el.ecoToggleBtn.setAttribute("aria-pressed", String(on));
    if (el.ecoToggleLabel) el.ecoToggleLabel.textContent = on ? "Mát máy: BẬT" : "Mát máy";
  }

  function toggleEcoMode() {
    settings.eco = !settings.eco;
    save();
    applyTheme();
  }

  function applyTheme() {
    if (isTet2027EraActive()) {
      purgeNoelThemeForever();
      if (settings.theme === "noel2027" || !getAllowedThemes().includes(settings.theme)) {
        settings.theme = "tet2027";
        settings.tet2027_auto_v1 = true;
        save();
      }
    } else {
      updateThemeScheduleNote();
    }
    document.documentElement.setAttribute("data-theme", settings.theme);
    const tc = document.querySelector('meta[name="theme-color"]');
    if (tc) tc.setAttribute("content", { default: "#0d1318", tet2027: "#1c0509", noel2027: "#070e17" }[settings.theme] || "#1c0509");
    const fxActive = Boolean(settings.fx && !settings.eco);
    document.body.classList.toggle("fx-off", !fxActive);
    syncEcoUi();
    document.querySelectorAll(".theme-chip").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.themeVal === settings.theme));
    });
    const copy = THEME_COPY[settings.theme] || THEME_COPY[getDefaultThemeName()];
    if (el.brandSeasonMark) el.brandSeasonMark.textContent = copy.brandSub;
    if (el.seasonBadge) el.seasonBadge.textContent = copy.badge;
    if (el.heroTitle && copy.heroTitleHtml) el.heroTitle.innerHTML = copy.heroTitleHtml;
    if (el.heroLead) el.heroLead.textContent = copy.lead;
    if (el.footGreeting) el.footGreeting.textContent = copy.footer;
    if (el.funIcon) el.funIcon.textContent = copy.funIcon;
    if (el.funActionLabel) el.funActionLabel.textContent = copy.funBtn;
    if (el.funToast) el.funToast.hidden = true;
    if (!job) document.title = copy.docTitle;
    el.fxToggleBtn.setAttribute("aria-pressed", String(fxActive));
    el.fxToggleLabel.textContent = fxActive ? "Hiệu ứng" : "Đã tắt";
    updateFunCountdown();

    clearTimeout(santaFlyKickTimer);
    clearInterval(santaAutoTimer);
    clearNoelCameos();
    clearTimeout(tetParadeKickTimer);
    clearInterval(tetParadeAutoTimer);
    clearTetCameos();

    if (settings.theme === "noel2027" && fxActive && !isTet2027EraActive()) {
      santaFlightTurn = 0;
      // Xuất hiện hiếm và tinh tế: lần đầu sau 15 giây, sau đó mỗi ~60 giây mới luân phiên 1 lượt
      santaFlyKickTimer = setTimeout(() => {
        if (!document.hidden && settings.theme === "noel2027" && settings.fx && !settings.eco && el.watch.hidden) {
          triggerNextNoelCameo();
        }
      }, 15000);
      santaAutoTimer = setInterval(() => {
        if (!document.hidden && settings.theme === "noel2027" && settings.fx && !settings.eco && el.watch.hidden) {
          triggerNextNoelCameo();
        }
      }, 60000);
    } else if (settings.theme === "tet2027" && fxActive) {
      // Đoàn Múa Lân Chúc Xuân Đinh Mùi 2027 diễu hành tinh tế trên trang chủ (lần đầu sau 10s, lặp lại mỗi 55s)
      tetParadeKickTimer = setTimeout(() => {
        if (!document.hidden && settings.theme === "tet2027" && settings.fx && !settings.eco && el.watch.hidden) {
          triggerTetLionParade();
        }
      }, 10000);
      tetParadeAutoTimer = setInterval(() => {
        if (!document.hidden && settings.theme === "tet2027" && settings.fx && !settings.eco && el.watch.hidden) {
          triggerTetLionParade();
        }
      }, 55000);
    }
    if (typeof syncFxLoopState === "function") syncFxLoopState();
  }

  // Tự động chuyển sang giao diện Tết 2027 & xoá Giáng Sinh đúng thời khắc 00:00 ngày 01/01/2027 (nếu người dùng đang mở sẵn trang qua Giao Thừa Dương Lịch)
  function scheduleTet2027AutoSwitch() {
    if (isTet2027EraActive()) {
      purgeNoelThemeForever();
      return;
    }
    const tick = () => {
      if (isTet2027EraActive()) {
        purgeNoelThemeForever();
        settings.theme = "tet2027";
        settings.tet2027_auto_v1 = true;
        save();
        applyTheme();
        resetFestiveParticles();
        if (typeof bumpFxActivity === "function") bumpFxActivity();
        if (el.watch.hidden && settings.fx && !settings.eco) {
          spawnTetFirework();
          setTimeout(() => spawnTetFirework(), 300);
          setTimeout(() => triggerTetLionParade(), 600);
        }
        return;
      }
      updateThemeScheduleNote();
      const rem = TET_AUTO_LAUNCH_MS - getEffectiveNowMs();
      const delay = Math.min(Math.max(1000, rem), 3600000);
      setTimeout(tick, delay);
    };
    const initialRem = TET_AUTO_LAUNCH_MS - getEffectiveNowMs();
    setTimeout(tick, Math.min(Math.max(1000, initialRem), 3600000));
  }
  scheduleTet2027AutoSwitch();

  document.querySelectorAll(".theme-chip").forEach((b) => {
    b.addEventListener("click", () => {
      const val = b.dataset.themeVal;
      const allowed = getAllowedThemes();
      settings.theme = allowed.includes(val) ? val : getDefaultThemeName();
      settings.theme_v3 = true;
      settings.theme_v4 = true;
      if (isTet2027EraActive()) settings.tet2027_auto_v1 = true;
      save();
      applyTheme();
      resetFestiveParticles();
      if (typeof bumpFxActivity === "function") bumpFxActivity();
    });
  });

  el.fxToggleBtn.addEventListener("click", () => {
    if (settings.eco) settings.eco = false;
    else settings.fx = !settings.fx;
    save();
    applyTheme();
    if (settings.fx && !settings.eco && typeof bumpFxActivity === "function") bumpFxActivity();
  });
  el.ecoToggleBtn?.addEventListener("click", toggleEcoMode);

  // Nút dán nhanh từ clipboard
  if (el.pasteUrlBtn) {
    let pasteResetTimer = null;
    el.pasteUrlBtn.addEventListener("click", async () => {
      clearTimeout(pasteResetTimer);
      try {
        const text = (await navigator.clipboard.readText()).trim();
        if (text) {
          el.input.value = text;
          el.input.focus();
          el.pasteUrlBtn.classList.add("ok");
          if (el.pasteUrlLabel) el.pasteUrlLabel.textContent = "Đã dán!";
          pasteResetTimer = setTimeout(() => {
            el.pasteUrlBtn.classList.remove("ok");
            if (el.pasteUrlLabel) el.pasteUrlLabel.textContent = "Dán link";
          }, 1800);
          return;
        }
      } catch { /* trình duyệt không cấp quyền đọc clipboard trực tiếp */ }
      el.input.focus();
      if (el.pasteUrlLabel) el.pasteUrlLabel.textContent = "Nhấn dán";
      pasteResetTimer = setTimeout(() => {
        if (el.pasteUrlLabel) el.pasteUrlLabel.textContent = "Dán link";
      }, 1800);
    });
  }

  // Các nút nền tảng tương tác (Web khác, YouTube, Bilibili, Facebook, TikTok, Douyin...)
  let formPulseTimer = null;
  document.querySelectorAll(".platform-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      document.querySelectorAll(".platform-pill.is-picked").forEach((p) => p.classList.remove("is-picked"));
      pill.classList.add("is-picked");
      if (pill.dataset.hint) el.input.placeholder = pill.dataset.hint;
      if (pill.dataset.platform === "AnyWeb" && typeof openWebGrabModal === "function") {
        const cur = (el.input.value || "").trim();
        openWebGrabModal({ url: /^https?:\/\//i.test(cur) ? cur : "", autoScan: /^https?:\/\//i.test(cur) });
        return;
      }
      el.form.classList.add("pulse-focus");
      clearTimeout(formPulseTimer);
      formPulseTimer = setTimeout(() => el.form.classList.remove("pulse-focus"), 900);
      el.input.focus();
    });
  });

  // Góc tương tác vui nhộn theo chủ đề (Rút Lì Xì + Múa Lân + Pháo Hoa 2027 / Gợi ý phim ngẫu nhiên / Mở Quà Noel trước 01/01/2027)
  if (el.funActionBtn) {
    el.funActionBtn.addEventListener("click", (ev) => {
      if (typeof bumpFxActivity === "function") bumpFxActivity();
      const rect = el.funActionBtn.getBoundingClientRect();
      const bx = rect.left + rect.width / 2;
      const by = rect.top + rect.height / 2;

      if (settings.theme === "tet2027") {
        let idx = Math.floor(Math.random() * TET_WISHES.length);
        if (idx === lastFunIdx) idx = (idx + 1) % TET_WISHES.length;
        lastFunIdx = idx;
        el.funToast.innerHTML = `<span>${escapeHtml(TET_WISHES[idx])}</span>`;
        el.funToast.hidden = false;
        triggerTetLionParade();
        spawnTetFirework(bx, Math.max(90, by - 120));
        setTimeout(() => spawnTetFirework(), 240);
        setTimeout(() => spawnTetFirework(), 520);
        return;
      }

      if (settings.theme === "noel2027" && !isTet2027EraActive()) {
        let idx = Math.floor(Math.random() * NOEL_GIFTS.length);
        if (idx === lastFunIdx) idx = (idx + 1) % NOEL_GIFTS.length;
        lastFunIdx = idx;
        el.funToast.innerHTML = `<span>${escapeHtml(NOEL_GIFTS[idx])}</span>`;
        el.funToast.hidden = false;
        triggerNextNoelCameo();
        spawnBurstAt(bx, by);
        spawnNoelComet();
        if (typeof spawnFallingGift === "function") {
          spawnFallingGift();
        }
        return;
      }

      // Chủ đề Mặc định mới: gợi ý phim & giọng thuyết minh thú vị kèm nút Xem thử 1 chạm
      let idx = Math.floor(Math.random() * RANDOM_PICKS.length);
      if (idx === lastFunIdx) idx = (idx + 1) % RANDOM_PICKS.length;
      lastFunIdx = idx;
      const pick = RANDOM_PICKS[idx];
      el.funToast.innerHTML = `<span>✨ <strong>${escapeHtml(pick.title)}</strong> — ${escapeHtml(pick.note)}</span>`
        + `<button type="button" class="fun-toast-launch">Xem thử ngay →</button>`;
      el.funToast.hidden = false;
      spawnBurstAt(bx, by);
      el.funToast.querySelector(".fun-toast-launch")?.addEventListener("click", () => {
        ensureAudioContext(true);
        settings.voice = pick.voice;
        if (pick.ai_voice) settings.ai_voice = pick.ai_voice;
        save();
        renderSettings();
        el.input.value = pick.url;
        createJob(pick.url, {
          title: pick.title,
          thumbnail: pick.thumbnail,
          extractor: pick.extractor,
        });
      });
    });
  }

  setInterval(() => {
    if (!document.hidden && el.watch.hidden && !settings.eco) updateFunCountdown();
  }, IS_MOBILE_DEVICE ? 2000 : 1000);

  // Canvas hiệu ứng riêng cho cả 3 chủ đề (chỉ chạy theo nhu cầu trên trang chủ, tắt hẳn rAF khi xem phim / ẩn tab / nhàn rỗi → chống nóng máy tối đa):
  // - Mặc định mới: bokeh san hô / hổ phách / bạc hà + sao 4 cánh + nút Play mini bay bổng
  // - Tết 2027 Việt Nam: hoa mai vàng 5 cánh + cánh đào hồng + bao lì xì mini + pháo hoa hoàng kim
  // - Giáng Sinh hoạt hoạ: tuyết pha lê 6 nhánh + bông tuyết mịn + sao băng đêm đông
  const fxCtx = el.festiveCanvas ? el.festiveCanvas.getContext("2d") : null;
  let fxParticles = [];
  let fxSparks = [];
  let fxComets = [];
  let fxGifts = [];
  let fxW = 0, fxH = 0, lastBurstAt = 0, lastCometAt = 0, lastGiftAt = 0;
  let fxRafId = 0;
  let fxIdleTimer = null;
  let fxIdlePaused = false;

  function resizeFestiveCanvas() {
    if (!el.festiveCanvas) return;
    // Trên điện thoại ép DPR = 1 (giảm 4 lần số điểm ảnh vẽ mỗi khung hình → mát máy rõ rệt!)
    const dpr = IS_MOBILE_DEVICE ? 1 : Math.min(window.devicePixelRatio || 1, 1.5);
    fxW = window.innerWidth;
    fxH = window.innerHeight;
    el.festiveCanvas.width = Math.floor(fxW * dpr);
    el.festiveCanvas.height = Math.floor(fxH * dpr);
    if (fxCtx) fxCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function spawnParticle(randomY = false) {
    if (settings.theme === "default") {
      const roll = Math.random();
      const kind = roll < 0.24 ? "spark4" : roll < 0.36 ? "play" : "orb";
      const palette = [
        `rgba(255, 130, 92, ${(0.22 + Math.random() * 0.34).toFixed(2)})`,
        `rgba(255, 200, 86, ${(0.22 + Math.random() * 0.34).toFixed(2)})`,
        `rgba(45, 226, 182, ${(0.22 + Math.random() * 0.32).toFixed(2)})`,
      ];
      return {
        kind,
        color: palette[Math.floor(Math.random() * palette.length)],
        x: Math.random() * (fxW || 1200),
        y: randomY ? Math.random() * (fxH || 800) : (fxH || 800) + 18,
        r: kind === "spark4" ? (3.8 + Math.random() * 3.8) : kind === "play" ? (4.4 + Math.random() * 2.8) : (2.0 + Math.random() * 3.2),
        vy: -(0.28 + Math.random() * 0.56),
        vx: -0.22 + Math.random() * 0.44,
        phase: Math.random() * Math.PI * 2,
        spin: (Math.random() - 0.5) * 0.02,
        angle: Math.random() * Math.PI * 2,
      };
    }

    if (settings.theme === "noel2027") {
      // Bông tuyết nhỏ mịn & tinh thể tuyết 6 cánh rơi dịu nhẹ khắp toàn trang web
      const crystal = Math.random() < 0.34;
      return {
        kind: crystal ? "crystal" : "snowdot",
        color: crystal
          ? `rgba(235, 250, 255, ${(0.36 + Math.random() * 0.36).toFixed(2)})`
          : (Math.random() < 0.82
            ? `rgba(255, 255, 255, ${(0.32 + Math.random() * 0.40).toFixed(2)})`
            : `rgba(186, 238, 255, ${(0.28 + Math.random() * 0.34).toFixed(2)})`),
        x: Math.random() * (fxW || 1200),
        y: randomY ? Math.random() * (fxH || 800) : -14,
        r: crystal ? (2.4 + Math.random() * 2.6) : (1.0 + Math.random() * 1.8),
        vy: 0.32 + Math.random() * 0.62,
        vx: -0.22 + Math.random() * 0.44,
        phase: Math.random() * Math.PI * 2,
        spin: (Math.random() - 0.5) * 0.022,
        angle: Math.random() * Math.PI * 2,
      };
    }

    // Tết Nguyên Đán Đinh Mùi 2027: hoa mai vàng 5 cánh + hoa đào hồng 5 cánh + cánh hoa + bao lì xì + đèn trời bay lên
    const roll = Math.random();
    const kind = roll < 0.28 ? "mai" : roll < 0.50 ? "dao" : roll < 0.72 ? "petal" : roll < 0.83 ? "lixi" : roll < 0.92 ? "lantern" : "gold";
    const isLantern = kind === "lantern";
    return {
      kind,
      color: kind === "mai"
        ? `rgba(255, 214, 78, ${(0.52 + Math.random() * 0.38).toFixed(2)})`
        : kind === "dao"
          ? `rgba(255, 152, 184, ${(0.52 + Math.random() * 0.36).toFixed(2)})`
          : kind === "petal"
            ? `rgba(255, 174, 198, ${(0.38 + Math.random() * 0.38).toFixed(2)})`
            : kind === "lixi"
              ? `rgba(226, 36, 56, ${(0.68 + Math.random() * 0.26).toFixed(2)})`
              : isLantern
                ? `rgba(255, 168, 56, ${(0.58 + Math.random() * 0.28).toFixed(2)})`
                : `rgba(255, 232, 134, ${(0.42 + Math.random() * 0.42).toFixed(2)})`,
      x: Math.random() * (fxW || 1200),
      y: randomY ? Math.random() * (fxH || 800) : (isLantern ? (fxH || 800) + 22 : -18),
      r: kind === "mai" || kind === "dao"
        ? (4.6 + Math.random() * 3.4)
        : kind === "lixi"
          ? (5.2 + Math.random() * 2.4)
          : isLantern
            ? (6.4 + Math.random() * 2.8)
            : kind === "petal"
              ? (3.6 + Math.random() * 3.0)
              : (1.6 + Math.random() * 2.2),
      vy: isLantern ? -(0.34 + Math.random() * 0.36) : (0.38 + Math.random() * 0.78),
      vx: isLantern ? (-0.14 + Math.random() * 0.28) : (-0.30 + Math.random() * 0.60),
      phase: Math.random() * Math.PI * 2,
      spin: isLantern ? 0 : (Math.random() - 0.5) * 0.032,
      angle: isLantern ? 0 : Math.random() * Math.PI * 2,
    };
  }

  function spawnTetFirework(customX, customY) {
    const cx = Number.isFinite(customX) ? customX : (0.14 + Math.random() * 0.72) * (fxW || 1200);
    const cy = Number.isFinite(customY) ? customY : (0.09 + Math.random() * 0.28) * (fxH || 800);
    const palettes = [
      [44, 24],
      [352, 44],
      [338, 48],
      [46, 152],
    ];
    const [hueOuter, hueInner] = palettes[Math.floor(Math.random() * palettes.length)];
    const outerN = IS_MOBILE_DEVICE ? 16 : 22;
    for (let k = 0; k < outerN; k++) {
      const a = (Math.PI * 2 * k) / outerN + (Math.random() - 0.5) * 0.14;
      const sp = 1.2 + Math.random() * 1.9;
      fxSparks.push({
        x: cx, y: cy, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp,
        life: 1.0, decay: 0.014 + Math.random() * 0.009, hue: hueOuter,
      });
    }
    const innerN = IS_MOBILE_DEVICE ? 8 : 12;
    for (let k = 0; k < innerN; k++) {
      const a = (Math.PI * 2 * k) / innerN + 0.15;
      const sp = 0.55 + Math.random() * 0.85;
      fxSparks.push({
        x: cx, y: cy, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp,
        life: 0.95, decay: 0.017 + Math.random() * 0.01, hue: hueInner,
      });
    }
  }

  function spawnBurstAt(cx, cy) {
    if (!settings.fx || !el.watch.hidden) return;
    const hues = settings.theme === "noel2027"
      ? [192, 46, 156, 352]
      : settings.theme === "tet2027"
        ? [44, 352, 26]
        : [16, 36, 166];
    const n = 14;
    for (let k = 0; k < n; k++) {
      const a = (Math.PI * 2 * k) / n + (Math.random() - 0.5) * 0.2;
      const sp = 0.9 + Math.random() * 2.1;
      fxSparks.push({
        x: cx, y: cy, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp,
        life: 1.0, decay: 0.02 + Math.random() * 0.012,
        hue: hues[k % hues.length],
      });
    }
  }

  function spawnNoelComet() {
    fxComets.push({
      x: (0.12 + Math.random() * 0.52) * (fxW || 1200),
      y: 72 + Math.random() * 110,
      vx: 6.2 + Math.random() * 3.8,
      vy: 1.5 + Math.random() * 1.4,
      life: 1.0,
      decay: 0.024,
    });
  }

  // Chạm vào khoảng trống trên trang chủ để tạo tia sáng vui nhộn theo chủ đề
  if (el.hero) {
    el.hero.addEventListener("pointerdown", (e) => {
      if (!settings.fx || settings.eco || !el.watch.hidden) return;
      bumpFxActivity();
      if (e.target.closest("button, a, input, select, textarea, label, .settings, .url-bar, .upload-dropbar, .recent-strip, .fun-strip")) return;
      spawnBurstAt(e.clientX, e.clientY);
    }, { passive: true });
  }

  const GIFT_STYLES = [
    // 0: Hộp vuông đỏ thẫm ruy băng vàng kim
    { shape: "square", body: "#e11d48", lid: "#f43f5e", ribbon: "#ffd24c", pattern: "none", parachute: false },
    // 1: Hộp cao xanh lá thông ruy băng đỏ tươi
    { shape: "tall", body: "#059669", lid: "#10b981", ribbon: "#ff4d6d", pattern: "none", parachute: false },
    // 2: Hộp chữ nhật ngang sọc kẹo gậy đỏ trắng
    { shape: "wide", body: "#fff7f7", lid: "#e11d48", ribbon: "#fbbf24", pattern: "stripes", parachute: false },
    // 3: Hộp xanh da trời chấm bi tuyết & ngôi sao
    { shape: "square", body: "#2563eb", lid: "#38bdf8", ribbon: "#ffffff", pattern: "dots", parachute: false },
    // 4: Hộp vàng hoàng kim có dù tuyết mini bay lơ lửng
    { shape: "tall", body: "#f59e0b", lid: "#fbbf24", ribbon: "#dc2626", pattern: "none", parachute: true },
    // 5: Hộp tím hồng pastel lấp lánh có dù tuyết mini
    { shape: "wide", body: "#9333ea", lid: "#ec4899", ribbon: "#fef08a", pattern: "dots", parachute: true },
  ];

  function spawnFallingGift(customX, customY) {
    if (fxGifts.length >= 2) return;
    const style = GIFT_STYLES[Math.floor(Math.random() * GIFT_STYLES.length)];
    const base = IS_MOBILE_DEVICE ? (15 + Math.random() * 5) : (18 + Math.random() * 7);
    const w = style.shape === "wide" ? base * 1.32 : style.shape === "tall" ? base * 0.86 : base;
    const h = style.shape === "tall" ? base * 1.28 : style.shape === "wide" ? base * 0.84 : base;
    fxGifts.push({
      style,
      w,
      h,
      x: Number.isFinite(customX) ? customX : (0.08 + Math.random() * 0.84) * (fxW || 1000),
      y: Number.isFinite(customY) ? customY : -32,
      vy: style.parachute ? (0.58 + Math.random() * 0.34) : (0.85 + Math.random() * 0.55),
      vx: -0.18 + Math.random() * 0.36,
      phase: Math.random() * Math.PI * 2,
      swayAmp: style.parachute ? 0.65 : 0.42,
      tiltAmp: style.parachute ? 0.14 : 0.24,
    });
  }

  function drawGiftBox(ctx, g) {
    const { style, w, h } = g;
    const hw = w / 2, hh = h / 2;

    // Dù tuyết mini phía trên hộp quà (với các mẫu quà có dù)
    if (style.parachute) {
      const py = -hh - 17;
      const pr = Math.max(hw + 4, 12);
      ctx.strokeStyle = "rgba(255,255,255,0.65)";
      ctx.lineWidth = 0.9;
      ctx.beginPath();
      ctx.moveTo(-pr * 0.78, py + 2); ctx.lineTo(-hw * 0.6, -hh);
      ctx.moveTo(0, py + 2); ctx.lineTo(0, -hh);
      ctx.moveTo(pr * 0.78, py + 2); ctx.lineTo(hw * 0.6, -hh);
      ctx.stroke();
      ctx.fillStyle = "rgba(255, 250, 240, 0.92)";
      ctx.beginPath();
      ctx.arc(0, py + 2, pr, Math.PI, 0);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = style.body;
      ctx.beginPath();
      ctx.arc(0, py + 2, pr, Math.PI * 1.32, Math.PI * 1.68);
      ctx.lineTo(0, py + 2);
      ctx.closePath();
      ctx.fill();
    }

    // Thân hộp quà
    ctx.fillStyle = style.body;
    ctx.beginPath();
    ctx.roundRect ? ctx.roundRect(-hw, -hh, w, h, 3) : ctx.rect(-hw, -hh, w, h);
    ctx.fill();

    // Họa tiết riêng cho từng dạng hộp (sọc chéo kẹo gậy / chấm bi tuyết)
    if (style.pattern === "stripes") {
      ctx.save();
      ctx.beginPath();
      ctx.rect(-hw, -hh, w, h);
      ctx.clip();
      ctx.strokeStyle = "#e11d48";
      ctx.lineWidth = 2.6;
      for (let s = -w; s < w * 1.5; s += 6.5) {
        ctx.beginPath();
        ctx.moveTo(-hw + s, -hh);
        ctx.lineTo(-hw + s - h, hh);
        ctx.stroke();
      }
      ctx.restore();
    } else if (style.pattern === "dots") {
      ctx.fillStyle = "rgba(255,255,255,0.62)";
      const pts = [[-hw * 0.55, -hh * 0.2], [hw * 0.55, -hh * 0.2], [-hw * 0.52, hh * 0.45], [hw * 0.52, hh * 0.45]];
      for (const [dx, dy] of pts) {
        ctx.beginPath();
        ctx.arc(dx, dy, 1.4, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // Nắp hộp hơi nhô ra hai bên
    const lidH = Math.max(4, h * 0.25);
    ctx.fillStyle = style.lid;
    ctx.beginPath();
    ctx.roundRect ? ctx.roundRect(-hw - 1.5, -hh - 1.5, w + 3, lidH, 2.2) : ctx.rect(-hw - 1.5, -hh - 1.5, w + 3, lidH);
    ctx.fill();

    // Dải ruy băng chữ thập
    const rw = Math.max(2.6, Math.min(w, h) * 0.19);
    ctx.fillStyle = style.ribbon;
    ctx.fillRect(-rw / 2, -hh - 1.5, rw, h + 1.5);
    ctx.fillRect(-hw, -rw / 2 + 1.5, w, rw);

    // Nơ ruy băng 2 cánh trên đỉnh nắp
    ctx.strokeStyle = style.ribbon;
    ctx.lineWidth = 1.9;
    ctx.beginPath();
    ctx.ellipse(-3.6, -hh - 4.2, 3.6, 2.2, -0.35, 0, Math.PI * 2);
    ctx.ellipse(3.6, -hh - 4.2, 3.6, 2.2, 0.35, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = style.ribbon;
    ctx.beginPath();
    ctx.arc(0, -hh - 2.6, 1.8, 0, Math.PI * 2);
    ctx.fill();
  }

  function resetFestiveParticles() {
    const isNoel = settings.theme === "noel2027";
    const count = isNoel
      ? (IS_MOBILE_DEVICE ? 20 : (window.innerWidth < 1100 ? 32 : 44))
      : (IS_MOBILE_DEVICE ? 14 : (window.innerWidth < 1100 ? 24 : 36));
    fxParticles = Array.from({ length: count }, () => spawnParticle(true));
    fxSparks = [];
    fxComets = [];
    fxGifts = [];
    const nowTs = (typeof performance !== "undefined" && performance.now) ? performance.now() : Date.now();
    lastGiftAt = nowTs;
    lastCometAt = nowTs;
  }

  function drawSnowCrystal(ctx, r) {
    ctx.lineWidth = 1.05;
    ctx.beginPath();
    for (let k = 0; k < 3; k++) {
      const a = (k * Math.PI) / 3;
      const dx = Math.cos(a) * r, dy = Math.sin(a) * r;
      ctx.moveTo(-dx, -dy); ctx.lineTo(dx, dy);
    }
    ctx.stroke();
  }

  function drawFourStar(ctx, r) {
    ctx.beginPath();
    for (let k = 0; k < 8; k++) {
      const rad = k % 2 === 0 ? r : r * 0.32;
      const a = (k * Math.PI) / 4;
      const px = Math.cos(a) * rad, py = Math.sin(a) * rad;
      if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fill();
  }

  function drawMiniPlay(ctx, r) {
    ctx.beginPath();
    ctx.moveTo(-r * 0.55, -r * 0.72);
    ctx.lineTo(r * 0.85, 0);
    ctx.lineTo(-r * 0.55, r * 0.72);
    ctx.closePath();
    ctx.fill();
  }

  function drawMiniLiXi(ctx, r) {
    const w = r * 1.15, h = r * 1.55;
    ctx.fillRect(-w / 2, -h / 2, w, h);
    ctx.strokeStyle = "rgba(255, 224, 110, 0.88)";
    ctx.lineWidth = 0.9;
    ctx.strokeRect(-w / 2, -h / 2, w, h);
    ctx.fillStyle = "rgba(255, 218, 92, 0.92)";
    ctx.beginPath();
    ctx.arc(0, -h * 0.08, r * 0.25, 0, Math.PI * 2);
    ctx.fill();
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
    ctx.fillStyle = "rgba(220, 42, 58, 0.85)";
    ctx.beginPath();
    ctx.arc(0, 0, r * 0.26, 0, Math.PI * 2);
    ctx.fill();
  }

  function drawDaoBlossom(ctx, r) {
    const pr = r * 0.44;
    const d = r * 0.52;
    for (let k = 0; k < 5; k++) {
      const a = (k * Math.PI * 2) / 5;
      ctx.beginPath();
      ctx.arc(Math.cos(a) * d, Math.sin(a) * d, pr, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = "rgba(255, 214, 78, 0.92)";
    ctx.beginPath();
    ctx.arc(0, 0, r * 0.26, 0, Math.PI * 2);
    ctx.fill();
  }

  function drawSkyLantern(ctx, r) {
    const w = r * 1.15;
    const h = r * 1.45;
    const grad = ctx.createRadialGradient(0, h * 0.15, r * 0.15, 0, 0, h * 0.85);
    grad.addColorStop(0, "rgba(255, 244, 178, 0.92)");
    grad.addColorStop(0.55, "rgba(255, 134, 48, 0.72)");
    grad.addColorStop(1, "rgba(196, 26, 46, 0.58)");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.moveTo(-w * 0.52, -h * 0.42);
    ctx.quadraticCurveTo(0, -h * 0.68, w * 0.52, -h * 0.42);
    ctx.lineTo(w * 0.36, h * 0.44);
    ctx.lineTo(-w * 0.36, h * 0.44);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(255, 224, 120, 0.65)";
    ctx.lineWidth = 0.8;
    ctx.stroke();
    ctx.fillStyle = "rgba(255, 240, 150, 0.95)";
    ctx.beginPath();
    ctx.arc(0, h * 0.34, r * 0.16, 0, Math.PI * 2);
    ctx.fill();
  }

  let lastFxFrame = 0;
  let fxBootReady = false;
  function shouldRunFxLoop() {
    if (!fxBootReady || !fxCtx || !settings.fx || settings.eco || document.hidden) return false;
    if (typeof isAnyFs === "function" && isAnyFs()) return false;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return false;
    // Ở giao diện Noel: bông tuyết nhỏ rơi dịu nhẹ xuyên suốt toàn web (kể cả khi đang ở trang xem phim không toàn màn hình)
    if (settings.theme === "noel2027" && !isTet2027EraActive()) return true;
    if (!el.watch.hidden || fxIdlePaused) return false;
    return true;
  }

  function stopFxLoop(clearCanvas = false) {
    if (fxRafId) {
      cancelAnimationFrame(fxRafId);
      fxRafId = 0;
    }
    if (clearCanvas && fxCtx) fxCtx.clearRect(0, 0, fxW, fxH);
  }

  function fxLoopFrame(now) {
    fxRafId = 0;
    if (!shouldRunFxLoop()) {
      if (fxCtx && (!settings.fx || settings.eco || (settings.theme !== "noel2027" && !el.watch.hidden))) fxCtx.clearRect(0, 0, fxW, fxH);
      return;
    }
    stepFestiveCanvas(now);
    fxRafId = requestAnimationFrame(fxLoopFrame);
  }

  function syncFxLoopState() {
    if (shouldRunFxLoop()) {
      if (!fxRafId) fxRafId = requestAnimationFrame(fxLoopFrame);
    } else {
      stopFxLoop(!settings.fx || settings.eco || (settings.theme !== "noel2027" && !el.watch.hidden));
    }
  }

  function bumpFxActivity() {
    fxIdlePaused = false;
    clearTimeout(fxIdleTimer);
    if (settings.fx && !settings.eco && !document.hidden) {
      syncFxLoopState();
      if (settings.theme !== "noel2027" && el.watch.hidden) {
        // Tự nghỉ vẽ Canvas khi người dùng không chạm màn hình ở các chủ đề khác
        fxIdleTimer = setTimeout(() => {
          fxIdlePaused = true;
          stopFxLoop(false);
        }, IS_MOBILE_DEVICE ? 15000 : 45000);
      }
    }
  }

  function stepFestiveCanvas(now = 0) {
    if (!fxCtx) return;
    // Giới hạn 20fps trên điện thoại (50ms) và 30fps trên máy tính (33ms) — hiệu ứng mượt mà vẫn mát máy
    const minInterval = IS_MOBILE_DEVICE ? 50 : 33;
    if (now - lastFxFrame < minInterval) return;
    lastFxFrame = now;
    fxCtx.clearRect(0, 0, fxW, fxH);

    for (let i = 0; i < fxParticles.length; i++) {
      const p = fxParticles[i];
      p.phase += 0.022;
      p.y += p.vy * (IS_MOBILE_DEVICE ? 1.35 : 1.15);
      p.x += p.vx + Math.sin(p.phase) * 0.36;
      p.angle += p.spin;
      const outOfBounds = p.vy >= 0
        ? (p.y > fxH + 24 || p.x < -30 || p.x > fxW + 30)
        : (p.y < -28 || p.x < -30 || p.x > fxW + 30);
      if (outOfBounds) {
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
      } else if (p.kind === "dao") {
        drawDaoBlossom(fxCtx, p.r);
      } else if (p.kind === "lantern") {
        drawSkyLantern(fxCtx, p.r);
      } else if (p.kind === "lixi") {
        drawMiniLiXi(fxCtx, p.r);
      } else if (p.kind === "spark4") {
        drawFourStar(fxCtx, p.r);
      } else if (p.kind === "play") {
        drawMiniPlay(fxCtx, p.r);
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

    // Pháo hoa ánh kim cho chủ đề Tết 2027 & các tia sáng tương tác trên cả 3 chủ đề
    if (settings.theme === "tet2027" && el.watch.hidden && now - lastBurstAt > (IS_MOBILE_DEVICE ? 5200 : 3800)) {
      lastBurstAt = now;
      spawnTetFirework();
    }
    for (let i = fxSparks.length - 1; i >= 0; i--) {
      const s = fxSparks[i];
      s.x += s.vx; s.y += s.vy; s.vy += 0.025; s.vx *= 0.985;
      s.life -= s.decay;
      if (s.life <= 0) { fxSparks.splice(i, 1); continue; }
      fxCtx.fillStyle = `hsla(${s.hue}, 100%, 68%, ${(s.life * 0.72).toFixed(2)})`;
      fxCtx.beginPath();
      fxCtx.arc(s.x, s.y, 2.0 * s.life + 0.6, 0, Math.PI * 2);
      fxCtx.fill();
    }

    // Hộp quà Giáng Sinh nhiều dạng rơi thi thoảng hiếm khi & sao băng nhẹ trên bầu trời đêm Noel (tự xoá từ 01/01/2027)
    if (settings.theme === "noel2027" && !isTet2027EraActive() && el.watch.hidden) {
      if (now - lastGiftAt > (IS_MOBILE_DEVICE ? 46000 : 36000)) {
        lastGiftAt = now;
        spawnFallingGift();
      }
      for (let i = fxGifts.length - 1; i >= 0; i--) {
        const g = fxGifts[i];
        g.phase += 0.036;
        g.y += g.vy * (IS_MOBILE_DEVICE ? 1.25 : 1.05);
        g.x += g.vx + Math.sin(g.phase) * g.swayAmp;
        if (g.y > fxH + 46 || g.x < -50 || g.x > fxW + 50) {
          fxGifts.splice(i, 1);
          continue;
        }
        fxCtx.save();
        fxCtx.translate(g.x, g.y);
        fxCtx.rotate(Math.sin(g.phase) * g.tiltAmp);
        drawGiftBox(fxCtx, g);
        fxCtx.restore();
      }

      if (now - lastCometAt > (IS_MOBILE_DEVICE ? 18000 : 14000)) {
        lastCometAt = now;
        spawnNoelComet();
      }
      for (let i = fxComets.length - 1; i >= 0; i--) {
        const c = fxComets[i];
        c.x += c.vx; c.y += c.vy; c.life -= c.decay;
        if (c.life <= 0 || c.x > fxW + 60) { fxComets.splice(i, 1); continue; }
        const grad = fxCtx.createLinearGradient(c.x, c.y, c.x - c.vx * 7, c.y - c.vy * 7);
        grad.addColorStop(0, `rgba(255, 245, 190, ${(c.life * 0.92).toFixed(2)})`);
        grad.addColorStop(1, "rgba(130, 236, 255, 0)");
        fxCtx.strokeStyle = grad;
        fxCtx.lineWidth = 2.1;
        fxCtx.lineCap = "round";
        fxCtx.beginPath();
        fxCtx.moveTo(c.x, c.y);
        fxCtx.lineTo(c.x - c.vx * 7, c.y - c.vy * 7);
        fxCtx.stroke();
      }
    }
  }
  window.addEventListener("resize", () => {
    resizeFestiveCanvas();
    resetFestiveParticles();
    if (el.player.classList.contains("fs-rotated")) syncRotatedDimensions();
    if (typeof syncAutoFsFill === "function") syncAutoFsFill();
    if (typeof rebuildDisplayCues === "function" && cues.length) rebuildDisplayCues();
  }, { passive: true });
  window.visualViewport?.addEventListener?.("resize", () => {
    if (el.player.classList.contains("fs-rotated")) syncRotatedDimensions();
    if (typeof syncAutoFsFill === "function") syncAutoFsFill();
  }, { passive: true });

  // ---------------- job, YouTube IFrame Player API & dual-audio state ----------------
  let job = null, cues = [], hls = null, pollTimer = null, started = false, lastCueKey = null, activeIdx = -1;
  let lastStatus = null;
  let pendingSeekTime = 0;         // mốc cần tua tới theo thời gian cục bộ của player (giây)
  let pendingResumeOrigTarget = 0; // mốc thời gian gốc (s) để tự bù nếu backend hạ time_offset về 0
  let pendingResumePaused = false; // true = mở lại xong tua đúng mốc cũ rồi DỪNG YÊN (không tự phát)
  let userExplicitlyPaused = false;// true CHỈ khi người dùng tự bấm tạm dừng (không nhầm khi buffering/ended/iOS background)
  let lastPlayingAt = 0;           // thời điểm gần nhất video thực sự đang phát mượt
  let jobFallbackInfo = null;      // giữ tên phim/ảnh bìa/nguồn cũ khi nối tiếp phiên (tránh nháy "Đang lấy thông tin…")
  let programmaticSeekUntil = 0;   // phân biệt tua tự động của app vs người dùng kéo thanh tua
  let lastVideoEvictReloadAt = 0;  // chống gọi el.video.load() 2 lần liên tiếp khi quay lại từ app khác trên iPhone
  let lostWaitDebounceTimer = null;// trì hoãn kiểm tra hết đệm khi serverSessionLost
  let lastKnownPlayerTime = 0;     // mốc giây cục bộ mới nhất đã xác nhận (chống iOS reset về 0 ở nền)
  let waitingForBuffer = false;    // true = video đang tự tạm dừng chờ AI dịch xong đoạn kế tiếp
  let internalBufferPause = false; // phân biệt pause tự động chờ dịch vs người dùng bấm dừng thủ công
  let recoveryItem = null;
  let dubMuted = false, origSpeechMuted = false, origMuted = false;
  let jobOrigOverride = null;
  let playerReadyTimer = null;

  // YouTube official IFrame Player API state
  let ytPlayer = null, ytReady = false, ytPlaying = false, ytApiPromise = null;

  let audioCtx = null, mediaElSource = null, origGain = null, origSpeechGain = null, dubGain = null, masterScale = null;
  let usingNativeHls = false, mediaTapReady = false;
  const voiceBuffers = new Map();       // segIdx -> AudioBuffer (GIỮ NGUYÊN đang phát khi tải giọng mới, không bao giờ ghi đè bằng "loading"!)
  const voiceBufferKeys = new Map();    // segIdx -> stemKey (vf|ver) đã gắn vào voiceBuffers
  const voiceDecodedCache = new Map();  // stemKey -> AudioBuffer (cache RAM đổi qua lại giữa các giọng 0ms!)
  const bgBuffers = new Map();          // segIdx -> AudioBuffer (âm thanh nền + nhạc hát gốc nguyên bản)
  const speechBuffers = new Map();      // segIdx -> AudioBuffer (giọng nói gốc đã tách riêng)
  const loadingStems = new Set();       // tập các stemKey đang tải
  let activeVoiceNode = null, activeVoiceSeg = -1, activeVoiceKey = "", activeVoiceCtxStart = 0, activeVoiceVideoAnchor = 0, activeVoiceRate = 1;
  let activeBgNode = null, activeBgSeg = -1, activeBgCtxStart = 0, activeBgVideoAnchor = 0, activeBgRate = 1;
  let activeSpeechNode = null, activeSpeechSeg = -1, activeSpeechCtxStart = 0, activeSpeechVideoAnchor = 0, activeSpeechRate = 1;
  let finishedVoiceSeg = -1, finishedVoiceKey = "", finishedBgSeg = -1, finishedSpeechSeg = -1;
  let lastDriftResyncAt = 0;
  let hiddenSinceAt = 0, lastAwayMs = 0;
  let audioCtxClockVal = 0, audioCtxClockAt = 0, lastAudioRecreateAt = 0;
  let lastAutoResumeAt = 0, gestureRecreateTimer = null, interruptedGestureCount = 0;
  let appMutedVideo = false, appMuteGuardUntil = 0, appWantedVideoMuted = false, userNativeMuted = false, iosPreferNativeUnmuted = false;

  let previewAudio = null, previewBtnActive = null;

  // Khi tự nối tiếp giữa chừng: chỉ lùi nhẹ 2 giây so với mốc đang xem để phân đoạn ĐẦU TIÊN (8s)
  // bao trùm ngay mốc hiện tại với ~6s phát mượt tức thì (không dịch lại từ đầu, không nhảy cóc nhiều lần!)
  function computeSafeResumeStartAt(origTime) {
    const t = Math.max(0, Number(origTime || 0));
    return t > 12 ? Math.max(0, Math.floor(t - 2)) : 0;
  }

  function isActivelyWatchingNow() {
    if (userExplicitlyPaused) return false;
    if (isPlayerPlaying() || waitingForBuffer) return true;
    return lastPlayingAt > 0 && (Date.now() - lastPlayingAt) < 15000;
  }

  function recoverIosEvictedVideoIfNeeded() {
    if (!job || !started || isYtMode() || lastKnownPlayerTime <= 1.2) return false;
    if (isPlayerPlaying()) return false;
    const now = Date.now();
    if (now - lastVideoEvictReloadAt < 3000) return false;
    const curNow = Number(el.video.currentTime) || 0;
    const evicted = el.video.readyState === 0 || (curNow < 1.0 && lastKnownPlayerTime > 2.5 && el.video.paused);
    if (!evicted) return false;
    lastVideoEvictReloadAt = now;
    if (serverSessionLost) {
      resumeLostServerSession(null, { force: false });
      return true;
    }
    pendingSeekTime = lastKnownPlayerTime;
    pendingResumeOrigTarget = getJobTimeOffset(job) + lastKnownPlayerTime;
    if (userExplicitlyPaused || pendingResumePaused) pendingResumePaused = true;
    if (el.video.readyState === 0) {
      if (usingNativeHls) {
        el.video.src = api(job.playlist);
        el.video.load();
      } else if (hls) {
        try { hls.startLoad(lastKnownPlayerTime); } catch { /* ignore */ }
        applyPendingSeekIfReady();
      }
    } else {
      applyPendingSeekIfReady();
    }
    return true;
  }

  function setBufferWait(on, msg) {
    waitingForBuffer = Boolean(on);
    if (el.bufferWaitPill) {
      el.bufferWaitPill.hidden = !waitingForBuffer;
      if (msg && el.bufferWaitText) el.bufferWaitText.textContent = msg;
    }
  }

  function getJobTimeOffset(j = job) {
    return Number((j && j.time_offset) || 0);
  }

  function getOriginalPublishedDuration(j = job) {
    if (!j) return 0;
    if (j.player_mode === "youtube") return Number(j.published_duration || 0);
    return getJobTimeOffset(j) + Number(j.published_duration || 0);
  }

  function getSeekableEnd() {
    if (isYtMode()) return Number(job?.info?.duration || job?.published_duration || 999999);
    let end = 0;
    try {
      const sk = el.video.seekable;
      if (sk && sk.length > 0) end = sk.end(sk.length - 1);
    } catch { /* ignore */ }
    if (!end && Number.isFinite(el.video.duration) && el.video.duration > 0) end = el.video.duration;
    return end;
  }

  function getPlayableBgAhead() {
    if (!job || !hasLegacySilentTrack()) return 999;
    const segs = job.segments_audio || [];
    const t = getPlayerTime();
    const k0 = findAudioSegmentIndex(segs, t);
    if (k0 < 0) return 0;
    let endT = t;
    for (let k = k0; k < segs.length; k++) {
      const s = segs[k];
      if (s.bg === false) {
        endT = Math.max(endT, Number(s.start || 0) + Number(s.dur || 0));
        continue;
      }
      const bBuf = bgBuffers.get(s.i);
      if (!(bBuf instanceof AudioBuffer)) break;
      endT = Math.max(endT, Number(s.start || 0) + Math.min(Number(s.dur || bBuf.duration), bBuf.duration));
    }
    return Math.max(0, endT - t);
  }

  function getBufferedAhead() {
    if (isYtMode()) return 999;
    const t = getPlayerTime();
    let hasRanges = false;
    let bestAhead = 0;
    try {
      const bf = el.video.buffered;
      if (bf && bf.length > 0) {
        hasRanges = true;
        for (let i = 0; i < bf.length; i++) {
          if (t >= bf.start(i) - 0.5 && t <= bf.end(i) + 0.5) {
            bestAhead = Math.max(bestAhead, bf.end(i) - t);
          }
        }
      }
    } catch { /* ignore */ }
    let vidAhead = hasRanges
      ? Math.max(0, bestAhead)
      : (el.video.readyState >= 2 && job ? Math.max(0, Number(job.published_duration || 0) - t) : 0);
    // Chỉ chặn theo bgBuffers khi kết nối phiên cũ silent_video_track (không có âm nền trong seg_*.ts)
    if (serverSessionLost && hasLegacySilentTrack()) {
      vidAhead = Math.min(vidAhead, getPlayableBgAhead());
    }
    return Math.max(0, vidAhead);
  }

  function getEffectivePlayerTime() {
    if (pendingSeekTime > 0.5) return pendingSeekTime;
    if (started) {
      const t = getPlayerTime();
      if (t > 0.2) return t;
      if (lastKnownPlayerTime > 0.5) return lastKnownPlayerTime;
    }
    return Math.max(0, lastKnownPlayerTime || 0);
  }

  function getEffectiveOriginalTime() {
    return Math.max(0, getJobTimeOffset() + getEffectivePlayerTime());
  }

  let nativeTrack = null;
  let nativeCueList = [];
  try {
    nativeTrack = el.video.addTextTrack("subtitles", "Quân Học Giỏi", "vi");
    nativeTrack.mode = "hidden";
  } catch { /* ignore */ }

  let audioSuspendTimer = null;
  function scheduleAudioSuspend(delayMs = 2500) {
    clearTimeout(audioSuspendTimer);
    if (!audioCtx || audioCtx.state !== "running") return;
    audioSuspendTimer = setTimeout(() => {
      if (audioCtx && audioCtx.state === "running" && (!job || !started || !isPlayerPlaying())) {
        audioCtx.suspend().catch(() => {});
      }
    }, delayMs);
  }
  function cancelAudioSuspend() {
    clearTimeout(audioSuspendTimer);
  }

  function syncWatchingClass() {
    const playing = Boolean(!el.watch.hidden && started && isPlayerPlaying());
    document.body.classList.toggle("watching-playing", playing);
    el.player.classList.toggle("is-paused", Boolean(!el.watch.hidden && started && !playing));
    if (playing) {
      cancelAudioSuspend();
      if (typeof startPlaybackLoop === "function") startPlaybackLoop();
    } else {
      if (typeof stopPlaybackLoop === "function") stopPlaybackLoop();
      scheduleAudioSuspend(2500);
    }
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

  // ---------------- Dịch tiêu đề gốc sang tiếng Việt & hiển thị ngay bên cạnh tiêu đề ----------------
  const TITLE_TR_CACHE_KEY = "dpl-title-tr-cache-v1";
  const titleTrCache = new Map();
  const titleTrPending = new Set();
  try {
    const savedMap = JSON.parse(localStorage.getItem(TITLE_TR_CACHE_KEY) || "{}");
    if (savedMap && typeof savedMap === "object") {
      for (const [k, v] of Object.entries(savedMap)) titleTrCache.set(k, v);
    }
  } catch { /* ignore */ }

  function saveTitleTrCache() {
    try {
      const entries = [...titleTrCache.entries()].slice(-120);
      localStorage.setItem(TITLE_TR_CACHE_KEY, JSON.stringify(Object.fromEntries(entries)));
    } catch { /* ignore */ }
  }

  function cleanTitleText(s) {
    return String(s || "").replace(/\s+/g, " ").trim();
  }

  function isTranslatableTitle(raw) {
    const t = cleanTitleText(raw);
    if (!t || t.length < 2) return false;
    if (/^https?:\/\//i.test(t) || t === "Đang lấy thông tin…" || t === "Video") return false;
    return true;
  }

  function getCachedTitleTr(origTitle, targetLang = "vi", knownTr = null) {
    const raw = cleanTitleText(origTitle);
    const tl = targetLang === "zh" ? "zh-CN" : (targetLang || "vi");
    const key = `${tl}|${raw}`;
    const kn = cleanTitleText(knownTr);
    if (kn && kn.toLowerCase() !== raw.toLowerCase()) {
      titleTrCache.set(key, kn);
      return kn;
    }
    if (titleTrCache.has(key)) return titleTrCache.get(key) || null;
    return null;
  }

  function requestTitleTranslation(origTitle, targetLang = "vi", onDone = null) {
    const raw = cleanTitleText(origTitle);
    if (!isTranslatableTitle(raw)) return;
    const tl = targetLang === "zh" ? "zh-CN" : (targetLang || "vi");
    const key = `${tl}|${raw}`;
    if (titleTrCache.has(key) || titleTrPending.has(key)) return;
    titleTrPending.add(key);
    const url = `https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=${encodeURIComponent(tl)}&dt=t&q=${encodeURIComponent(raw.slice(0, 280))}`;
    fetch(url, { mode: "cors" })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!Array.isArray(data)) return;
        const srcLang = String(data[2] || "").toLowerCase();
        const tr = cleanTitleText((data[0] || []).map((seg) => (seg && seg[0]) || "").join(""));
        const norm = (x) => x.toLowerCase().replace(/[\s.!?…]+$/g, "");
        const res = (!tr || srcLang === tl.toLowerCase() || norm(tr) === norm(raw)) ? null : tr.slice(0, 240);
        titleTrCache.set(key, res);
        saveTitleTrCache();
        if (res && typeof onDone === "function") onDone(res);
      })
      .catch(() => {})
      .finally(() => { titleTrPending.delete(key); });
  }

  function formatBilingualTitle(origTitle, trTitle) {
    const orig = cleanTitleText(origTitle);
    const tr = cleanTitleText(trTitle);
    if (!orig) return tr || "";
    if (!tr || tr.toLowerCase() === orig.toLowerCase()) return orig;
    return `${orig} — ${tr}`;
  }

  function renderBilingualTitle(node, origTitle, trTitle) {
    if (!node) return;
    const rawOrig = cleanTitleText(origTitle);
    const orig = (rawOrig && rawOrig !== "…" && rawOrig !== "...") ? rawOrig : "Đang lấy thông tin…";
    const tr = cleanTitleText(trTitle);
    node.textContent = "";
    node.append(document.createTextNode(orig));
    if (tr && tr.toLowerCase() !== orig.toLowerCase() && tr !== "…" && tr !== "...") {
      const sep = document.createElement("span");
      sep.className = "title-tr-sep";
      sep.textContent = "—";
      const trEl = document.createElement("span");
      trEl.className = "title-tr";
      trEl.textContent = tr;
      node.append(sep, trEl);
    }
    node.dataset.renderedKey = `${orig}||${tr || ""}`;
    node.title = formatBilingualTitle(orig, tr);
  }

  function applyTranslatedTitleEverywhere(origTitle, trTitle) {
    const raw = cleanTitleText(origTitle);
    const tr = cleanTitleText(trTitle);
    if (!raw || !tr) return;
    let changedHist = false;
    for (const item of historyItems) {
      if (cleanTitleText(item.title) === raw && !item.title_tr) {
        item.title_tr = tr;
        changedHist = true;
      }
    }
    if (changedHist) {
      saveLocalHistory();
      renderHistoryUi();
    }
    if (job && job.info && cleanTitleText(job.info.title) === raw) {
      if (!job.info.title_tr) job.info.title_tr = tr;
      renderBilingualTitle(el.title, job.info.title, job.info.title_tr);
      document.title = `${formatBilingualTitle(job.info.title, job.info.title_tr)} · Quân Học Giỏi`;
      persistActiveJob(true);
    } else if (recoveryItem && cleanTitleText(recoveryItem.title) === raw) {
      recoveryItem.title_tr = tr;
      renderBilingualTitle(el.title, recoveryItem.title, recoveryItem.title_tr);
      document.title = `${formatBilingualTitle(recoveryItem.title, recoveryItem.title_tr)} · Quân Học Giỏi`;
    }
  }

  function loadActiveJobSnapshot() {
    try {
      const raw = JSON.parse(localStorage.getItem(ACTIVE_JOB_KEY) || "null");
      if (raw && raw.url && raw.id) return raw;
    } catch { /* ignore */ }
    const ck = readCookieJson(ACTIVE_JOB_COOKIE);
    if (ck && ck.url && ck.id) {
      try { localStorage.setItem(ACTIVE_JOB_KEY, JSON.stringify(ck)); } catch { /* ignore */ }
      return ck;
    }
    return null;
  }

  function saveActiveJobEntry(entry) {
    if (!entry || !entry.url || !entry.id) return;
    try { localStorage.setItem(ACTIVE_JOB_KEY, JSON.stringify(entry)); } catch { /* ignore */ }
    const compact = {
      id: entry.id,
      job_id: entry.job_id || entry.id,
      url: String(entry.url).slice(0, 600),
      title: String(entry.title || "").slice(0, 140),
      title_tr: entry.title_tr ? String(entry.title_tr).slice(0, 140) : null,
      extractor: String(entry.extractor || "Web").slice(0, 32),
      target_lang: entry.target_lang || "vi",
      last_time: Number(entry.last_time || 0),
      time_offset: Number(entry.time_offset || 0),
      published_duration: Number(entry.published_duration || 0),
      status: entry.status || "processing",
      was_paused: Boolean(entry.was_paused),
      want_translating: entry.want_translating !== false,
      options: entry.options || null,
      updated_at: Number(entry.updated_at || Date.now() / 1000),
    };
    writeCookieJson(ACTIVE_JOB_COOKIE, compact, 30);
  }

  function persistActiveJob(forceServerSync = false) {
    if (!job || !job.id) return;
    const origTime = getEffectiveOriginalTime();
    const pubOrigDur = getOriginalPublishedDuration(job);
    const info = job.info || {};
    const existing = findHistoryEntry(job.id, job.url);
    const fbTitle = jobFallbackInfo && jobFallbackInfo.title && jobFallbackInfo.title !== "Đang lấy thông tin…" ? jobFallbackInfo.title : "";
    const resolvedTitle = (info.title && info.title !== "Đang lấy thông tin…") ? info.title : (fbTitle || existing?.title || info.title || job.url);
    const targetLang = (job.options && job.options.target_lang) || settings.target_lang || "vi";
    const resolvedTitleTr = getCachedTitleTr(resolvedTitle, targetLang, info.title_tr || jobFallbackInfo?.title_tr || existing?.title_tr || null);
    const prevSnap = loadActiveJobSnapshot();
    const isSameJob = prevSnap && prevSnap.id === job.id;
    const effectiveLastTime = origTime > 0.5
      ? origTime
      : (isSameJob && Number(prevSnap.last_time || 0) > 0.5 ? Number(prevSnap.last_time) : 0);
    const wasPaused = Boolean(
      pendingResumePaused
      || userExplicitlyPaused
      || (started && !isActivelyWatchingNow())
    );
    const effectiveRef = job.referer || job.options?.referer || (isSameJob ? prevSnap.referer : null) || null;
    const savedOpts = job.options ? { ...job.options, ...(effectiveRef ? { referer: effectiveRef } : {}) } : (effectiveRef ? { referer: effectiveRef } : null);
    const entry = {
      id: job.id,
      job_id: job.id,
      url: job.url,
      referer: effectiveRef,
      title: resolvedTitle,
      title_tr: resolvedTitleTr || null,
      thumbnail: info.thumbnail || jobFallbackInfo?.thumbnail || existing?.thumbnail || null,
      extractor: (info.extractor && info.extractor !== "Web") ? info.extractor : (jobFallbackInfo?.extractor || existing?.extractor || "Web"),
      language: job.language || null,
      target_lang: targetLang,
      duration: info.duration || null,
      time_offset: getJobTimeOffset(job),
      published_duration: Number(Math.max(pubOrigDur, isSameJob ? Number(prevSnap.published_duration || 0) : 0).toFixed(1)),
      last_time: Number(Math.max(0, effectiveLastTime).toFixed(1)),
      cue_count: cues.length || Number(job.cue_count || 0),
      status: job.status || "processing",
      was_paused: wasPaused,
      want_translating: job.status !== "done",
      options: savedOpts,
      updated_at: Date.now() / 1000,
    };
    saveActiveJobEntry(entry);
    upsertLocalHistory(entry);
    if (forceServerSync) syncHistoryEntryToServer(entry);
  }

  function clearActiveJobSnapshot() {
    try { localStorage.removeItem(ACTIVE_JOB_KEY); } catch { /* ignore */ }
    clearCookie(ACTIVE_JOB_COOKIE);
  }

  function findHistoryEntry(id, url) {
    return historyItems.find((x) => (id && (x.id === id || x.job_id === id)) || (url && x.url === url)) || null;
  }

  function upsertLocalHistory(entry) {
    if (!entry || !entry.url) return;
    const keyId = entry.id || entry.job_id || "";
    const existing = findHistoryEntry(keyId, entry.url);
    const mergedTitle = (entry.title && entry.title !== "Đang lấy thông tin…") ? entry.title : ((existing && existing.title) || entry.title || entry.url);
    const incomingTime = Number(entry.last_time ?? 0);
    const prevTime = Number((existing && existing.last_time) ?? 0);
    const merged = {
      ...(existing || {}),
      ...entry,
      title: mergedTitle,
      title_tr: entry.title_tr || (existing && existing.title_tr) || getCachedTitleTr(mergedTitle, entry.target_lang || "vi") || null,
      thumbnail: entry.thumbnail || (existing && existing.thumbnail) || null,
      last_time: Math.max(0, incomingTime > 0.5 ? incomingTime : prevTime),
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
          title_tr: entry.title_tr || null,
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
      // Gộp an toàn lịch sử máy chủ + lịch sử cục bộ (giữ nguyên mốc đang xem & đoạn đã dịch kể cả khi Render vừa khởi động lại)
      const byKey = new Map();
      const putMerged = (it, preferRemote) => {
        if (!it || !it.url) return;
        const k = String(it.url).trim().replace(/\/+$/, "");
        const prev = byKey.get(k);
        if (!prev) {
          byKey.set(k, {
            ...it,
            title_tr: it.title_tr || getCachedTitleTr(it.title, it.target_lang || "vi") || null,
          });
          return;
        }
        const newer = Number(it.updated_at || 0) >= Number(prev.updated_at || 0) ? it : prev;
        const older = newer === it ? prev : it;
        const title = (newer.title && newer.title !== "Đang lấy thông tin…") ? newer.title : (older.title || newer.title || it.url);
        byKey.set(k, {
          ...older,
          ...newer,
          title,
          title_tr: newer.title_tr || older.title_tr || getCachedTitleTr(title, newer.target_lang || "vi") || null,
          thumbnail: newer.thumbnail || older.thumbnail || null,
          options: newer.options || older.options || null,
          last_time: Math.max(Number(newer.last_time || 0), preferRemote ? 0 : Number(older.last_time || 0)) || Math.max(Number(newer.last_time || 0), Number(older.last_time || 0)),
          published_duration: Math.max(Number(newer.published_duration || 0), Number(older.published_duration || 0)),
          updated_at: Math.max(Number(newer.updated_at || 0), Number(older.updated_at || 0)),
        });
      };
      for (const local of historyItems) putMerged(local, false);
      for (const rem of remote) putMerged(rem, true);
      historyItems = Array.from(byKey.values())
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

  async function tryFindServerJobForUrl(url, targetLang, startAt = 0) {
    if (!url || isUploadUrl(url)) return null;
    try {
      const qs = new URLSearchParams({
        url,
        target_lang: targetLang || settings.target_lang || "vi",
        start_at: String(Math.max(0, Number(startAt || 0))),
      });
      const r = await fetch(api(`/api/jobs/match?${qs.toString()}`), { cache: "no-store" });
      if (r.ok) {
        const m = await r.json().catch(() => null);
        if (m && m.found && m.job) return m.job;
      }
    } catch { /* ignore */ }
    return null;
  }

  async function tryContinueStoppedServerJob(d) {
    if (!d || d.status !== "stopped" || isUploadUrl(d.url)) return d;
    try {
      const r = await fetch(api(`/api/jobs/${d.id}/resume?since=0`), { method: "POST" });
      if (r.ok) {
        const res = await r.json().catch(() => null);
        if (res && res.job) {
          return {
            ...res.job,
            cues: (Array.isArray(res.job.cues) && res.job.cues.length) ? res.job.cues : (d.cues || []),
          };
        }
      }
    } catch { /* giữ nguyên dữ liệu đã dịch sẵn */ }
    return d;
  }

  async function resumeHistoryItem(item, { jumpToSaved = false } = {}) {
    if (!item || !item.url) return;
    closeDrawer();
    ensureAudioContext(true);
    const targetId = item.job_id || item.id;
    const seekTo = Math.max(0, Number(item.last_time || 0));
    const targetLang = item.target_lang || (item.options && item.options.target_lang) || settings.target_lang || "vi";
    await resolveApiBase();

    let serverJob = null;
    if (targetId && /^[a-f0-9]{10}$/.test(targetId)) {
      try {
        const r = await fetch(api(`/api/jobs/${targetId}`), { cache: "no-store" });
        if (r.ok) serverJob = await r.json();
      } catch { /* thử khớp theo URL bên dưới */ }
    }
    // Luôn ưu tiên bản dịch đầy đủ từ 00:00 (time_offset <= 2s) để xem lại được mọi đoạn trước đó!
    if (!serverJob || (!jumpToSaved && getJobTimeOffset(serverJob) > 2)) {
      const fullJob = await tryFindServerJobForUrl(item.url, targetLang, 0);
      if (fullJob && getJobTimeOffset(fullJob) <= 2) {
        serverJob = fullJob;
      } else if (!serverJob && jumpToSaved) {
        serverJob = await tryFindServerJobForUrl(item.url, targetLang, seekTo);
      }
    }
    const canReuseServer = Boolean(
      serverJob && (jumpToSaved || getJobTimeOffset(serverJob) <= 2 || serverJob.player_mode === "youtube")
    );
    if (canReuseServer) {
      if (serverJob.status === "stopped" && serverJob.published > 0) {
        serverJob = await tryContinueStoppedServerJob(serverJob);
      }
      // Mở lại từ bản đang còn trên máy chủ: giữ trọn toàn bộ đoạn trước từ 00:00 và dừng đúng mốc đang xem!
      openJob(serverJob, { resumeTime: seekTo, startPaused: seekTo > 2 });
      return;
    }
    if (/^upload:\/\//i.test(String(item.url || ""))) {
      if (!el.watch.hidden) await goHome();
      showNotice(
        '<span>Phiên dịch tệp tải lên này đã hết thời gian lưu tạm trên máy chủ. Hãy chọn lại tệp từ thiết bị để dịch mới.</span>' +
        '<button type="button" class="link-btn" id="notice-reupload-btn">Chọn tệp ngay</button>'
      );
      $("#notice-reupload-btn")?.addEventListener("click", () => {
        el.notice.hidden = true;
        triggerFilePicker();
      });
      return;
    }
    el.input.value = item.url;
    if (jumpToSaved && seekTo > 35) {
      // Người dùng chủ động chọn nhảy thẳng tới mốc cũ (bỏ qua đoạn đầu để tải nhanh)
      const startAt = Math.max(0, seekTo - 15);
      await createJob(item.url, {
        resumeTime: seekTo,
        startAt,
        startPaused: true,
        savedOptions: item.options,
        title: item.title,
        title_tr: item.title_tr,
        thumbnail: item.thumbnail,
        extractor: item.extractor,
      });
      return;
    }
    // Mặc định khi mở lại từ lịch sử mà phiên cũ đã hết hạn: dịch trọn vẹn từ 00:00 (startAt = 0) để xem lại đầy đủ mọi đoạn trước đó!
    await createJob(item.url, {
      resumeTime: seekTo <= 35 ? seekTo : 0,
      startAt: 0,
      startPaused: false,
      forceNew: Boolean(serverJob && getJobTimeOffset(serverJob) > 2),
      savedOptions: item.options,
      title: item.title,
      title_tr: item.title_tr,
      thumbnail: item.thumbnail,
      extractor: item.extractor,
    });
  }

  function relTime(tsSec) {
    if (!tsSec) return "";
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - tsSec));
    if (diff < 60) return "Vừa xong";
    if (diff < 3600) return `${Math.floor(diff / 60)} phút trước`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} giờ trước`;
    return new Date(tsSec * 1000).toLocaleDateString("vi-VN");
  }

  function normalizeThumbUrl(url) {
    const s = String(url || "").trim();
    if (!s) return "";
    if (/^http:\/\//i.test(s) && (location.protocol === "https:" || /hdslb\.com|douyinpic\.com|ytimg\.com/i.test(s))) {
      return "https://" + s.slice(7);
    }
    return s;
  }

  function createThumbElement({ url, className, tagFallback, fallbackText, onClick }) {
    const safeUrl = normalizeThumbUrl(url);
    const makeFallback = () => {
      const box = document.createElement(tagFallback || "span");
      box.className = className;
      box.textContent = fallbackText;
      if (onClick) box.addEventListener("click", onClick);
      return box;
    };
    if (!safeUrl) return makeFallback();
    const img = document.createElement("img");
    img.className = className;
    img.referrerPolicy = "no-referrer";
    img.decoding = "async";
    img.loading = "lazy";
    img.alt = "";
    img.src = safeUrl;
    if (onClick) img.addEventListener("click", onClick);
    img.addEventListener("error", () => {
      if (img.parentNode) img.replaceWith(makeFallback());
    }, { once: true });
    return img;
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

        const thumbEl = createThumbElement({
          url: item.thumbnail,
          className: "history-thumb",
          tagFallback: "div",
          fallbackText: (item.extractor || "HD").slice(0, 4).toUpperCase(),
          onClick: () => resumeHistoryItem(item),
        });

        const main = document.createElement("div");
        main.className = "history-main";

        const rawT = item.title || item.url;
        const trT = getCachedTitleTr(rawT, item.target_lang || "vi", item.title_tr);
        if (!trT && isTranslatableTitle(rawT)) {
          requestTitleTranslation(rawT, item.target_lang || "vi", (tr) => applyTranslatedTitleEverywhere(rawT, tr));
        }

        const t = document.createElement("p");
        t.className = "history-title";
        renderBilingualTitle(t, rawT, trT);
        t.addEventListener("click", () => resumeHistoryItem(item));

        const meta = document.createElement("div");
        meta.className = "history-meta";
        const bits = [
          item.extractor || "Web",
          item.last_time > 2 ? `Đang xem ${fmt(item.last_time)}` : null,
          item.published_duration > 2 ? `Đã dịch ${fmt(item.published_duration)}` : null,
          relTime(item.updated_at),
        ].filter(Boolean);
        meta.textContent = bits.join(" · ");

        const actions = document.createElement("div");
        actions.className = "history-actions";

        const playBtn = document.createElement("button");
        playBtn.type = "button";
        playBtn.className = "history-resume";
        playBtn.textContent = item.last_time > 2 ? "Mở lại (đủ từ đầu)" : "Mở & Dịch tiếp";
        playBtn.title = "Mở lại trọn vẹn từ 00:00 để tua xem lại được toàn bộ các đoạn trước đó";
        playBtn.addEventListener("click", () => resumeHistoryItem(item, { jumpToSaved: false }));

        actions.append(playBtn);
        if (item.last_time > 35 && !isUploadUrl(item.url)) {
          const jumpBtn = document.createElement("button");
          jumpBtn.type = "button";
          jumpBtn.className = "history-jump";
          jumpBtn.textContent = `Tới ${fmt(item.last_time)}`;
          jumpBtn.title = `Nhảy nhanh tới mốc ${fmt(item.last_time)} (có thể bấm «Xem lại từ đầu» bất cứ lúc nào)`;
          jumpBtn.addEventListener("click", (e) => { e.stopPropagation(); resumeHistoryItem(item, { jumpToSaved: true }); });
          actions.append(jumpBtn);
        }

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "history-del";
        delBtn.title = "Xoá khỏi lịch sử";
        delBtn.setAttribute("aria-label", "Xoá mục lịch sử");
        delBtn.textContent = "✕";
        delBtn.addEventListener("click", (e) => { e.stopPropagation(); deleteHistoryItem(item); });

        actions.append(delBtn);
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

        card.append(createThumbElement({
          url: item.thumbnail,
          className: "recent-thumb",
          tagFallback: "span",
          fallbackText: (item.extractor || "HD").slice(0, 3).toUpperCase(),
        }));
        const info = document.createElement("span");
        info.className = "recent-info";
        const tt = document.createElement("span");
        tt.className = "recent-title";
        const rawT = item.title || item.url;
        const trT = getCachedTitleTr(rawT, item.target_lang || "vi", item.title_tr);
        renderBilingualTitle(tt, rawT, trT);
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
      img.loading = "lazy";
      img.decoding = "async";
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
      }
      // Không bao giờ tự đăng xuất người dùng khi tải lại trang hoặc máy chủ vừa khởi động lại;
      // tài khoản chỉ đăng xuất khi người dùng chủ động bấm «Đăng xuất» / «Chế độ Khách».
      renderAuthUi();
    } catch { /* giữ nguyên trạng thái tài khoản đã lưu */ }
  }

  // ---------------- volume mixer (3 kênh độc lập: Thuyết minh · Giọng nói gốc · Âm thanh nền) ----------------
  function effectiveOrigVol() {
    return jobOrigOverride !== null ? jobOrigOverride : Number(settings.orig_vol);
  }

  function effectiveOrigSpeechVol() {
    if (job && job.options && job.options.voice === "off") return 100;
    return Number(settings.orig_speech_vol ?? 0);
  }

  function effectiveDubVol() {
    if (job && job.options && job.options.voice === "off") return 0;
    return Number(settings.dub_vol);
  }

  function renderVolumeUi() {
    const voiceOff = Boolean(job && job.options && job.options.voice === "off");
    const ytMode = isYtMode();
    const dVal = effectiveDubVol();
    const sVal = effectiveOrigSpeechVol();
    const oVal = effectiveOrigVol();
    const dShown = dubMuted || voiceOff ? 0 : dVal;
    const sShown = (origSpeechMuted && !voiceOff) ? 0 : sVal;
    const oShown = origMuted ? 0 : oVal;

    el.dubVol.disabled = voiceOff;
    el.fsDubVol.disabled = voiceOff;
    el.dubMuteBtn.disabled = voiceOff;

    el.dubVol.value = String(dVal);
    el.fsDubVol.value = String(dVal);
    el.origVol.value = String(oVal);
    el.fsOrigVol.value = String(oVal);

    if (el.origSpeechControl) el.origSpeechControl.hidden = ytMode;
    if (el.fsSpeechRow) el.fsSpeechRow.hidden = ytMode;
    if (el.origSpeechVol) {
      el.origSpeechVol.disabled = voiceOff || ytMode;
      el.origSpeechVol.value = String(sVal);
    }
    if (el.fsOrigSpeechVol) {
      el.fsOrigSpeechVol.disabled = voiceOff || ytMode;
      el.fsOrigSpeechVol.value = String(sVal);
    }
    if (el.origSpeechMuteBtn) {
      el.origSpeechMuteBtn.disabled = voiceOff || ytMode;
      el.origSpeechMuteBtn.classList.toggle("muted", !voiceOff && (origSpeechMuted || sVal === 0));
    }

    const dLabel = voiceOff ? "Tắt" : `${dShown}%`;
    const sLabel = voiceOff ? "100%" : `${sShown}%`;
    const oLabel = `${oShown}%`;
    el.dubVolVal.textContent = dLabel;
    el.fsDubVal.textContent = dLabel;
    if (el.origSpeechVolVal) el.origSpeechVolVal.textContent = sLabel;
    if (el.fsOrigSpeechVal) el.fsOrigSpeechVal.textContent = sLabel;
    el.origVolVal.textContent = oLabel;
    el.fsOrigVal.textContent = oLabel;

    el.dubMuteBtn.classList.toggle("muted", dubMuted || voiceOff || dVal === 0);
    el.origMuteBtn.classList.toggle("muted", origMuted || oVal === 0);
    applyAudioGains();
  }

  function isAudioCtxInactive(ctx = audioCtx) {
    return Boolean(ctx && ctx.state !== "running" && ctx.state !== "closed");
  }

  function updateAudioUnlockBanner() {
    /* Đã bỏ biểu ngữ nút cam che khung hình video */
  }

  const IS_IOS = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  // Ưu tiên phát âm thanh nền gốc (bg) trực tiếp từ luồng HLS <video> (embedded_bg_track = true)
  // để trên iPhone/Safari/PWA luôn có tiếng gốc 100% bền bỉ, không bị hiện biểu tượng tắt loa hay rớt tiếng khi chuyển đoạn.
  // Chỉ chuyển sang WebAudio bg_*.mp3 khi backend cũ (silent_video_track) HOẶC khi người dùng iOS chủ động kéo Âm thanh nền xuống dưới 70%.
  const hasEmbeddedBg = () => Boolean(job && job.embedded_bg_track && !isYtMode());
  const hasLegacySilentTrack = () => Boolean(job && job.silent_video_track && !job.embedded_bg_track && !isYtMode());
  const hasSeparatedStems = () => Boolean(job && (job.embedded_bg_track || job.silent_video_track) && !isYtMode());
  const wantIosWebAudioBg = () => Boolean(
    hasEmbeddedBg() && IS_IOS && !iosPreferNativeUnmuted && !origMuted && effectiveOrigVol() > 0 && effectiveOrigVol() < 70
  );
  const useWebAudioOrig = () => Boolean(hasLegacySilentTrack() || wantIosWebAudioBg());
  let dubCompressor = null;

  function isCurrentBgBuffered() {
    if (!job || !Array.isArray(job.segments_audio) || !job.segments_audio.length) return false;
    const k = findAudioSegmentIndex(job.segments_audio, getPlayerTime());
    if (k < 0) return false;
    const seg = job.segments_audio[k];
    return seg.bg === false || (bgBuffers.get(seg.i) instanceof AudioBuffer);
  }

  function setVideoMutedByApp(val) {
    const next = Boolean(val);
    appWantedVideoMuted = next;
    if (el.video.muted === next) return;
    appMutedVideo = true;
    appMuteGuardUntil = performance.now() + 500;
    try { el.video.muted = next; } catch { /* ignore */ }
    setTimeout(() => {
      if (performance.now() >= appMuteGuardUntil) appMutedVideo = false;
    }, 520);
  }

  function enablePlaybackAudioSession() {
    try {
      if (navigator.audioSession && navigator.audioSession.type !== "playback") {
        navigator.audioSession.type = "playback";
      }
    } catch { /* ignore */ }
  }

  function kickWebAudioHardware(ctx) {
    if (!ctx || ctx.state === "closed") return;
    try {
      if (typeof ctx.createBuffer === "function") {
        const b = ctx.createBuffer(1, 1, 22050);
        const s = ctx.createBufferSource();
        s.buffer = b;
        s.connect(ctx.destination);
        s.start(0);
      }
    } catch { /* ignore */ }
  }

  // Đường cong cảm nhận tai người (logarit/lũy thừa) để mỗi nấc kéo âm lượng đều thay đổi rõ rệt & mượt mà
  function origPerceptualGain(pct) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    if (p <= 0) return 0;
    return Math.pow(p / 100, 2.2);
  }
  function dubPerceptualGain(pct) {
    const p = Math.max(0, Math.min(200, Number(pct) || 0));
    if (p <= 0) return 0;
    // Khuếch đại rõ rệt từng nấc 0% → 200% (chỉ dùng limiter bảo vệ đỉnh -2dB để không bóp mất sự khác biệt âm lượng)
    return Math.pow(p / 100, 1.35) * 1.85;
  }

  function setGainSmooth(param, target, immediate = false) {
    if (!audioCtx || !param) return;
    const val = Number.isFinite(target) ? Math.max(0, target) : 0;
    if (audioCtx.state === "running") {
      const now = audioCtx.currentTime;
      try {
        param.cancelScheduledValues(now);
        if (immediate) {
          param.setValueAtTime(val, now);
          param.value = val;
        } else {
          param.setValueAtTime(param.value, now);
          param.linearRampToValueAtTime(val, now + 0.02);
        }
      } catch {
        param.value = val;
      }
    } else {
      param.value = val;
    }
  }

  function buildAudioGraph(ctx) {
    origGain = ctx.createGain();
    origSpeechGain = ctx.createGain();
    dubGain = ctx.createGain();
    masterScale = ctx.createGain();
    origGain.connect(masterScale);
    origSpeechGain.connect(masterScale);
    if (typeof ctx.createDynamicsCompressor === "function") {
      dubCompressor = ctx.createDynamicsCompressor();
      dubCompressor.threshold.value = -2;
      dubCompressor.knee.value = 6;
      dubCompressor.ratio.value = 4;
      dubCompressor.attack.value = 0.002;
      dubCompressor.release.value = 0.08;
      dubGain.connect(dubCompressor);
      dubCompressor.connect(masterScale);
    } else {
      dubCompressor = null;
      dubGain.connect(masterScale);
    }
    masterScale.connect(ctx.destination);
    audioCtxClockVal = Number(ctx.currentTime) || 0;
    audioCtxClockAt = performance.now();
    ctx.onstatechange = () => {
      if (ctx !== audioCtx) return;
      updateAudioUnlockBanner();
      if (ctx.state === "running") {
        interruptedGestureCount = 0;
        clearTimeout(gestureRecreateTimer);
        audioCtxClockVal = Number(ctx.currentTime) || 0;
        audioCtxClockAt = performance.now();
        applyAudioGains(true);
        if (job && started && isPlayerPlaying()) {
          prefetchAudioStems();
          syncDualAudio(true);
        }
      } else {
        stopStemNodes();
        applyAudioGains(true);
      }
    };
  }

  function resumeAudioContext(fromGesture = false) {
    enablePlaybackAudioSession();
    if (!audioCtx) return ensureAudioContext(fromGesture);
    if (audioCtx.state === "closed") {
      return recreateAudioContext(fromGesture);
    }
    if (audioCtx.state === "running") return audioCtx;

    const nowPerf = performance.now();
    // Tuyệt đối KHÔNG dùng cờ khóa kiểu audioResumeInFlight: trên iOS Safari, resume() gọi ngoài cử chỉ chạm sẽ treo Promise mãi mãi,
    // khiến các cú chạm thật sau đó bị chặn vĩnh viễn!
    if (!fromGesture) {
      if (nowPerf - lastAutoResumeAt < 750) return audioCtx;
      lastAutoResumeAt = nowPerf;
    } else {
      // Nếu iOS kẹt cứng ở trạng thái "interrupted" qua 2 cử chỉ chạm liên tiếp → tái tạo ngay AudioContext mới trong đúng cử chỉ chạm!
      if (audioCtx.state === "interrupted") {
        interruptedGestureCount++;
        if (interruptedGestureCount >= 2) {
          interruptedGestureCount = 0;
          return recreateAudioContext(true);
        }
      }
      kickWebAudioHardware(audioCtx);
    }

    const targetCtx = audioCtx;
    try {
      targetCtx.resume().then(() => {
        if (targetCtx !== audioCtx) return;
        interruptedGestureCount = 0;
        clearTimeout(gestureRecreateTimer);
        audioCtxClockVal = Number(targetCtx.currentTime) || 0;
        audioCtxClockAt = performance.now();
        updateAudioUnlockBanner();
        applyAudioGains(true);
        if (job && started && isPlayerPlaying()) {
          prefetchAudioStems();
          syncDualAudio(true);
        }
      }).catch(() => {
        if (targetCtx === audioCtx) applyAudioGains(true);
      });
    } catch { /* ignore */ }

    if (fromGesture) {
      clearTimeout(gestureRecreateTimer);
      gestureRecreateTimer = setTimeout(() => {
        if (targetCtx === audioCtx && targetCtx.state !== "running" && job && started && isPlayerPlaying()) {
          recreateAudioContext(false);
        }
      }, 400);
    }
    return audioCtx;
  }

  function recreateAudioContext(fromGesture = false) {
    const nowPerf = performance.now();
    if (!fromGesture && nowPerf - lastAudioRecreateAt < 1800) return audioCtx;
    lastAudioRecreateAt = nowPerf;
    clearTimeout(gestureRecreateTimer);
    interruptedGestureCount = 0;
    enablePlaybackAudioSession();
    stopStemNodes();
    const old = audioCtx;
    audioCtx = null;
    origGain = null; origSpeechGain = null; dubGain = null; masterScale = null; dubCompressor = null;
    if (old) {
      try { old.onstatechange = null; } catch { /* ignore */ }
      try { if (old.state !== "closed") old.close().catch(() => {}); } catch { /* ignore */ }
    }
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    try {
      audioCtx = new Ctx();
      buildAudioGraph(audioCtx);
    } catch {
      audioCtx = null;
      return null;
    }
    applyAudioGains(true);
    if (fromGesture || isPlayerPlaying()) {
      resumeAudioContext(fromGesture);
      if (audioCtx && audioCtx.state === "running" && job && started && isPlayerPlaying()) {
        prefetchAudioStems();
        syncDualAudio(true);
      }
    }
    updateAudioUnlockBanner();
    return audioCtx;
  }

  function ensureAudioContext(fromGesture = false) {
    enablePlaybackAudioSession();
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!audioCtx || audioCtx.state === "closed") {
      try {
        audioCtx = new Ctx();
        buildAudioGraph(audioCtx);
      } catch {
        audioCtx = null;
        return null;
      }
    }
    mediaTapReady = false;
    if (fromGesture && audioCtx && isAudioCtxInactive(audioCtx)) {
      resumeAudioContext(true);
    }
    applyAudioGains();
    updateAudioUnlockBanner();
    return audioCtx;
  }

  function applyAudioGains(immediate = false) {
    const voiceOff = Boolean(job && job.options && job.options.voice === "off");
    const origPct = origMuted ? 0 : effectiveOrigVol();
    const speechPct = (origSpeechMuted && !voiceOff) ? 0 : effectiveOrigSpeechVol();
    const dubPct = (dubMuted || voiceOff) ? 0 : effectiveDubVol();
    const oGain = origPerceptualGain(origPct);
    const sGain = origPerceptualGain(speechPct);
    const dGain = dubPerceptualGain(dubPct);

    const embedded = hasEmbeddedBg();
    const iosSoftBg = Boolean(
      embedded && wantIosWebAudioBg() && !userNativeMuted
      && audioCtx && audioCtx.state === "running" && isCurrentBgBuffered()
    );
    const webAudioBgGain = embedded ? (iosSoftBg ? oGain : 0) : oGain;

    if (audioCtx && origGain && origSpeechGain && dubGain && masterScale) {
      setGainSmooth(origGain.gain, webAudioBgGain, immediate);
      setGainSmooth(origSpeechGain.gain, sGain, immediate);
      setGainSmooth(dubGain.gain, dGain, immediate);
      const master = hasLegacySilentTrack()
        ? (el.video.muted ? 0 : 1)
        : (userNativeMuted ? 0 : 1);
      setGainSmooth(masterScale.gain, master, immediate);
    }
    if (isYtMode() && ytPlayer && ytReady) {
      try {
        const ytVol = Math.round(Math.max(0, Math.min(100, oGain * 100)));
        if (origPct <= 0) {
          ytPlayer.mute();
        } else {
          ytPlayer.unMute();
          ytPlayer.setVolume(Math.max(1, ytVol));
        }
      } catch { /* ignore */ }
    } else if (embedded) {
      // Luồng HLS seg_*.ts đã mang sẵn âm thanh nền gốc (bg) phát phần cứng:
      // - Desktop/Android: chỉnh mượt el.video.volume từ 0–100%.
      // - iPhone: giữ LOA <video> MỞ từ 70%–100% (hoặc khi WebAudio chưa chạy) để không hiện biểu tượng tắt loa và không bao giờ rớt tiếng!
      try {
        if (!IS_IOS) {
          el.video.volume = Math.max(0, Math.min(1, oGain));
          setVideoMutedByApp(Boolean(userNativeMuted || origMuted || origPct <= 0));
        } else {
          setVideoMutedByApp(Boolean(userNativeMuted || origMuted || origPct <= 0 || iosSoftBg));
        }
      } catch { /* iOS read-only volume */ }
    } else if (hasLegacySilentTrack()) {
      // Phiên backend cũ dùng silent_video_track → giữ loa <video> mở
    } else {
      try {
        if (!IS_IOS) el.video.volume = Math.max(0, Math.min(1, oGain));
        setVideoMutedByApp(Boolean(userNativeMuted || origMuted || origPct <= 0));
      } catch { /* iOS read-only */ }
    }
  }

  function onDubInput(val) {
    ensureAudioContext(true);
    settings.dub_vol = Math.max(0, Math.min(200, Number(val)));
    if (settings.dub_vol > 0) {
      dubMuted = false;
      userNativeMuted = false;
    }
    save();
    renderVolumeUi();
    syncDualAudio(false);
  }

  function onOrigSpeechInput(val) {
    ensureAudioContext(true);
    settings.orig_speech_vol = Math.max(0, Math.min(100, Number(val)));
    if (settings.orig_speech_vol > 0) {
      origSpeechMuted = false;
      userNativeMuted = false;
    }
    save();
    renderVolumeUi();
    prefetchAudioStems();
    syncDualAudio(false);
  }

  function onOrigInput(val) {
    ensureAudioContext(true);
    jobOrigOverride = null;
    iosPreferNativeUnmuted = false;
    settings.orig_vol = Math.max(0, Math.min(100, Number(val)));
    if (settings.orig_vol > 0) {
      origMuted = false;
      userNativeMuted = false;
    }
    save();
    renderVolumeUi();
    prefetchAudioStems();
    syncDualAudio(false);
  }

  for (const evName of ["input", "change"]) {
    el.dubVol.addEventListener(evName, () => onDubInput(el.dubVol.value));
    el.fsDubVol.addEventListener(evName, () => onDubInput(el.fsDubVol.value));
    el.origSpeechVol?.addEventListener(evName, () => onOrigSpeechInput(el.origSpeechVol.value));
    el.fsOrigSpeechVol?.addEventListener(evName, () => onOrigSpeechInput(el.fsOrigSpeechVol.value));
    el.origVol.addEventListener(evName, () => onOrigInput(el.origVol.value));
    el.fsOrigVol.addEventListener(evName, () => onOrigInput(el.fsOrigVol.value));
  }

  el.dubMuteBtn.addEventListener("click", () => {
    ensureAudioContext(true);
    if (!dubMuted && Number(settings.dub_vol) === 0) settings.dub_vol = 130;
    else dubMuted = !dubMuted;
    if (!dubMuted) userNativeMuted = false;
    save();
    renderVolumeUi();
    syncDualAudio(false);
  });

  el.origSpeechMuteBtn?.addEventListener("click", () => {
    ensureAudioContext(true);
    if (!origSpeechMuted && Number(settings.orig_speech_vol) === 0) {
      settings.orig_speech_vol = 35;
    } else if (origSpeechMuted && Number(settings.orig_speech_vol) === 0) {
      origSpeechMuted = false;
      settings.orig_speech_vol = 35;
    } else {
      origSpeechMuted = !origSpeechMuted;
    }
    if (!origSpeechMuted) userNativeMuted = false;
    save();
    renderVolumeUi();
    prefetchAudioStems();
    syncDualAudio(false);
  });

  el.origMuteBtn.addEventListener("click", () => {
    ensureAudioContext(true);
    if (!origMuted && effectiveOrigVol() === 0) {
      jobOrigOverride = null;
      if (Number(settings.orig_vol) === 0) settings.orig_vol = 100;
    } else {
      origMuted = !origMuted;
    }
    if (!origMuted) {
      userNativeMuted = false;
      iosPreferNativeUnmuted = false;
    }
    save();
    renderVolumeUi();
    prefetchAudioStems();
    syncDualAudio(false);
  });

  // Tôn trọng thao tác bấm bật/tắt loa của người dùng trong trình phát (bỏ qua hoàn toàn các lần app tự tắt/bật loa & độ trễ sự kiện trên iOS Safari)
  el.video.addEventListener("volumechange", () => {
    if (appMutedVideo || performance.now() < appMuteGuardUntil) return;
    if (hasLegacySilentTrack()) {
      if (audioCtx && masterScale) {
        setGainSmooth(masterScale.gain, el.video.muted ? 0 : 1, true);
      }
    } else if (hasEmbeddedBg()) {
      const origPct = origMuted ? 0 : effectiveOrigVol();
      const expectingAppMute = Boolean(
        appWantedVideoMuted || origMuted || origPct <= 0
        || (IS_IOS && wantIosWebAudioBg() && audioCtx && audioCtx.state === "running" && isCurrentBgBuffered())
      );
      if (!el.video.muted) {
        // Người dùng vừa chủ động bấm mở loa trên trình phát gốc → mở toàn bộ tiếng & giữ loa gốc mở trên iOS!
        userNativeMuted = false;
        appWantedVideoMuted = false;
        if (IS_IOS && wantIosWebAudioBg()) {
          iosPreferNativeUnmuted = true;
        }
        if (origMuted || origPct <= 0) {
          origMuted = false;
          jobOrigOverride = null;
          if (Number(settings.orig_vol || 0) <= 0) settings.orig_vol = 80;
          save();
          renderVolumeUi();
        }
        ensureAudioContext(true);
        resumeAudioContext(true);
        applyAudioGains(true);
        syncDualAudio(true);
      } else if (!expectingAppMute) {
        // Chỉ tắt tiếng khi loa <video> trước đó ĐANG MỞ và người dùng chủ động bấm tắt loa trên trình phát!
        userNativeMuted = true;
        if (audioCtx && masterScale) {
          setGainSmooth(masterScale.gain, 0, true);
        }
      }
    }
  });

  const unlockOnGesture = () => {
    enablePlaybackAudioSession();
    if (audioCtx && audioCtx.state !== "running") {
      resumeAudioContext(true);
    }
  };
  window.addEventListener("pointerdown", unlockOnGesture, { passive: true });
  window.addEventListener("touchstart", unlockOnGesture, { passive: true });
  window.addEventListener("touchend", unlockOnGesture, { passive: true });
  window.addEventListener("click", unlockOnGesture, { passive: true });
  window.addEventListener("keydown", unlockOnGesture, { passive: true });
  if (el.player) {
    el.player.addEventListener("touchstart", unlockOnGesture, { capture: true, passive: true });
    el.player.addEventListener("touchend", unlockOnGesture, { capture: true, passive: true });
    el.player.addEventListener("click", unlockOnGesture, { capture: true, passive: true });
  }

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
    if (parts.length >= 3 && /^(CapCut|AI)$/i.test(parts[0])) {
      const cleanName = parts[2].replace(/\s*\([^)]*\)\s*$/, "").trim();
      return `${parts[0]} · ${parts[1]} · ${cleanName}`;
    }
    if (parts.length >= 2 && /^(CapCut|AI)$/i.test(parts[0])) {
      return `${parts[0]} · ${parts[1].replace(/\s*\([^)]*\)\s*$/, "").trim()}`;
    }
    return parts[0] || raw;
  }

  function populateVoiceSelect(sel, list, useShort, currentVal, fallbackVal) {
    if (!sel || !Array.isArray(list) || !list.length) return currentVal;
    const prev = currentVal || sel.value;
    sel.innerHTML = "";
    const hasGroups = list.some((i) => i && i.group);
    if (hasGroups) {
      const grouped = new Map();
      for (const item of list) {
        if (!item || !item.id) continue;
        const g = item.group || "Khác";
        if (!grouped.has(g)) grouped.set(g, []);
        grouped.get(g).push(item);
      }
      for (const [gName, items] of grouped.entries()) {
        const og = document.createElement("optgroup");
        og.label = `${gName} (${items.length})`;
        for (const item of items) {
          const opt = document.createElement("option");
          opt.value = item.id;
          opt.textContent = (useShort && item.short_label) ? item.short_label : (item.label || item.id);
          og.append(opt);
        }
        sel.append(og);
      }
    } else {
      for (const item of list) {
        if (!item || !item.id) continue;
        const opt = document.createElement("option");
        opt.value = item.id;
        opt.textContent = (useShort && item.short_label) ? item.short_label : (item.label || item.id);
        sel.append(opt);
      }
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
    const activeTransStyle = TRANS_STYLES[settings.trans_style] ? settings.trans_style : "cinema";
    settings.trans_style = activeTransStyle;
    if (el.transStyle) el.transStyle.value = activeTransStyle;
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

    const transLabel = TRANS_STYLES[activeTransStyle] || TRANS_STYLES.cinema;
    if (voiceOff) {
      el.hint.textContent = `Giữ nguyên 100% âm thanh gốc, chỉ hiển thị phụ đề trực tiếp · văn phong ${transLabel}.`;
    } else {
      const fName = selectedOptionText(el.femaleVoice);
      const mName = selectedOptionText(el.maleVoice);
      const aiName = selectedOptionText(el.aiVoice);
      const styleNames = { natural: "khớp khẩu hình lời gốc", cinema: "phong cách phim rạp trầm ấm", lively: "nhịp sôi động / anime" };
      const bpModeNote = byteplusTtsReady ? " · BytePlus BV gốc" : " · mô phỏng miễn phí";
      const pairTxt = isAi
        ? `Thuyết minh ${aiName.startsWith("CapCut") ? aiName : `Tiếng AI (${aiName})`}${bpModeNote}`
        : !isVi
          ? `Thuyết minh ${LANGS[settings.target_lang] || settings.target_lang}`
          : settings.voice === "auto"
            ? `Kết hợp Nữ (${fName}) + Nam (${mName}) theo từng nhân vật`
            : settings.voice === "female"
              ? `Toàn bộ giọng Nữ (${fName})`
              : `Toàn bộ giọng Nam (${mName})`;
      const modeTxt = settings.audio_mode === "separate"
        ? "chỉ tách giọng nói, giữ nguyên 100% âm thanh nền & nhạc hát gốc"
        : settings.audio_mode === "duck" ? "giảm nhỏ tiếng gốc khi có thoại" : "tắt mặc định tiếng gốc";
      const spdTxt = Math.abs(spd - 1.0) >= 0.02 ? ` · tốc độ ${spd.toFixed(2)}x` : "";
      el.hint.textContent = `${pairTxt}${spdTxt} · dịch kiểu ${transLabel} · ${styleNames[settings.dub_style] || styleNames.natural} · ${modeTxt}.`;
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
        rebuildDisplayCues();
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
  el.transStyle?.addEventListener("change", () => { settings.trans_style = el.transStyle.value; save(); renderSettings(); });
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
    if (el.watchTransStyle) {
      const ts = opts.trans_style || settings.trans_style || "cinema";
      el.watchTransStyle.value = TRANS_STYLES[ts] ? ts : "cinema";
    }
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
    if (partial.trans_style !== undefined && !TRANS_STYLES[partial.trans_style]) {
      partial.trans_style = "cinema";
    }
    const keys = Object.keys(partial);
    const onlyTransStyle = keys.length === 1 && keys[0] === "trans_style";
    Object.assign(settings, partial);
    save();
    renderSettings();

    if (!job || !job.id) {
      syncWatchVoiceUi();
      return;
    }

    job.options = { ...(job.options || {}), ...partial };
    if (!onlyTransStyle) {
      if (job.options.voice === "off") {
        stopVoiceNode();
        if (jobOrigOverride === 0 || isYtMode()) jobOrigOverride = 100;
        prefetchAudioStems();
        syncDualAudio(true);
      } else {
        if (jobOrigOverride === 100) {
          jobOrigOverride = isYtMode()
            ? Math.min(Number(settings.orig_vol), 25)
            : (job.options.audio_mode === "mute" ? 0 : null);
        }
        syncDualAudio(true);
      }
      renderVolumeUi();
    }
    const transLabel = TRANS_STYLES[job.options.trans_style] || TRANS_STYLES.cinema;
    syncWatchVoiceUi(
      onlyTransStyle
        ? `Đang đổi dịch phim: ${transLabel}…`
        : (job.options.voice === "off" ? "Đã tắt giọng thuyết minh · chỉ hiện phụ đề" : "Đang cập nhật giọng & tốc độ…"),
      onlyTransStyle ? "working" : (job.options.voice === "off" ? "ok" : "working")
    );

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
          trans_style: job.options.trans_style || settings.trans_style || "cinema",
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
        if (onlyTransStyle) {
          syncWatchVoiceUi(`Đã đổi dịch phim: ${transLabel} (từ đoạn kế tiếp)`, "ok");
        } else if (job.options.voice === "off") {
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
  el.watchTransStyle?.addEventListener("change", () => applyLiveVoiceChange({ trans_style: el.watchTransStyle.value }));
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

  // ---------------- Video mẫu tự động làm mới mỗi ngày (00:00 giờ Việt Nam UTC+7) ----------------
  const DAILY_SAMPLES_STORAGE_KEY = "dichphim_daily_samples_v1";
  let dailySamplesLoadedDay = "";
  let dailySamplesFetching = false;

  function getVietnamDayInfo() {
    const vn = new Date(Date.now() + 7 * 3600 * 1000);
    const y = vn.getUTCFullYear();
    const m = String(vn.getUTCMonth() + 1).padStart(2, "0");
    const d = String(vn.getUTCDate()).padStart(2, "0");
    return { dayKey: `${y}-${m}-${d}`, shortLabel: `${d}/${m}` };
  }

  function updateDailySamplesBadge(shortLabel) {
    if (!el.samplesDailyBadge) return;
    const lbl = shortLabel || getVietnamDayInfo().shortLabel;
    el.samplesDailyBadge.innerHTML = `<i></i>Hôm nay ${escapeHtml(lbl)} · Làm mới mỗi ngày`;
  }

  function resolveSampleThumbUrl(item) {
    if (item && item.thumb_path && String(item.thumb_path).startsWith("/api/")) {
      return api(item.thumb_path);
    }
    const raw = (item && (item.thumbnail || item.fallback_thumb)) || "";
    if (raw.startsWith("./assets/")) return raw.includes("?") ? raw : `${raw}?v=2027bg`;
    return normalizeThumbUrl(raw);
  }

  function renderDailySampleCards(items, meta = {}) {
    if (!el.samplesGrid || !Array.isArray(items) || !items.length) return;
    const frag = document.createDocumentFragment();
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (!it || !it.url) continue;
      const thumbUrl = resolveSampleThumbUrl(it);
      const fallbackRaw = it.fallback_thumb || "./assets/samples/bili-vangia.webp";
      const fallbackUrl = fallbackRaw.includes("?") ? fallbackRaw : `${fallbackRaw}?v=2027bg`;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sample-card";
      btn.dataset.url = it.url;
      btn.dataset.title = it.title || it.url;
      btn.dataset.extractor = it.platform || "Web";
      btn.dataset.thumb = thumbUrl || fallbackUrl;

      const wrap = document.createElement("span");
      wrap.className = "sample-thumb-wrap";

      const img = document.createElement("img");
      img.className = "sample-thumb";
      img.width = 480;
      img.height = 270;
      img.loading = "lazy";
      img.decoding = "async";
      img.referrerPolicy = "no-referrer";
      img.alt = it.title || "";
      img.src = thumbUrl || fallbackUrl;
      img.addEventListener("error", () => {
        if (img.dataset.fallbackApplied) return;
        img.dataset.fallbackApplied = "1";
        img.src = fallbackUrl;
        btn.dataset.thumb = fallbackUrl;
      }, { once: true });

      const badge = document.createElement("span");
      badge.className = `sample-badge ${it.badge_cls || ""}`;
      const dot = document.createElement("i");
      dot.className = `pdot ${it.dot_cls || "pd-web"}`;
      badge.append(dot, document.createTextNode(it.platform || "Video"));

      const dur = document.createElement("span");
      dur.className = "sample-dur";
      dur.textContent = it.dur_text || "HD";

      const play = document.createElement("span");
      play.className = "sample-play";
      play.setAttribute("aria-hidden", "true");
      play.innerHTML = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.5v13l11-6.5z"/></svg>';

      wrap.append(img, badge, dur, play);

      const body = document.createElement("span");
      body.className = "sample-body";
      const titleEl = document.createElement("span");
      titleEl.className = "sample-title";
      titleEl.textContent = it.title || it.url;
      const subEl = document.createElement("span");
      subEl.className = "sample-sub";
      subEl.textContent = it.sub || it.platform || "";
      body.append(titleEl, subEl);

      btn.append(wrap, body);
      frag.append(btn);
    }
    el.samplesGrid.replaceChildren(frag);
    updateDailySamplesBadge(meta.short_label);

    // Đồng bộ luôn kho "Gợi ý phim ngẫu nhiên" theo 6 video mới của hôm nay
    RANDOM_PICKS = items.map((it) => ({
      title: `${it.title} (${it.platform || "Video"})`,
      url: it.url,
      thumbnail: resolveSampleThumbUrl(it),
      extractor: it.platform || "Web",
      voice: it.voice || "auto",
      ai_voice: it.ai_voice || "ai_review",
      note: it.note || "Video mẫu tự động làm mới hôm nay — chạm để dịch & thuyết minh ngay!",
    }));
  }

  const DAILY_SAMPLES_CACHE_VERSION = 2;
  const DAILY_SAMPLES_TTL_MS = 6 * 3600 * 1000;

  function hydrateDailySamplesFromStorage() {
    const today = getVietnamDayInfo();
    updateDailySamplesBadge(today.shortLabel);
    try {
      const cached = JSON.parse(localStorage.getItem(DAILY_SAMPLES_STORAGE_KEY) || "null");
      const fresh = cached
        && cached._v === DAILY_SAMPLES_CACHE_VERSION
        && Number.isFinite(cached._ts)
        && (Date.now() - cached._ts) <= DAILY_SAMPLES_TTL_MS
        && cached.day_key === today.dayKey
        && Array.isArray(cached.items)
        && cached.items.length >= 3;
      if (fresh) {
        renderDailySampleCards(cached.items, cached);
        dailySamplesLoadedDay = cached.day_key;
        return true;
      }
      if (cached) localStorage.removeItem(DAILY_SAMPLES_STORAGE_KEY);
    } catch { /* ignore */ }
    return false;
  }

  async function loadDailySamples(force = false) {
    const today = getVietnamDayInfo();
    if (!force && dailySamplesLoadedDay === today.dayKey) return;
    if (dailySamplesFetching) return;
    dailySamplesFetching = true;
    try {
      await resolveApiBase();
      const ctl = typeof AbortController !== "undefined" ? new AbortController() : null;
      const tid = ctl ? setTimeout(() => ctl.abort(), 14000) : null;
      try {
        const r = await fetch(api("/api/samples/daily"), { cache: "no-store", signal: ctl ? ctl.signal : undefined });
        if (!r.ok) return;
        const data = await r.json();
        if (data && data.day_key && Array.isArray(data.items) && data.items.length >= 3) {
          dailySamplesLoadedDay = data.day_key;
          try {
            localStorage.setItem(DAILY_SAMPLES_STORAGE_KEY, JSON.stringify({
              ...data,
              _v: DAILY_SAMPLES_CACHE_VERSION,
              _ts: Date.now(),
            }));
          } catch { /* ignore */ }
          renderDailySampleCards(data.items, data);
        }
      } finally {
        if (tid) clearTimeout(tid);
      }
    } catch {
      /* Giữ nguyên mẫu dự phòng sẵn có nếu máy chủ đang ngủ */
    } finally {
      dailySamplesFetching = false;
    }
  }

  if (el.samplesGrid) {
    el.samplesGrid.addEventListener("click", (e) => {
      const card = e.target && e.target.closest ? e.target.closest(".sample-card, .sample-chip") : null;
      if (!card || !card.dataset.url) return;
      ensureAudioContext(true);
      const url = card.dataset.url;
      el.input.value = url;
      createJob(url, {
        title: card.dataset.title || undefined,
        thumbnail: card.dataset.thumb || undefined,
        extractor: card.dataset.extractor || undefined,
      });
    });
  }
  hydrateDailySamplesFromStorage();
  loadDailySamples();
  // Tự động kiểm tra đổi ngày lúc 00:00 giờ Việt Nam (kể cả khi giữ tab mở qua đêm)
  setInterval(() => {
    if (!document.hidden && getVietnamDayInfo().dayKey !== dailySamplesLoadedDay) {
      loadDailySamples(true);
    }
  }, 15 * 60 * 1000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && getVietnamDayInfo().dayKey !== dailySamplesLoadedDay) {
      loadDailySamples(true);
    }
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
      if (dailySamplesLoadedDay !== getVietnamDayInfo().dayKey) {
        loadDailySamples();
      }

      authProviders = h.auth_providers || h.settings?.auth_providers || { google: false, facebook: false };
      const srvMaxUpload = Number(h.max_upload_mb || h.settings?.max_upload_mb || 0);
      if (srvMaxUpload > 0) {
        maxUploadMb = srvMaxUpload;
        if (el.uploadMaxMb) el.uploadMaxMb.textContent = String(maxUploadMb);
      }
      const hasGemini = Boolean(h.gemini || (h.settings && h.settings.has_gemini_key));
      const geminiCount = Number(h.gemini_key_count || h.settings?.gemini_key_count || (hasGemini ? 1 : 0));
      const geminiReady = typeof h.gemini_ready_keys === "number" ? h.gemini_ready_keys : geminiCount;
      const geminiCooling = Boolean(h.gemini_in_cooldown);
      const hasGroq = Boolean(h.groq || (h.settings && h.settings.has_groq_key));
      const groqCount = Number(h.groq_key_count || h.settings?.groq_key_count || (hasGroq ? 1 : 0));
      const groqReady = typeof h.groq_ready_keys === "number" ? h.groq_ready_keys : groqCount;
      const groqCooling = Boolean(h.groq_in_cooldown);
      byteplusTtsReady = Boolean(h.byteplus_tts || h.settings?.has_byteplus_tts || h.voices?.byteplus_tts);

      el.sys.innerHTML = "";
      if (hasGemini) {
        const rawGm = String(h.ai_diag?.last_model || h.gemini_model || "").trim();
        const prettyGm = rawGm === "gemini-4-neon"
          ? "Gemini 4 Neon"
          : rawGm === "gemini-helium"
            ? "Gemini Helium"
            : rawGm === "gemini-4-hydrogen"
              ? "Gemini 4 Hydrogen"
              : (rawGm ? rawGm : "Gemini AI");
        const gLabel = geminiCount > 1
          ? `${prettyGm} · ${geminiReady}/${geminiCount} key`
          : (geminiCooling ? `${prettyGm} (nghỉ 429)` : prettyGm);
        const gTip = geminiCount > 1
          ? `Mô hình ${rawGm || "gemini-helium"} · Xoay vòng ${geminiCount} khoá Gemini (sẵn sàng ${geminiReady}/${geminiCount})${hasGroq ? ` + dự phòng Groq (${groqReady}/${groqCount} key)` : ""}`
          : `Mô hình ${rawGm || "gemini-helium"} · Hệ thống AI trực tuyến${hasGroq ? ` · Dự phòng Groq (${groqReady}/${groqCount} key)` : ""}`;
        el.sys.append(chipEl(geminiCooling ? "standby" : "on", gLabel, gTip));
      } else if (hasGroq) {
        const qLabel = groqCount > 1 ? `Groq AI · ${groqReady}/${groqCount} key` : "Groq AI";
        el.sys.append(chipEl(groqCooling ? "standby" : "on", qLabel, `Groq Cloud Whisper + LLM trực tuyến (${groqReady}/${groqCount} khoá sẵn sàng)`));
      } else if (h.whisper) {
        el.sys.append(chipEl("standby", "Whisper AI", "Chế độ nhận dạng giọng nói tự động"));
      } else {
        el.sys.append(chipEl("off", "Đang bảo trì", "Hệ thống AI tạm thời bảo trì"));
      }
      if (hasGemini && hasGroq) {
        const groqTakingOver = geminiCooling && groqReady > 0;
        const fbLabel = groqTakingOver
          ? `Groq Dự phòng · Đang chạy`
          : (groqCount > 1 ? `Groq Dự phòng · ${groqReady}/${groqCount}` : "Groq Dự phòng");
        const fbTip = groqTakingOver
          ? `Toàn bộ khoá Gemini đang nghỉ hạn mức → Groq Cloud (${groqReady}/${groqCount} key) đang tự động gánh tải`
          : `Tự động chuyển sang Groq Cloud (${groqReady}/${groqCount} key) khi Gemini chạm giới hạn 429`;
        el.sys.append(chipEl(groqCooling ? "standby" : "on", fbLabel, fbTip));
      }
      const hasSep = Boolean(h.vocal_separation || h.demucs);
      const sepLabel = h.demucs
        ? "Demucs AI · tách giọng nói, giữ 100% âm thanh nền"
        : hasSep
          ? "STFT siêu tốc · tách giọng nói, giữ 100% âm thanh nền"
          : "Giảm nhỏ tiếng gốc";
      el.sys.append(chipEl(hasSep ? "on" : "off", "Tách giọng AI", sepLabel));
      if (byteplusTtsReady) {
        el.sys.append(chipEl("on", "BytePlus BV", "API BytePlus Speech chính thức đang kích hoạt cho các giọng BV & BigTTS"));
      }

      if (!hasGemini && !hasGroq && !h.whisper) {
        showNotice("<span>Máy chủ AI đang bảo trì ngắn hạn. Vui lòng thử lại sau ít phút.</span>");
      } else {
        el.notice.hidden = true;
      }

      const sepBtn = $("#audio-separate");
      if (sepBtn) {
        if (hasSep) {
          sepBtn.disabled = false;
          delete sepBtn.dataset.locked;
          sepBtn.title = "Mặc định: chỉ tách riêng giọng nói để thuyết minh, giữ nguyên 100% âm thanh nền & nhạc hát gốc";
        } else {
          sepBtn.disabled = true;
          sepBtn.dataset.locked = "1";
          sepBtn.title = "Máy chủ dùng chế độ giảm nhỏ tiếng gốc siêu nhanh";
          if (settings.audio_mode === "separate") settings.audio_mode = "duck";
        }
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

  function renderAiKeyList(container, rows, provider) {
    if (!container) return;
    const list = Array.isArray(rows) ? rows : [];
    container.innerHTML = "";
    if (!list.length) {
      container.hidden = true;
      return;
    }
    container.hidden = false;
    for (const row of list) {
      const pill = document.createElement("span");
      const st = row.status || "ready";
      pill.className = `ai-key-pill is-${st}`;
      const dot = document.createElement("span");
      dot.className = "ai-dot";
      const lbl = document.createElement("span");
      let stTxt = "OK";
      if (st === "cooldown") stTxt = `nghỉ ${row.cooldown_left_s || 0}s`;
      else if (st === "invalid") stTxt = "lỗi key";
      else if (row.ok > 0) stTxt = `${row.ok} OK`;
      lbl.textContent = `#${row.index} ${row.masked} · ${stTxt}`;
      const src = document.createElement("span");
      src.className = "ai-key-src";
      src.textContent = row.kind === "vertex" ? `Vertex·${row.source || "ui"}` : (row.source || "ui");
      pill.title = [
        `Khoá ${provider === "groq" ? "Groq" : (row.kind === "vertex" ? "Gemini Vertex Express" : "Gemini AI Studio")} #${row.index} (${row.masked}) · Nguồn: ${row.source || "ui"}`,
        `Trạng thái: ${st === "ready" ? "Sẵn sàng" : (st === "invalid" ? "Khoá lỗi / bị từ chối" : `Đang nghỉ ${row.cooldown_left_s || 0}s`)}`,
        `Thành công: ${row.ok || 0} · Lỗi: ${row.errors || 0}`,
        row.last_model ? `Model gần nhất: ${row.last_model}` : "",
        row.last_error ? `Ghi chú lỗi: ${row.last_error}` : "",
      ].filter(Boolean).join("\n");
      pill.append(dot, lbl, src);
      if (row.removable && row.fp) {
        const rm = document.createElement("button");
        rm.type = "button";
        rm.className = "ai-key-rm";
        rm.title = `Xoá riêng khoá #${row.index} (${row.masked}) khỏi danh sách tuỳ chỉnh`;
        rm.textContent = "×";
        rm.addEventListener("click", async () => {
          rm.disabled = true;
          try {
            const payload = provider === "groq"
              ? { remove_groq_key_fp: row.fp }
              : { remove_gemini_key_fp: row.fp };
            await postAdminSettings(payload);
            showAdminMsg(el.adminSaveMsg, `Đã xoá khoá ${provider === "groq" ? "Groq" : "Gemini"} #${row.index} (${row.masked}).`, true);
          } catch (err) {
            showAdminMsg(el.adminSaveMsg, err.message, false);
          }
        });
        pill.append(rm);
      }
      container.append(pill);
    }
  }

  function populateAdminSettings(pub) {
    if (!pub) return;
    el.cfgModel.value = pub.model || "gemini-helium";
    const pool = pub.ai_pool || {};
    const gKeys = Array.isArray(pub.masked_keys) ? pub.masked_keys : (pub.masked_key ? [pub.masked_key] : []);
    const gCount = Number(pub.gemini_key_count || gKeys.length || 0);
    const gReady = typeof pool.gemini_ready_keys === "number" ? pool.gemini_ready_keys : gCount;
    if (pub.has_gemini_key) {
      const preview = gKeys.slice(0, 2).join(", ") + (gKeys.length > 2 ? ` +${gKeys.length - 2}` : "");
      el.cfgKeyBadge.textContent = gCount > 1
        ? `Xoay vòng ${gReady}/${gCount} key (${preview})`
        : (gReady > 0 ? `Sẵn sàng (${pub.masked_key || "••••"})` : `Đang nghỉ (${pub.masked_key || "••••"})`);
      el.cfgKeyBadge.classList.toggle("active", gReady > 0);
      el.cfgKeyBadge.classList.toggle("warn", gCount > 0 && gReady === 0);
    } else {
      el.cfgKeyBadge.textContent = "Chưa gắn key";
      el.cfgKeyBadge.classList.remove("active", "warn");
    }
    renderAiKeyList(el.cfgGeminiKeyList, pool.gemini_keys, "gemini");
    if (el.cfgGeminiPoolNote) {
      if (gCount > 0) {
        const rot = Number(pool.gemini_rotations || 0);
        const ok = Number(pool.gemini_ok || 0);
        const eta = pool.gemini_in_cooldown && pool.gemini_next_ready_in > 0
          ? ` · Hồi phục sau ~${Math.ceil(pool.gemini_next_ready_in)}s`
          : "";
        el.cfgGeminiPoolNote.textContent =
          `Đang nạp ${gCount} khoá Gemini (UI: ${pub.ui_gemini_key_count || 0} · Env: ${pub.env_gemini_key_count || 0}) · Sẵn sàng: ${gReady}/${gCount}${eta} · Thành công: ${ok} · Xoay vòng: ${rot} lần.`;
      } else {
        el.cfgGeminiPoolNote.textContent =
          "Hỗ trợ nhiều key cùng lúc (mỗi dòng 1 key hoặc biến GEMINI_API_KEYS / GEMINI_API_KEY_1..50 trên Render). Khi 1 key chạm 429 hoặc lỗi, hệ thống cô lập riêng key đó và tự xoay sang key kế tiếp trong 0ms.";
      }
    }

    const gq = pub.groq || {};
    const qKeys = Array.isArray(gq.masked_keys) ? gq.masked_keys : (gq.masked_key ? [gq.masked_key] : []);
    const qCount = Number(gq.key_count || qKeys.length || 0);
    const qReady = typeof pool.groq_ready_keys === "number" ? pool.groq_ready_keys : qCount;
    if (el.cfgGroqBadge) {
      if (gq.enabled) {
        const qPrev = qKeys.slice(0, 2).join(", ") + (qKeys.length > 2 ? ` +${qKeys.length - 2}` : "");
        el.cfgGroqBadge.textContent = qCount > 1
          ? `Dự phòng ${qReady}/${qCount} key (${qPrev})`
          : (qReady > 0 ? `Sẵn sàng (${gq.masked_key || "••••"})` : `Đang nghỉ (${gq.masked_key || "••••"})`);
      } else {
        el.cfgGroqBadge.textContent = "Chưa gắn key dự phòng";
      }
      el.cfgGroqBadge.classList.toggle("active", Boolean(gq.enabled) && qReady > 0);
      el.cfgGroqBadge.classList.toggle("warn", Boolean(gq.enabled) && qReady === 0);
    }
    renderAiKeyList(el.cfgGroqKeyList, pool.groq_keys, "groq");
    if (el.cfgGroqKey) el.cfgGroqKey.value = "";
    if (el.cfgGroqWhisper && gq.whisper_model) el.cfgGroqWhisper.value = gq.whisper_model;
    if (el.cfgGroqLlm && gq.llm_model) el.cfgGroqLlm.value = gq.llm_model;
    if (el.cfgGroqPoolNote) {
      if (gq.enabled) {
        const fbCnt = Number(pool.groq_fallbacks || 0);
        const qRot = Number(pool.groq_rotations || 0);
        const qOk = Number(pool.groq_ok || 0);
        const qEta = pool.groq_in_cooldown && pool.groq_next_ready_in > 0
          ? ` · Hồi phục sau ~${Math.ceil(pool.groq_next_ready_in)}s`
          : "";
        el.cfgGroqPoolNote.textContent =
          `Đang bật ${qCount} khoá Groq dự phòng (UI: ${gq.ui_key_count || 0} · Env: ${gq.env_key_count || 0}) · Sẵn sàng: ${qReady}/${qCount}${qEta} · Dự phòng: ${fbCnt} lần (thành công ${qOk}, xoay ${qRot} lần).`;
      } else {
        el.cfgGroqPoolNote.textContent =
          "Khi tất cả khoá Gemini chạm giới hạn 429 hoặc lỗi, máy chủ tự động chuyển sang Groq Cloud (Whisper + LLM) không tốn RAM Render, rồi tự quay lại Gemini ngay khi hết cooldown.";
      }
    }

    if (el.aiPoolSummary) {
      const hint = pool.active_engine_hint || "none";
      const hintLabel = hint === "gemini"
        ? `Gemini AI (${gReady}/${gCount} key sẵn sàng)`
        : hint === "groq"
          ? `Groq Cloud Dự phòng (${qReady}/${qCount} key sẵn sàng)`
          : hint === "cooldown"
            ? "Toàn bộ khoá đám mây đang nghỉ cooldown"
            : hint === "whisper"
              ? "Whisper ngoại tuyến"
              : "Chưa gắn khoá AI";
      const lastUsed = pool.last_engine
        ? ` · Gần nhất: ${pool.last_engine.toUpperCase()} ${pool.last_key_tag || ""} (${pool.last_model || ""})`
        : "";
      const rec = Number(pool.gemini_recoveries || 0);
      const recTxt = rec > 0 ? ` · Tự quay về Gemini: ${rec} lần` : "";
      el.aiPoolSummary.innerHTML = `<b>Động cơ hiện tại:</b> ${escapeHtml(hintLabel)}${escapeHtml(lastUsed)}<br>` +
        `Gemini OK: <b>${Number(pool.gemini_ok || 0)}</b> · Xoay vòng: <b>${Number(pool.gemini_rotations || 0)}</b> · ` +
        `Dự phòng Groq: <b>${Number(pool.groq_fallbacks || 0)}</b> (OK: <b>${Number(pool.groq_ok || 0)}</b>)${escapeHtml(recTxt)}`;
    }

    const bp = pub.byteplus_tts || {};
    if (el.cfgBpBadge) {
      el.cfgBpBadge.textContent = bp.enabled
        ? `Đã kích hoạt BytePlus BV (${bp.masked_key || "••••"})`
        : "Đang dùng mô phỏng miễn phí";
      el.cfgBpBadge.classList.toggle("active", Boolean(bp.enabled));
    }
    if (el.cfgBpKey) el.cfgBpKey.value = "";
    if (el.cfgBpAppId) el.cfgBpAppId.value = bp.app_id || "";
    if (el.cfgBpAccess) el.cfgBpAccess.value = "";
    if (el.cfgBpEndpoint) el.cfgBpEndpoint.value = bp.endpoint || "";
    if (el.cfgBpResource) el.cfgBpResource.value = bp.resource_id || "";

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
    if (el.cfgGroqKey) el.cfgGroqKey.value = "";
    el.cfgCookiesText.value = "";
    if (el.cfgBpKey) el.cfgBpKey.value = "";
    if (el.cfgBpAccess) el.cfgBpAccess.value = "";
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
      showAdminMsg(el.adminLoginMsg, err.message || "Không mở khoá được quyền Quản trị.", false);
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

  el.testAiKeysBtn?.addEventListener("click", async () => {
    el.testAiKeysBtn.disabled = true;
    showAdminMsg(el.adminSaveMsg, "Đang kiểm tra trực tiếp toàn bộ khoá Gemini & Groq (0 token)…", true);
    try {
      await resolveApiBase();
      const res = await fetch(api("/api/admin/ai/test"), {
        method: "POST",
        headers: adminHeaders(),
      });
      if (res.status === 403) {
        saveAdminToken("");
        setAdminModalUnlocked(false);
        throw new Error("Phiên quản trị đã hết hạn. Vui lòng mở khoá lại.");
      }
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.detail || "Không kiểm tra được khoá AI.");
      if (d.settings) populateAdminSettings(d.settings);
      await loadHealth();
      const summary = `Kiểm tra xong: Gemini ${d.gemini_ok || 0}/${d.gemini_total || 0} hợp lệ · Groq ${d.groq_ok || 0}/${d.groq_total || 0} hợp lệ.`;
      const allOk = (d.gemini_ok === d.gemini_total) && (d.groq_ok === d.groq_total) && ((d.gemini_total || 0) + (d.groq_total || 0) > 0);
      showAdminMsg(el.adminSaveMsg, summary, allOk || (d.gemini_ok || 0) + (d.groq_ok || 0) > 0);
    } catch (err) {
      showAdminMsg(el.adminSaveMsg, err.message || "Lỗi kiểm tra khoá AI.", false);
    } finally {
      el.testAiKeysBtn.disabled = false;
    }
  });

  el.resetAiCdBtn?.addEventListener("click", async () => {
    el.resetAiCdBtn.disabled = true;
    try {
      await resolveApiBase();
      const res = await fetch(api("/api/admin/ai/reset-cooldown"), {
        method: "POST",
        headers: adminHeaders(),
      });
      if (res.status === 403) {
        saveAdminToken("");
        setAdminModalUnlocked(false);
        throw new Error("Phiên quản trị đã hết hạn. Vui lòng mở khoá lại.");
      }
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.detail || "Không làm mới được cooldown.");
      populateAdminSettings(d);
      await loadHealth();
      showAdminMsg(el.adminSaveMsg, "Đã xoá toàn bộ cooldown của Gemini & Groq — tất cả khoá đã sẵn sàng xoay vòng!", true);
    } catch (err) {
      showAdminMsg(el.adminSaveMsg, err.message || "Lỗi làm mới cooldown.", false);
    } finally {
      el.resetAiCdBtn.disabled = false;
    }
  });

  el.refreshAiPoolBtn?.addEventListener("click", async () => {
    el.refreshAiPoolBtn.disabled = true;
    try {
      await resolveApiBase();
      const res = await fetch(api("/api/admin/settings"), {
        headers: adminHeaders(),
        cache: "no-store",
      });
      if (res.status === 403) {
        saveAdminToken("");
        setAdminModalUnlocked(false);
        throw new Error("Phiên quản trị đã hết hạn. Vui lòng mở khoá lại.");
      }
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.detail || "Không cập nhật được trạng thái.");
      populateAdminSettings(d);
      await loadHealth();
      showAdminMsg(el.adminSaveMsg, "Đã cập nhật trạng thái cụm khoá AI mới nhất.", true);
    } catch (err) {
      showAdminMsg(el.adminSaveMsg, err.message || "Lỗi cập nhật trạng thái.", false);
    } finally {
      el.refreshAiPoolBtn.disabled = false;
    }
  });

  el.clearKeyBtn.addEventListener("click", async () => {
    try {
      await postAdminSettings({ gemini_api_key: "", gemini_keys_mode: "replace" });
      showAdminMsg(el.adminSaveMsg, "Đã xoá toàn bộ key Gemini tuỳ chỉnh (quay về biến môi trường máy chủ).", true);
    } catch (err) {
      showAdminMsg(el.adminSaveMsg, err.message, false);
    }
  });

  el.clearGroqBtn?.addEventListener("click", async () => {
    if (el.cfgGroqKey) el.cfgGroqKey.value = "";
    try {
      await postAdminSettings({ groq_api_key: "", groq_keys_mode: "replace" });
      showAdminMsg(el.adminSaveMsg, "Đã xoá toàn bộ khoá Groq tuỳ chỉnh (quay về biến môi trường máy chủ nếu có).", true);
    } catch (err) {
      showAdminMsg(el.adminSaveMsg, err.message, false);
    }
  });

  el.clearBpBtn?.addEventListener("click", async () => {
    try {
      await postAdminSettings({
        byteplus_api_key: "",
        byteplus_app_id: "",
        byteplus_access_key: "",
        byteplus_tts_url: "",
        byteplus_resource_id: "",
      });
      showAdminMsg(el.adminSaveMsg, "Đã xoá khoá BytePlus (quay về chế độ mô phỏng Edge Neural + FX miễn phí).", true);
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
      const newGroqKey = el.cfgGroqKey ? el.cfgGroqKey.value.trim() : "";
      const newCookies = el.cfgCookiesText.value.trim();
      const bpKey = el.cfgBpKey ? el.cfgBpKey.value.trim() : "";
      const bpAppId = el.cfgBpAppId ? el.cfgBpAppId.value.trim() : "";
      const bpAccess = el.cfgBpAccess ? el.cfgBpAccess.value.trim() : "";
      const bpEndpoint = el.cfgBpEndpoint ? el.cfgBpEndpoint.value.trim() : "";
      const bpResource = el.cfgBpResource ? el.cfgBpResource.value.trim() : "";
      const gId = el.cfgGoogleId ? el.cfgGoogleId.value.trim() : "";
      const gSec = el.cfgGoogleSecret ? el.cfgGoogleSecret.value.trim() : "";
      const fId = el.cfgFbId ? el.cfgFbId.value.trim() : "";
      const fSec = el.cfgFbSecret ? el.cfgFbSecret.value.trim() : "";
      const newPw = el.cfgNewAdminPw ? el.cfgNewAdminPw.value.trim() : "";

      if (newKey) {
        payload.gemini_api_key = newKey;
        payload.gemini_keys_mode = el.cfgGeminiAppend?.checked ? "append" : "replace";
      }
      if (newGroqKey) {
        payload.groq_api_key = newGroqKey;
        payload.groq_keys_mode = el.cfgGroqAppend?.checked ? "append" : "replace";
      }
      if (el.cfgGroqWhisper) payload.groq_whisper_model = el.cfgGroqWhisper.value;
      if (el.cfgGroqLlm) payload.groq_llm_model = el.cfgGroqLlm.value;
      if (newCookies) payload.cookies_text = newCookies;
      if (bpKey) payload.byteplus_api_key = bpKey;
      if (el.cfgBpAppId) payload.byteplus_app_id = bpAppId;
      if (bpAccess) payload.byteplus_access_key = bpAccess;
      if (el.cfgBpEndpoint) payload.byteplus_tts_url = bpEndpoint;
      if (el.cfgBpResource) payload.byteplus_resource_id = bpResource;
      if (el.cfgGoogleId) payload.google_client_id = gId;
      if (gSec) payload.google_client_secret = gSec;
      if (el.cfgFbId) payload.facebook_app_id = fId;
      if (fSec) payload.facebook_app_secret = fSec;
      if (newPw) payload.new_admin_password = newPw;

      await postAdminSettings(payload);
      el.cfgKey.value = "";
      if (el.cfgGroqKey) el.cfgGroqKey.value = "";
      el.cfgCookiesText.value = "";
      if (el.cfgBpKey) el.cfgBpKey.value = "";
      if (el.cfgBpAccess) el.cfgBpAccess.value = "";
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

  // ---------------- job lifecycle & local file upload ----------------
  const isUploadUrl = (u) => /^upload:\/\//i.test(String(u || ""));
  const ALLOWED_UPLOAD_EXT_RE = /\.(mp4|mkv|webm|mov|m4v|avi|ts|flv|wmv|mpeg|mpg|3gp|mp3|m4a|wav|ogg|flac|aac|opus|wma)$/i;

  function triggerFilePicker() {
    if (uploadInFlight || !el.uploadInput) return;
    el.uploadInput.value = "";
    el.uploadInput.click();
  }

  function setUploadUiState(busy, pct = 0, text = "") {
    uploadInFlight = busy;
    if (el.uploadBtn) el.uploadBtn.disabled = busy;
    if (el.submit) el.submit.disabled = busy;
    if (el.uploadDropbar) el.uploadDropbar.classList.toggle("is-uploading", busy);
    if (el.uploadProgWrap) el.uploadProgWrap.hidden = !busy;
    const clamped = Math.max(0, Math.min(100, Number(pct || 0)));
    if (el.uploadProgBar) el.uploadProgBar.style.width = `${clamped}%`;
    if (el.uploadPandaMover) {
      el.uploadPandaMover.style.transform = `translateX(clamp(0px, calc(${clamped.toFixed(2)}% - var(--panda-w) * 0.5), calc(100% - var(--panda-w))))`;
    }
    if (el.uploadProgText && text) el.uploadProgText.textContent = text;
  }

  async function uploadLocalFile(file) {
    if (!file || uploadInFlight) return;
    const isMediaType = /^(video|audio)\//i.test(file.type || "") || ALLOWED_UPLOAD_EXT_RE.test(file.name || "");
    if (!isMediaType) {
      const msg = "Định dạng tệp chưa được hỗ trợ. Hãy chọn tệp video/âm thanh như MP4, MKV, WebM, MOV, MP3, M4A, WAV…";
      if (!el.watch.hidden) {
        setStatus({ title: "Định dạng tệp không hợp lệ", detail: msg, error: true, showUpload: true, showHome: true });
      } else {
        showNotice(`<span>${escapeHtml(msg)}</span>`);
      }
      return;
    }
    const maxBytes = maxUploadMb * 1024 * 1024;
    if (file.size <= 0) {
      showNotice("<span>Tệp đã chọn bị trống. Vui lòng chọn tệp khác.</span>");
      return;
    }
    if (file.size > maxBytes) {
      const mb = (file.size / (1024 * 1024)).toFixed(1);
      const msg = `Tệp «${file.name}» có dung lượng ${mb} MB, vượt quá giới hạn tối đa ${maxUploadMb} MB của máy chủ.`;
      if (!el.watch.hidden) {
        setStatus({ title: "Tệp vượt quá dung lượng cho phép", detail: msg, error: true, showUpload: true, showHome: true });
      } else {
        showNotice(`<span>${escapeHtml(msg)}</span>`);
      }
      return;
    }

    ensureAudioContext(true);
    stopVoicePreview();
    el.notice.hidden = true;
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    const inWatch = !el.watch.hidden;
    setUploadUiState(true, 2, `Đang tải lên «${file.name}» (${sizeMb} MB)… 0%`);
    if (inWatch) {
      setStatus({
        title: "Đang tải tệp video lên máy chủ…",
        detail: `${file.name} (${sizeMb} MB) · 0%`,
        progress: 0.02,
      });
    }

    try {
      await resolveApiBase();
      const fd = new FormData();
      fd.append("file", file, file.name);
      fd.append("target_lang", settings.target_lang);
      fd.append("voice", settings.voice);
      fd.append("female_voice", settings.female_voice);
      fd.append("male_voice", settings.male_voice);
      fd.append("ai_voice", settings.ai_voice);
      fd.append("dub_style", settings.dub_style);
      fd.append("dub_speed", String(Number(settings.dub_speed || 1.0)));
      fd.append("trans_style", settings.trans_style || "cinema");
      fd.append("audio_mode", settings.audio_mode);
      fd.append("chunk_seconds", String(Number(settings.chunk_seconds)));
      fd.append("engine", "auto");

      const data = await new Promise((resolveReq, rejectReq) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", api("/api/jobs/upload"), true);
        const hdrs = authHeaders();
        for (const [k, v] of Object.entries(hdrs)) {
          xhr.setRequestHeader(k, v);
        }
        xhr.upload.onprogress = (ev) => {
          if (!ev.lengthComputable || ev.total <= 0) return;
          const pct = Math.min(99, Math.round((ev.loaded / ev.total) * 100));
          const msg = pct >= 99
            ? `Đang kiểm tra định dạng «${file.name}» trên máy chủ…`
            : `Đang tải lên «${file.name}» (${sizeMb} MB)… ${pct}%`;
          setUploadUiState(true, pct, msg);
          if (!el.watch.hidden) {
            setStatus({
              title: pct >= 99 ? "Đang kiểm tra tệp media…" : "Đang tải tệp video lên máy chủ…",
              detail: `${file.name} (${sizeMb} MB) · ${pct}%`,
              progress: Math.max(0.05, pct / 100),
            });
          }
        };
        xhr.onload = () => {
          let payload = null;
          try { payload = JSON.parse(xhr.responseText || "{}"); } catch { payload = null; }
          if (xhr.status >= 200 && xhr.status < 300 && payload && payload.id) {
            resolveReq(payload);
          } else {
            rejectReq(new Error((payload && payload.detail) || `Không tải lên được tệp (HTTP ${xhr.status || 502})`));
          }
        };
        xhr.onerror = () => rejectReq(new Error("Mất kết nối trong khi tải tệp lên máy chủ. Vui lòng thử lại."));
        xhr.onabort = () => rejectReq(new Error("Đã huỷ quá trình tải tệp lên."));
        xhr.send(fd);
      });

      backendOnline = true;
      el.notice.hidden = true;
      setUploadUiState(false, 0, "");
      openJob(data, { resumeTime: 0 });
    } catch (err) {
      const msg = err && /Failed to fetch|Mất kết nối|HTTP 5\d\d/i.test(String(err.message || err))
        ? "Máy chủ xử lý video AI đang khởi động lại hoặc mất kết nối, vui lòng thử tải lên lại sau vài giây."
        : (err?.message || "Không tải tệp lên được.");
      setUploadUiState(false, 0, "");
      if (!el.watch.hidden) {
        setStatus({ title: "Không tải lên được tệp này", detail: msg, error: true, showUpload: true, showHome: true });
      } else {
        showNotice(
          `<span>${escapeHtml(msg)}</span>` +
          '<button type="button" class="link-btn" id="err-upload-retry">Chọn tệp khác</button>'
        );
        $("#err-upload-retry")?.addEventListener("click", () => { el.notice.hidden = true; triggerFilePicker(); });
      }
      scheduleHealthRetry();
    }
  }

  el.uploadBtn?.addEventListener("click", () => { ensureAudioContext(true); triggerFilePicker(); });
  el.errUploadBtn?.addEventListener("click", () => { ensureAudioContext(true); triggerFilePicker(); });
  el.uploadDropbar?.addEventListener("click", () => { ensureAudioContext(true); triggerFilePicker(); });
  el.uploadDropbar?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      ensureAudioContext(true);
      triggerFilePicker();
    }
  });
  el.uploadInput?.addEventListener("change", () => {
    const f = el.uploadInput.files && el.uploadInput.files[0];
    if (f) uploadLocalFile(f);
  });

  function bindFileDropZone(target) {
    if (!target) return;
    let dragDepth = 0;
    const clearDrag = () => { dragDepth = 0; target.classList.remove("is-dragover"); };
    target.addEventListener("dragenter", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
      dragDepth++;
      target.classList.add("is-dragover");
    });
    target.addEventListener("dragover", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
    });
    target.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) target.classList.remove("is-dragover");
    });
    target.addEventListener("drop", (e) => {
      const files = e.dataTransfer && e.dataTransfer.files;
      if (!files || !files.length) return;
      e.preventDefault();
      clearDrag();
      uploadLocalFile(files[0]);
    });
  }
  bindFileDropZone(el.uploadDropbar);
  bindFileDropZone(el.form);

  // ---------------- Quét lấy video từ trang web khác & Bookmarklet 1 chạm ----------------
  let wgScanInFlight = false;
  let wgActiveTab = "scan";

  function buildWebBookmarkletHref() {
    const appOrigin = (window.location.origin + window.location.pathname).replace(/index\.html$/i, "");
    const safeApp = JSON.stringify(appOrigin);
    const code = `(function(){`
      + `var a=${safeApp},r=location.href,f="",s=0;`
      + `function c(u,p){if(!u||typeof u!=="string")return;u=u.trim();if(u.indexOf("//")===0)u=location.protocol+u;if(!/^https?:\\/\\//i.test(u))return;if(/doubleclick|googlesyndication|adnxs|vast|vpaid/i.test(u))return;if(p>s){s=p;f=u;}}`
      + `try{var vs=document.querySelectorAll("video,video source");for(var i=0;i<vs.length;i++){var u=vs[i].currentSrc||vs[i].src||vs[i].getAttribute("data-src");if(u&&/^https?:\\/\\//i.test(u))c(u,/\\.m3u8(\\?|$)/i.test(u)?95:90);}}catch(e){}`
      + `try{var pf=performance.getEntriesByType?performance.getEntriesByType("resource"):[];for(var j=pf.length-1;j>=0;j--){var n=pf[j].name||"";if(/\\.m3u8(\\?|$)/i.test(n))c(n,/master|index|playlist/i.test(n)?100:94);else if(/\\.mpd(\\?|$)/i.test(n))c(n,88);else if(/\\.(mp4|m4v|webm)(\\?|$)/i.test(n))c(n,85);}}catch(e){}`
      + `try{var ifs=document.querySelectorAll("iframe[src]");for(var k=0;k<ifs.length;k++){var iu=ifs[k].src||"";if(/youtube|youtu\\.be|vimeo|bilibili|dailymotion|ok\\.ru|vk\\.com|twitch|facebook\\.com\\/plugins\\/video|rumble|streamable/i.test(iu))c(iu,82);}}catch(e){}`
      + `var t=f||r,q="?url="+encodeURIComponent(t)+"&referer="+encodeURIComponent(r)+(f?"":"&scan=1");`
      + `window.open(a+q,"_blank");`
      + `})();`;
    return `javascript:${code}`;
  }

  function syncBookmarkletLink() {
    if (!el.wgBookmarkletLink) return;
    const href = buildWebBookmarkletHref();
    el.wgBookmarkletLink.setAttribute("href", href);
    el.wgBookmarkletLink.dataset.bmCode = href;
  }

  function setWebGrabTab(tab) {
    wgActiveTab = tab === "bm" ? "bm" : "scan";
    const isScan = wgActiveTab === "scan";
    if (el.wgTabScan) {
      el.wgTabScan.classList.toggle("is-active", isScan);
      el.wgTabScan.setAttribute("aria-selected", String(isScan));
    }
    if (el.wgTabBm) {
      el.wgTabBm.classList.toggle("is-active", !isScan);
      el.wgTabBm.setAttribute("aria-selected", String(!isScan));
    }
    if (el.wgPanelScan) el.wgPanelScan.hidden = !isScan;
    if (el.wgPanelBm) el.wgPanelBm.hidden = isScan;
    if (!isScan) syncBookmarkletLink();
  }

  function setWgStatus(text, { loading = false, error = false } = {}) {
    if (!el.wgStatus) return;
    if (!text) {
      el.wgStatus.hidden = true;
      return;
    }
    el.wgStatus.hidden = false;
    el.wgStatus.classList.toggle("is-error", Boolean(error));
    if (el.wgSpinner) el.wgSpinner.hidden = !loading;
    if (el.wgStatusText) el.wgStatusText.textContent = text;
  }

  function openWebGrabModal({ url = "", referer = "", autoScan = false, tab = "scan" } = {}) {
    if (!el.wgModal) return;
    syncBookmarkletLink();
    setWebGrabTab(tab);
    const cleanU = String(url || "").trim();
    const cleanR = String(referer || "").trim();
    if (el.wgUrlInput) el.wgUrlInput.value = cleanU;
    if (el.wgRefererInput) el.wgRefererInput.value = cleanR;
    if (el.wgAdvanced && cleanR) el.wgAdvanced.open = true;
    if (!autoScan && !cleanU) {
      setWgStatus("");
      if (el.wgResults) el.wgResults.hidden = true;
    }
    if (!el.wgModal.open) {
      try { el.wgModal.showModal(); } catch { el.wgModal.setAttribute("open", ""); }
    }
    if (autoScan && /^https?:\/\//i.test(cleanU)) {
      runWebScan(cleanU, cleanR);
    } else if (tab === "scan") {
      setTimeout(() => { try { el.wgUrlInput?.focus(); } catch { /* ignore */ } }, 40);
    }
  }

  function closeWebGrabModal() {
    if (!el.wgModal) return;
    try { el.wgModal.close(); } catch { el.wgModal.removeAttribute("open"); }
  }

  function kindBadgeLabel(kind) {
    return ({
      hls: "HLS .m3u8",
      mp4: "MP4 / Video",
      dash: "DASH .mpd",
      embed: "Trình phát nhúng",
      audio: "Âm thanh",
      web: "Web",
    })[kind] || "Video";
  }

  function renderWebScanResult(data) {
    if (!el.wgResults || !el.wgList) return;
    const cands = Array.isArray(data && data.candidates) ? data.candidates : [];
    const pageTitle = (data && data.page_title) || "Trang web";
    const pageUrl = (data && data.page_url) || "";
    const thumb = (data && data.thumbnail) || "";
    const ifrCount = Number((data && data.scanned_iframes) || 0);

    if (el.wgPageTitle) el.wgPageTitle.textContent = pageTitle;
    if (el.wgPageSub) {
      let hostTxt = pageUrl;
      try { hostTxt = new URL(pageUrl).hostname + (ifrCount > 0 ? ` · Đã quét ${ifrCount} khung iframe` : ""); } catch { /* ignore */ }
      el.wgPageSub.textContent = hostTxt;
    }
    if (el.wgPageThumb) {
      if (thumb && /^https?:\/\//i.test(thumb)) {
        el.wgPageThumb.referrerPolicy = "no-referrer";
        el.wgPageThumb.src = normalizeThumbUrl(thumb);
        el.wgPageThumb.hidden = false;
        el.wgPageThumb.onerror = () => { el.wgPageThumb.hidden = true; };
      } else {
        el.wgPageThumb.hidden = true;
      }
    }
    if (el.wgPageCount) {
      el.wgPageCount.textContent = `${cands.length} video`;
      el.wgPageCount.classList.toggle("ok", cands.length > 0);
    }

    el.wgList.innerHTML = "";
    for (const c of cands) {
      const kind = String(c.kind || "web");
      const kindCls = ["hls", "mp4", "dash", "embed", "audio"].includes(kind) ? `wg-badge-${kind}` : "";
      const row = document.createElement("div");
      row.className = "wg-item";
      const refBadge = c.referer ? `<span class="wg-badge wg-badge-ref" title="Tự động đính kèm Referer khi phát">Có Referer</span>` : "";
      const qualBadge = c.quality ? `<span class="wg-badge">${escapeHtml(c.quality)}</span>` : "";
      const srcBadge = c.source ? `<span class="wg-badge">${escapeHtml(c.source)}</span>` : "";
      const durText = Number.isFinite(Number(c.duration)) && Number(c.duration) > 0 ? ` · ${fmt(Number(c.duration))}` : "";
      row.innerHTML = `
        <div class="wg-item-main">
          <div class="wg-badges">
            <span class="wg-badge ${kindCls}">${escapeHtml(kindBadgeLabel(kind))}</span>
            ${qualBadge}
            ${srcBadge}
            ${refBadge}
          </div>
          <div class="wg-item-title">${escapeHtml((c.title || pageTitle) + durText)}</div>
          <div class="wg-item-url" title="${escapeHtml(c.url || "")}">${escapeHtml(c.url || "")}</div>
        </div>
        <div class="wg-item-actions">
          <button type="button" class="btn btn-ghost wg-copy-btn">Chép link</button>
          <button type="button" class="btn btn-primary wg-play-btn">Dịch ngay →</button>
        </div>
      `;
      row.querySelector(".wg-copy-btn")?.addEventListener("click", async (ev) => {
        const btn = ev.currentTarget;
        try {
          await navigator.clipboard.writeText(c.url || "");
          btn.textContent = "Đã chép!";
          setTimeout(() => { btn.textContent = "Chép link"; }, 1600);
        } catch {
          btn.textContent = "Lỗi chép";
        }
      });
      row.querySelector(".wg-play-btn")?.addEventListener("click", () => {
        ensureAudioContext(true);
        closeWebGrabModal();
        el.input.value = c.url || "";
        createJob(c.url, {
          referer: c.referer || "",
          title: c.title || pageTitle,
          thumbnail: c.thumbnail || thumb || null,
          extractor: c.platform || "Web",
        });
      });
      el.wgList.appendChild(row);
    }

    if (el.wgWarning) {
      const warn = data && data.warning;
      if (warn || cands.length === 0) {
        el.wgWarningText.textContent = warn || "Chưa tìm thấy luồng video công khai trên trang này.";
        el.wgWarning.hidden = false;
      } else {
        el.wgWarning.hidden = true;
      }
    }
    el.wgResults.hidden = false;
  }

  async function runWebScan(rawUrl, rawReferer = "") {
    const m = String(rawUrl || "").match(/https?:\/\/[^\s<>"'】\]）)]+/i);
    const url = m ? m[0].replace(/[.,;!?]+$/, "") : String(rawUrl || "").trim();
    if (!/^https?:\/\//i.test(url)) {
      setWgStatus("Vui lòng dán đường dẫn trang web hợp lệ (bắt đầu bằng http:// hoặc https://).", { error: true });
      el.wgUrlInput?.focus();
      return;
    }
    if (wgScanInFlight) return;
    wgScanInFlight = true;
    if (el.wgUrlInput) el.wgUrlInput.value = url;
    if (el.wgSubmitBtn) el.wgSubmitBtn.disabled = true;
    if (el.wgSubmitLabel) el.wgSubmitLabel.textContent = "Đang quét…";
    if (el.wgResults) el.wgResults.hidden = true;
    setWgStatus("Đang quét thẻ <video>, luồng .m3u8/.mp4, trình phát JS và khung nhúng iframe…", { loading: true });

    try {
      await resolveApiBase();
      const payload = { url };
      const cleanRef = String(rawReferer || "").trim();
      if (/^https?:\/\//i.test(cleanRef)) payload.referer = cleanRef;
      const r = await fetch(api("/api/web/scan"), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      });
      let data = null;
      try { data = await r.json(); } catch { data = null; }
      if (!r.ok) {
        const msg = (data && data.detail) || `Không quét được trang web này (HTTP ${r.status})`;
        setWgStatus(msg, { error: true });
        if (el.wgResults && el.wgWarning) {
          if (el.wgList) el.wgList.innerHTML = "";
          if (el.wgPageTitle) el.wgPageTitle.textContent = url;
          if (el.wgPageSub) el.wgPageSub.textContent = data && data.code === "cloudflare_antibot" ? "Bị tường lửa Cloudflare chặn" : "Không thể quét trực tiếp";
          if (el.wgPageCount) { el.wgPageCount.textContent = "0 video"; el.wgPageCount.classList.remove("ok"); }
          if (el.wgPageThumb) el.wgPageThumb.hidden = true;
          el.wgWarningText.textContent = msg;
          el.wgWarning.hidden = false;
          el.wgResults.hidden = false;
        }
        return;
      }
      setWgStatus("");
      renderWebScanResult(data);
    } catch (err) {
      setWgStatus(`Lỗi kết nối máy chủ khi quét trang web: ${(err && err.message) || "Không rõ"}`, { error: true });
    } finally {
      wgScanInFlight = false;
      if (el.wgSubmitBtn) el.wgSubmitBtn.disabled = false;
      if (el.wgSubmitLabel) el.wgSubmitLabel.textContent = "Quét tìm video";
    }
  }

  el.scanWebBtn?.addEventListener("click", () => {
    const cur = (el.input.value || "").trim();
    const hasUrl = /^https?:\/\//i.test(cur);
    openWebGrabModal({ url: hasUrl ? cur : "", autoScan: hasUrl, tab: "scan" });
  });
  el.wgCloseBtn?.addEventListener("click", closeWebGrabModal);
  el.wgCloseFootBtn?.addEventListener("click", closeWebGrabModal);
  el.wgModal?.addEventListener("click", (e) => { if (e.target === el.wgModal) closeWebGrabModal(); });
  el.wgTabScan?.addEventListener("click", () => setWebGrabTab("scan"));
  el.wgTabBm?.addEventListener("click", () => setWebGrabTab("bm"));
  el.wgSwitchBmBtn?.addEventListener("click", () => setWebGrabTab("bm"));
  el.wgUploadFallbackBtn?.addEventListener("click", () => {
    closeWebGrabModal();
    ensureAudioContext(true);
    triggerFilePicker();
  });
  el.wgForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    runWebScan(el.wgUrlInput?.value || "", el.wgRefererInput?.value || "");
  });
  el.wgDirectGoBtn?.addEventListener("click", () => {
    const rawU = (el.wgUrlInput?.value || "").trim();
    const rawR = (el.wgRefererInput?.value || "").trim();
    if (!/^https?:\/\//i.test(rawU)) {
      setWgStatus("Hãy nhập đường dẫn video/luồng (.m3u8/.mp4) ở ô trên trước.", { error: true });
      el.wgUrlInput?.focus();
      return;
    }
    ensureAudioContext(true);
    closeWebGrabModal();
    el.input.value = rawU;
    createJob(rawU, { referer: /^https?:\/\//i.test(rawR) ? rawR : "" });
  });
  el.wgBookmarkletLink?.addEventListener("click", (e) => {
    e.preventDefault();
    syncBookmarkletLink();
    setWgStatus("");
    if (el.wgCopyBmBtn) el.wgCopyBmBtn.focus();
  });
  el.wgCopyBmBtn?.addEventListener("click", async () => {
    syncBookmarkletLink();
    const code = el.wgBookmarkletLink?.dataset.bmCode || buildWebBookmarkletHref();
    try {
      await navigator.clipboard.writeText(code);
      el.wgCopyBmBtn.textContent = "Đã sao chép mã!";
      setTimeout(() => { el.wgCopyBmBtn.textContent = "Sao chép mã Bookmarklet"; }, 2000);
    } catch {
      el.wgCopyBmBtn.textContent = "Không thể tự chép";
      setTimeout(() => { el.wgCopyBmBtn.textContent = "Sao chép mã Bookmarklet"; }, 2000);
    }
  });

  el.form.addEventListener("submit", async (e) => {
    e.preventDefault();
    ensureAudioContext(true);
    el.input.blur();
    await createJob(el.input.value.trim());
  });

  let pollInFlight = false;
  let pollAbort = null;
  let pollSeq = 0;
  let pollStartedAt = 0;
  let consecutiveReal404 = 0;
  let serverSessionLost = false;
  let createJobInFlight = false;
  let autoResumeAttempts = 0;
  let lastPersistedPubDur = -1;
  let seenCueKeys = new Set();
  let displayCues = [];

  function enterWatchPlaceholder(saved, statusTitle, statusDetail) {
    document.body.classList.add("is-watching");
    el.hero.hidden = true; el.watch.hidden = false; el.newBtn.hidden = false;
    if (typeof syncFxLoopState === "function") syncFxLoopState();
    if (!window.Hls && (window.MediaSource || window.ManagedMediaSource)) ensureHlsJs();
    const rawTitle = (saved && (saved.title || saved.url)) || "Video đang dịch";
    const targetLang = (saved && saved.target_lang) || settings.target_lang || "vi";
    const trTitle = getCachedTitleTr(rawTitle, targetLang, saved && saved.title_tr);
    renderBilingualTitle(el.title, rawTitle, trTitle);
    document.title = `${formatBilingualTitle(rawTitle, trTitle) || "Đang dịch video"} · Quân Học Giỏi`;
    const subParts = [(saved && saved.extractor) || "Web"];
    if (saved && saved.last_time > 2) subParts.push(`Mốc đã xem: ${fmt(saved.last_time)}`);
    else subParts.push("Đang giữ phiên dịch");
    el.sub.textContent = subParts.join(" · ");
    setStatus({
      title: statusTitle || "Đang tiếp tục phiên dịch video…",
      detail: statusDetail || "Hệ thống đang tự kết nối lại và giữ nguyên trạng thái dịch video của bạn.",
      progress: null,
      thumb: saved && saved.thumbnail,
    });
  }

  async function createJob(rawUrl, opts = {}) {
    const m = String(rawUrl || "").match(/https?:\/\/[^\s<>"'】\]）)]+/i);
    const url = m ? m[0].replace(/[.,;!?]+$/, "") : String(rawUrl || "").trim();
    if (!/^https?:\/\//i.test(url)) { shake(); el.input.focus(); return; }
    if (createJobInFlight) return;
    createJobInFlight = true;
    if (!opts.silentResume) autoResumeAttempts = 0;
    stopVoicePreview();
    el.input.value = url;
    el.submit.disabled = true; el.submit.querySelector(".btn-label").textContent = "Đang gửi…";
    const srcOpts = opts.savedOptions || {};
    const rawRef = String(opts.referer || srcOpts.referer || "").trim();
    const referer = /^https?:\/\//i.test(rawRef) ? rawRef : "";
    const resumeTime = Math.max(0, Number(opts.resumeTime || 0));
    const startAt = Math.max(0, Number(opts.startAt ?? 0));
    const startPaused = Boolean(opts.startPaused);
    const body = {
      url,
      ...(referer ? { referer } : {}),
      target_lang: srcOpts.target_lang || settings.target_lang,
      voice: srcOpts.voice || settings.voice,
      female_voice: srcOpts.female_voice || settings.female_voice,
      male_voice: srcOpts.male_voice || settings.male_voice,
      ai_voice: srcOpts.ai_voice || settings.ai_voice,
      dub_style: srcOpts.dub_style || settings.dub_style,
      dub_speed: Number(srcOpts.dub_speed || settings.dub_speed || 1.0),
      trans_style: srcOpts.trans_style || settings.trans_style || "cinema",
      audio_mode: srcOpts.audio_mode || settings.audio_mode,
      chunk_seconds: Number(srcOpts.chunk_seconds || settings.chunk_seconds),
      engine: "auto",
      start_at: startAt,
      force_new: Boolean(opts.forceNew),
    };
    const pendingSnap = {
      id: "pending",
      job_id: "pending",
      url,
      referer: referer || null,
      title: opts.title || url,
      title_tr: opts.title_tr || null,
      thumbnail: opts.thumbnail || null,
      extractor: opts.extractor || "Web",
      target_lang: body.target_lang,
      last_time: resumeTime,
      time_offset: startAt,
      published_duration: 0,
      status: "resolving",
      was_paused: startPaused,
      want_translating: true,
      options: body,
      updated_at: Date.now() / 1000,
    };
    saveActiveJobEntry(pendingSnap);
    if (!el.watch.hidden) {
      recoveryItem = pendingSnap;
      enterWatchPlaceholder(
        pendingSnap,
        startAt > 2
          ? `Đang tiếp tục dịch từ mốc ${fmt(resumeTime || startAt)}…`
          : (opts.silentResume ? "Đang tự động tiếp tục dịch video…" : "Đang gửi yêu cầu dịch video…"),
        startAt > 2
          ? "Không dịch lại từ đầu — hệ thống đang nối tiếp đúng đoạn bạn dừng."
          : "Vui lòng giữ màn hình này hoặc chuyển sang ứng dụng khác — hệ thống sẽ tiếp tục dịch nền cho bạn."
      );
    }
    try {
      await resolveApiBase();
      const postJob = () => fetch(api("/api/jobs"), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(body),
      });

      let res = null;
      let lastErr = null;
      const maxAttempts = opts.silentResume ? 5 : 4;
      for (let attempt = 0; attempt < maxAttempts; attempt++) {
        try {
          res = await postJob();
          if (res.status >= 500 || (res.status === 404 && !isRealBackend404(res))) {
            throw new Error(`HTTP ${res.status}`);
          }
          lastErr = null;
          break;
        } catch (err) {
          lastErr = err;
          if (attempt >= maxAttempts - 1) throw err;
          if (isHfStaticHost()) {
            await resolveApiBase(true);
          }
          await new Promise((r) => setTimeout(r, Math.min(5000, 1500 + attempt * 1200)));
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
      openJob(data, {
        resumeTime,
        startPaused,
        fallbackInfo: {
          title: opts.title || pendingSnap.title || "",
          title_tr: opts.title_tr || pendingSnap.title_tr || null,
          thumbnail: opts.thumbnail || pendingSnap.thumbnail || null,
          extractor: opts.extractor || pendingSnap.extractor || null,
        },
      });
    } catch (err) {
      const msg = err && /Failed to fetch|NetworkError|Load failed|HTTP 5\d\d/i.test(String(err.message || err))
        ? "Máy chủ xử lý video AI đang khởi động lại, vui lòng đợi 5–10 giây rồi bấm Thử lại (trạng thái video vẫn được giữ nguyên)."
        : (err.message || "Không tạo được phiên dịch");
      if (!el.watch.hidden) {
        recoveryItem = pendingSnap;
        setStatus({ title: "Đang chờ kết nối lại máy chủ AI", detail: msg, error: true, retry: true, showCfg: false, showHome: true, thumb: pendingSnap.thumbnail });
      } else {
        clearActiveJobSnapshot();
        showNotice(`<span>${escapeHtml(msg)}</span><button type="button" class="link-btn" id="err-notice-retry">Thử lại</button>`);
        $("#err-notice-retry")?.addEventListener("click", () => { el.notice.hidden = true; loadHealth(); });
        shake();
      }
      scheduleHealthRetry();
    } finally {
      createJobInFlight = false;
      el.submit.disabled = false; el.submit.querySelector(".btn-label").textContent = "Dịch ngay";
    }
  }

  function openJob(data, { resumeTime = 0, startPaused = false, fallbackInfo = null } = {}) {
    clearTimeout(pollTimer);
    pollSeq++;
    pollStartedAt = 0;
    consecutiveReal404 = 0;
    serverSessionLost = false;
    if (pollAbort) { try { pollAbort.abort(); } catch { /* ignore */ } pollAbort = null; }
    resetPlayer();
    recoveryItem = null;
    autoResumeAttempts = 0;
    lastPersistedPubDur = -1;

    // Giữ nguyên tên phim / ảnh bìa / nguồn gốc khi đang nối tiếp phiên để không nháy về "Đang lấy thông tin…"
    const prevHist = findHistoryEntry(data.id, data.url);
    const isRealTitle = (t) => Boolean(t && t !== "Đang lấy thông tin…" && t !== "Video" && t !== data.url);
    const mergedFbTitle = (fallbackInfo && isRealTitle(fallbackInfo.title))
      ? fallbackInfo.title
      : ((prevHist && isRealTitle(prevHist.title)) ? prevHist.title : "");
    jobFallbackInfo = {
      title: mergedFbTitle || "",
      title_tr: (fallbackInfo && fallbackInfo.title_tr) || prevHist?.title_tr || null,
      thumbnail: (fallbackInfo && fallbackInfo.thumbnail) || prevHist?.thumbnail || null,
      extractor: (fallbackInfo && fallbackInfo.extractor && fallbackInfo.extractor !== "Web")
        ? fallbackInfo.extractor
        : ((prevHist && prevHist.extractor && prevHist.extractor !== "Web") ? prevHist.extractor : null),
    };
    if (!data.info || typeof data.info !== "object") data.info = {};
    if (!isRealTitle(data.info.title) && jobFallbackInfo.title) data.info.title = jobFallbackInfo.title;
    if (!data.info.title_tr && jobFallbackInfo.title_tr) data.info.title_tr = jobFallbackInfo.title_tr;
    if (!data.info.thumbnail && jobFallbackInfo.thumbnail) data.info.thumbnail = jobFallbackInfo.thumbnail;
    if ((!data.info.extractor || data.info.extractor === "Web") && jobFallbackInfo.extractor) data.info.extractor = jobFallbackInfo.extractor;

    job = data; cues = []; displayCues = []; seenCueKeys = new Set(); started = false; activeIdx = -1; lastStatus = null;
    el.statDone.textContent = "0:00";
    el.statSpeed.textContent = "–";
    el.statBuffer.textContent = "–";
    const jobOffset = getJobTimeOffset(data);
    const origTarget = Math.max(0, Number(resumeTime || 0));
    const localTarget = data.player_mode === "youtube" ? origTarget : Math.max(0, origTarget - jobOffset);
    pendingSeekTime = localTarget > 0.8 ? localTarget : 0;
    pendingResumeOrigTarget = origTarget > 0.8 ? origTarget : 0;
    pendingResumePaused = Boolean(startPaused);
    userExplicitlyPaused = Boolean(startPaused);
    lastKnownPlayerTime = localTarget;
    pollInFlight = false;
    dubMuted = false; origSpeechMuted = false; origMuted = false;
    userNativeMuted = false; appWantedVideoMuted = false; iosPreferNativeUnmuted = false; appMuteGuardUntil = 0;
    if (data.options && data.options.voice === "off") jobOrigOverride = 100;
    else if (data.options && data.options.audio_mode === "mute") jobOrigOverride = 0;
    else if (data.player_mode === "youtube") jobOrigOverride = Math.min(Number(settings.orig_vol), 25);
    else jobOrigOverride = null;

    history.replaceState(null, "", `#job=${data.id}`);
    document.body.classList.add("is-watching");
    syncFxLoopState();
    el.hero.hidden = true; el.watch.hidden = false; el.newBtn.hidden = false;
    el.transcript.innerHTML = jobOffset > 2
      ? `<li class="empty">Đang nối tiếp lời thoại từ mốc ${fmt(origTarget || jobOffset)}…</li>`
      : '<li class="empty">Lời thoại sẽ xuất hiện ở đây khi các đoạn đầu tiên được dịch xong.</li>';
    el.logs.innerHTML = "";
    el.stop.disabled = false; el.stop.textContent = "Tạm dừng dịch"; el.stop.className = "btn btn-ghost btn-danger";
    updateDownloadLink();
    renderVolumeUi();
    syncWatchVoiceUi();
    const isLocal = data.source_type === "upload" || isUploadUrl(data.url);
    setStatus({
      title: isLocal
        ? "Đang đọc tệp video tải lên…"
        : (jobOffset > 2 ? `Đang tiếp tục dịch từ ${fmt(origTarget || jobOffset)}…` : "Đang lấy link video…"),
      detail: isLocal
        ? "Đang tách đoạn âm thanh và hình ảnh từ tệp của bạn"
        : (jobOffset > 2
            ? (pendingResumePaused
                ? "Không dịch lại từ đầu — sẽ dừng sẵn đúng mốc bạn đang xem sau vài giây"
                : "Không dịch lại từ đầu — sẽ tự phát tiếp đúng mốc bạn đang xem sau vài giây")
            : "Đang kết nối tới nền tảng"),
      progress: null,
      thumb: data.info?.thumbnail || jobFallbackInfo?.thumbnail || undefined,
    });
    if (el.title) el.title.dataset.renderedKey = "";
    update(data);
    persistActiveJob(true);
    window.scrollTo({ top: 0, behavior: "smooth" });
    poll();
  }

  function openRecoveryView(saved) {
    clearTimeout(pollTimer);
    pollSeq++;
    pollStartedAt = 0;
    consecutiveReal404 = 0;
    serverSessionLost = false;
    if (pollAbort) { try { pollAbort.abort(); } catch { /* ignore */ } pollAbort = null; }
    pollInFlight = false;
    resetPlayer();
    recoveryItem = saved;
    job = null;
    if (saved && saved.url && saved.id) saveActiveJobEntry(saved);
    document.body.classList.add("is-watching");
    syncFxLoopState();
    el.hero.hidden = true; el.watch.hidden = false; el.newBtn.hidden = false;
    const rawTitle = saved.title || saved.url;
    const targetLang = saved.target_lang || settings.target_lang || "vi";
    const trTitle = getCachedTitleTr(rawTitle, targetLang, saved.title_tr);
    if (!trTitle && isTranslatableTitle(rawTitle)) {
      requestTitleTranslation(rawTitle, targetLang, (tr) => applyTranslatedTitleEverywhere(rawTitle, tr));
    }
    renderBilingualTitle(el.title, rawTitle, trTitle);
    document.title = `${formatBilingualTitle(rawTitle, trTitle) || "Khôi phục video"} · Quân Học Giỏi`;
    el.sub.textContent = [saved.extractor || "Web", saved.last_time > 2 ? `Mốc đã xem: ${fmt(saved.last_time)}` : "Sẵn sàng dịch tiếp"].join(" · ");
    el.stop.disabled = false; el.stop.textContent = "Tiếp tục dịch"; el.stop.className = "btn btn-primary";
    syncWatchVoiceUi("Chọn giọng sẵn sàng", "");
    setStatus({
      title: formatBilingualTitle(saved.title, trTitle) || "Video đang xem trước đó",
      detail: saved.last_time > 2
        ? `Máy chủ vừa khởi động lại. Bấm «Dịch tiếp video này» để dịch tiếp ngay từ mốc ${fmt(saved.last_time)} mà không cần dịch lại từ đầu.`
        : "Máy chủ vừa khởi động lại nên phiên tạm cũ cần khôi phục. Bấm «Dịch tiếp video này» để tiếp tục ngay mà không cần dán lại link.",
      resume: true,
      showHome: true,
      thumb: saved.thumbnail,
    });
  }

  let lostResumeInFlight = false;
  async function resumeLostServerSession(mySeq = null, opts = {}) {
    if (!job || createJobInFlight || uploadInFlight || lostResumeInFlight) return;
    lostResumeInFlight = true;
    try {
      await resumeLostServerSessionInner(mySeq, opts);
    } finally {
      lostResumeInFlight = false;
    }
  }

  async function resumeLostServerSessionInner(mySeq = null, { force = false } = {}) {
    if (!job) return;
    const prevSnap = loadActiveJobSnapshot();
    const isSameJobSnap = Boolean(prevSnap && prevSnap.id === job.id);
    const origTime = Math.max(
      getEffectiveOriginalTime(),
      getJobTimeOffset(job) + Math.max(0, lastKnownPlayerTime || 0),
      isSameJobSnap ? Number(prevSnap.last_time || 0) : 0
    );
    const wasPaused = Boolean(
      !isActivelyWatchingNow()
      && (pendingResumePaused || userExplicitlyPaused || (isSameJobSnap && prevSnap.was_paused && !started))
    );
    const bestTitle = (job.info?.title && job.info.title !== "Đang lấy thông tin…")
      ? job.info.title
      : ((jobFallbackInfo?.title && jobFallbackInfo.title !== "Đang lấy thông tin…")
          ? jobFallbackInfo.title
          : (prevSnap?.title || job.url));
    const snap = {
      ...(prevSnap || {}),
      id: job.id,
      job_id: job.id,
      url: job.url,
      title: bestTitle,
      title_tr: job.info?.title_tr || jobFallbackInfo?.title_tr || prevSnap?.title_tr || null,
      thumbnail: job.info?.thumbnail || jobFallbackInfo?.thumbnail || prevSnap?.thumbnail || null,
      extractor: (job.info?.extractor && job.info.extractor !== "Web")
        ? job.info.extractor
        : (jobFallbackInfo?.extractor || prevSnap?.extractor || "Web"),
      target_lang: job.options?.target_lang || settings.target_lang || "vi",
      last_time: Number(origTime.toFixed(1)),
      time_offset: getJobTimeOffset(job),
      published_duration: Number(getOriginalPublishedDuration(job).toFixed(1)),
      status: job.status,
      was_paused: wasPaused,
      want_translating: job.status !== "done",
      options: job.options || null,
      updated_at: Date.now() / 1000,
    };
    saveActiveJobEntry(snap);
    upsertLocalHistory(snap);

    if (snap.url && !isUploadUrl(snap.url)) {
      const matched = await tryFindServerJobForUrl(snap.url, snap.target_lang, origTime);
      if (mySeq !== null && mySeq !== pollSeq) return;
      if (matched) {
        const readyJob = (matched.status === "stopped" && matched.published > 0)
          ? await tryContinueStoppedServerJob(matched)
          : matched;
        if (mySeq !== null && mySeq !== pollSeq) return;
        serverSessionLost = false;
        openJob(readyJob, {
          resumeTime: origTime,
          startPaused: wasPaused,
          fallbackInfo: {
            title: snap.title,
            title_tr: snap.title_tr,
            thumbnail: snap.thumbnail,
            extractor: snap.extractor,
          },
        });
        return;
      }
    }

    if (snap.url && !isUploadUrl(snap.url) && (force || autoResumeAttempts < 2)) {
      autoResumeAttempts++;
      const startAt = computeSafeResumeStartAt(origTime);
      serverSessionLost = false;
      job = null;
      recoveryItem = snap;
      enterWatchPlaceholder(
        snap,
        origTime > 2
          ? `Đang nối tiếp đúng đoạn ${fmt(origTime)}…`
          : "Máy chủ vừa khởi động lại — đang tự dịch tiếp…",
        startAt > 0
          ? (wasPaused
              ? "Không dịch lại từ đầu — sẽ dừng sẵn đúng mốc bạn đang xem sau vài giây."
              : "Không dịch lại từ đầu — sẽ tự phát tiếp đúng mốc bạn đang xem sau vài giây.")
          : "Giữ nguyên đoạn đầu video và tự tua lại đúng vị trí bạn đang xem."
      );
      createJob(snap.url, {
        resumeTime: origTime,
        startAt,
        startPaused: wasPaused,
        savedOptions: snap.options,
        title: snap.title,
        title_tr: snap.title_tr,
        thumbnail: snap.thumbnail,
        extractor: snap.extractor,
        silentResume: true,
      });
    } else {
      openRecoveryView(snap);
    }
  }

  let lastSubMetaKey = "";
  async function poll() {
    clearTimeout(pollTimer);
    if (!job || pollInFlight || serverSessionLost) return;
    pollInFlight = true;
    const mySeq = ++pollSeq;
    pollStartedAt = Date.now();
    const reqJobId = job.id;
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    pollAbort = ctrl;
    let timedOut = false;
    const abortTimer = ctrl ? setTimeout(() => { timedOut = true; try { ctrl.abort(); } catch { /* ignore */ } }, 15000) : null;
    let hadTransientErr = false;
    try {
      const res = await fetch(api(`/api/jobs/${reqJobId}?since=${cues.length}`), {
        cache: "no-store",
        signal: ctrl ? ctrl.signal : undefined,
      });
      if (mySeq !== pollSeq || !job || job.id !== reqJobId) return;
      if (res.status === 404) {
        // Phản hồi 404 không phải JSON từ backend (ví dụ 404 tĩnh của HF Space hoặc proxy mạng) → KHÔNG huỷ phiên!
        if (!isRealBackend404(res)) {
          hadTransientErr = true;
          if (isHfStaticHost()) resolveApiBase(true).catch(() => {});
        } else {
          consecutiveReal404++;
          // Xác nhận 4 lần 404 JSON liên tiếp (~7.2s) từ backend trước khi kết luận máy chủ đã khởi động lại
          if (consecutiveReal404 < 4) {
            hadTransientErr = true;
          } else {
            consecutiveReal404 = 0;
            // Nếu người dùng ĐANG XEM phần video đã nạp sẵn trong bộ đệm trình duyệt (hoặc AVPlayer iOS đang phát mượt readyState >= 3):
            // TUYỆT ĐỐI KHÔNG cắt ngang trình phát — cứ cho xem hết đoạn đệm rồi mới tự nối tiếp đúng mốc!
            const ahead = started
              ? Math.min(getBufferedAhead(), getPlayableBgAhead())
              : 0;
            const keepPlayingLocal = Boolean(
              started
              && !isYtMode()
              && !el.video.ended
              && (ahead > 1.5 || (isPlayerPlaying() && el.video.readyState >= 3))
            );
            if (keepPlayingLocal) {
              serverSessionLost = true;
              persistActiveJob(false);
              job.status = "stopped";
              syncStopResumeBtn();
              return;
            }
            await resumeLostServerSession(mySeq, { force: false });
            return;
          }
        }
      } else if (res.status >= 502 && res.status <= 504) {
        throw new Error(`HTTP ${res.status}`);
      } else if (res.ok) {
        consecutiveReal404 = 0;
        serverSessionLost = false;
        const d = await res.json();
        if (mySeq !== pollSeq || !job || job.id !== reqJobId) return;
        update(d);
        const pubDur = getOriginalPublishedDuration(d);
        if (Math.abs(pubDur - lastPersistedPubDur) >= 15 || d.status !== lastStatus) {
          lastPersistedPubDur = pubDur;
          persistActiveJob(false);
        }
      } else {
        hadTransientErr = true;
      }
    } catch {
      // Nếu bị huỷ chủ động bởi openJob/goHome/refreshConnectionOnResume → thoát sạch, không ghi đè trạng thái!
      if (mySeq !== pollSeq || (!timedOut && ctrl && ctrl.signal.aborted)) return;
      hadTransientErr = true;
      if (isHfStaticHost()) resolveApiBase(true).catch(() => {});
    } finally {
      if (abortTimer) clearTimeout(abortTimer);
      if (mySeq === pollSeq) {
        if (pollAbort === ctrl) pollAbort = null;
        pollInFlight = false;
      }
    }
    if (mySeq === pollSeq && !serverSessionLost && job && job.id === reqJobId && (["resolving", "processing"].includes(job.status) || job.redubbing)) {
      // Thăm dò thích ứng: siêu nhanh (450ms) lúc chờ đoạn đầu để phát ngay, giãn dần 1.8s–5s khi đã có bộ đệm
      let nextMs = hadTransientErr ? (consecutiveReal404 > 0 ? 1800 : 3000) : (started ? 1100 : 450);
      if (!hadTransientErr) {
        if (job.redubbing) {
          nextMs = 650;
        } else if (document.hidden) {
          nextMs = 6000;
        } else if (started) {
          const ahead = Math.max(0, (job.published_duration || 0) - getPlayerTime());
          if (ahead > 45) nextMs = 5000;
          else if (ahead > 15) nextMs = 3000;
          else nextMs = 1800;
        }
      }
      pollTimer = setTimeout(poll, nextMs);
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
    const prevTitleTr = job.info && job.info.title_tr;
    const prevMode = job.player_mode;
    const prevOffset = getJobTimeOffset(job);

    // Giữ thông tin phim dự phòng (tên, ảnh bìa, nguồn) trong lúc backend còn resolving, và cập nhật khi có tên thật!
    if (!d.info || typeof d.info !== "object") d.info = {};
    if (jobFallbackInfo) {
      const dHasRealTitle = Boolean(d.info.title && d.info.title !== "Đang lấy thông tin…" && d.info.title !== "Video");
      if (dHasRealTitle) {
        jobFallbackInfo.title = d.info.title;
        if (d.info.title_tr) jobFallbackInfo.title_tr = d.info.title_tr;
      } else if (jobFallbackInfo.title) {
        d.info.title = jobFallbackInfo.title;
        if (!d.info.title_tr && jobFallbackInfo.title_tr) d.info.title_tr = jobFallbackInfo.title_tr;
      }
      if (d.info.thumbnail) jobFallbackInfo.thumbnail = d.info.thumbnail;
      else if (jobFallbackInfo.thumbnail) d.info.thumbnail = jobFallbackInfo.thumbnail;
      if (d.info.extractor && d.info.extractor !== "Web") jobFallbackInfo.extractor = d.info.extractor;
      else if (jobFallbackInfo.extractor) d.info.extractor = jobFallbackInfo.extractor;
    }

    job = d;

    // Nếu backend không tua trực tiếp được và hạ time_offset về 0 → tự điều chỉnh lại pendingSeekTime để vẫn tua đúng mốc gốc!
    const newOffset = getJobTimeOffset(d);
    if (pendingResumeOrigTarget > 0.8 && Math.abs(newOffset - prevOffset) > 1.5 && d.player_mode !== "youtube") {
      const nextLocal = Math.max(0, pendingResumeOrigTarget - newOffset);
      pendingSeekTime = nextLocal > 0.8 ? nextLocal : 0;
    }

    if (d.player_mode === "youtube" && prevMode !== "youtube" && d.options && d.options.voice !== "off" && jobOrigOverride === null) {
      jobOrigOverride = Math.min(Number(settings.orig_vol), 25);
      renderVolumeUi();
    }

    if (d.cues && d.cues.length) {
      const prevLen = cues.length;
      const lastPrevStart = prevLen ? cues[prevLen - 1].start : -Infinity;
      let inOrder = true;
      const newlyAdded = [];
      for (const c of d.cues) {
        const k = `${c.start}|${c.end}|${c.text}`;
        if (!seenCueKeys.has(k)) {
          seenCueKeys.add(k);
          if (c.start < lastPrevStart) inOrder = false;
          cues.push(c);
          newlyAdded.push(c);
        }
      }
      if (newlyAdded.length) {
        if (inOrder && prevLen > 0) {
          // Chỉ nối thêm các dòng thoại mới thay vì xoá vẽ lại toàn bộ hàng trăm <li> → cực nhẹ CPU & RAM di động!
          appendTranscriptCues(prevLen);
          unlockPlayableCues(d.published_duration || 0);
        } else {
          cues.sort((a, b) => a.start - b.start);
          renderTranscript();
        }
        rebuildDisplayCues();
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
    const rawTitle = info.title || "Đang lấy thông tin…";
    const targetLang = (d.options && d.options.target_lang) || settings.target_lang || "vi";
    const trTitle = getCachedTitleTr(rawTitle, targetLang, info.title_tr);
    if (trTitle && !info.title_tr) info.title_tr = trTitle;
    if (!trTitle && isTranslatableTitle(rawTitle)) {
      requestTitleTranslation(rawTitle, targetLang, (tr) => applyTranslatedTitleEverywhere(rawTitle, tr));
    }
    const curTitleTxt = (el.title && el.title.textContent ? el.title.textContent : "").trim();
    const wantTitleKey = `${cleanTitleText(rawTitle) || "Đang lấy thông tin…"}||${cleanTitleText(trTitle) || ""}`;
    if (
      rawTitle !== prevTitle
      || trTitle !== prevTitleTr
      || !curTitleTxt
      || curTitleTxt === "…"
      || curTitleTxt === "..."
      || (el.title && el.title.dataset.renderedKey !== wantTitleKey)
    ) {
      renderBilingualTitle(el.title, rawTitle, trTitle);
      document.title = info.title ? `${formatBilingualTitle(info.title, trTitle)} · Quân Học Giỏi` : "Quân Học Giỏi";
    }
    if (info.thumbnail && !el.video.poster) el.video.poster = normalizeThumbUrl(info.thumbnail);
    if ((info.title && info.title !== prevTitle) || (trTitle && trTitle !== prevTitleTr)) persistActiveJob(true);

    const engineLabel = d.player_mode === "youtube"
      ? "YouTube HD · Gemini AI"
      : (d.engine === "gemini" ? "Gemini AI" : (d.engine === "groq" ? "Groq AI (Dự phòng)" : "Whisper AI"));
    const sepTag = d.options.audio_mode === "separate"
      ? (d.demucs ? "Tách giọng Demucs" : "Tách giọng STFT · giữ 100% nền")
      : d.options.audio_mode === "mute" ? "Tắt tiếng gốc" : "Giảm nhỏ tiếng gốc";
    const voiceBadge = d.options.voice === "off"
      ? "Chỉ phụ đề"
      : d.options.voice === "ai"
        ? `CapCut AI · ${sepTag}`
        : sepTag;
    const transStyleTag = TRANS_STYLES[d.options?.trans_style] || TRANS_STYLES.cinema;
    const parts = [
      info.extractor,
      `${d.language || "Đang nhận diện ngôn ngữ"} → ${LANGS[d.options.target_lang] || d.options.target_lang}`,
      transStyleTag,
      engineLabel,
      voiceBadge,
    ];
    const subKey = `${info.is_live ? "1" : "0"}|${parts.filter(Boolean).join(" · ")}`;
    if (subKey !== lastSubMetaKey) {
      lastSubMetaKey = subKey;
      el.sub.innerHTML = "";
      if (info.is_live) { const t = document.createElement("span"); t.className = "live-tag"; t.textContent = "LIVE"; el.sub.append(t); }
      el.sub.append(parts.filter(Boolean).join(" · "));
    }

    const origPubDur = getOriginalPublishedDuration(d);
    el.statDone.textContent = fmt(origPubDur);
    if (getJobTimeOffset(d) > 1) {
      el.statDone.title = `Đang dịch tiếp từ ${fmt(getJobTimeOffset(d))} đến ${fmt(origPubDur)}`;
    }
    if (d.speed != null) {
      el.statSpeed.textContent = `${d.speed.toFixed(1)}×`;
      el.statSpeed.classList.toggle("slow", d.speed < 1 && d.status === "processing");
      el.statSpeed.title = d.speed >= 1 ? "Xử lý nhanh hơn thời gian thực" : "Xử lý chậm hơn thời gian thực, video có thể chờ thêm đệm";
    }
    renderLogs(d.logs || []);

    if (d.status === "error") {
      setBufferWait(false);
      const errText = d.error || "";
      const isCloudflare = d.error_code === "cloudflare_antibot" || /cloudflare|anti-bot/i.test(errText);
      const isBlocked403 = d.error_code === "http_403" || d.error_code === "auth_required" || /http 403|từ chối truy cập|xác thực/i.test(errText);
      const isLocalErr = d.source_type === "upload" || isUploadUrl(d.url);
      setStatus({
        title: isCloudflare
          ? "Trang nguồn chặn truy cập tự động (Cloudflare)"
          : (isLocalErr ? "Không xử lý được tệp tải lên" : "Không dịch được video này"),
        detail: errText,
        error: true,
        retry: !isCloudflare && !isLocalErr,
        showScan: !isCloudflare && !isLocalErr,
        showUpload: isCloudflare || isBlocked403 || isLocalErr,
        showCfg: false,
        showHome: true,
      });
      return syncStopResumeBtn();
    }
    if (!started) {
      const isLocal = d.source_type === "upload" || isUploadUrl(d.url);
      if (d.published >= Math.min(NEED_SEGMENTS, d.segments_total || NEED_SEGMENTS) || (d.published > 0 && d.status !== "processing")) {
        startPlayer();
      } else if (d.status === "resolving") {
        const jobOff = getJobTimeOffset(d);
        setStatus({
          title: isLocal
            ? "Đang đọc tệp video tải lên…"
            : (jobOff > 2 ? `Đang nối tiếp dịch từ ${fmt(getEffectiveOriginalTime() || jobOff)}…` : "Đang lấy link video…"),
          detail: isLocal
            ? "Đang tách đoạn từ tệp của bạn"
            : (jobOff > 2
                ? (pendingResumePaused
                    ? "Không dịch lại từ đầu — sẽ dừng sẵn đúng mốc bạn đang xem sau vài giây"
                    : "Không dịch lại từ đầu — sẽ tự phát tiếp đúng mốc bạn đang xem sau vài giây")
                : "Đang kết nối tới nền tảng gốc"),
          progress: null,
          thumb: info.thumbnail || jobFallbackInfo?.thumbnail || undefined,
        });
      } else if (d.status === "paused") {
        setStatus({
          title: "Đã tạm dừng dịch",
          detail: d.warning || "Bấm «Tiếp tục dịch» bên dưới video để tiếp tục dịch ngay.",
          progress: null,
        });
      } else if (d.status === "processing") {
        const total = d.segments_total ? `/${d.segments_total}` : "";
        const wantPauseMsg = pendingResumePaused && getEffectiveOriginalTime() > 2
          ? `Video sẽ dừng sẵn đúng mốc ${fmt(getEffectiveOriginalTime())} ngay khi ${Math.min(NEED_SEGMENTS, d.segments_total || NEED_SEGMENTS)} đoạn đầu sẵn sàng.`
          : `Video sẽ tự phát tiếp ngay khi ${Math.min(NEED_SEGMENTS, d.segments_total || NEED_SEGMENTS)} đoạn đầu hoàn tất.`;
        setStatus({
          title: d.player_mode === "youtube"
            ? "Đang dịch trực tiếp YouTube bằng Gemini AI…"
            : (d.segments_received ? "Đang dịch và lồng tiếng các đoạn…" : (isLocal ? "Đang tách đoạn tệp tải lên…" : "Đang nhận luồng video…")),
          detail: d.segments_received
            ? `Đã xong ${d.segments_done}${total} đoạn. ${wantPauseMsg}`
            : (isLocal ? "Đang cắt tệp tải lên thành từng phân đoạn ngắn để dịch nhanh" : "Đang tải luồng trực tiếp và cắt thành từng phân đoạn"),
          progress: d.segments_received
            ? Math.min(
                0.88,
                (d.published + 0.28 * Math.min(3, Math.max(0, d.segments_received - d.published)) + (d.segments_done > d.published ? 0.12 : 0)) / NEED_SEGMENTS
              )
            : null,
          thumb: info.thumbnail || jobFallbackInfo?.thumbnail || undefined,
        });
      } else if (d.published === 0) {
        setStatus({ title: "Không nhận được nội dung", detail: "Luồng video kết thúc trước khi có đoạn nào được xử lý.", error: true, retry: !isLocal, showUpload: isLocal, showHome: true });
      }
    } else {
      if (pendingSeekTime > 0.8) {
        applyPendingSeekIfReady();
      }
      if (waitingForBuffer) {
        const ahead = Number(d.published_duration || 0) - getPlayerTime();
        if (d.status === "done" || ahead >= 2.2) {
          setBufferWait(false);
          if (hls) { try { hls.startLoad(); } catch { /* ignore */ } }
          prefetchAudioStems();
          playMedia().then(() => {
            syncWatchingClass();
            applyAudioGains();
            syncDualAudio(true);
          }).catch(() => {});
        } else if (["paused", "stopped"].includes(d.status)) {
          setBufferWait(false);
        }
      }
    }
    syncStopResumeBtn();
    if (d.status !== lastStatus && ["done", "stopped", "paused"].includes(d.status)) {
      persistActiveJob(true);
      if (started && !el.status.classList.contains("error") && el.playBtn.hidden) hideStatus();
    }
    lastStatus = d.status;
    if (d.warning && d.status === "processing" && !started) el.statusDetail.textContent += ` (Cảnh báo: ${d.warning.slice(0, 160)})`;
    if (cues.length === 0 && el.transcript) {
      const emptyEl = el.transcript.querySelector("li.empty");
      if (emptyEl) {
        const msg = d.warning
          ? `⚠️ ${d.warning}`
          : "Lời thoại sẽ xuất hiện ở đây khi các đoạn đầu tiên được dịch xong.";
        if (emptyEl.textContent !== msg) emptyEl.textContent = msg;
      }
    }
  }

  function syncStopResumeBtn() {
    if (!job) {
      if (el.restartStartBtn) el.restartStartBtn.hidden = true;
      return;
    }
    if (el.restartStartBtn) {
      const canRestartStart = Boolean(!isYtMode() && getJobTimeOffset(job) > 2 && job.url && !isUploadUrl(job.url));
      el.restartStartBtn.hidden = !canRestartStart;
    }
    const st = job.status;
    if (st === "done") {
      el.stop.disabled = true;
      el.stop.textContent = "Đã dịch xong";
      el.stop.className = "btn btn-ghost";
    } else if (st === "paused" || st === "stopped" || st === "error") {
      el.stop.disabled = false;
      el.stop.textContent = "Tiếp tục dịch";
      el.stop.className = "btn btn-primary";
    } else {
      el.stop.disabled = false;
      el.stop.textContent = "Tạm dừng dịch";
      el.stop.className = "btn btn-ghost btn-danger";
    }
  }

  // ---------------- dual-audio buffer prefetch & sample-locked playback ----------------
  function findAudioSegmentIndex(segs, t) {
    if (!segs || !segs.length) return -1;
    for (let k = 0; k < segs.length; k++) {
      const s = segs[k];
      const nextStart = k + 1 < segs.length ? segs[k + 1].start : s.start + s.dur + 0.15;
      if (t >= s.start && t < nextStart) return k;
    }
    return t < segs[0].start ? 0 : -1;
  }

  function voiceStemKey(seg) {
    const vf = seg.vf || `voice_${String(seg.i).padStart(5, "0")}.mp3`;
    return `${vf}|${Number(seg.v || 1)}`;
  }

  function putVoiceCache(key, buf) {
    const maxCap = IS_MOBILE_DEVICE ? 10 : 28;
    voiceDecodedCache.set(key, buf);
    if (voiceDecodedCache.size > maxCap) {
      const oldest = voiceDecodedCache.keys().next().value;
      if (oldest && oldest !== key) voiceDecodedCache.delete(oldest);
    }
  }

  function wantOrigSpeechStem() {
    if (!hasSeparatedStems() || isYtMode()) return false;
    const voiceOff = Boolean(job && job.options && job.options.voice === "off");
    // Dưới <=5% (mức mặc định gần như tắt tiếng gốc, -57 dB) không mở thêm kênh WebAudio thứ 3 để tránh vang lặp với tiếng nền <video>
    return voiceOff || (!origSpeechMuted && effectiveOrigSpeechVol() > 5);
  }

  function fetchStemBuffer(jobId, kind, segIdx, map, version = 1, voiceFile = "", attempt = 0) {
    const isVoice = kind === "voice";
    const isSpeech = kind === "speech";
    const pad = String(segIdx).padStart(5, "0");
    const fname = isVoice ? (voiceFile || `voice_${pad}.mp3`) : (isSpeech ? `speech_${pad}.mp3` : `bg_${pad}.mp3`);
    const stemKey = isVoice ? `${fname}|${version}` : `${kind}:${segIdx}`;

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

    if (serverSessionLost) return;
    const ctx = ensureAudioContext(false);
    if (!ctx) return;
    loadingStems.add(stemKey);
    const hasSigName = isVoice && /^voice_\d{5}_[a-f0-9]{6,16}\.mp3$/.test(fname);
    const qs = (isVoice && !hasSigName) ? `?v=${encodeURIComponent(version)}` : "";
    fetch(api(`/media/${jobId}/${fname}${qs}`), (isVoice && !hasSigName) ? { cache: "no-store" } : undefined)
      .then((r) => {
        if (!r.ok) {
          const err = new Error(`HTTP ${r.status}`);
          err.status = r.status;
          err.realBackend404 = isRealBackend404(r);
          throw err;
        }
        return r.arrayBuffer();
      })
      .then((ab) => {
        const decCtx = ensureAudioContext(false) || ctx;
        return decCtx.decodeAudioData(ab);
      })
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
          if (!isSpeech) applyAudioGains(true);
          syncDualAudio(false);
        }
      })
      .catch((err) => {
        loadingStems.delete(stemKey);
        if (!job || job.id !== jobId) return;
        // Chỉ xử lý khôi phục phiên khi kết nối backend cũ silent_video_track (không có tiếng nền trong seg_*.ts)
        // và xác nhận chính xác phiên job đã thực sự biến mất trên máy chủ (tránh cắt nhầm đoạn đầu video!)
        if (!isVoice && !isSpeech && err && err.realBackend404 && hasLegacySilentTrack()) {
          fetch(api(`/api/jobs/${jobId}?since=${cues.length}`), { cache: "no-store" })
            .then((jr) => {
              if (!job || job.id !== jobId) return;
              if (jr.status === 404 && isRealBackend404(jr)) {
                const segs = job.segments_audio || [];
                const curK = findAudioSegmentIndex(segs, getPlayerTime());
                const curSegIdx = curK >= 0 ? segs[curK].i : -1;
                serverSessionLost = true;
                persistActiveJob(false);
                if (job.status !== "done") {
                  job.status = "stopped";
                  syncStopResumeBtn();
                }
                if (segIdx === curSegIdx && !(bgBuffers.get(curSegIdx) instanceof AudioBuffer)) {
                  resumeLostServerSession(null, { force: false });
                }
              }
            })
            .catch(() => {});
          return;
        }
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
    const curSegI = segs[curK] ? segs[curK].i : -1;
    const voiceEnabled = job.options && job.options.voice !== "off";
    const wantSpeech = wantOrigSpeechStem();
    const aheadCnt = IS_MOBILE_DEVICE ? 2 : 3;
    const keepBehind = IS_MOBILE_DEVICE ? 3 : 6;

    for (let k = curK; k <= Math.min(segs.length - 1, curK + aheadCnt); k++) {
      const s = segs[k];
      const ver = Number(s.v || 1);
      if (voiceEnabled && s.voice) {
        const key = voiceStemKey(s);
        if (voiceBufferKeys.get(s.i) !== key || !(voiceBuffers.get(s.i) instanceof AudioBuffer)) {
          fetchStemBuffer(job.id, "voice", s.i, voiceBuffers, ver, s.vf || "");
        }
      }
      if (useWebAudioOrig() && !isYtMode() && !(bgBuffers.get(s.i) instanceof AudioBuffer)) {
        fetchStemBuffer(job.id, "bg", s.i, bgBuffers, 1);
      }
      if (wantSpeech && s.speech && !(speechBuffers.get(s.i) instanceof AudioBuffer)) {
        fetchStemBuffer(job.id, "speech", s.i, speechBuffers, 1);
      }
    }

    if (curK > keepBehind + 1) {
      const minKeep = segs[curK - keepBehind].i;
      for (const key of voiceBuffers.keys()) {
        if (key < minKeep && key !== curSegI) { voiceBuffers.delete(key); voiceBufferKeys.delete(key); }
      }
      for (const key of bgBuffers.keys()) if (key < minKeep && key !== curSegI) bgBuffers.delete(key);
      for (const key of speechBuffers.keys()) if (key < minKeep && key !== curSegI) speechBuffers.delete(key);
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
      activeBgCtxStart = 0;
      activeBgVideoAnchor = 0;
      try { b.onended = null; b.stop(); b.disconnect(); } catch { /* ignore */ }
    }
  }

  function stopSpeechNode() {
    if (activeSpeechNode) {
      const s = activeSpeechNode;
      activeSpeechNode = null;
      activeSpeechSeg = -1;
      activeSpeechCtxStart = 0;
      activeSpeechVideoAnchor = 0;
      try { s.onended = null; s.stop(); s.disconnect(); } catch { /* ignore */ }
    }
  }

  function clearFinishedStems() {
    finishedVoiceSeg = -1;
    finishedVoiceKey = "";
    finishedBgSeg = -1;
    finishedSpeechSeg = -1;
  }

  function stopStemNodes() {
    stopVoiceNode();
    stopBgNode();
    stopSpeechNode();
  }

  function syncDualAudio(mode = false) {
    updateAudioUnlockBanner();
    syncWatchingClass();
    if (!job || !job.dual_audio || !started) {
      stopStemNodes();
      return;
    }
    if (!isPlayerPlaying()) {
      stopStemNodes();
      return;
    }
    if (!audioCtx || audioCtx.state === "closed") {
      ensureAudioContext(false);
    }
    if (!audioCtx || audioCtx.state !== "running") {
      stopStemNodes();
      // Đảm bảo mở loa <video> gốc ngay lập tức khi WebAudio chưa chạy để tuyệt đối không mất âm thanh nền gốc!
      applyAudioGains(true);
      if (audioCtx && isAudioCtxInactive(audioCtx)) resumeAudioContext(false);
      return;
    }

    const hardForce = mode === "hard";
    if (hardForce) clearFinishedStems();

    const nowPerf = performance.now();
    // Phát hiện WebAudio bị đóng băng đồng hồ phần cứng (zombie AudioContext trên iOS Safari sau khi để nền lâu) → tự tái tạo ngay!
    const ctxNow = Number(audioCtx.currentTime) || 0;
    if (activeBgNode || activeVoiceNode || activeSpeechNode) {
      if (ctxNow > audioCtxClockVal + 0.002) {
        audioCtxClockVal = ctxNow;
        audioCtxClockAt = nowPerf;
      } else if (nowPerf - audioCtxClockAt > 650) {
        recreateAudioContext(false);
        return;
      }
    } else {
      audioCtxClockVal = ctxNow;
      audioCtxClockAt = nowPerf;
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
    // Bù trễ cực nhỏ (<=30ms) riêng cho giọng thuyết minh; KHÔNG cộng hwLat vào bg/speech để không lệch pha tạo tiếng vang lặp với <video>!
    const rawHwLat = Math.max(0, Number(audioCtx.outputLatency || audioCtx.baseLatency || 0));
    const voiceLat = Math.min(0.03, rawHwLat);

    // Khi video đã chuyển sang phân đoạn mới → xoá cờ đã kết thúc của đoạn cũ
    if (finishedVoiceSeg !== -1 && finishedVoiceSeg !== segMeta.i) { finishedVoiceSeg = -1; finishedVoiceKey = ""; }
    if (finishedBgSeg !== -1 && finishedBgSeg !== segMeta.i) finishedBgSeg = -1;
    if (finishedSpeechSeg !== -1 && finishedSpeechSeg !== segMeta.i) finishedSpeechSeg = -1;

    // --- Kênh 1: Giọng thuyết minh (khớp khẩu hình, không bao giờ phát lặp đoạn vừa đọc xong) ---
    if (!voiceEnabled) {
      stopVoiceNode();
    } else {
      const wantedKey = voiceStemKey(segMeta);
      const loadedKey = voiceBufferKeys.get(segMeta.i) || "";
      const vBuf = voiceBuffers.get(segMeta.i);
      if (loadedKey !== wantedKey) {
        fetchStemBuffer(job.id, "voice", segMeta.i, voiceBuffers, Number(segMeta.v || 1), segMeta.vf || "");
      }
      const alreadyFinished = !hardForce && finishedVoiceSeg === segMeta.i && finishedVoiceKey === loadedKey;
      const driftLim = isYtMode() ? 0.35 : 0.42;
      const expectedT = activeVoiceVideoAnchor + (audioCtx.currentTime - activeVoiceCtxStart) * activeVoiceRate;
      const drifted = activeVoiceNode && Math.abs(expectedT - t) > driftLim && (nowPerf - lastDriftResyncAt > 2500);
      const rateChanged = activeVoiceNode && Math.abs(activeVoiceRate - rate) > 0.01;
      const keySwapped = Boolean(loadedKey && activeVoiceKey !== loadedKey);
      const wrongSeg = activeVoiceNode && activeVoiceSeg !== segMeta.i;
      const needVoiceRestart = !alreadyFinished && (hardForce || !activeVoiceNode || wrongSeg || keySwapped || rateChanged || drifted);

      const voiceOffset = Math.max(0, offset + voiceLat);
      if (needVoiceRestart && vBuf instanceof AudioBuffer && voiceOffset < vBuf.duration - 0.06) {
        if (drifted) lastDriftResyncAt = nowPerf;
        stopVoiceNode();
        try {
          const src = audioCtx.createBufferSource();
          src.buffer = vBuf;
          src.playbackRate.value = rate;
          src.connect(dubGain);
          src.start(0, voiceOffset);
          const startedSeg = segMeta.i;
          const startedKey = loadedKey;
          activeVoiceNode = src;
          activeVoiceSeg = startedSeg;
          activeVoiceKey = startedKey;
          activeVoiceRate = rate;
          activeVoiceCtxStart = audioCtx.currentTime;
          activeVoiceVideoAnchor = t;
          src.onended = () => {
            if (activeVoiceNode === src) {
              activeVoiceNode = null;
              activeVoiceSeg = -1;
              activeVoiceKey = "";
              finishedVoiceSeg = startedSeg;
              finishedVoiceKey = startedKey;
              // KHÔNG truyền force=true để tránh cắt ngang & khởi động lại kênh nền/thoại đang chạy song song!
              syncDualAudio(false);
            }
          };
        } catch {
          voiceBuffers.delete(segMeta.i);
          voiceBufferKeys.delete(segMeta.i);
          fetchStemBuffer(job.id, "voice", segMeta.i, voiceBuffers, Number(segMeta.v || 1), segMeta.vf || "");
        }
      }
    }

    // --- Kênh 2: Âm thanh nền + hiệu ứng + nhạc hát gốc nguyên bản (bg_*.mp3 -> origGain, chỉ chạy khi cần WebAudio) ---
    if (!useWebAudioOrig() || segMeta.bg === false) {
      if (activeBgNode) {
        stopBgNode();
        applyAudioGains(true);
      }
    } else {
      const alreadyBgDone = !hardForce && finishedBgSeg === segMeta.i;
      const expectedBgT = activeBgVideoAnchor + (audioCtx.currentTime - activeBgCtxStart) * activeBgRate;
      const bgDrifted = activeBgNode && Math.abs(expectedBgT - t) > 0.45 && (nowPerf - lastDriftResyncAt > 2500);
      const bgRateChanged = activeBgNode && Math.abs(activeBgRate - rate) > 0.01;
      const needBgRestart = !alreadyBgDone && (hardForce || !activeBgNode || activeBgSeg !== segMeta.i || bgRateChanged || bgDrifted);
      if (needBgRestart) {
        const bBuf = bgBuffers.get(segMeta.i);
        const bgOffset = Math.max(0, offset);
        if (bBuf instanceof AudioBuffer && bgOffset < bBuf.duration - 0.06) {
          if (bgDrifted) lastDriftResyncAt = nowPerf;
          stopBgNode();
          try {
            const bSrc = audioCtx.createBufferSource();
            bSrc.buffer = bBuf;
            bSrc.playbackRate.value = rate;
            bSrc.connect(origGain);
            bSrc.start(0, bgOffset);
            const startedBgSeg = segMeta.i;
            activeBgNode = bSrc;
            activeBgSeg = startedBgSeg;
            activeBgRate = rate;
            activeBgCtxStart = audioCtx.currentTime;
            activeBgVideoAnchor = t;
            applyAudioGains(true);
            bSrc.onended = () => {
              if (activeBgNode === bSrc) {
                activeBgNode = null;
                activeBgSeg = -1;
                activeBgCtxStart = 0;
                activeBgVideoAnchor = 0;
                finishedBgSeg = startedBgSeg;
                syncDualAudio(false);
              }
            };
          } catch {
            bgBuffers.delete(segMeta.i);
            fetchStemBuffer(job.id, "bg", segMeta.i, bgBuffers, 1);
          }
        } else if (!bBuf) {
          if (hasEmbeddedBg()) applyAudioGains(true);
          if (serverSessionLost && hasLegacySilentTrack()) {
            resumeLostServerSession(null, { force: false });
            return;
          }
          fetchStemBuffer(job.id, "bg", segMeta.i, bgBuffers, 1);
        }
      }
    }

    // --- Kênh 3: Giọng nói gốc đã tách riêng (speech_*.mp3 -> origSpeechGain, tăng/giảm độc lập) ---
    if (!hasSeparatedStems() || !segMeta.speech || !wantOrigSpeechStem()) {
      stopSpeechNode();
    } else {
      const alreadySpDone = !hardForce && finishedSpeechSeg === segMeta.i;
      const expectedSpT = activeSpeechVideoAnchor + (audioCtx.currentTime - activeSpeechCtxStart) * activeSpeechRate;
      const spDrifted = activeSpeechNode && Math.abs(expectedSpT - t) > 0.45 && (nowPerf - lastDriftResyncAt > 2500);
      const spRateChanged = activeSpeechNode && Math.abs(activeSpeechRate - rate) > 0.01;
      const needSpeechRestart = !alreadySpDone && (hardForce || !activeSpeechNode || activeSpeechSeg !== segMeta.i || spRateChanged || spDrifted);
      if (needSpeechRestart) {
        const sBuf = speechBuffers.get(segMeta.i);
        const speechOffset = Math.max(0, offset);
        if (sBuf instanceof AudioBuffer && speechOffset < sBuf.duration - 0.06) {
          if (spDrifted) lastDriftResyncAt = nowPerf;
          stopSpeechNode();
          try {
            const sSrc = audioCtx.createBufferSource();
            sSrc.buffer = sBuf;
            sSrc.playbackRate.value = rate;
            sSrc.connect(origSpeechGain);
            sSrc.start(0, speechOffset);
            const startedSpSeg = segMeta.i;
            activeSpeechNode = sSrc;
            activeSpeechSeg = startedSpSeg;
            activeSpeechRate = rate;
            activeSpeechCtxStart = audioCtx.currentTime;
            activeSpeechVideoAnchor = t;
            sSrc.onended = () => {
              if (activeSpeechNode === sSrc) {
                activeSpeechNode = null;
                activeSpeechSeg = -1;
                activeSpeechCtxStart = 0;
                activeSpeechVideoAnchor = 0;
                finishedSpeechSeg = startedSpSeg;
                syncDualAudio(false);
              }
            };
          } catch {
            speechBuffers.delete(segMeta.i);
            fetchStemBuffer(job.id, "speech", segMeta.i, speechBuffers, 1);
          }
        } else if (!sBuf) {
          fetchStemBuffer(job.id, "speech", segMeta.i, speechBuffers, 1);
        }
      }
    }
  }

  // ---------------- player (HLS video + YouTube HD chính thức) ----------------
  function applyPendingSeekIfReady() {
    if (!job || pendingSeekTime <= 0.8) return false;
    if (isYtMode()) {
      if (!ytPlayer || !ytReady) return false;
      const target = pendingSeekTime;
      seekMedia(target);
      pendingSeekTime = 0;
      lastKnownPlayerTime = target;
      if (pendingResumePaused) {
        try { ytPlayer.pauseVideo(); } catch { /* ignore */ }
      }
      if (typeof syncPlaybackStep === "function") syncPlaybackStep();
      return true;
    }
    if (el.video.readyState < 1) return false;
    const pubMax = Math.max(0, Number(job.published_duration || 0) - 0.6);
    const seekEnd = getSeekableEnd();
    const avail = seekEnd > 1.0 ? Math.min(pubMax || seekEnd, Math.max(0, seekEnd - 0.35)) : pubMax;
    if (avail < 1.0) return false;

    const waitingMore = pendingSeekTime > avail + 1.0 && ["resolving", "processing"].includes(job.status);
    const target = Math.min(pendingSeekTime, avail);
    programmaticSeekUntil = Date.now() + 900;
    try {
      el.video.currentTime = target;
    } catch {
      return false;
    }
    const actual = Number(el.video.currentTime) || 0;
    const landed = Math.abs(actual - target) <= 2.5;
    if (!landed) {
      // iOS Safari chưa sẵn sàng seekable range — giữ nguyên pendingSeekTime để thử lại ngay khi canplay/playing!
      return false;
    }
    lastKnownPlayerTime = actual;
    if (!waitingMore) {
      pendingSeekTime = 0;
      pendingResumeOrigTarget = 0;
    }
    if (pendingResumePaused) {
      el.video.pause();
      hideStatus();
      syncWatchingClass();
    }
    prefetchAudioStems();
    if (typeof syncPlaybackStep === "function") syncPlaybackStep();
    return true;
  }

  function showReadyToPlayPrompt() {
    if (!job || !started || isPlayerPlaying() || el.status.classList.contains("error")) return;
    const origAt = getEffectiveOriginalTime();
    const hasPos = origAt > 2.0;
    if (el.playBtn) {
      el.playBtn.textContent = hasPos ? `Xem tiếp từ ${fmt(origAt)}` : "Bắt đầu xem";
    }
    setStatus({
      title: hasPos ? `Đang dừng đúng mốc ${fmt(origAt)}` : "Đã sẵn sàng phát!",
      detail: hasPos
        ? `Chạm «Xem tiếp từ ${fmt(origAt)}» để phát tiếp đúng đoạn đã dừng (hệ thống vẫn đang dịch nối tiếp).`
        : "Chạm «Bắt đầu xem» để phát video cùng phụ đề và thuyết minh tiếng Việt.",
      play: true,
      thumb: (job && job.info && job.info.thumbnail) || (jobFallbackInfo && jobFallbackInfo.thumbnail) || undefined,
    });
  }

  function pauseForBufferWait() {
    if (!job || !started) return;
    if (serverSessionLost) {
      resumeLostServerSession(null, { force: false });
      return;
    }
    if (!["processing", "resolving"].includes(job.status)) return;
    if (waitingForBuffer) return;
    stopStemNodes();
    hideStatus();
    internalBufferPause = true;
    try { pauseMedia(); } finally {
      setTimeout(() => { internalBufferPause = false; }, 120);
    }
    setBufferWait(true, "Đang dịch tiếp… (tua lại xem được)");
    syncWatchingClass();
    if (!pollInFlight) {
      clearTimeout(pollTimer);
      poll();
    }
  }

  function startYouTubePlayer() {
    el.video.hidden = true;
    el.ytHost.hidden = false;
    ensureAudioContext(false);
    prefetchAudioStems();
    const jobId = job.id;
    const vid = job.youtube_id;
    const startSec = pendingSeekTime > 0.8 ? Math.floor(pendingSeekTime) : 0;
    const shouldStayPaused = pendingResumePaused;
    pendingSeekTime = 0;
    pendingResumeOrigTarget = 0;
    lastKnownPlayerTime = startSec;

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
            if (shouldStayPaused) {
              syncWatchingClass();
              if (typeof syncPlaybackStep === "function") syncPlaybackStep();
            } else {
              try { ev.target.playVideo(); } catch { /* người dùng chạm nút Play trên trình phát YouTube */ }
            }
          },
          onStateChange: (ev) => {
            if (!job || job.id !== jobId) return;
            const st = ev.data;
            if (st === YT.PlayerState.PLAYING) {
              ytPlaying = true;
              userExplicitlyPaused = false;
              lastPlayingAt = Date.now();
              pendingResumePaused = false;
              setBufferWait(false);
              hideStatus();
              syncWatchingClass();
              ensureAudioContext(false);
              resumeAudioContext();
              applyAudioGains(true);
              prefetchAudioStems();
              syncDualAudio(true);
            } else {
              ytPlaying = false;
              stopStemNodes();
              syncWatchingClass();
              updateAudioUnlockBanner();
              if (st === YT.PlayerState.PAUSED || st === YT.PlayerState.ENDED) {
                if (st === YT.PlayerState.PAUSED && !internalBufferPause) userExplicitlyPaused = true;
                if (!internalBufferPause) setBufferWait(false);
                persistActiveJob(true);
              }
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

  let hlsLoadPromise = null;
  function ensureHlsJs() {
    if (window.Hls) return Promise.resolve(window.Hls);
    if (hlsLoadPromise) return hlsLoadPromise;
    const hlsUrl = (document.documentElement && document.documentElement.dataset && document.documentElement.dataset.hlsSrc)
      || "./dist/hls.min.js";
    hlsLoadPromise = new Promise((resolve) => {
      const s = document.createElement("script");
      s.src = hlsUrl;
      s.async = true;
      const done = () => resolve(window.Hls || null);
      const timer = setTimeout(done, 8000);
      s.onload = () => { clearTimeout(timer); done(); };
      s.onerror = () => { clearTimeout(timer); hlsLoadPromise = null; resolve(null); };
      document.head.appendChild(s);
    });
    return hlsLoadPromise;
  }

  async function startPlayer() {
    started = true;
    clearTimeout(playerReadyTimer);
    if (isYtMode()) {
      startYouTubePlayer();
      return;
    }

    const curJobId = job ? job.id : null;
    const hasMse = Boolean(window.MediaSource || window.ManagedMediaSource);
    // Phải nạp hls.js trên CẢ iPhone (iOS 17.1+ hỗ trợ ManagedMediaSource) để trình phát hiện thanh tua video bình thường
    // thay vì bị AVPlayer Native HLS biến thành «Phát trực tiếp» và giật mốc currentTime!
    if (!window.Hls && hasMse) {
      await ensureHlsJs();
      if (!job || job.id !== curJobId || !started) return;
    }

    el.ytHost.hidden = true;
    el.video.hidden = false;
    el.video.querySelectorAll("source").forEach((s) => s.remove());
    userNativeMuted = false;
    setVideoMutedByApp(false);
    const src = api(job.playlist);
    const isLive = !!(job.info && job.info.is_live);
    const canHlsJs = Boolean(window.Hls && window.Hls.isSupported());
    usingNativeHls = !canHlsJs && Boolean(el.video.canPlayType("application/vnd.apple.mpegurl"));

    // Chỉ gắn crossorigin="anonymous" cho hls.js (Chrome/Edge/Firefox & iOS ManagedMediaSource).
    // Trên iOS cũ không có ManagedMediaSource (Native HLS), bỏ crossorigin để AVPlayer không kẹt xoay vòng!
    if (canHlsJs) {
      el.video.crossOrigin = "anonymous";
      if (!window.MediaSource && window.ManagedMediaSource) {
        try { el.video.disableRemotePlayback = true; } catch { /* ignore */ }
      }
    } else {
      el.video.removeAttribute("crossorigin");
    }

    ensureAudioContext(false);
    prefetchAudioStems();

    const startPos = isLive ? -1 : (pendingSeekTime > 0.8 && pendingSeekTime < (job.published_duration || 0) - 0.6 ? pendingSeekTime : 0);

    if (canHlsJs) {
      let manifestParsed = false;
      hls = new Hls({
        startPosition: startPos, liveSyncDurationCount: 2, liveDurationInfinity: false,
        maxBufferLength: 60, backBufferLength: 180,
        manifestLoadingMaxRetry: 10, levelLoadingMaxRetry: 10, fragLoadingMaxRetry: 10,
      });
      hls.loadSource(src);
      hls.attachMedia(el.video);
      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        manifestParsed = true;
        clearTimeout(playerReadyTimer);
        applyPendingSeekIfReady();
        if (pendingResumePaused) {
          el.video.pause();
          hideStatus();
          syncWatchingClass();
          if (typeof syncPlaybackStep === "function") syncPlaybackStep();
        } else {
          tryPlay();
        }
      });
      hls.on(Hls.Events.ERROR, (_, data) => {
        if (!data.fatal) return;
        if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
          if (serverSessionLost && getBufferedAhead() < 1.5) {
            resumeLostServerSession(null, { force: false });
            return;
          }
          setTimeout(() => {
            if (!hls || serverSessionLost) return;
            if (!manifestParsed) {
              hls.loadSource(src);
            } else {
              // Đã phát rồi thì CHỈ gọi startLoad() để nạp nối tiếp đúng mốc hiện tại — tuyệt đối không gọi loadSource() đẩy về 0:00!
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
        if (pendingResumePaused) {
          el.video.pause();
          hideStatus();
          syncWatchingClass();
          if (typeof syncPlaybackStep === "function") syncPlaybackStep();
        } else {
          tryPlay();
        }
      };
      el.video.src = src;
      el.video.load();
      el.video.addEventListener("loadedmetadata", onNativeReady, { once: true });
      el.video.addEventListener("canplay", onNativeReady, { once: true });
      // iOS Safari thường chờ người dùng chạm mới nạp metadata → sau 2.2s hiện ngay nút «Xem tiếp từ …» thay vì xoay tròn mãi!
      playerReadyTimer = setTimeout(showReadyToPlayPrompt, 2200);
    } else {
      setStatus({ title: "Trình duyệt không hỗ trợ phát HLS", detail: "Hãy dùng Chrome, Edge, Firefox hoặc Safari bản mới.", error: true, showHome: true });
    }
  }

  function tryPlay() {
    clearTimeout(playerReadyTimer);
    if (pendingResumePaused) {
      hideStatus();
      syncWatchingClass();
      return;
    }
    resumeAudioContext();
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
          if (pendingSeekTime > 0.8) applyPendingSeekIfReady();
          syncWatchingClass();
          applyAudioGains(true);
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
        if (pendingSeekTime > 0.8) applyPendingSeekIfReady();
        syncWatchingClass();
        applyAudioGains(true);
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
    pendingResumePaused = false;
    setBufferWait(false);
    hideStatus();
    ensureAudioContext(true);
    resumeAudioContext(true);
    if (!origMuted) {
      userNativeMuted = false;
      setVideoMutedByApp(false);
    }
    if (usingNativeHls && job && !el.video.src) {
      el.video.src = api(job.playlist);
      el.video.load();
    }
    // Chỉ tua khi metadata đã sẵn sàng; nếu iOS đang nạp thì sự kiện loadedmetadata/canplay/playing sẽ tự tua ngay lập tức!
    if (el.video.readyState >= 1) applyPendingSeekIfReady();
    playMedia().then(() => {
      if (pendingSeekTime > 0.8) applyPendingSeekIfReady();
      syncWatchingClass();
      applyAudioGains(true);
      syncDualAudio(true);
    }).catch(() => {
      showReadyToPlayPrompt();
    });
  });
  el.resumeJobBtn.addEventListener("click", () => {
    const src = recoveryItem || loadActiveJobSnapshot();
    if (src && src.url) {
      ensureAudioContext(true);
      if (isUploadUrl(src.url)) {
        triggerFilePicker();
      } else {
        const resumeAt = Math.max(0, Number(src.last_time || 0));
        createJob(src.url, {
          resumeTime: resumeAt,
          startAt: computeSafeResumeStartAt(resumeAt),
          startPaused: Boolean(src.was_paused || resumeAt > 2),
          savedOptions: src.options,
          title: src.title,
          title_tr: src.title_tr,
          thumbnail: src.thumbnail,
          extractor: src.extractor,
        });
      }
    }
  });
  el.retryBtn.addEventListener("click", () => {
    const src = job || recoveryItem || loadActiveJobSnapshot();
    if (!src || !src.url) return;
    ensureAudioContext(true);
    if (src.source_type === "upload" || isUploadUrl(src.url)) {
      triggerFilePicker();
    } else {
      el.input.value = src.url;
      const resumeAt = Math.max(0, Number(src.last_time || getEffectiveOriginalTime() || 0));
      createJob(src.url, {
        referer: src.referer || src.options?.referer || "",
        resumeTime: resumeAt,
        startAt: computeSafeResumeStartAt(resumeAt),
        startPaused: Boolean(src.was_paused || pendingResumePaused),
        savedOptions: src.options,
      });
    }
  });
  el.errScanBtn?.addEventListener("click", () => {
    const src = job || recoveryItem || loadActiveJobSnapshot();
    const targetUrl = (src && src.url && !isUploadUrl(src.url)) ? src.url : (el.input.value || "").trim();
    const targetRef = (src && (src.referer || src.options?.referer)) || "";
    openWebGrabModal({ url: targetUrl, referer: targetRef, autoScan: /^https?:\/\//i.test(targetUrl), tab: "scan" });
  });
  el.statusHomeBtn.addEventListener("click", goHome);

  // Thử áp dụng lại pendingSeekTime trên mọi sự kiện nạp metadata của iOS Safari Native HLS
  const _retryPendingSeek = () => {
    if (job && started && pendingSeekTime > 0.8) applyPendingSeekIfReady();
  };
  el.video.addEventListener("loadedmetadata", _retryPendingSeek);
  el.video.addEventListener("loadeddata", _retryPendingSeek);
  el.video.addEventListener("canplay", _retryPendingSeek);
  el.video.addEventListener("durationchange", _retryPendingSeek);

  // Bắt ngay thao tác bấm Play trên trình phát gốc (đặc biệt sau khi để lâu quay lại trên iPhone/Safari)
  el.video.addEventListener("play", () => {
    userExplicitlyPaused = false;
    lastPlayingAt = Date.now();
    if (!el.video.muted && userNativeMuted) userNativeMuted = false;
    ensureAudioContext(true);
    resumeAudioContext(true);
    applyAudioGains(true);
    prefetchAudioStems();
  });

  el.video.addEventListener("playing", () => {
    clearTimeout(playerReadyTimer);
    clearTimeout(lostWaitDebounceTimer);
    userExplicitlyPaused = false;
    lastPlayingAt = Date.now();
    if (pendingSeekTime > 0.8) {
      applyPendingSeekIfReady();
    }
    if (pendingResumePaused) {
      // Đang ở chế độ mở lại và dừng sẵn đúng đoạn cũ: giữ yên nếu chưa có tác động phát từ người dùng
      pendingResumePaused = false;
    }
    hideStatus();
    if (job && ["processing", "resolving"].includes(job.status) && !isYtMode()) {
      const ahead = Number(job.published_duration || 0) - getPlayerTime();
      if (ahead < 0.7 && getPlayerTime() > 1.0) {
        pauseForBufferWait();
        return;
      }
    }
    setBufferWait(false);
    syncWatchingClass();
    if (!el.video.muted && userNativeMuted) userNativeMuted = false;
    ensureAudioContext(true);
    resumeAudioContext(true);
    applyAudioGains(true);
    prefetchAudioStems();
    syncDualAudio(true);
  });
  el.video.addEventListener("pause", () => {
    stopStemNodes();
    if (!internalBufferPause) {
      // Chỉ đánh dấu người dùng tự bấm tạm dừng khi video thực sự đang có khung hình và chưa hết đệm/mất phiên
      if (!el.video.ended && !serverSessionLost && !pendingResumePaused && el.video.readyState >= 2) {
        userExplicitlyPaused = true;
      }
      // Người dùng bấm dừng thủ công → không tự phát lại
      setBufferWait(false);
    }
    const cur = getPlayerTime();
    if (cur > 0.2) lastKnownPlayerTime = cur;
    syncWatchingClass();
    updateAudioUnlockBanner();
    persistActiveJob(true);
  });
  el.video.addEventListener("seeking", () => {
    stopStemNodes();
    clearFinishedStems();
    revealControls(3600);
    // Nếu người dùng chủ động kéo thanh tua → huỷ mốc tua tự động cũ để không bị giật ngược lại!
    if (Date.now() > programmaticSeekUntil && pendingSeekTime > 0.8) {
      pendingSeekTime = 0;
      pendingResumeOrigTarget = 0;
    }
    // Nếu người dùng chủ động tua lùi lại phần đã dịch xong → thoát chờ đệm ngay lập tức để xem mượt!
    if (waitingForBuffer && job && (Number(job.published_duration || 0) - getPlayerTime()) >= 1.8) {
      setBufferWait(false);
    }
  });
  el.video.addEventListener("seeked", () => {
    revealControls(3400);
    const cur = getPlayerTime();
    if (cur > 0.2 || pendingSeekTime <= 0.8) lastKnownPlayerTime = cur;
    if (waitingForBuffer && job && (Number(job.published_duration || 0) - cur) >= 1.8) {
      setBufferWait(false);
    }
    prefetchAudioStems();
    syncDualAudio("hard");
    if (typeof syncPlaybackStep === "function") syncPlaybackStep();
    persistActiveJob(false);
  });
  el.video.addEventListener("ratechange", () => syncDualAudio("hard"));
  el.video.addEventListener("ended", () => {
    stopStemNodes();
    if (job && started && !isYtMode() && serverSessionLost) {
      resumeLostServerSession(null, { force: false });
      return;
    }
    if (job && started && !isYtMode() && ["processing", "resolving"].includes(job.status)) {
      // Đã xem chạm mép đoạn vừa dịch xong → dừng gọn ngay khung hình hiện tại & tự chạy tiếp khi có đoạn mới (vẫn tua ngược lại thoải mái!)
      pauseForBufferWait();
      return;
    }
    setBufferWait(false);
    syncWatchingClass();
    persistActiveJob(true);
  });
  el.video.addEventListener("error", () => {
    if (!job || !started || isYtMode()) return;
    if (serverSessionLost) {
      resumeLostServerSession(null, { force: false });
      return;
    }
    if (usingNativeHls && el.video.src) {
      // Tự thử nạp lại luồng HLS 1 lần nếu Safari vừa gặp lỗi tạm thời (giữ nguyên mốc & trạng thái dừng)
      const wasPaused = Boolean(userExplicitlyPaused || pendingResumePaused);
      if (!el.video.dataset.retried) {
        el.video.dataset.retried = "1";
        setTimeout(() => {
          if (!job || !started) return;
          if (lastKnownPlayerTime > 1.2 && pendingSeekTime <= 0.8) {
            pendingSeekTime = lastKnownPlayerTime;
            pendingResumeOrigTarget = getJobTimeOffset(job) + lastKnownPlayerTime;
          }
          if (wasPaused) pendingResumePaused = true;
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
    if (pendingSeekTime <= 0.8 && el.video.readyState >= 2 && (el.video.currentTime > 0.5 || !el.video.paused)) {
      lastKnownPlayerTime = el.video.currentTime;
    }
    if (!el.video.paused && !el.video.ended && el.video.readyState >= 2) {
      lastPlayingAt = Date.now();
    }
    if (!el.video.paused && el.video.readyState >= 2 && el.playBtn.hidden && !el.status.classList.contains("error")) {
      hideStatus();
    }
    if (typeof syncPlaybackStep === "function") syncPlaybackStep();
  });
  el.video.addEventListener("waiting", () => {
    stopStemNodes();
    if (!job || !started || isYtMode()) return;
    if (serverSessionLost) {
      if (getBufferedAhead() < 0.8 && el.video.readyState < 3) {
        clearTimeout(lostWaitDebounceTimer);
        lostWaitDebounceTimer = setTimeout(() => {
          if (job && started && serverSessionLost && !isPlayerPlaying() && el.video.readyState < 3 && getBufferedAhead() < 0.8) {
            resumeLostServerSession(null, { force: false });
          }
        }, 1200);
      }
      return;
    }
    const ahead = Number(job.published_duration || 0) - el.video.currentTime;
    if (ahead < 1.6 && ["processing", "resolving"].includes(job.status)) {
      // KHÔNG che màn hình đen chặn điều khiển — dừng gọn video tại khung hiện tại để vẫn tua lùi xem lại được và tự phát tiếp khi AI dịch xong!
      pauseForBufferWait();
    }
  });

  window.addEventListener("pagehide", () => {
    hiddenSinceAt = Date.now();
    stopStemNodes();
    persistActiveJob(false);
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
      hiddenSinceAt = Date.now();
      persistActiveJob(true);
      stopFxLoop(false);
      if (typeof stopPlaybackLoop === "function") stopPlaybackLoop();
      if (audioCtx && audioCtx.state === "running" && (!job || !started || !isPlayerPlaying())) {
        stopStemNodes();
        audioCtx.suspend().catch(() => {});
      }
    } else {
      const awayMs = hiddenSinceAt > 0 ? (Date.now() - hiddenSinceAt) : 0;
      lastAwayMs = Math.max(lastAwayMs, awayMs);
      hiddenSinceAt = 0;
      if (el.watch.hidden) bumpFxActivity();
      else {
        syncFxLoopState();
        // Sau khi rời ứng dụng lâu (>5s): huỷ sạch node âm thanh cũ (tránh node bg chết âm thầm) và đánh thức lại AudioContext!
        if (awayMs > 5000) {
          stopStemNodes();
        }
        // Nếu iOS giải phóng bộ nhớ video ở nền khiến currentTime tụt về 0 hoặc readyState=0 → tự khôi phục đúng đoạn (qua hàm chống lặp load()!)
        recoverIosEvictedVideoIfNeeded();
        if (job && started) {
          ensureAudioContext(false);
          if (isPlayerPlaying()) {
            resumeAudioContext();
            applyAudioGains(true);
            prefetchAudioStems();
            syncDualAudio(true);
            if (typeof startPlaybackLoop === "function") startPlaybackLoop();
          } else {
            applyAudioGains(true);
            updateAudioUnlockBanner();
          }
        }
      }
    }
  });

  function setStatus({ title, detail = "", progress, error = false, retry = false, play = false, resume = false, showScan = false, showUpload = false, showCfg = false, showHome = false, thumb }) {
    el.status.classList.remove("gone");
    el.status.classList.toggle("error", error);
    el.statusTitle.textContent = title;
    el.statusDetail.textContent = detail || "";
    el.statusSpinner.hidden = error || play || resume;
    el.statusProgress.hidden = error || play || resume || progress === undefined;
    el.statusProgress.classList.toggle("indeterminate", progress === null);
    if (typeof progress === "number") {
      const pct = Math.max(0, Math.min(100, progress * 100));
      el.statusBar.style.width = `${Math.max(4, pct).toFixed(1)}%`;
      if (el.statusPandaMover) {
        el.statusPandaMover.style.transform = `translateX(clamp(0px, calc(${pct.toFixed(2)}% - var(--panda-w) * 0.5), calc(100% - var(--panda-w))))`;
      }
    } else if (progress === null) {
      el.statusBar.style.width = "";
      if (el.statusPandaMover) el.statusPandaMover.style.transform = "";
    }
    el.playBtn.hidden = !play;
    el.resumeJobBtn.hidden = !resume;
    if (el.errScanBtn) el.errScanBtn.hidden = !showScan;
    if (el.errUploadBtn) el.errUploadBtn.hidden = !showUpload;
    el.retryBtn.hidden = !retry;
    el.errCookiesBtn.hidden = true;
    el.statusHomeBtn.hidden = !showHome;
    if (thumb) {
      const safeThumb = normalizeThumbUrl(thumb);
      if (safeThumb) {
        el.status.classList.add("thumb");
        el.status.style.backgroundImage = `linear-gradient(hsl(0 0% 4% / .78), hsl(0 0% 2% / .92)), url("${safeThumb.replace(/"/g, "%22")}")`;
      }
    }
  }
  function hideStatus() { el.status.classList.add("gone"); }

  function resetPlayer() {
    clearTimeout(playerReadyTimer);
    clearTimeout(voiceDebounceTimer);
    clearTimeout(lostWaitDebounceTimer);
    voiceReqSeq++;
    if (typeof stopPlaybackLoop === "function") stopPlaybackLoop();
    stopStemNodes();
    clearFinishedStems();
    setBufferWait(false);
    pendingResumePaused = false;
    pendingResumeOrigTarget = 0;
    userExplicitlyPaused = false;
    lastPlayingAt = 0;
    programmaticSeekUntil = 0;
    lastKnownPlayerTime = 0;
    voiceBuffers.clear();
    voiceBufferKeys.clear();
    voiceDecodedCache.clear();
    bgBuffers.clear();
    speechBuffers.clear();
    loadingStems.clear();
    lastDriftResyncAt = 0;
    lastSubMetaKey = "";
    destroyYtPlayer();
    document.body.classList.remove("watching-playing");
    el.player.classList.remove("is-paused");
    scheduleAudioSuspend(1500);
    if (el.restartStartBtn) el.restartStartBtn.hidden = true;
    if (hls) { hls.destroy(); hls = null; }
    userNativeMuted = false;
    iosPreferNativeUnmuted = false;
    appWantedVideoMuted = false;
    appMuteGuardUntil = 0;
    setVideoMutedByApp(false);
    usingNativeHls = false;
    exitPseudoFs();
    closeFsMixer();
    delete el.video.dataset.retried;
    el.video.pause();
    el.video.querySelectorAll("source").forEach((s) => s.remove());
    el.video.removeAttribute("src"); el.video.removeAttribute("poster"); el.video.load();
    el.status.classList.remove("thumb"); el.status.style.backgroundImage = "";
    el.subOrig.textContent = ""; el.subTr.textContent = ""; lastCueKey = null;
    clearNativeTrack();
  }

  async function goHome() {
    clearTimeout(pollTimer);
    pollSeq++;
    pollStartedAt = 0;
    consecutiveReal404 = 0;
    serverSessionLost = false;
    if (pollAbort) { try { pollAbort.abort(); } catch { /* ignore */ } pollAbort = null; }
    pollInFlight = false;
    autoResumeAttempts = 0;
    if (isAnyFs()) await exitAllFs();
    if (job) persistActiveJob(true);
    clearActiveJobSnapshot();
    if (job && ["resolving", "processing", "paused"].includes(job.status)) fetch(api(`/api/jobs/${job.id}/stop`), { method: "POST" }).catch(() => {});
    job = null; recoveryItem = null; jobFallbackInfo = null; resetPlayer();
    history.replaceState(null, "", location.pathname);
    document.body.classList.remove("is-watching");
    const copy = THEME_COPY[settings.theme] || THEME_COPY[getDefaultThemeName()];
    document.title = copy.docTitle;
    el.watch.hidden = true; el.hero.hidden = false; el.newBtn.hidden = true;
    updateFunCountdown();
    bumpFxActivity();
    renderHistoryUi();
    loadHealth();
  }
  el.newBtn.addEventListener("click", () => {
    closeDrawer();
    goHome();
  });
  el.brand.addEventListener("click", (e) => {
    if (!el.watch.hidden) { e.preventDefault(); goHome(); }
  });
  el.restartStartBtn?.addEventListener("click", async () => {
    const src = job || recoveryItem || loadActiveJobSnapshot();
    if (!src || !src.url || isUploadUrl(src.url)) return;
    ensureAudioContext(true);
    resumeAudioContext(true);
    const oldId = job && job.id;
    if (oldId && ["resolving", "processing", "paused"].includes(job.status)) {
      fetch(api(`/api/jobs/${oldId}/stop`), { method: "POST" }).catch(() => {});
    }
    autoResumeAttempts = 0;
    serverSessionLost = false;
    await createJob(src.url, {
      resumeTime: 0,
      startAt: 0,
      startPaused: false,
      forceNew: true,
      savedOptions: src.options || null,
      title: src.info?.title || src.title,
      title_tr: src.info?.title_tr || src.title_tr,
      thumbnail: src.info?.thumbnail || src.thumbnail,
      extractor: src.info?.extractor || src.extractor,
    });
  });
  el.stop.addEventListener("click", async () => {
    ensureAudioContext(true);
    if (!job) {
      if (recoveryItem && recoveryItem.url) {
        const targetUrl = recoveryItem.url;
        const seekTo = Math.max(0, Number(recoveryItem.last_time || 0));
        if (isUploadUrl(targetUrl)) {
          triggerFilePicker();
          return;
        }
        el.stop.disabled = true; el.stop.textContent = "Đang tiếp tục…";
        await createJob(targetUrl, {
          resumeTime: seekTo,
          startAt: computeSafeResumeStartAt(seekTo),
          startPaused: Boolean(recoveryItem.was_paused || seekTo > 2),
          savedOptions: recoveryItem.options,
          title: recoveryItem.title,
          title_tr: recoveryItem.title_tr,
          thumbnail: recoveryItem.thumbnail,
          extractor: recoveryItem.extractor,
        });
      }
      return;
    }
    const st = job.status;
    if (st === "done") return;

    // 1. Đang dịch → Tạm dừng dịch (có nút Tiếp tục dịch ngay sau đó!)
    if (st === "resolving" || st === "processing") {
      el.stop.disabled = true;
      el.stop.textContent = "Đang tạm dừng…";
      clearTimeout(pollTimer);
      try {
        let r = await fetch(api(`/api/jobs/${job.id}/pause`), { method: "POST" });
        if (r.ok) {
          const d = await r.json().catch(() => null);
          if (d && d.id === job.id) {
            update(d);
          } else {
            job.status = "paused";
          }
        } else {
          // Dự phòng khi máy chủ backend chưa cập nhật endpoint /pause: gọi /stop nhưng vẫn mở nút «Tiếp tục dịch»!
          await fetch(api(`/api/jobs/${job.id}/stop`), { method: "POST" }).catch(() => {});
          job.status = "stopped";
        }
      } catch {
        job.status = "stopped";
      }
      syncStopResumeBtn();
      persistActiveJob(true);
      return;
    }

    // 2. Đang tạm dừng / đã dừng / lỗi → Tiếp tục dịch nối tiếp ngay từ đoạn đã dịch!
    if (st === "paused" || st === "stopped" || st === "error") {
      if (serverSessionLost) {
        el.stop.disabled = true;
        el.stop.textContent = "Đang tiếp tục…";
        await resumeLostServerSession(null, { force: true });
        return;
      }
      el.stop.disabled = true;
      el.stop.textContent = "Đang tiếp tục…";
      if (st === "paused" || st === "stopped") {
        try {
          const r = await fetch(api(`/api/jobs/${job.id}/resume`), { method: "POST" });
          if (r.ok) {
            const d = await r.json().catch(() => null);
            if (d && d.resumed && d.job) {
              update(d.job);
              syncStopResumeBtn();
              poll();
              return;
            }
          }
        } catch { /* rơi xuống tạo phiên dịch tiếp ở đúng mốc đang xem */ }
      }
      const resumeUrl = job.url;
      if (job.source_type === "upload" || isUploadUrl(resumeUrl)) {
        syncStopResumeBtn();
        triggerFilePicker();
        return;
      }
      const resumeAt = getEffectiveOriginalTime();
      await createJob(resumeUrl, {
        resumeTime: resumeAt,
        startAt: computeSafeResumeStartAt(resumeAt),
        startPaused: !isPlayerPlaying(),
        savedOptions: job.options,
      });
    }
  });

  // ---------------- toàn màn hình chuẩn xác (ẩn sạch thanh Safari trên iPhone + Tràn viền an toàn không zoom quá cỡ) ----------------
  let nativeFsJoined = false;
  let nativeFsEnteredAt = 0;
  let fsFillManual = null;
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

  function getFsAspectInfo() {
    let sw = window.visualViewport ? window.visualViewport.width : window.innerWidth;
    let sh = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    if (el.player.classList.contains("fs-rotated")) [sw, sh] = [sh, sw];
    const vw = el.video.videoWidth || 16;
    const vh = el.video.videoHeight || 9;
    if (!sw || !sh || !vw || !vh) return { sameOrient: false, ratioDiff: 99 };
    const sameOrient = (vw >= vh) === (sw >= sh);
    const vr = vw / vh;
    const sr = sw / sh;
    return { sameOrient, ratioDiff: Math.max(sr / vr, vr / sr) };
  }

  function shouldAutoFillFs() {
    // Chỉ tự động phủ tràn viền khi thực sự ở chế độ Native Fullscreen (không bị thanh địa chỉ trình duyệt ép dẹt khung hình)
    if (!getNativeFsEl()) return false;
    const { sameOrient, ratioDiff } = getFsAspectInfo();
    return sameOrient && ratioDiff <= 1.32;
  }

  function setFsFill(on) {
    const fill = Boolean(on) && isAnyFs() && !isYtMode();
    const { sameOrient, ratioDiff } = getFsAspectInfo();
    const safeCover = fill && sameOrient && ratioDiff <= 1.35;
    const gentleZoom = fill && !safeCover;
    el.player.classList.toggle("fs-fill", safeCover);
    el.player.classList.toggle("fs-fill-gentle", gentleZoom);
    if (el.fsFillBtn) {
      el.fsFillBtn.classList.toggle("is-active", fill);
      el.fsFillBtn.setAttribute("aria-pressed", String(fill));
      el.fsFillBtn.title = fill ? "Đang phóng gọn viền — bấm để xem vừa khung chuẩn" : "Bấm để phủ gọn viền màn hình";
    }
    if (el.fsFillLabel) {
      el.fsFillLabel.textContent = fill ? "Vừa khung" : "Tràn viền";
    }
  }

  function syncAutoFsFill() {
    if (!isAnyFs() || isYtMode()) {
      setFsFill(false);
      return;
    }
    setFsFill(fsFillManual !== null ? fsFillManual : shouldAutoFillFs());
  }

  el.fsFillBtn?.addEventListener("click", (e) => {
    e.stopPropagation();
    const currentlyFilled = el.player.classList.contains("fs-fill") || el.player.classList.contains("fs-fill-gentle");
    const next = !currentlyFilled;
    fsFillManual = next;
    setFsFill(next);
    revealControls(1800);
  });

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
    syncAutoFsFill();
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
    fsFillManual = null;
    el.player.classList.add("pseudo-fs");
    document.documentElement.classList.add("fs-lock");
    document.body.classList.add("fs-lock");
    updateFsUi();
    revealControls(1500);
  }

  function exitPseudoFs() {
    nativeFsJoined = false;
    nativeFsEnteredAt = 0;
    fsFillManual = null;
    clearTimeout(ctlTimer);
    setFsRotated(false);
    el.player.classList.remove("pseudo-fs", "controls-visible", "fs-fill", "fs-fill-gentle");
    document.documentElement.classList.remove("fs-lock");
    document.body.classList.remove("fs-lock");
    updateFsUi();
  }

  async function exitAllFs() {
    nativeFsJoined = false;
    nativeFsEnteredAt = 0;
    fsFillManual = null;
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

    const fsEnabled = document.fullscreenEnabled !== false && document.webkitFullscreenEnabled !== false;
    const req = fsEnabled && (el.player.requestFullscreen || el.player.webkitRequestFullscreen || el.player.msRequestFullscreen);

    // Trên iPhone Safari, Fullscreen API không hỗ trợ thẻ <div> mà chỉ hỗ trợ trình phát toàn màn hình gốc <video>.webkitEnterFullscreen()
    // Gọi trực tiếp webkitEnterFullscreen() để ẨN HOÀN TOÀN thanh địa chỉ, thanh tab Safari và mọi tác vụ thừa!
    if (!req && !isYtMode() && typeof el.video.webkitEnterFullscreen === "function") {
      try {
        rebuildNativeTrack();
        el.video.webkitEnterFullscreen();
        return;
      } catch { /* dự phòng xuống pseudo-fs nếu video chưa kịp tải metadata */ }
    }

    enterPseudoFs();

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
    if (el.fsFillBtn) {
      el.fsFillBtn.hidden = !(active && !isYtMode() && !isVideoOnlyFs());
    }
    syncAutoFsFill();
    rebuildDisplayCues();
    syncNativeTrackMode();
  }

  // ---------------- Tách phụ đề thông minh: luôn hiển thị gọn ĐÚNG 1 HÀNG CHỮ duy nhất ----------------
  function splitTextToSingleLineChunks(text, maxChars = 36) {
    const clean = String(text || "").replace(/\s+/g, " ").trim();
    if (!clean) return [];
    if (clean.length <= maxChars) return [clean];

    // Ưu tiên ngắt theo dấu câu tự nhiên (. ? ! ; : , — …) trước
    const rawParts = clean.split(/(?<=[.!?;:,—…])\s+/).filter(Boolean);
    const pieces = [];
    for (const part of rawParts) {
      if (part.length <= maxChars) {
        pieces.push(part);
      } else {
        // Chia đều đoạn dài thành n hàng gần bằng nhau để mỗi hàng <= maxChars, không bị rớt chữ lẻ
        const words = part.split(/\s+/);
        const nLines = Math.max(2, Math.ceil(part.length / maxChars));
        const targetLen = Math.ceil(part.length / nLines);
        let cur = "";
        for (const w of words) {
          if (!cur) { cur = w; continue; }
          if ((cur.length + 1 + w.length) <= maxChars && (cur.length < targetLen || (cur.length + 1 + w.length) <= targetLen + 5)) {
            cur += " " + w;
          } else {
            pieces.push(cur);
            cur = w;
          }
        }
        if (cur) pieces.push(cur);
      }
    }
    // Ghép nhẹ 2 mảnh quá ngắn liên tiếp nếu tổng vẫn <= maxChars
    const merged = [];
    for (const p of pieces) {
      if (merged.length && (merged[merged.length - 1].length + 1 + p.length) <= maxChars) {
        merged[merged.length - 1] += " " + p;
      } else {
        merged.push(p);
      }
    }
    return merged.length ? merged : [clean.slice(0, maxChars)];
  }

  function distributeChunksOverTime(chunks, start, end) {
    if (!chunks.length) return [];
    const dur = Math.max(0.35, end - start);
    if (chunks.length === 1) return [{ start, end: start + dur, text: chunks[0] }];
    const weights = chunks.map((s) => Math.max(4, s.length));
    const totalW = weights.reduce((a, b) => a + b, 0);
    const out = [];
    let cursor = start;
    for (let k = 0; k < chunks.length; k++) {
      const sliceDur = (k === chunks.length - 1) ? Math.max(0.22, (start + dur) - cursor) : Math.max(0.22, (dur * weights[k]) / totalW);
      const segEnd = (k === chunks.length - 1) ? Math.max(cursor + 0.22, start + dur) : Math.min(start + dur - 0.04, cursor + sliceDur);
      out.push({ start: cursor, end: segEnd, text: chunks[k] });
      cursor = segEnd;
    }
    return out;
  }

  function rebuildDisplayCues() {
    const pw = el.player?.clientWidth || window.innerWidth || 800;
    const maxChars = pw < 520 ? 34 : pw < 860 ? 46 : 56;
    const m = settings.sub_mode;
    const built = [];

    for (let idx = 0; idx < cues.length; idx++) {
      const c = cues[idx];
      const start = Math.max(0, Number(c.start) || 0);
      const rawEnd = Math.max(start + 0.35, Number(c.end) || (start + 2.5));
      const tr = String(c.tr || "").replace(/\s+/g, " ").trim();
      const og = String(c.text || "").replace(/\s+/g, " ").trim();
      const primary = m === "orig" ? og : (tr || og);
      const chunks = splitTextToSingleLineChunks(primary, maxChars);
      if (!chunks.length) continue;
      const timed = distributeChunksOverTime(chunks, start, rawEnd);
      const ogChunks = (m === "both" && og && og.toLowerCase() !== tr.toLowerCase())
        ? splitTextToSingleLineChunks(og, Math.max(28, maxChars - 4))
        : [];
      for (let k = 0; k < timed.length; k++) {
        const ogIdx = ogChunks.length ? Math.min(ogChunks.length - 1, Math.floor((k * ogChunks.length) / timed.length)) : -1;
        built.push({
          start: timed[k].start,
          end: timed[k].end,
          tr: m === "orig" ? "" : timed[k].text,
          text: m === "orig" ? timed[k].text : (ogIdx >= 0 ? ogChunks[ogIdx] : ""),
          origIdx: idx,
        });
      }
    }
    built.sort((a, b) => a.start - b.start);
    for (let i = 0; i < built.length - 1; i++) {
      if (built[i].end > built[i + 1].start - 0.02) {
        built[i].end = Math.max(built[i].start + 0.18, built[i + 1].start - 0.02);
      }
    }
    displayCues = built;
    lastCueKey = null;
  }

  function clearNativeTrack() {
    if (!nativeTrack) return;
    try {
      // WebKit trả nativeTrack.cues === null khi mode === "disabled", khiến cue cũ bị nhân bản nhiều tầng khi zoom!
      if (nativeTrack.mode === "disabled") nativeTrack.mode = "hidden";
      if (nativeTrack.cues) {
        while (nativeTrack.cues.length > 0) nativeTrack.removeCue(nativeTrack.cues[0]);
      }
      for (const oldCue of nativeCueList) {
        try { nativeTrack.removeCue(oldCue); } catch { /* ignore */ }
      }
    } catch { /* ignore */ }
    nativeCueList = [];
  }

  function rebuildNativeTrack() {
    if (!nativeTrack) return;
    const CueCtor = window.VTTCue || window.TextTrackCue;
    if (!CueCtor) return;
    clearNativeTrack();
    const m = settings.sub_mode;
    if (m === "off") { syncNativeTrackMode(); return; }
    try { nativeTrack.mode = "hidden"; } catch { /* ignore */ }

    // Trong toàn màn hình gốc iOS: tách gọn tối đa 36 ký tự/đoạn & CHỈ hiện 1 hàng chữ duy nhất, không bao giờ che 3–4 hàng!
    const cleaned = [];
    const seenNative = new Set();
    for (const c of cues) {
      const start = Math.max(0, (Number(c.start) || 0) - 0.08);
      const rawEnd = Math.max(start + 0.35, (Number(c.end) || (start + 2.5)) - 0.04);
      const tr = String(c.tr || "").replace(/\s+/g, " ").trim();
      const og = String(c.text || "").replace(/\s+/g, " ").trim();
      const primary = m === "orig" ? og : (tr || og);
      if (!primary) continue;
      const chunks = splitTextToSingleLineChunks(primary, 36);
      const timed = distributeChunksOverTime(chunks, start, rawEnd);
      for (const seg of timed) {
        const sig = `${Math.round(seg.start * 20)}|${seg.text}`;
        if (seenNative.has(sig)) continue;
        seenNative.add(sig);
        cleaned.push({ start: seg.start, end: seg.end, body: seg.text });
      }
    }
    cleaned.sort((a, b) => a.start - b.start);

    for (let i = 0; i < cleaned.length; i++) {
      const cur = cleaned[i];
      const nxt = cleaned[i + 1];
      let end = cur.end;
      if (nxt && end > nxt.start - 0.03) {
        end = Math.max(cur.start + 0.18, nxt.start - 0.03);
      }
      if (end <= cur.start + 0.05) continue;
      try {
        const cue = new CueCtor(cur.start, end, cur.body);
        try {
          cue.snapToLines = true;
          cue.line = -1;
          cue.align = "center";
        } catch { /* ignore */ }
        nativeTrack.addCue(cue);
        nativeCueList.push(cue);
      } catch { /* ignore */ }
    }
    syncNativeTrackMode();
  }

  function syncNativeTrackMode() {
    const vidOnly = isVideoOnlyFs();
    el.subs.hidden = vidOnly;
    if (nativeTrack) {
      // Giữ "hidden" thay vì "disabled" để WebKit luôn xoá sạch cue cũ, tuyệt đối không chồng chữ khi phóng to
      nativeTrack.mode = (vidOnly && settings.sub_mode !== "off") ? "showing" : "hidden";
    }
  }

  el.fsBtn.addEventListener("click", toggleFs);
  el.toolbarFsBtn.addEventListener("click", toggleFs);
  el.video.addEventListener("dblclick", (e) => { e.preventDefault(); toggleFs(); });
  el.video.addEventListener("loadedmetadata", syncAutoFsFill);
  document.addEventListener("fullscreenchange", onNativeFsChange);
  document.addEventListener("webkitfullscreenchange", onNativeFsChange);
  el.video.addEventListener("webkitbeginfullscreen", () => { rebuildNativeTrack(); updateFsUi(); applyAudioGains(); });
  el.video.addEventListener("webkitendfullscreen", () => { updateFsUi(); applyAudioGains(); syncDualAudio(true); });

  el.player.addEventListener("mousemove", () => revealControls(2200));
  el.player.addEventListener("touchstart", () => revealControls(3800), { passive: true });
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
      const order = ["tr", "both", "orig", "off"];
      settings.sub_mode = order[(order.indexOf(settings.sub_mode) + 1) % order.length];
      save(); renderSettings(); lastCueKey = null; rebuildDisplayCues(); rebuildNativeTrack();
    } else if (e.key === "ArrowLeft" && started) {
      seekMedia(Math.max(0, getPlayerTime() - 5));
    } else if (e.key === "ArrowRight" && started && job) {
      const cap = isYtMode() ? (job.info?.duration || job.published_duration || 9999) : Math.max(0, job.published_duration - 0.5);
      seekMedia(Math.min(cap, getPlayerTime() + 5));
    }
  });

  // ---------------- phụ đề & lời thoại ----------------
  function findDisplayCue(t) {
    let lo = 0, hi = displayCues.length - 1, ans = -1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (displayCues[m].start <= t) { ans = m; lo = m + 1; } else hi = m - 1; }
    return ans >= 0 && t <= displayCues[ans].end + 0.18 ? ans : -1;
  }

  function setLine(p, text) {
    p.textContent = "";
    if (text) { const s = document.createElement("span"); s.textContent = text; p.append(s); }
  }

  let lastBufferUpdate = 0, lastAudioSyncCheck = 0, lastHistoryTick = 0;
  let playbackTimer = null;

  function syncPlaybackStep() {
    if (!job || !started) return;
    const now = performance.now();
    const t = getPlayerTime();
    if (t > 0.2 && pendingSeekTime <= 0.8) lastKnownPlayerTime = t;

    // Nếu phiên server cũ đã mất trong khi người dùng đang xem nốt đoạn đệm cục bộ:
    // chỉ tự nối tiếp dịch đúng mốc khi thực sự chạm sát mép hết đệm (<0.45s và không còn readyState >= 3)!
    if (isPlayerPlaying() && serverSessionLost && !isYtMode()) {
      if (getBufferedAhead() < 0.45 && el.video.readyState < 3 && t > 1.0) {
        resumeLostServerSession(null, { force: false });
        return;
      }
    }

    // Khi đang phát chạm sát mép đoạn AI chưa dịch kịp → chủ động dừng gọn khung hình để người dùng vẫn tua lùi xem lại được và tự phát tiếp ngay khi có đoạn mới
    if (isPlayerPlaying() && ["processing", "resolving"].includes(job.status) && Number(job.published_duration || 0) > 0) {
      const aheadNow = Number(job.published_duration || 0) - t;
      if (aheadNow < 0.7 && t > 1.0) {
        pauseForBufferWait();
        return;
      }
    }

    // Bù +80ms độ trễ nhận thức thị giác để chữ phụ đề lên khớp ngay khi nhân vật mở miệng
    const i = findDisplayCue(t + 0.08);
    const key = `${i}|${settings.sub_mode}`;
    if (key !== lastCueKey) {
      lastCueKey = key;
      const c = displayCues[i];
      const m = settings.sub_mode;
      setLine(el.subTr, c && (m === "both" || m === "tr") ? c.tr : "");
      setLine(el.subOrig, c && (m === "both" || m === "orig") ? c.text : "");
      highlight(c ? c.origIdx : -1);
    }
    if (now - lastAudioSyncCheck > 60) {
      lastAudioSyncCheck = now;
      syncDualAudio(false);
    }
    if (now - lastBufferUpdate > 1000) {
      lastBufferUpdate = now;
      el.statBuffer.textContent = fmt(Math.max(0, job.published_duration - t));
      prefetchAudioStems();
    }
    if (now - lastHistoryTick > 2000 && isPlayerPlaying()) {
      lastHistoryTick = now;
      persistActiveJob(true);
    }
  }

  function startPlaybackLoop() {
    if (playbackTimer) return;
    syncPlaybackStep();
    // ~16Hz (60ms) chỉ chạy khi video ĐANG PHÁT: chữ sub & giọng dịch bám sát khẩu hình (<60ms) mà vẫn cực nhẹ pin!
    playbackTimer = setInterval(syncPlaybackStep, 60);
  }

  function stopPlaybackLoop() {
    if (playbackTimer) {
      clearInterval(playbackTimer);
      playbackTimer = null;
    }
  }

  function buildTranscriptLi(c, i, published) {
    const li = document.createElement("li");
    li.dataset.i = i;
    if (!isYtMode() && c.start > published) li.classList.add("locked");
    const time = document.createElement("time"); time.textContent = fmt(getJobTimeOffset() + c.start);
    const body = document.createElement("div");
    const tr = document.createElement("span"); tr.className = "tr"; tr.textContent = c.tr;
    const og = document.createElement("span"); og.className = "og"; og.textContent = c.text;
    body.append(tr, og); li.append(time, body);
    return li;
  }

  function appendTranscriptCues(startIndex) {
    const published = job ? job.published_duration : 0;
    const emptyEl = el.transcript.querySelector("li.empty");
    if (emptyEl) emptyEl.remove();
    const frag = document.createDocumentFragment();
    for (let i = startIndex; i < cues.length; i++) {
      frag.append(buildTranscriptLi(cues[i], i, published));
    }
    el.transcript.append(frag);
    el.cueCount.textContent = cues.length ? `· ${cues.length} câu` : "";
  }

  function renderTranscript() {
    const frag = document.createDocumentFragment();
    const published = job ? job.published_duration : 0;
    cues.forEach((c, i) => frag.append(buildTranscriptLi(c, i, published)));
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

  // ---------------- PWA: cài App iPhone & Android, service worker, nhận link được chia sẻ ----------------
  const pwa = (() => {
    const ua = navigator.userAgent || "";
    const isIOS = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const isAndroid = /Android/i.test(ua);
    const isIOSSafari = isIOS && /Safari/i.test(ua) && !/CriOS|FxiOS|EdgiOS|OPiOS|FBAN|FBAV|FB_IAB|Instagram|Line\/|Zalo|GSA\/|TikTok|musical_ly/i.test(ua);
    const mq = (q) => { try { return window.matchMedia(q).matches; } catch { return false; } };
    const isStandalone = () => mq("(display-mode: standalone)") || mq("(display-mode: fullscreen)") || mq("(display-mode: minimal-ui)") || navigator.standalone === true;

    const topBtn = $("#install-app-btn");
    const guide = $("#install-guide");
    const toast = $("#pwa-update-toast");
    const toastText = toast?.querySelector("span");
    const toastBtn = $("#pwa-update-btn");
    let deferredPrompt = null;
    let waitingWorker = null;
    let reloadRequested = false;

    function refreshButtons() {
      const standalone = isStandalone();
      document.documentElement.classList.toggle("is-standalone", standalone);
      const canPrompt = Boolean(deferredPrompt);
      if (topBtn) topBtn.hidden = standalone || !(canPrompt || isIOS || isAndroid);
    }

    function openGuide() {
      if (!guide) return;
      const showIOS = isIOS || !isAndroid;
      $("#install-steps-ios").hidden = !showIOS;
      $("#install-ios-nonsafari").hidden = !(isIOS && !isIOSSafari);
      $("#install-steps-android").hidden = isIOS;
      try { closeDrawer(); } catch { /* ignore */ }
      if (typeof guide.showModal === "function") { if (!guide.open) guide.showModal(); } else guide.setAttribute("open", "");
    }
    function closeGuide() { if (guide?.open) guide.close(); else guide?.removeAttribute("open"); }

    async function install() {
      try { closeDrawer(); } catch { /* ignore */ }
      if (deferredPrompt) {
        const p = deferredPrompt;
        deferredPrompt = null;
        try {
          await p.prompt();
          const choice = await p.userChoice;
          if (choice && choice.outcome === "accepted") showToast("🎉 Đang cài Dịch Phim lên máy của bạn…", null);
        } catch { openGuide(); }
        refreshButtons();
        return;
      }
      openGuide();
    }

    function showToast(msg, actionLabel) {
      if (!toast) return;
      if (toastText) toastText.textContent = msg;
      if (toastBtn) { toastBtn.hidden = !actionLabel; if (actionLabel) toastBtn.textContent = actionLabel; }
      toast.hidden = false;
      if (!actionLabel) setTimeout(() => { toast.hidden = true; }, 5000);
    }

    function trackWorker(worker) {
      if (!worker) return;
      const check = () => {
        if (worker.state === "installed" && navigator.serviceWorker.controller) {
          waitingWorker = worker;
          showToast("✨ Đã có phiên bản mới của Dịch Phim.", "Tải lại");
        }
      };
      check();
      worker.addEventListener("statechange", check);
    }

    function registerSW() {
      if (!("serviceWorker" in navigator) || !/^https?:$/.test(location.protocol)) return;
      navigator.serviceWorker.register("./sw.js", { scope: "./" }).then((reg) => {
        if (reg.waiting) trackWorker(reg.waiting);
        reg.addEventListener("updatefound", () => trackWorker(reg.installing));
        document.addEventListener("visibilitychange", () => { if (!document.hidden) reg.update().catch(() => {}); });
      }).catch(() => { /* trình duyệt chặn SW (chế độ riêng tư…) – web vẫn chạy bình thường */ });
      navigator.serviceWorker.addEventListener("controllerchange", () => {
        if (reloadRequested) location.reload();
      });
    }

    // Link được chia sẻ từ YouTube/TikTok/Facebook… hoặc Bookmarklet 1 chạm (?url=...&referer=...&scan=1)
    function takeSharedUrl() {
      let params;
      try { params = new URLSearchParams(location.search); } catch { return null; }
      const keys = ["share_url", "share_text", "share_title", "url", "text"];
      if (!keys.some((k) => params.has(k))) return null;
      let found = null;
      for (const k of keys) {
        const m = String(params.get(k) || "").match(/https?:\/\/[^\s<>"'】\]）)]+/i);
        if (m) { found = m[0].replace(/[.,;!?]+$/, ""); break; }
      }
      const rawRef = String(params.get("referer") || params.get("ref") || "").trim();
      const refM = rawRef.match(/https?:\/\/[^\s<>"'】\]）)]+/i);
      const referer = refM ? refM[0].replace(/[.,;!?]+$/, "") : "";
      const scan = ["1", "true", "yes"].includes(String(params.get("scan") || "").toLowerCase());
      [...keys, "referer", "ref", "scan"].forEach((k) => params.delete(k));
      const qs = params.toString();
      try { history.replaceState(null, "", location.pathname + (qs ? `?${qs}` : "") + location.hash); } catch { /* ignore */ }
      return found ? { url: found, referer, scan } : null;
    }
    function takeNewShortcut() {
      if (location.hash !== "#new") return false;
      try { history.replaceState(null, "", location.pathname + location.search); } catch { /* ignore */ }
      return true;
    }

    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      deferredPrompt = e;
      refreshButtons();
    });
    window.addEventListener("appinstalled", () => {
      deferredPrompt = null;
      refreshButtons();
      showToast("✅ Đã cài Dịch Phim! Mở từ biểu tượng trên màn hình chính.", null);
    });
    try { window.matchMedia("(display-mode: standalone)").addEventListener("change", refreshButtons); } catch { /* ignore */ }

    topBtn?.addEventListener("click", install);
    $("#install-guide-close")?.addEventListener("click", closeGuide);
    $("#install-guide-ok")?.addEventListener("click", closeGuide);
    guide?.addEventListener("click", (e) => { if (e.target === guide) closeGuide(); });
    toastBtn?.addEventListener("click", () => {
      if (waitingWorker) {
        reloadRequested = true;
        waitingWorker.postMessage({ type: "SKIP_WAITING" });
        setTimeout(() => location.reload(), 2500);
      }
      toast.hidden = true;
    });
    $("#pwa-update-dismiss")?.addEventListener("click", () => { toast.hidden = true; });

    refreshButtons();
    if (document.readyState === "complete") registerSW();
    else window.addEventListener("load", registerSW, { once: true });

    return { isStandalone, isIOS, isAndroid, openGuide, install, takeSharedUrl, takeNewShortcut };
  })();

  // ---------------- khởi động & tự khôi phục video đang dịch (không bị đẩy ra trang chủ / không dịch lại từ đầu khi chuyển app FB) ----------------
  let restoreInFlight = false;
  async function restoreSessionOnBoot(opts = {}) {
    if (restoreInFlight || createJobInFlight || uploadInFlight) return;
    const forceHashId = opts && opts.forceHashId ? String(opts.forceHashId) : "";
    if (job && (!forceHashId || job.id === forceHashId)) return;
    const hashMatch = location.hash.match(/job=([a-f0-9]{10})/);
    const saved = loadActiveJobSnapshot();
    const targetId = forceHashId || (hashMatch ? hashMatch[1] : (saved && saved.id ? saved.id : null));
    if (!targetId) return;

    restoreInFlight = true;
    try {
      const fallback = (saved && saved.id === targetId) ? saved : (saved || findHistoryEntry(targetId, null));
      const resumeTime = Math.max(
        0,
        (saved && saved.id === targetId) ? Number(saved.last_time || 0) : Number(fallback?.last_time || 0)
      );
      const wasPaused = Boolean(
        (saved && saved.id === targetId && typeof saved.was_paused === "boolean")
          ? saved.was_paused
          : (typeof fallback?.was_paused === "boolean" ? fallback.was_paused : resumeTime > 2)
      );
      const targetLang = (fallback && (fallback.target_lang || fallback.options?.target_lang)) || settings.target_lang || "vi";

      if (el.watch.hidden && fallback) {
        enterWatchPlaceholder(
          fallback,
          resumeTime > 2 ? `Đang mở lại đúng mốc ${fmt(resumeTime)}…` : "Đang kết nối lại phiên dịch video…",
          "Hệ thống giữ nguyên tiến độ dịch và dừng sẵn đúng đoạn bạn vừa xem."
        );
      }

      if (targetId !== "pending") {
        let saw404 = false;
        for (let attempt = 0; attempt < 6; attempt++) {
          if (job && (!forceHashId || job.id === forceHashId)) return;
          try {
            const ctrl = typeof AbortController === "function" ? new AbortController() : null;
            const t = ctrl ? setTimeout(() => { try { ctrl.abort(); } catch { /* ignore */ } }, 12000) : null;
            let r;
            try {
              r = await fetch(api(`/api/jobs/${targetId}`), {
                cache: "no-store",
                signal: ctrl ? ctrl.signal : undefined,
              });
            } finally {
              if (t) clearTimeout(t);
            }
            if (job && (!forceHashId || job.id === forceHashId)) return;
            if (r.ok) {
              let d = await r.json();
              // Nếu phiên vẫn còn các đoạn đã dịch trên máy chủ (status === "stopped" && published > 0)
              // → GIỮ NGUYÊN toàn bộ đoạn cũ, gọi /resume để dịch nối tiếp từ đoạn cuối và dừng đúng mốc đang xem!
              if (d.status === "stopped" && d.published > 0) {
                if (fallback?.want_translating !== false && fallback?.status !== "done" && !isUploadUrl(d.url || fallback?.url)) {
                  d = await tryContinueStoppedServerJob(d);
                }
                openJob(d, { resumeTime, startPaused: wasPaused });
                return;
              }
              if (
                d.status === "stopped"
                && d.published === 0
                && fallback
                && fallback.want_translating !== false
                && !isUploadUrl(d.url || fallback.url)
                && autoResumeAttempts < 2
              ) {
                autoResumeAttempts++;
                const startAt = computeSafeResumeStartAt(resumeTime);
                await createJob(d.url || fallback.url, {
                  resumeTime,
                  startAt,
                  startPaused: wasPaused,
                  savedOptions: d.options || fallback.options,
                  title: d.info?.title || fallback.title,
                  title_tr: d.info?.title_tr || fallback.title_tr,
                  thumbnail: d.info?.thumbnail || fallback.thumbnail,
                  extractor: d.info?.extractor || fallback.extractor,
                  silentResume: true,
                });
                return;
              }
              openJob(d, { resumeTime, startPaused: wasPaused });
              return;
            }
            if (r.status === 404) {
              if (isRealBackend404(r)) {
                saw404 = true;
                break;
              }
              // 404 tĩnh không phải JSON (HF Space / proxy): nạp lại apiBase rồi thử lại, KHÔNG kết luận mất phiên!
              if (isHfStaticHost()) await resolveApiBase(true);
            }
            // 502/503/504 khi Render đang thức dậy -> đợi rồi thử lại
          } catch {
            if (isHfStaticHost()) await resolveApiBase(true);
          }
          if (attempt < 5) {
            await new Promise((res) => setTimeout(res, Math.min(5000, 1500 + attempt * 1000)));
          }
        }

        if (job && (!forceHashId || job.id === forceHashId)) return;
        if (saw404 && fallback && fallback.url && !isUploadUrl(fallback.url)) {
          // Trước khi tạo mới: tìm xem máy chủ đã có sẵn phiên dịch cho đúng link này chưa
          const matched = await tryFindServerJobForUrl(fallback.url, targetLang, resumeTime);
          if (job && (!forceHashId || job.id === forceHashId)) return;
          if (matched) {
            const readyJob = (matched.status === "stopped" && matched.published > 0)
              ? await tryContinueStoppedServerJob(matched)
              : matched;
            openJob(readyJob, { resumeTime, startPaused: wasPaused });
            return;
          }
          if (autoResumeAttempts < 2) {
            autoResumeAttempts++;
            const startAt = computeSafeResumeStartAt(resumeTime);
            await createJob(fallback.url, {
              resumeTime,
              startAt,
              startPaused: wasPaused,
              savedOptions: fallback.options,
              title: fallback.title,
              title_tr: fallback.title_tr,
              thumbnail: fallback.thumbnail,
              extractor: fallback.extractor,
              silentResume: true,
            });
            return;
          }
        }
      } else if (fallback && fallback.url && !isUploadUrl(fallback.url)) {
        const matched = await tryFindServerJobForUrl(fallback.url, targetLang, resumeTime);
        if (job && (!forceHashId || job.id === forceHashId)) return;
        if (matched) {
          const readyJob = (matched.status === "stopped" && matched.published > 0)
            ? await tryContinueStoppedServerJob(matched)
            : matched;
          openJob(readyJob, { resumeTime, startPaused: wasPaused });
          return;
        }
        if (autoResumeAttempts < 2) {
          autoResumeAttempts++;
          const startAt = computeSafeResumeStartAt(resumeTime);
          await createJob(fallback.url, {
            resumeTime,
            startAt,
            startPaused: wasPaused,
            savedOptions: fallback.options,
            title: fallback.title,
            title_tr: fallback.title_tr,
            thumbnail: fallback.thumbnail,
            extractor: fallback.extractor,
            silentResume: true,
          });
          return;
        }
      }

      if (job && (!forceHashId || job.id === forceHashId)) return;
      if (fallback && fallback.url) {
        openRecoveryView(fallback);
      }
    } finally {
      restoreInFlight = false;
    }
  }

  applyTheme();
  renderAuthUi();
  setAuthMode("register");
  renderHistoryUi();
  renderSettings();
  const startFestiveCanvasDeferred = () => {
    if (fxBootReady) return;
    fxBootReady = true;
    resizeFestiveCanvas();
    resetFestiveParticles();
    bumpFxActivity();
  };
  const fxDelayMs = IS_MOBILE_DEVICE ? 1600 : 750;
  setTimeout(() => {
    if (typeof window.requestIdleCallback === "function") {
      window.requestIdleCallback(startFestiveCanvasDeferred, { timeout: 1200 });
    } else {
      requestAnimationFrame(startFestiveCanvasDeferred);
    }
  }, fxDelayMs);

  window.addEventListener("hashchange", () => {
    if (location.hash === "#login" || location.hash === "#admin") {
      handleOAuthReturn();
      return;
    }
    const m = location.hash.match(/job=([a-f0-9]{10})/);
    if (m && (!job || job.id !== m[1])) restoreSessionOnBoot({ forceHashId: m[1] });
  });

  let lastResumeCheckAt = 0;
  function refreshConnectionOnResume() {
    const now = Date.now();
    if (now - lastResumeCheckAt < 2500) return;
    lastResumeCheckAt = now;
    const awayMs = Math.max(lastAwayMs, hiddenSinceAt > 0 ? (now - hiddenSinceAt) : 0);
    lastAwayMs = 0;
    hiddenSinceAt = 0;

    // Khi quay lại từ app khác (FB/Zalo...) mà iOS vừa thu hồi bộ đệm <video> khiến vị trí tụt về 0: tự khôi phục đúng mốc (chống gọi load() 2 lần!)
    if (job && started && !isYtMode()) {
      if (recoverIosEvictedVideoIfNeeded()) return;
      if (pendingSeekTime > 0.8) {
        applyPendingSeekIfReady();
      }
    }

    if (job && started) {
      applyAudioGains(true);
      if (isPlayerPlaying()) {
        resumeAudioContext(false);
        prefetchAudioStems();
        syncDualAudio(true);
      }
    }

    resolveApiBase().then(async () => {
      loadHealth();
      if (createJobInFlight || uploadInFlight || restoreInFlight) return;
      if (job && !serverSessionLost && (["resolving", "processing", "paused"].includes(job.status) || job.redubbing)) {
        // Chỉ huỷ poll cũ nếu thực sự đã bị treo quá 4 giây ở nền; không cắt ngang poll mới khoẻ mạnh!
        const stalePoll = pollInFlight && pollStartedAt > 0 && (Date.now() - pollStartedAt) > 4000;
        if (stalePoll) {
          pollSeq++;
          if (pollAbort) { try { pollAbort.abort(); } catch { /* ignore */ } pollAbort = null; }
          pollInFlight = false;
        }
        if (!pollInFlight) {
          clearTimeout(pollTimer);
          poll();
        }
      } else if (job && started && hasLegacySilentTrack() && !serverSessionLost && ["done", "stopped"].includes(job.status) && awayMs > 20000) {
        // Khi kết nối phiên cũ silent_video_track đã dịch xong và rời trang lâu (>20s): kiểm tra file bg_*.mp3 còn sống trên server hay không
        const checkId = job.id;
        try {
          const r = await fetch(api(`/api/jobs/${checkId}?since=${cues.length}`), { cache: "no-store" });
          if (!job || job.id !== checkId) return;
          if (r.status === 404 && isRealBackend404(r)) {
            const bgAhead = getPlayableBgAhead();
            if (bgAhead > 2.5) {
              serverSessionLost = true;
              persistActiveJob(false);
            } else {
              await resumeLostServerSession(null, { force: false });
            }
          } else if (r.ok) {
            prefetchAudioStems();
          }
        } catch { /* bỏ qua lỗi mạng nhất thời */ }
      } else if (!job && !el.watch.hidden && recoveryItem) {
        restoreSessionOnBoot();
      } else if (!job && el.watch.hidden && /job=[a-f0-9]{10}/.test(location.hash || "")) {
        restoreSessionOnBoot();
      }
    });
  }
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshConnectionOnResume();
  });
  window.addEventListener("pageshow", (e) => {
    if (e.persisted || !el.watch.hidden) refreshConnectionOnResume();
  });
  window.addEventListener("online", refreshConnectionOnResume);

  const pwaSharedUrl = pwa.takeSharedUrl();
  const pwaNewShortcut = pwa.takeNewShortcut();

  // Khoá sẵn vào màn hình xem/dịch ngay lập tức trước khi gọi mạng nếu đang có phiên dịch chưa thoát -> không bao giờ bị đẩy ra trang chủ
  if (!pwaSharedUrl && !pwaNewShortcut) {
    const bootHash = location.hash.match(/job=([a-f0-9]{10})/);
    const bootSaved = loadActiveJobSnapshot();
    if (bootHash || (bootSaved && bootSaved.id && bootSaved.url)) {
      enterWatchPlaceholder(
        bootSaved || { id: bootHash[1], url: "", title: "Đang khôi phục phiên dịch…" },
        "Đang khôi phục phiên dịch video…",
        "Trạng thái dịch và xem tiếp của bạn được giữ nguyên khi tải lại hoặc chuyển sang ứng dụng khác."
      );
    }
  }

  syncBookmarkletLink();

  resolveApiBase().then(async () => {
    await handleOAuthReturn();
    loadHealth();
    if (pwaSharedUrl && pwaSharedUrl.url) {
      el.input.value = pwaSharedUrl.url;
      if (pwaSharedUrl.scan) {
        openWebGrabModal({
          url: pwaSharedUrl.url,
          referer: pwaSharedUrl.referer || "",
          autoScan: true,
          tab: "scan",
        });
      } else {
        createJob(pwaSharedUrl.url, { referer: pwaSharedUrl.referer || "" });
      }
      return;
    }
    if (pwaNewShortcut) {
      try { el.input.focus(); } catch { /* ignore */ }
      return;
    }
    await restoreSessionOnBoot();
  });
})();
