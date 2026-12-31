/* Auto-Claim 控制台前端
 *
 * 与 Python 后端通过 pywebview 的 JS bridge 通信：
 *   window.pywebview.api.<method>()  —— 调用
 *   window.__onBackend(kind, data)   —— 后端事件推送（app.py 里 _push 触发）
 */

'use strict';

// 调试模式下的错误留痕：后端探针会把它读走并落盘。
// 放在最前面，尽量保证后续任何一步出错都有地方可记。
window.__errs = window.__errs || [];

// 强调色需按比例调整亮度：完全依赖 CSS 的 filter 会在嵌套元素上出问题
const state = {
  theme: 'light',
  accent: [0, 120, 212],
  history: [],
  ready: false,
};

const $ = (id) => document.getElementById(id);

/* ---------- 工具 ---------- */

function cls(el, name, on) {
  if (el) el.classList.toggle(name, !!on);
}

function setBadge(text, kind) {
  const b = $('badge');
  b.textContent = text;
  b.className = 'badge' + (kind ? ' ' + kind : '');
}

function esc(s) {
  return String(s).replace(/[&<>"]/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

/* ---------- 侧边栏页面切换 ---------- */

const PAGE_KEY = 'wbPage';
// 页面数据保质期：启动时后台预取、切回页面时若超过这个时间就静默重拉，
// 避免预取过的页面一直停在旧数据上，又不会每次点侧边栏都联网。
const PAGE_DATA_TTL = 60 * 1000;
let CURRENT_PAGE = 'workbuddy';
let QODER_LOADED = false;
let QODER_LOADING = false;
let QODER_AT = 0;
let TRAE_LOADED = false;
let TRAE_LOADING = false;
let TRAE_AT = 0;
let WBAI_LOADED = false;
let WBAI_LOADING = false;
let WBAI_AT = 0;
let MINIMAX_LOADED = false;
let MINIMAX_LOADING = false;
let MINIMAX_AT = 0;
let DOUBAO_LOADED = false;
let DOUBAO_LOADING = false;
let DOUBAO_AT = 0;
let PAGE_PREFETCH_STARTED = false;
let WB_STATUS = null;
let WB_DOCTOR = null;
let WB_ACCOUNT_PENDING = null;
let WB_LAST_EVENT = null;

/* 本机桌面端安装 / 运行状态，由后端 bootstrap / monitor 一起下发。
 * 形状：{installed: true|false|null, running: true|false|null, path, source}。
 * null 表示探测不可用（非 Windows 或探测异常），此时只看登录态，
 * 不把「未知」当成「未安装」。 */
const DESKTOP = {
  workbuddy: null, 'workbuddy-ai': null, qoder: null, trae: null,
  minimax: null, doubao: null,
};

/* 侧边栏导航顺序、平台图标与最小化状态。
 * 图标由后端 bootstrap 的 desktop_icons 下发（PNG data URL），
 * 未安装或提取失败时为 null，继续显示字母徽章。 */
const PAGE_ORDER = ['workbuddy', 'workbuddy-ai', 'qoder', 'trae', 'minimax', 'doubao'];
const PAGE_META = {
  workbuddy: { pageId: 'page-workbuddy', label: 'WorkBuddy', badge: 'W' },
  'workbuddy-ai': { pageId: 'page-workbuddy-ai', label: 'WorkBuddy AI（国际）', badge: 'AI' },
  qoder: { pageId: 'page-qoder', label: 'Qoder CN', badge: 'Q' },
  trae: { pageId: 'page-trae', label: 'Trae', badge: 'T' },
  minimax: { pageId: 'page-minimax', label: 'MiniMax Code', badge: 'M' },
  doubao: { pageId: 'page-doubao', label: '豆包', badge: 'D' },
};
const DESKTOP_ICONS = {
  workbuddy: null, 'workbuddy-ai': null, qoder: null, trae: null,
  minimax: null, doubao: null,
};
const MIN_PAGES = {};
const MIN_KEY = 'wbMinPages';
let MIN_PAGES_LOADED = false;
// 右键导航卡片后进入待确认状态：只有点击卡片上的【确认】才真正最小化。
let PENDING_MIN_PAGE = null;
// 点击底部最小化图标后进入待确认状态：只有点击气泡里的【确认】才恢复模块。
let PENDING_RESTORE_PAGE = null;
const PAGE_SNAPSHOTS = {};
const PAGE_BUILT = {};
const PAGE_EPOCH = {
  workbuddy: 0, 'workbuddy-ai': 0, qoder: 0, trae: 0, minimax: 0, doubao: 0,
};
let BOOT_INFO = null;

function applyDesktopInfo(map) {
  if (!map || typeof map !== 'object') return;
  ['workbuddy', 'workbuddy-ai', 'qoder', 'trae', 'minimax', 'doubao'].forEach((kind) => {
    const item = map[kind];
    if (item && typeof item === 'object') DESKTOP[kind] = item;
  });
  paintDesktopAbsent();
}

function applyDesktopIcons(map) {
  if (map && typeof map === 'object') {
    PAGE_ORDER.forEach((kind) => {
      const value = map[kind];
      DESKTOP_ICONS[kind] = (typeof value === 'string' && value) ? value : null;
    });
  }
  paintSideBadges();
  renderSideDock();
}

function sideTabs() {
  if (typeof document.querySelectorAll !== 'function') return [];
  const list = document.querySelectorAll('.side-tab');
  return list ? Array.prototype.slice.call(list) : [];
}

function findSideTab(page) {
  const tabs = sideTabs();
  for (let i = 0; i < tabs.length; i++) {
    const tab = tabs[i];
    if (tab && tab.dataset && tab.dataset.page === page) return tab;
  }
  return null;
}

/** 同一元素同一事件只绑定一次；根页面重建后的新元素会重新绑定。 */
function bindOnce(el, type, fn) {
  if (!el || typeof el.addEventListener !== 'function') return false;
  const marks = el.__acBound || (el.__acBound = {});
  if (marks[type]) return false;
  marks[type] = true;
  el.addEventListener(type, fn);
  return true;
}

function paintSideBadges() {
  PAGE_ORDER.forEach((page) => {
    const tab = findSideTab(page);
    if (!tab || typeof tab.querySelector !== 'function') return;
    const badge = tab.querySelector('.side-badge');
    if (!badge) return;
    const icon = DESKTOP_ICONS[page];
    if (icon) {
      if (badge.classList) badge.classList.add('has-icon');
      badge.innerHTML = '';
      const img = document.createElement('img');
      img.alt = '';
      img.src = icon;
      img.draggable = false;
      if (typeof img.setAttribute === 'function') {
        img.setAttribute('aria-hidden', 'true');
      }
      badge.appendChild(img);
    } else {
      if (badge.classList) badge.classList.remove('has-icon');
      badge.textContent = (PAGE_META[page] && PAGE_META[page].badge) || '';
    }
  });
}

function renderSideDock() {
  const dock = $('sideDock');
  if (!dock) return;
  dock.innerHTML = '';
  PAGE_ORDER.forEach((page) => {
    if (!MIN_PAGES[page]) return;
    const meta = PAGE_META[page] || { label: page, badge: '' };
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'side-mini';
    if (btn.dataset) btn.dataset.page = page;
    btn.title = meta.label + ' · 已最小化，点击恢复';
    if (typeof btn.setAttribute === 'function') {
      btn.setAttribute('aria-label', meta.label + '（已最小化，点击恢复）');
    }
    const icon = DESKTOP_ICONS[page];
    if (icon) {
      if (btn.classList) btn.classList.add('has-icon');
      const img = document.createElement('img');
      img.alt = '';
      img.src = icon;
      img.draggable = false;
      if (typeof img.setAttribute === 'function') {
        img.setAttribute('aria-hidden', 'true');
      }
      btn.appendChild(img);
    } else {
      btn.textContent = meta.badge || '';
    }
    if (typeof btn.addEventListener === 'function') {
      btn.addEventListener('click', (event) => {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
        openRestoreConfirm(page);
      });
      btn.addEventListener('contextmenu', (event) => {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
        openRestoreConfirm(page);
      });
    }
    dock.appendChild(btn);
  });
}

/* ---------- 侧边栏最小化 / 根页面清理与恢复 ---------- */

function pageMinimized(page) {
  return !!MIN_PAGES[page];
}

/** 读取上次退出时保存的最小化模块列表；损坏数据一律忽略。 */
function savedMinPageIds() {
  try {
    const raw = localStorage.getItem(MIN_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return PAGE_ORDER.filter((page) => parsed.indexOf(page) >= 0);
  } catch (e) {
    return [];
  }
}

function saveMinPages() {
  const list = PAGE_ORDER.filter((page) => !!MIN_PAGES[page]);
  try {
    if (!list.length) localStorage.removeItem(MIN_KEY);
    else localStorage.setItem(MIN_KEY, JSON.stringify(list));
  } catch (e) { /* localStorage 不可用时忽略 */ }
}

function loadMinPages() {
  if (MIN_PAGES_LOADED) return;
  MIN_PAGES_LOADED = true;
  savedMinPageIds().forEach((page) => { MIN_PAGES[page] = true; });
}

/** 启动时把已持久化的最小化状态落到 DOM：隐藏标签、清理页面与定时器、重建底部图标。 */
function applySavedMinPages() {
  PAGE_ORDER.forEach((page) => {
    if (!MIN_PAGES[page]) return;
    setTabHidden(page, true);
    cleanupPage(page);
    clearPageDom(page);
    const main = pageMain(page);
    if (main) main.hidden = true;
  });
  renderSideDock();
}

function pageMain(page) {
  const meta = PAGE_META[page];
  return meta ? $(meta.pageId) : null;
}

/** DOMContentLoaded 时（boot 修改页面前）给四个根页面拍静态快照。 */
function snapshotPages() {
  PAGE_ORDER.forEach((page) => {
    const main = pageMain(page);
    if (!main) return;
    if (typeof PAGE_SNAPSHOTS[page] !== 'string') {
      PAGE_SNAPSHOTS[page] = main.innerHTML;
    }
    PAGE_BUILT[page] = true;
  });
}

function setTabHidden(page, hidden) {
  const tab = findSideTab(page);
  if (!tab) return;
  const item = sideItemFor(page);
  if (item) item.hidden = !!hidden;
  tab.hidden = !!hidden;
  if (hidden && tab.classList) tab.classList.remove('active');
  if (typeof tab.setAttribute === 'function') {
    tab.setAttribute('aria-current', hidden ? 'false' : (CURRENT_PAGE === page ? 'page' : 'false'));
  }
}

/* 导航卡片外层（包含 tab 与其上的二次确认条）。 */
function sideItemFor(page) {
  const tab = findSideTab(page);
  if (!tab) return null;
  if (typeof tab.closest === 'function') {
    const item = tab.closest('.side-item');
    if (item) return item;
  }
  const parent = tab.parentNode;
  if (parent && parent.classList && parent.classList.contains('side-item')) {
    return parent;
  }
  return null;
}

function sideConfirmFor(page) {
  const item = sideItemFor(page);
  if (!item || typeof item.querySelector !== 'function') return null;
  const panel = item.querySelector('.side-confirm');
  if (!panel) return null;
  return {
    item,
    panel,
    yes: typeof panel.querySelector === 'function'
      ? panel.querySelector('.side-confirm-yes') : null,
    no: typeof panel.querySelector === 'function'
      ? panel.querySelector('.side-confirm-no') : null,
  };
}

/* 右键导航：只在当前导航卡片上展开【是否最小化？】【确认】【取消】。 */
function openMinimizeConfirm(page) {
  if (!PAGE_META[page] || pageMinimized(page)) return false;
  if (PENDING_MIN_PAGE && PENDING_MIN_PAGE !== page) closeMinimizeConfirm();
  if (PENDING_RESTORE_PAGE) closeRestoreConfirm();
  const refs = sideConfirmFor(page);
  if (!refs) return false;
  PENDING_MIN_PAGE = page;
  if (refs.item.classList) refs.item.classList.add('confirming');
  refs.panel.hidden = false;
  // 默认聚焦【取消】，避免一路回车误触确认。
  if (refs.no && typeof refs.no.focus === 'function') refs.no.focus();
  return true;
}

function closeMinimizeConfirm(page) {
  const target = page || PENDING_MIN_PAGE;
  if (!target) return false;
  if (page && PENDING_MIN_PAGE && PENDING_MIN_PAGE !== page) return false;
  const refs = sideConfirmFor(target);
  if (refs) {
    if (refs.item.classList) refs.item.classList.remove('confirming');
    refs.panel.hidden = true;
  }
  if (PENDING_MIN_PAGE === target) PENDING_MIN_PAGE = null;
  return true;
}

function confirmMinimizePage(page) {
  if (PENDING_MIN_PAGE !== page) return false;
  closeMinimizeConfirm(page);
  return minimizePage(page);
}

/* 底部最小化模块入口的气泡二次确认。 */
function findSideMini(page) {
  const dock = $('sideDock');
  if (!dock) return null;
  let list = null;
  if (typeof dock.querySelectorAll === 'function') {
    const found = dock.querySelectorAll('.side-mini');
    if (found) list = Array.prototype.slice.call(found);
  }
  if (!list) list = Array.prototype.slice.call(dock.children || []);
  for (let i = 0; i < list.length; i++) {
    const btn = list[i];
    if (btn && btn.dataset && btn.dataset.page === page) return btn;
  }
  return null;
}

function restoreTipRefs() {
  const tip = $('sideRestoreTip');
  if (!tip) return null;
  const pick = (selector) => (typeof tip.querySelector === 'function'
    ? tip.querySelector(selector) : null);
  return {
    tip,
    title: pick('.side-restore-title'),
    yes: pick('.side-restore-yes'),
    no: pick('.side-restore-no'),
  };
}

function openRestoreConfirm(page) {
  if (!PAGE_META[page] || !pageMinimized(page)) return false;
  if (PENDING_MIN_PAGE) closeMinimizeConfirm();
  const refs = restoreTipRefs();
  if (!refs) return false;
  PENDING_RESTORE_PAGE = page;
  refs.tip.hidden = false;
  // 默认聚焦【取消】，避免一路回车误触恢复。
  if (refs.no && typeof refs.no.focus === 'function') refs.no.focus();
  return true;
}

function closeRestoreConfirm(page) {
  const target = page || PENDING_RESTORE_PAGE;
  if (!target) return false;
  if (page && PENDING_RESTORE_PAGE && PENDING_RESTORE_PAGE !== page) return false;
  const refs = restoreTipRefs();
  if (refs) refs.tip.hidden = true;
  if (PENDING_RESTORE_PAGE === target) PENDING_RESTORE_PAGE = null;
  return true;
}

function confirmRestorePage(page) {
  if (PENDING_RESTORE_PAGE !== page) return false;
  closeRestoreConfirm(page);
  const restored = restorePage(page);
  if (restored) {
    const tab = findSideTab(page);
    if (tab && typeof tab.focus === 'function') tab.focus();
  }
  return restored;
}

function bindPageFor(page) {
  if (page === 'workbuddy') bindWorkbuddyPage();
  else if (page === 'workbuddy-ai') bindWbaiPage();
  else if (page === 'qoder') bindQoderPage();
  else if (page === 'trae') bindTraePage();
  else if (page === 'minimax') bindMinimaxPage();
  else if (page === 'doubao') bindDoubaoPage();
}

function nextVisiblePage(from) {
  const start = PAGE_ORDER.indexOf(from);
  if (start < 0) return PAGE_ORDER.find((p) => !pageMinimized(p)) || null;
  for (let step = 1; step <= PAGE_ORDER.length; step++) {
    const candidate = PAGE_ORDER[(start + step) % PAGE_ORDER.length];
    if (!pageMinimized(candidate)) return candidate;
  }
  return null;
}

function clearPageDom(page) {
  const main = pageMain(page);
  if (main) main.innerHTML = '';
  PAGE_BUILT[page] = false;
}

function restorePageDom(page) {
  const main = pageMain(page);
  if (!main) return;
  const snapshot = PAGE_SNAPSHOTS[page];
  if (typeof snapshot === 'string') main.innerHTML = snapshot;
  PAGE_BUILT[page] = true;
  bindPageFor(page);
}

function clearPageTimer(id) {
  if (id != null && typeof clearTimeout === 'function') clearTimeout(id);
}

function hideAllPageMains() {
  PAGE_ORDER.forEach((page) => {
    const main = pageMain(page);
    if (main) main.hidden = true;
  });
  const tabs = sideTabs();
  tabs.forEach((tab) => {
    if (tab.className !== undefined) tab.className = String(tab.className)
      .split(/\s+/).filter((name) => name && name !== 'active').join(' ');
    if (typeof tab.setAttribute === 'function') tab.setAttribute('aria-current', 'false');
  });
}

function deleteSideAlert(elId) {
  if (elId && Object.prototype.hasOwnProperty.call(SVC_ALERTS, elId)) {
    delete SVC_ALERTS[elId];
  }
}

function cleanupWorkbuddyPage() {
  PAGE_EPOCH.workbuddy += 1;
  clearPageTimer(SVC_TIMER);
  SVC_TIMER = null;
  stopWbRecheckWatch();
  resetWorkbuddyLazy();
  deleteSideAlert('svcAlert');
  SERVICE = null;
  SVC_BUSY = false;
  SVC_PENDING = null;
  SVC_REFRESHING = false;
  SVC_REFRESH_SEQ += 1;
  BUSY = false;
  PENDING = null;
  WB_STATUS = null;
  WB_DOCTOR = null;
  WB_ACCOUNT_PENDING = null;
  WB_LAST_EVENT = null;
  WB_RECHECK_AT = 0;
  WB_RECHECK_FAILS = 0;
  TASKS = [];
  TASK_TAB = 'todo';
  GROWTH = null;
  GROWTH_LOADING = false;
  GROWTH_WANTED = false;
  CHECKIN_STARTED = false;
  CHECKIN_DONE = false;
}

function cleanupQoderPage() {
  PAGE_EPOCH.qoder += 1;
  clearPageTimer(QODER_SVC_TIMER);
  QODER_SVC_TIMER = null;
  QODER_SVC_SEQ += 1;
  deleteSideAlert('qsvcAlert');
  QODER_DATA = null;
  QODER_SERVICE = null;
  QODER_BUSY = false;
  QODER_PENDING = null;
  QODER_LAST_EVENT = null;
  QODER_SVC_BUSY = false;
  QODER_SVC_PENDING = null;
  QODER_SVC_REFRESHING = false;
  QODER_LOADED = false;
  QODER_LOADING = false;
  QODER_AT = 0;
}

function cleanupTraePage() {
  PAGE_EPOCH.trae += 1;
  clearPageTimer(TRAE_SVC_TIMER);
  TRAE_SVC_TIMER = null;
  deleteSideAlert('tsvcAlert');
  TRAE_SVC_SEQ += 1;
  TRAE_DATA = null;
  TRAE_SERVICE = null;
  TRAE_BUSY = false;
  TRAE_BUSY_LABEL = '';
  TRAE_PENDING = false;
  TRAE_LAST_EVENT = null;
  TRAE_EDIT_ID = null;
  TRAE_ACCOUNT_PENDING = null;
  TRAE_SVC_BUSY = false;
  TRAE_SVC_PENDING = null;
  TRAE_SVC_REFRESHING = false;
  TRAE_USAGE_DAYS_SET = false;
  TRAE_EXPIRING = [];
  TRAE_EXPIRING_ACCOUNT = null;
  TRAE_LOADED = false;
  TRAE_LOADING = false;
  TRAE_AT = 0;
  try {
    closeTraeAccountDialog();
    closeTraeSettings();
  } catch (e) { /* 对话框可能已被用户关闭 */ }
}

function cleanupWbaiPage() {
  PAGE_EPOCH['workbuddy-ai'] += 1;
  clearPageTimer(WBAI_SVC_TIMER);
  WBAI_SVC_TIMER = null;
  deleteSideAlert('wbaiSvcAlert');
  WBAI_SVC_SEQ += 1;
  WBAI_DATA = null;
  WBAI_SERVICE = null;
  WBAI_BUSY = false;
  WBAI_BUSY_LABEL = '';
  WBAI_PENDING = null;
  WBAI_LAST_EVENT = null;
  WBAI_ACCOUNT_PENDING = null;
  WBAI_SVC_BUSY = false;
  WBAI_SVC_PENDING = null;
  WBAI_SVC_REFRESHING = false;
  WBAI_FILTER = '__all__';
  WBAI_LOADED = false;
  WBAI_LOADING = false;
  WBAI_AT = 0;
}

function cleanupMinimaxPage() {
  PAGE_EPOCH.minimax += 1;
  clearPageTimer(MINIMAX_SVC_TIMER);
  MINIMAX_SVC_TIMER = null;
  MINIMAX_SVC_SEQ += 1;
  deleteSideAlert('msvcAlert');
  MINIMAX_DATA = null;
  MINIMAX_SERVICE = null;
  MINIMAX_BUSY = false;
  MINIMAX_PENDING = null;
  MINIMAX_LAST_EVENT = null;
  MINIMAX_SVC_BUSY = false;
  MINIMAX_SVC_PENDING = null;
  MINIMAX_SVC_REFRESHING = false;
  MINIMAX_LOADED = false;
  MINIMAX_LOADING = false;
  MINIMAX_AT = 0;
}

function cleanupDoubaoPage() {
  PAGE_EPOCH.doubao += 1;
  clearPageTimer(DOUBAO_SVC_TIMER);
  DOUBAO_SVC_TIMER = null;
  DOUBAO_SVC_SEQ += 1;
  deleteSideAlert('dsvcAlert');
  DOUBAO_DATA = null;
  DOUBAO_SERVICE = null;
  DOUBAO_BUSY = false;
  DOUBAO_PENDING = false;
  DOUBAO_LAST_EVENT = null;
  DOUBAO_EDIT_ID = null;
  DOUBAO_ACCOUNT_PENDING = null;
  DOUBAO_SVC_BUSY = false;
  DOUBAO_SVC_PENDING = null;
  DOUBAO_SVC_REFRESHING = false;
  DOUBAO_LOADED = false;
  DOUBAO_LOADING = false;
  DOUBAO_AT = 0;
  try {
    closeDoubaoAccountDialog();
  } catch (e) { /* 对话框可能已被用户关闭 */ }
}

function cleanupPage(page) {
  if (page === 'workbuddy') cleanupWorkbuddyPage();
  else if (page === 'workbuddy-ai') cleanupWbaiPage();
  else if (page === 'qoder') cleanupQoderPage();
  else if (page === 'trae') cleanupTraePage();
  else if (page === 'minimax') cleanupMinimaxPage();
  else if (page === 'doubao') cleanupDoubaoPage();
}

/** 右键侧边栏导航项：隐藏该页并释放页面 DOM / 定时器 / 页面状态。 */
function minimizePage(page) {
  if (!PAGE_META[page] || pageMinimized(page)) return false;
  closeMinimizeConfirm(page);
  closeRestoreConfirm();
  MIN_PAGES[page] = true;
  saveMinPages();
  setTabHidden(page, true);
  cleanupPage(page);
  clearPageDom(page);
  renderSideDock();
  if (CURRENT_PAGE === page) {
    const next = nextVisiblePage(page);
    if (next) {
      setPage(next);
    } else {
      CURRENT_PAGE = '';
      hideAllPageMains();
    }
  }
  return true;
}

/** 点击/右键底部单个图标：重建根页面、重新绑定事件并刷新数据。 */
function restorePage(page) {
  if (!PAGE_META[page]) return false;
  closeRestoreConfirm();
  if (!pageMinimized(page)) {
    if (CURRENT_PAGE !== page) setPage(page);
    return false;
  }
  delete MIN_PAGES[page];
  saveMinPages();
  setTabHidden(page, false);
  restorePageDom(page);
  // 页面 DOM 重建后，把全局保留的计划任务失败提示重新画回对应卡片。
  Object.keys(ALERT_EL_KIND).forEach((elId) => paintServiceAlert(elId));
  if (page === 'workbuddy' && state.actions && state.actions.length) {
    buildActions(state.actions);
  }
  renderSideDock();
  setPage(page);
  if (page === 'workbuddy') {
    startWbRecheckWatch();
    setupWorkbuddyLazy(BOOT_INFO);
  }
  return true;
}

/* 还没拿到登录态数据时，先把「本机没装」直接画出来：
 * 否则启动后一两秒里三个点都是灰的，用户会误以为「连接中」，
 * 而对压根没装的模块来说，这一两秒的等待毫无意义。 */
function paintDesktopAbsent() {
  if (!pageMinimized('workbuddy') && desktopMissing('workbuddy')
      && !WB_DOCTOR && !WB_STATUS) {
    wbSetDot('off', '本机未检测到 WorkBuddy 桌面端', '未安装');
  }
  if (!pageMinimized('qoder') && desktopMissing('qoder') && !QODER_DATA) {
    qoderSetDot('off', '本机未检测到 Qoder CN 桌面端（安装并登录后才会连接）', '未安装');
  }
  if (!pageMinimized('trae') && desktopMissing('trae') && !TRAE_DATA) {
    traeSetDot('off', '本机未检测到 Trae 桌面端', '未安装');
  }
  if (!pageMinimized('workbuddy-ai') && desktopMissing('workbuddy-ai') && !WBAI_DATA) {
    wbaiSetDot('off', '本机未检测到 WorkBuddy AI 版桌面端', '未安装');
  }
  if (!pageMinimized('minimax') && !MINIMAX_LOADING
      && desktopMissing('minimax') && !MINIMAX_DATA) {
    minimaxSetDot('off', '本机未检测到 MiniMax Code 桌面端', '未安装');
  }
  if (!pageMinimized('doubao') && !DOUBAO_LOADING
      && desktopMissing('doubao') && !DOUBAO_DATA) {
    doubaoSetDot('off', '本机未检测到豆包桌面端', '未安装');
  }
}

function desktopInfo(kind) {
  const item = DESKTOP[kind];
  return item && typeof item === 'object' ? item : null;
}

/** 桌面端探测明确判定「没安装」且当前也没在运行时才算缺失；
 *  探测不可用（installed:null）或进程正在运行都不能当成未安装。 */
function desktopMissing(kind) {
  const item = desktopInfo(kind);
  if (!item || item.installed !== false) return false;
  return item.running !== true;
}

/* 安装目录（去掉 exe 文件名），用于 tooltip 里说明「为什么算已安装」。 */
function desktopPath(kind) {
  const item = desktopInfo(kind);
  const raw = item && item.path ? String(item.path) : '';
  return raw.replace(/[\\/][^\\/]+$/, '');
}

/* 侧边栏状态图形统一语义（名称下方展示同一状态的最新事件）：
 *   ok        绿圈 + 对勾    签到成功
 *   warn      灰圈 + 横线    未登录 / 尚未签到
 *   err       红圈 + 叉号    签到失败
 *   off       灰空圈         未安装
 *   exception 蓝圈 + 感叹号  异常；未知状态或图文不一致时强制回退到这里
 *   busy      灰圈闪动       正在检测 / 正在领取
 * 五种正式状态共用 16px 圆圈，内部符号同色，避免只靠颜色区分。 */
const STATUS_DEFAULT_TEXT = {
  ok: '今天已签到，成功领取积分！',
  warn: '未登录',
  err: '签到失败，查看日志原因。',
  off: '未安装',
  exception: '异常！请查看日志！',
  busy: '正在检测…',
};

const STATUS_ALIAS = {
  success: 'ok', ok: 'ok',
  login: 'warn', warn: 'warn',
  fail: 'err', error: 'err', err: 'err',
  absent: 'off', missing: 'off', off: 'off',
  abnormal: 'exception', unknown: 'exception', exception: 'exception',
  busy: 'busy', '': 'busy',
};

/* 这些文案与图形是一一绑定的。若调用方把「未安装」配成绿圈，或把
 * 「今天已签到」配成红叉，说明状态已经自相矛盾，按需求统一回退成
 * 蓝色异常 +「异常！请查看日志！」。 */
const STATUS_TEXT_OWNER = {
  '未登录': 'warn',
  '未安装': 'off',
  '签到失败，查看日志原因。': 'err',
  '异常！请查看日志！': 'exception',
  '正在检测…': 'busy',
};

const STATUS_SVG = {
  ok: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.25"/><path d="M4.8 8.2l2.1 2.1 4.3-4.4"/></svg>',
  warn: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.25"/><path d="M4.8 8h6.4"/></svg>',
  err: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.25"/><path d="M5.5 5.5l5 5M10.5 5.5l-5 5"/></svg>',
  exception: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.25"/><path d="M8 4.4v4.3"/><circle cx="8" cy="11.15" r=".85" fill="currentColor" stroke="none"/></svg>',
  off: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.25"/></svg>',
  busy: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.25" stroke-dasharray="2.4 2.2"/></svg>',
};

function normalizedStatusKind(kind) {
  const key = String(kind == null ? '' : kind).toLowerCase();
  return STATUS_ALIAS[key] || 'exception';
}

function renderStatusGlyph(dot, kind) {
  if (!dot) return;
  const safeKind = normalizedStatusKind(kind);
  dot.innerHTML = STATUS_SVG[safeKind] || STATUS_SVG.exception;
}

function statusFallback(title) {
  return {
    kind: 'exception',
    text: STATUS_DEFAULT_TEXT.exception,
    title: title || STATUS_DEFAULT_TEXT.exception,
  };
}

/** 校验图形与文案是否属于同一状态；不一致时统一回退到蓝色异常。 */
function normalizeSideEvent(event) {
  const raw = event || {};
  const kind = normalizedStatusKind(raw.kind);
  let text = String(raw.text == null ? '' : raw.text).trim();
  if (kind === 'exception') {
    return statusFallback(raw.title || text || STATUS_DEFAULT_TEXT.exception);
  }
  const owner = STATUS_TEXT_OWNER[text];
  const successMismatch = /^今天已签到/.test(text) && kind !== 'ok';
  if ((owner && owner !== kind) || successMismatch) {
    return statusFallback(raw.title || ('状态不一致：' + (text || kind)));
  }
  if (!text) text = STATUS_DEFAULT_TEXT[kind] || STATUS_DEFAULT_TEXT.exception;
  return { kind, text, title: raw.title || text };
}

const SIDE_EVENT_FADE_MS = 160;

function sideEventMotionReduced() {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function sideEventTextKind(hint) {
  if (!hint) return '';
  if (typeof hint.getAttribute === 'function') {
    const state = hint.getAttribute('data-state');
    if (state) return state;
  }
  const m = /\b(ok|warn|err|off|exception|busy)\b/.exec(String(hint.className || ''));
  return m ? m[1] : '';
}

function removeSideEventGhost(ghost) {
  if (!ghost) return;
  if (ghost.parentNode && typeof ghost.parentNode.removeChild === 'function') {
    ghost.parentNode.removeChild(ghost);
  } else if (typeof ghost.remove === 'function') {
    ghost.remove();
  }
}

/** 在旧文案位置叠一层副本，主文案同步换成新内容后再做先渐隐、后渐显。 */
function createSideEventGhost(hint, text, kind) {
  if (sideEventMotionReduced()) return null;
  if (typeof document === 'undefined' || !document.body
      || typeof document.body.appendChild !== 'function'
      || typeof hint.cloneNode !== 'function'
      || typeof hint.getBoundingClientRect !== 'function') return null;
  let rect = null;
  try { rect = hint.getBoundingClientRect(); } catch (_) { return null; }
  if (!rect || !rect.width) return null;
  if (hint.__sideEventGhost) {
    removeSideEventGhost(hint.__sideEventGhost);
    hint.__sideEventGhost = null;
  }
  const ghost = hint.cloneNode(true);
  if (typeof ghost.removeAttribute === 'function') ghost.removeAttribute('id');
  ghost.className = 'side-event-text side-event-ghost ' + kind;
  ghost.textContent = text;
  if (typeof ghost.setAttribute === 'function') {
    ghost.setAttribute('aria-hidden', 'true');
  }
  if (ghost.style) {
    ghost.style.position = 'fixed';
    ghost.style.left = rect.left + 'px';
    ghost.style.top = rect.top + 'px';
    ghost.style.width = rect.width + 'px';
    ghost.style.margin = '0';
    ghost.style.pointerEvents = 'none';
    ghost.style.zIndex = '20';
    ghost.style.opacity = '1';
  }
  document.body.appendChild(ghost);
  hint.__sideEventGhost = ghost;
  return ghost;
}

function animateSideHintSwap(hint, ghost) {
  const dropGhost = () => {
    removeSideEventGhost(ghost);
    if (hint.__sideEventGhost === ghost) hint.__sideEventGhost = null;
  };
  if (sideEventMotionReduced() || typeof hint.animate !== 'function') {
    dropGhost();
    return;
  }
  if (typeof hint.getAnimations === 'function') {
    try {
      hint.getAnimations().forEach((anim) => anim.cancel());
    } catch (_) {}
  }
  let ghostVisible = false;
  if (ghost && typeof ghost.animate === 'function') {
    ghostVisible = true;
    let anim = null;
    try {
      anim = ghost.animate(
        [{ opacity: 1 }, { opacity: 0 }],
        { duration: SIDE_EVENT_FADE_MS, easing: 'ease', fill: 'forwards' });
    } catch (_) { ghostVisible = false; }
    if (anim && anim.finished && typeof anim.finished.then === 'function') {
      anim.finished.then(dropGhost).catch(dropGhost);
    } else if (ghostVisible && typeof setTimeout === 'function') {
      setTimeout(dropGhost, SIDE_EVENT_FADE_MS + 40);
    } else {
      dropGhost();
      ghostVisible = false;
    }
  } else {
    dropGhost();
  }
  try {
    hint.animate(
      [{ opacity: 0 }, { opacity: 1 }],
      {
        duration: SIDE_EVENT_FADE_MS,
        delay: ghostVisible ? SIDE_EVENT_FADE_MS : 0,
        easing: 'ease',
        fill: 'backwards',
      });
  } catch (_) {}
}

/** 状态文案切换：DOM 同步更新；可见过渡是旧文案渐隐、新文案渐显。 */
function paintSideHint(hint, safe) {
  const previousText = String(hint.textContent == null ? '' : hint.textContent);
  const previousKind = sideEventTextKind(hint);
  if (previousKind === safe.kind && previousText === safe.text) {
    hint.title = safe.title;
    if (typeof hint.setAttribute === 'function') {
      hint.setAttribute('data-state', safe.kind);
    }
    return;
  }
  const ghost = createSideEventGhost(hint, previousText, previousKind);
  hint.textContent = safe.text;
  hint.title = safe.title;
  hint.className = 'side-event-text ' + safe.kind;
  if (typeof hint.setAttribute === 'function') {
    hint.setAttribute('data-state', safe.kind);
  }
  animateSideHintSwap(hint, ghost);
}

/** 同时落图形、颜色、事件文案，避免任何一处单独更新后与其它位置不一致。 */
function paintSideEvent(dotId, hintId, event) {
  const safe = normalizeSideEvent(event);
  const dot = $(dotId);
  if (dot) {
    dot.className = 'side-dot ' + safe.kind;
    renderStatusGlyph(dot, safe.kind);
    dot.title = safe.title;
    if (typeof dot.setAttribute === 'function') {
      dot.setAttribute('aria-label', safe.text + ' · ' + safe.title);
      dot.setAttribute('data-state', safe.kind);
    }
  }
  const hint = $(hintId);
  if (hint) paintSideHint(hint, safe);
  return safe;
}

/* 首屏占位圆点不经过 paintSideEvent，启动时补一次内部 SVG。 */
function paintStaticDots() {
  document.querySelectorAll('.side-dot[data-state]').forEach((dot) => {
    const kind = normalizedStatusKind(
      (dot.dataset && dot.dataset.state) || 'off');
    dot.className = 'side-dot ' + kind;
    renderStatusGlyph(dot, kind);
  });
}

function isToday(timestamp) {
  if (!timestamp) return false;
  const then = new Date(timestamp);
  const now = new Date();
  return then.getFullYear() === now.getFullYear()
    && then.getMonth() === now.getMonth()
    && then.getDate() === now.getDate();
}

/** 采集日期键（本地时区），用于判断一份状态数据属于哪一天。
 *
 * 只认 `today_checked_in` 是不够的：控制台进程可以连开几天，机器休眠唤醒后
 * 窗口还在，昨天查到的 true 会一直挂在界面上，显示成「今天已签到」。
 * 字符串按 YYYY-MM-DD 前缀解析，避免依赖各运行时对 "YYYY-MM-DD HH:MM:SS"
 * 这种非 ISO 写法的宽松解析。 */
function dayKey(value) {
  if (value === null || value === undefined || value === '') return null;
  if (typeof value === 'string') {
    const m = /^(\d{4})-(\d{1,2})-(\d{1,2})/.exec(value.trim());
    if (m) return m[1] + '-' + Number(m[2]) + '-' + Number(m[3]);
  }
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  return d.getFullYear() + '-' + (d.getMonth() + 1) + '-' + d.getDate();
}

function todayKey() {
  return dayKey(new Date());
}

function statusSuccessText(credit) {
  const amount = firstNum(credit);
  return amount != null && amount > 0
    ? '今天已签到，成功领取' + amount + '积分！'
    : STATUS_DEFAULT_TEXT.ok;
}

function savedPage() {
  try {
    const saved = localStorage.getItem(PAGE_KEY);
    if (saved === 'workbuddy-ai' || saved === 'qoder' || saved === 'trae'
        || saved === 'minimax' || saved === 'doubao') return saved;
  } catch (e) { /* 忽略 */ }
  return 'workbuddy';
}

function setPage(page) {
  let target = (page === 'workbuddy-ai' || page === 'qoder' || page === 'trae'
      || page === 'minimax' || page === 'doubao')
    ? page : 'workbuddy';
  if (pageMinimized(target)) {
    const next = nextVisiblePage(target);
    if (!next) {
      CURRENT_PAGE = '';
      hideAllPageMains();
      return;
    }
    target = next;
  }
  CURRENT_PAGE = target;
  sideTabs().forEach((tab) => {
    const active = !!(tab && tab.dataset && tab.dataset.page === CURRENT_PAGE);
    if (tab && tab.classList) tab.classList.toggle('active', active);
    if (tab && typeof tab.setAttribute === 'function') {
      tab.setAttribute('aria-current', active ? 'page' : 'false');
    }
  });
  const wb = $('page-workbuddy');
  const wbai = $('page-workbuddy-ai');
  const qoder = $('page-qoder');
  const trae = $('page-trae');
  const minimax = $('page-minimax');
  const doubao = $('page-doubao');
  if (wb) wb.hidden = CURRENT_PAGE !== 'workbuddy';
  if (wbai) wbai.hidden = CURRENT_PAGE !== 'workbuddy-ai';
  if (qoder) qoder.hidden = CURRENT_PAGE !== 'qoder';
  if (trae) trae.hidden = CURRENT_PAGE !== 'trae';
  if (minimax) minimax.hidden = CURRENT_PAGE !== 'minimax';
  if (doubao) doubao.hidden = CURRENT_PAGE !== 'doubao';
  try { localStorage.setItem(PAGE_KEY, CURRENT_PAGE); } catch (e) { /* 忽略 */ }
  if (CURRENT_PAGE === 'workbuddy-ai') ensureWbai();
  else if (CURRENT_PAGE === 'qoder') ensureQoder();
  else if (CURRENT_PAGE === 'trae') ensureTrae();
  else if (CURRENT_PAGE === 'minimax') ensureMinimax();
  else if (CURRENT_PAGE === 'doubao') ensureDoubao();
  else lazyKick();   // 切回监控页时，未加载区块按新的可见性重新判定
}

function pageDataStale(at) {
  return !at || (Date.now() - at) > PAGE_DATA_TTL;
}

/** 确保 Qoder 数据已加载；已加载但过期时静默补拉，不阻塞切页。 */
function ensureQoder() {
  if (pageMinimized('qoder')) return Promise.resolve();
  if (QODER_LOADING) return Promise.resolve();
  if (QODER_LOADED && !pageDataStale(QODER_AT)) return Promise.resolve();
  const job = refreshQoder(QODER_LOADED);   // 已加载过就不要再刷一条“正在读取”
  refreshQoderService(true);
  scheduleQoderServicePoll();
  return job;
}

/** 确保 Trae 数据已加载；已加载但过期时静默补拉，不阻塞切页。 */
function ensureTrae() {
  if (pageMinimized('trae')) return Promise.resolve();
  if (TRAE_LOADING) return Promise.resolve();
  if (TRAE_LOADED && !pageDataStale(TRAE_AT)) return Promise.resolve();
  const job = refreshTrae(TRAE_LOADED);
  refreshTraeService(true);
  scheduleTraeServicePoll();
  return job;
}

/** 确保 WorkBuddy AI 版数据已加载；已加载但过期时静默补拉，不阻塞切页。 */
function ensureWbai() {
  if (pageMinimized('workbuddy-ai')) return Promise.resolve();
  if (WBAI_LOADING) return Promise.resolve();
  if (WBAI_LOADED && !pageDataStale(WBAI_AT)) return Promise.resolve();
  const job = refreshWbai(WBAI_LOADED);
  refreshWbaiService(true);
  scheduleWbaiServicePoll();
  return job;
}

/** 确保 MiniMax 数据已加载；已加载但过期时静默补拉，不阻塞切页。 */
function ensureMinimax() {
  if (pageMinimized('minimax')) return Promise.resolve();
  if (MINIMAX_LOADING) return Promise.resolve();
  if (MINIMAX_LOADED && !pageDataStale(MINIMAX_AT)) return Promise.resolve();
  const job = refreshMinimax(MINIMAX_LOADED);
  refreshMinimaxService(true);
  scheduleMinimaxServicePoll();
  return job;
}

/** 确保豆包数据已加载；已加载但过期时静默补拉，不阻塞切页。 */
function ensureDoubao() {
  if (pageMinimized('doubao')) return Promise.resolve();
  if (DOUBAO_LOADING) return Promise.resolve();
  if (DOUBAO_LOADED && !pageDataStale(DOUBAO_AT)) return Promise.resolve();
  const job = refreshDoubao(DOUBAO_LOADED);
  refreshDoubaoService(true);
  scheduleDoubaoServicePoll();
  return job;
}

/* ---------- 主题 ---------- */

// 首屏配色已由 index.html 里的内联脚本在样式表之前完成，这里只负责
// 运行期切换。本地记住的是「模式」而不是最终亮暗：system / light / dark。
const THEME_KEY = 'wbTheme';
const THEME_LABEL = { system: '跟随系统', light: '浅色', dark: '深色' };
const THEME_GLYPH = { system: '◐', light: '☀', dark: '☾' };

function systemPrefersDark() {
  try {
    return window.matchMedia('(prefers-color-scheme: dark)').matches;
  } catch (e) {
    return false;
  }
}

function savedThemeMode() {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === 'light' || saved === 'dark' || saved === 'system') return saved;
  } catch (e) { /* 忽略 */ }
  return 'system';               // 没有本地选择时默认跟随系统
}

function applyTheme(mode) {
  state.theme = mode;
  const root = document.documentElement;
  root.dataset.theme = mode;
  root.style.colorScheme = mode;
}

function syncThemeMenu() {
  const menu = $('themeMenu');
  if (!menu) return;
  menu.querySelectorAll('[data-theme-mode]').forEach((item) => {
    const active = item.dataset.themeMode === state.themeMode;
    item.classList.toggle('active', active);
    item.setAttribute('aria-checked', active ? 'true' : 'false');
  });
  const note = $('themeSystemState');
  if (note) note.textContent = state.systemDark ? '当前深色' : '当前浅色';
}

function updateThemeButton() {
  const btn = $('themeToggle');
  if (!btn) return;
  const mode = state.themeMode;
  btn.textContent = THEME_GLYPH[mode] || THEME_GLYPH.system;
  const text = mode === 'system'
    ? '主题：跟随系统（当前' + THEME_LABEL[state.theme] + '）'
    : '主题：' + THEME_LABEL[mode];
  btn.title = text + '，点击选择';
  btn.setAttribute('aria-label', btn.title);
}

/** 切换主题模式；system 模式使用最近一次读到的系统亮暗。 */
function applyThemeMode(mode, options) {
  options = options || {};
  if (mode !== 'light' && mode !== 'dark') mode = 'system';
  if (typeof options.systemDark === 'boolean') state.systemDark = options.systemDark;
  state.themeMode = mode;
  applyTheme(mode === 'system'
    ? (state.systemDark ? 'dark' : 'light')
    : mode);
  document.documentElement.dataset.themeMode = mode;
  if (options.persist) {
    try { localStorage.setItem(THEME_KEY, mode); } catch (e) { /* 忽略 */ }
  }
  updateThemeButton();
  syncThemeMenu();
}

/** 系统主题变化：只有「跟随系统」模式才改页面，手动选择保持不动。 */
function updateSystemTheme(dark) {
  state.systemDark = !!dark;
  if (state.themeMode === 'system') {
    applyThemeMode('system', { systemDark: state.systemDark });
  } else {
    syncThemeMenu();
  }
}

function setThemeMenu(open) {
  const menu = $('themeMenu');
  const btn = $('themeToggle');
  if (!menu || !btn) return;
  menu.hidden = !open;
  btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}

function chooseThemeMode(mode) {
  applyThemeMode(mode, { persist: true });
  setThemeMenu(false);
  const btn = $('themeToggle');
  if (btn) btn.focus();
}

function toggleThemeMenu() {
  const menu = $('themeMenu');
  if (menu) setThemeMenu(menu.hidden);
}

state.themeMode = savedThemeMode();
state.systemDark = systemPrefersDark();

// 浏览器媒体查询是系统主题最及时的信号；win_icon 的原生推送作为补充。
const systemThemeMedia = window.matchMedia
  ? window.matchMedia('(prefers-color-scheme: dark)')
  : null;
if (systemThemeMedia) {
  const onSystemThemeChange = (event) => updateSystemTheme(event.matches);
  if (systemThemeMedia.addEventListener) {
    systemThemeMedia.addEventListener('change', onSystemThemeChange);
  } else if (systemThemeMedia.addListener) {
    systemThemeMedia.addListener(onSystemThemeChange);   // 旧版 WebView2
  }
}

function applyAccent(rgb) {
  state.accent = rgb;
  const root = document.documentElement;
  const hex = '#' + rgb.map((v) => v.toString(16).padStart(2, '0')).join('');
  root.style.setProperty('--accent', hex);

  // 依据亮度决定强调色上的前景色，保证按钮文字可读
  const lum = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255;
  root.style.setProperty('--accent-fg', lum > 0.62 ? '#1c1c1c' : '#ffffff');
}

/* ---------- 日志 ---------- */

// 每种日志类型配一个图标 + 中文语义
const LOG_KINDS = {
  cmd:   { ico: '▸', name: '命令' },
  ok:    { ico: '✔', name: '成功' },
  warn:  { ico: '▲', name: '警告' },
  err:   { ico: '✖', name: '错误' },
  meta:  { ico: '·', name: '信息' },
  info:  { ico: 'ℹ', name: '提示' },
  field: { ico: ' ', name: '字段' },
};

function classify(text) {
  if (/^\[.*\]\s*\$/.test(text)) return 'cmd';
  if (/\[stderr\]|Traceback|^\s*File "|Error|Exception/i.test(text)) return 'err';
  if (/exit=0|成功|已就绪|就绪/.test(text)) return 'ok';
  if (/exit=[1-9]|-1|-2|失败|未找到|拒绝|警告/.test(text)) return 'warn';
  if (/^\[/.test(text)) return 'meta';
  if (/^\s{2,}\S+\s{2,}/.test(text)) return 'field';   // 摘要里的字段行
  return 'info';
}

function appendLog(text, kind) {
  if (pageMinimized('workbuddy')) return;
  const box = $('log');
  if (!box) return;
  kind = kind || classify(text);
  const spec = LOG_KINDS[kind] || LOG_KINDS.info;

  const row = document.createElement('div');
  row.className = 'line t-' + kind;

  const ico = document.createElement('span');
  ico.className = 'ico';
  ico.textContent = spec.ico;

  const txt = document.createElement('span');
  txt.className = 'txt';

  // 字段行渲染成 "key  value"，值按类型着色
  const m = text.match(/^(\s*)([A-Za-z_]+)(\s{2,})(.*)$/);
  if (kind === 'field' && m) {
    const k = document.createElement('span');
    k.className = 'k';
    k.textContent = m[2];
    const v = document.createElement('span');
    v.className = 'v';
    const val = m[4];
    if (/^-?\d[\d,]*(\.\d+)?$/.test(val)) v.classList.add('num');
    else if (val === '是') v.classList.add('bool-yes');
    else if (val === '否') v.classList.add('bool-no');
    v.textContent = val;
    txt.append(k, '  ', v);
  } else {
    txt.textContent = text;
  }

  row.append(ico, txt);
  box.appendChild(row);

  while (box.childElementCount > 800) box.removeChild(box.firstChild);
  const autoScroll = $('autoScroll');
  if (autoScroll && autoScroll.checked) box.scrollTop = box.scrollHeight;
}

function logText() {
  const box = $('log');
  if (!box) return '';
  return Array.from(box.children)
    .map((row) => {
      const ico = row.querySelector('.ico').textContent;
      const txt = row.querySelector('.txt').textContent;
      return ico === ' ' ? txt : ico + ' ' + txt;
    })
    .join('\n');
}

function copyLog() {
  const btn = $('btnCopy');
  if (!btn) return;
  const text = logText();
  const done = () => {
    btn.textContent = '已复制';
    btn.classList.add('done');
    setTimeout(() => { btn.textContent = '复制'; btn.classList.remove('done'); }, 1600);
  };
  const fail = (e) => appendLog('复制失败：' + e, 'err');

  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(() => fallback(text, done, fail));
  } else {
    fallback(text, done, fail);
  }
}

// WebView2 里 clipboard API 在非安全上下文可能被拒，退回 execCommand
function fallback(text, done, fail) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand('copy') ? done() : fail('execCommand 返回 false');
  } catch (e) {
    fail(e);
  } finally {
    document.body.removeChild(ta);
  }
}

/* ---------- 指标卡 ---------- */

function setCard(valueId, hintId, value, hint, title) {
  const valueEl = $(valueId);
  if (valueEl) {
    valueEl.textContent = value == null || value === '' ? '—' : String(value);
    valueEl.title = title || '';
  }
  const hintEl = $(hintId);
  if (hintEl) hintEl.textContent = hint || '';
}

/**
 * signin.py 的响应是套娃的，而且不止一层：
 *   status  -> {step, http, body:{code,msg,requestId, data:{...}}}
 *   doctor  -> {result, credential_format, runtime, ...}   ← 顶层就是平的
 *   auto    -> {result, credit, streak_days, ...}          ← 也是平的
 * 所以按「谁先命中谁」逐层下钻，而不是假定某个固定层级。
 */
function unwrap(payload) {
  if (!payload || typeof payload !== 'object') return null;
  let cur = payload;
  // 最多下钻 4 层，每层都在 body / data / result 里找更像业务负载的那个
  for (let i = 0; i < 4; i++) {
    const hasDirect = 'today_credit' in cur || 'streak_days' in cur
                   || 'credential_format' in cur || 'credit' in cur;
    if (hasDirect) return cur;

    let next = null;
    for (const key of ['data', 'body', 'result']) {
      const v = cur[key];
      if (v && typeof v === 'object' && !Array.isArray(v)) {
        // data 里带业务字段时优先，否则记下 body 兜底
        const score = ('today_credit' in v) + ('streak_days' in v)
                    + ('credential_format' in v) + ('total_credits' in v);
        if (!next || score > 0) next = v;
        if (score > 0) break;
      }
    }
    if (!next) return cur;
    cur = next;
  }
  return cur;
}

function firstNum(...vals) {
  for (const v of vals) {
    if (v !== null && v !== undefined && v !== '' && !Number.isNaN(Number(v))) {
      return Number(v);
    }
  }
  return null;
}

/** 渲染签到状态。at 缺省表示「刚查到」，缓存回填时必须传入当时的采集时间。 */
function renderFromStatus(raw, at) {
  if (pageMinimized('workbuddy')) return;
  const d = unwrap(raw);
  if (!d) return;

  // 失败/异常结果通常只有 result/report，没有签到字段。此时保留上一次
  // 渲染的数据，不要把指标卡和签到详情清成「—」。streak_days 不算：
  // 成长中心汇报里也有这个字段，正是它让 growth 结果被误当成签到状态。
  const hasStatus = ['today_checked_in', 'today_credit', 'daily_credit',
                     'credit', 'total_credits', 'checkin_dates',
                     'week_progress'].some((k) => k in d);
  if (!hasStatus) return;

  // 这份数据是什么时候采集的：实时查询就是现在，缓存回填由调用方传入 at。
  // 「已签到」只有在采集于今天时才算数，否则只把数字当历史值展示、结论改成待查询。
  const when = at || new Date();
  try { d._at = when; } catch (e) { /* 只读对象不致命，退化成按实时处理 */ }
  const fresh = dayKey(when) === todayKey();

  const checked = fresh && (d.today_checked_in === true || d.result === 'ALREADY'
                 || d.result === 'CLAIMED');
  const credit = firstNum(d.credit, d.today_credit, d.daily_credit);
  const streak = firstNum(d.streak_days);
  const total = firstNum(d.total_credits);

  setCard('vCredit', 'hCredit', credit,
    credit != null
      ? (checked ? '今日已签到' : (fresh ? '今日未领取' : '今日尚未查询'))
      : '未取到数据');
  setCard('vStreak', 'hStreak', streak, streak != null ? '连续签到' : '');
  setCard('vTotal', 'hTotal', total, total != null ? '历史累计' : '');

  const week = firstNum(d.week_checkin_days);
  const rows = [
    ['今日已签', checked ? '是' : (fresh ? '否' : '待查询')],
    ['连签天数', streak],
    ['累计积分', total],
    ['连签奖励日', d.is_streak_day === true ? '是' : '否'],
    ['本周签到', week != null ? week + ' / 7 天' : null],
    ['活动', d.activity_name || d.theme_name],
  ];
  const kv = $('kv');
  const dds = kv && typeof kv.querySelectorAll === 'function'
    ? kv.querySelectorAll('dd') : [];
  rows.forEach((r, i) => {
    if (dds[i]) dds[i].textContent = r[1] == null || r[1] === '' ? '—' : String(r[1]);
  });

  // 缓存渲染不写趋势图，否则每次启动都会多出一根重复柱子
  renderCalendar(d);
  WB_STATUS = d;
  renderWorkbuddyAccount();
  wbSideState();
}

function renderFromDoctor(raw) {
  if (pageMinimized('workbuddy')) return;
  const d = unwrap(raw);
  if (!d) return;
  WB_DOCTOR = d;
  const fmt = d.credential_format;
  setCard('vCred', 'hCred',
    fmt === 'plaintext' ? '明文' : fmt === 'sym-v1' ? 'sym-v1 加密' : (fmt || '—'),
    d.electron_version ? 'Electron ' + d.electron_version
      : (d.runtime ? '运行时已就绪' : (d.report || '')));
  renderWorkbuddyAccount();
  wbSideState();
}

function wbCredentialLabel(fmt) {
  return fmt === 'plaintext' ? '明文' : fmt === 'sym-v1' ? 'sym-v1 加密'
    : (fmt || '—');
}

function wbSetDot(kind, detail, text) {
  return paintSideEvent('wbDot', 'wbSideHint',
    { kind, title: detail, text });
}

/** 侧边栏 WorkBuddy 登录态点：保留给状态点回归测试与其它模块判断。 */
function wbDotState(doctor, status, desktop) {
  if (desktop && desktop.installed === false && desktop.running !== true) {
    return { kind: 'off', title: '本机未检测到 WorkBuddy 桌面端' };
  }
  if (doctor) {
    if (doctor.result === 'AUTH_READY') {
      return { kind: 'ok', title: 'WorkBuddy 登录态已就绪' };
    }
    if (doctor.result === 'NO_AUTH') {
      return { kind: 'warn', title: '未找到 WorkBuddy 登录态' };
    }
    if (doctor.result === 'AUTH_REJECTED') {
      return { kind: 'err', title: 'WorkBuddy 登录态已失效，请重新登录' };
    }
    return { kind: 'err',
             title: doctor.report || doctor.result || 'WorkBuddy 登录态异常' };
  }
  if (status) {
    if (status.result === 'AUTH_REJECTED') {
      return { kind: 'err', title: 'WorkBuddy 登录态已失效，请重新登录' };
    }
    if (status.result === 'NO_AUTH') {
      return { kind: 'warn', title: '未找到 WorkBuddy 登录态' };
    }
    return { kind: 'ok', title: status.report || '签到状态已更新' };
  }
  return { kind: '', title: '尚未检测 WorkBuddy 登录态' };
}

/** 状态数据是否采集于今天。没有采集时间的（进程内刚拿到的实时结果）按今天算。 */
function wbStatusFresh(status) {
  const at = status && status._at;
  if (!at) return true;
  return dayKey(at) === todayKey();
}

/** 采集时刻的可读文案（统一 YYYY-MM-DD HH:MM:SS），用于「上次检测：…」这类提示。
 *
 * 不用 toLocaleString：同样的数据在不同机器上会变成「2026/11/9」或
 * 「2026-11-09 22:48」，提示文案和日志里的时间对不上就没法对照排查。 */
function wbStatusAtText(status) {
  const at = status && status._at;
  if (!at) return '未知时间';
  const pad = (n) => String(n).padStart(2, '0');
  if (typeof at === 'string') {
    const m = /^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?/.exec(at.trim());
    if (!m) return at;
    let out = m[1] + '-' + pad(m[2]) + '-' + pad(m[3]);
    if (m[4] !== undefined) {
      out += ' ' + pad(m[4]) + ':' + m[5] + (m[6] ? ':' + m[6] : '');
    }
    return out;
  }
  const d = at instanceof Date ? at : new Date(at);
  if (Number.isNaN(d.getTime())) return String(at);
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate())
    + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
}

/** 是否「今日已签到」。跨日的旧数据一律不算：缓存回填的昨天状态不能顶着今天的界面。 */
function wbStatusChecked(status, at) {
  if (!status) return false;
  const when = at || status._at;
  if (when && dayKey(when) !== todayKey()) return false;
  return status.today_checked_in === true
    || status.result === 'ALREADY' || status.result === 'CLAIMED';
}

/** 账号卡片用：当天成功领取过就保持「已签到」，不依赖后续 status 是否回显。 */
function wbClaimedToday() {
  return wbStatusChecked(WB_STATUS)
    || !!(WB_LAST_EVENT && WB_LAST_EVENT.kind === 'ok'
          && isToday(WB_LAST_EVENT.at));
}

const WB_FAIL_RESULTS = ['AUTH_REJECTED', 'NO_SESSION', 'FORBIDDEN',
  'ERROR', 'NETWORK', 'TIMEOUT', 'UNKNOWN', 'AUTH_ERROR'];

/** 侧边栏 WorkBuddy 最新事件：同一份数据同时决定图形和文字。 */
function wbSideEvent() {
  const doctor = WB_DOCTOR;
  const status = WB_STATUS;

  if (desktopMissing('workbuddy')) {
    return { kind: 'off', text: '未安装',
             title: '本机未检测到 WorkBuddy 桌面端' };
  }

  const result = String((status && status.result) || '').toUpperCase();
  if (wbStatusChecked(status)) {
    return {
      kind: 'ok',
      text: statusSuccessText(status && firstNum(
        status.credit, status.today_credit, status.daily_credit)),
      title: (status && status.report) || 'WorkBuddy 今日已签到',
    };
  }
  if (result === 'NO_AUTH') {
    return { kind: 'warn', text: '未登录',
             title: (status && status.report) || '未找到 WorkBuddy 登录态' };
  }
  if (WB_FAIL_RESULTS.indexOf(result) >= 0) {
    return { kind: 'err', text: '签到失败，查看日志原因。',
             title: (status && status.report) || result };
  }

  // 查询成功只代表「现在还没签」，不能覆盖今天刚发生的领取结论。
  if (WB_LAST_EVENT && isToday(WB_LAST_EVENT.at)) {
    if (WB_LAST_EVENT.kind === 'err' || WB_LAST_EVENT.kind === 'exception'
        || WB_LAST_EVENT.kind === 'ok') {
      return WB_LAST_EVENT;
    }
  }

  // 采集时间不是今天（跨零点、或机器休眠唤醒后窗口一直没关）：昨天的结论既不能
  // 说「已签到」，也不能凭它说「尚未签到」。先明确降级成待检测，
  // 真正的结论由 wbMaybeRecheck() 补查后刷新。
  if (status && !wbStatusFresh(status)) {
    return {
      kind: 'warn',
      text: '今日尚未检测',
      title: '上次检测：' + wbStatusAtText(status) + '，已跨日失效；等待重新检测今日签到状态',
    };
  }

  if (status) {
    if (result === 'INACTIVE') {
      return { kind: 'warn', text: '签到活动未开启。',
               title: status.report || result };
    }
    if (!result || result === 'OK' || result === 'ALREADY'
        || result === 'CLAIMED') {
      return { kind: 'warn', text: '尚未签到，点击签到领取积分。',
               title: status.report || '今日尚未签到' };
    }
    return { kind: 'exception',
             title: status.report || ('未识别的签到状态：' + result) };
  }

  if (doctor) {
    const dr = String(doctor.result || '').toUpperCase();
    if (dr === 'NO_AUTH') {
      return { kind: 'warn', text: '未登录',
               title: doctor.report || '未找到 WorkBuddy 登录态' };
    }
    if (dr === 'AUTH_REJECTED') {
      return { kind: 'err', text: '签到失败，查看日志原因。',
               title: doctor.report || 'WorkBuddy 登录态已失效' };
    }
    if (dr === 'AUTH_READY') {
      return { kind: 'warn', text: '尚未签到，点击签到领取积分。',
               title: doctor.report || 'WorkBuddy 登录态已就绪' };
    }
    if (dr === 'AUTH_ERROR' || dr === 'ERROR') {
      return { kind: 'exception', title: doctor.report || dr };
    }
    return { kind: 'exception',
             title: doctor.report || ('未识别的登录状态：' + dr) };
  }

  return { kind: 'busy', text: '正在检测…',
           title: '尚未检测 WorkBuddy 登录态' };
}

/** 侧边栏 WorkBuddy 最新事件：图形、颜色、文案一起刷新。 */
function wbSideState() {
  if (pageMinimized('workbuddy')) return;
  const event = wbSideEvent();
  wbSetDot(event.kind, event.title, event.text);
}

/* ---------- 跨日 / 休眠唤醒后的补查 ----------
 *
 * 首屏只在区块第一次可见时查一次 status，之后不再有周期性检测。控制台进程可以
 * 连开几天，机器休眠一两天再唤醒时，界面上还挂着上次（可能是前天）查到的绿色
 * 「已签到」。这里在三个便宜时机做一次「今天查过没有」的判断：
 *   · 窗口重新可见（visibilitychange，含最小化还原）
 *   · 窗口重新获得焦点（点击/切回）
 *   · 每 5 分钟一次的定时器（休眠期间不推进，唤醒后立即补一次）
 * 只有发现数据不是今天采集的才真发一次查询，绝不无谓地反复起子进程；
 * 查询失败时按 1→2→4…→30 分钟退避，避免登录失效后每 5 分钟打一次网络。
 */
const WB_RECHECK_INTERVAL = 5 * 60 * 1000;
const WB_RECHECK_MAX_DELAY = 30 * 60 * 1000;
let WB_RECHECK_AT = 0;      // 上次补查尝试（ms）
let WB_RECHECK_FAILS = 0;   // 连续失败次数，用于退避
let WB_RECHECK_BOUND = false;
let WB_RECHECK_TIMER = null;

function wbNeedsRecheck() {
  if (pageMinimized('workbuddy')) return false;
  if (BUSY) return false;
  if (!CHECKIN_DONE) return false;      // 首屏那次查询还没结束，别和它抢同一个子进程
  if (!WB_STATUS) return false;         // 没有历史状态，谈不上过期
  return !wbStatusFresh(WB_STATUS);
}

function wbRecheckDelay() {
  if (!WB_RECHECK_FAILS) return 60 * 1000;
  return Math.min(WB_RECHECK_MAX_DELAY,
    60 * 1000 * Math.pow(2, WB_RECHECK_FAILS - 1));
}

function wbMaybeRecheck() {
  if (pageMinimized('workbuddy')) return false;
  if (!wbNeedsRecheck()) {
    WB_RECHECK_FAILS = 0;
    return false;
  }
  const now = Date.now();
  if (WB_RECHECK_AT && now - WB_RECHECK_AT < wbRecheckDelay()) return false;
  WB_RECHECK_AT = now;

  appendLog('界面上的签到状态停留在 ' + wbStatusAtText(WB_STATUS)
    + '，跨日失效，重新查询今日状态…', 'meta');
  // 先把「已签到」降级掉，再等查询结果，避免这几秒里继续显示过期结论
  wbSideState();
  renderWorkbuddyAccount();

  runSeries(['status', 'doctor'], () => {
    if (wbStatusFresh(WB_STATUS)) {
      WB_RECHECK_FAILS = 0;
    } else {
      WB_RECHECK_FAILS += 1;
      appendLog('今日签到状态暂未取到，' + Math.round(wbRecheckDelay() / 60000)
        + ' 分钟后重试', 'warn');
    }
  });
  return true;
}

function stopWbRecheckWatch() {
  if (WB_RECHECK_TIMER != null && typeof clearInterval === 'function') {
    clearInterval(WB_RECHECK_TIMER);
  }
  WB_RECHECK_TIMER = null;
}

function wbRecheckKick() {
  if (pageMinimized('workbuddy')) return;
  try {
    wbMaybeRecheck();
  } catch (e) {
    // 补查只是兜底，出错不能影响主流程
  }
}

function startWbRecheckWatch() {
  if (!WB_RECHECK_BOUND) {
    WB_RECHECK_BOUND = true;
    const kick = () => wbRecheckKick();
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) kick();
    });
    window.addEventListener('focus', kick);
  }
  if (pageMinimized('workbuddy') || WB_RECHECK_TIMER != null) return;
  WB_RECHECK_TIMER = setInterval(() => {
    if (!document.hidden) wbRecheckKick();
  }, WB_RECHECK_INTERVAL);
}

/** 记录 WorkBuddy 本轮领取结果；当天有效，跨天自动失效。 */
function recordWbOutcome(payload, exit) {
  const p = payload && typeof payload === 'object' ? payload : {};
  const result = String(p.result || '').toUpperCase();
  const report = p.report || p.error || result;
  const at = Date.now();

  if (result === 'NO_AUTH') {
    WB_LAST_EVENT = { kind: 'warn', text: '未登录', title: report, at };
  } else if (result === 'INACTIVE') {
    WB_LAST_EVENT = { kind: 'warn', text: '签到活动未开启。', title: report, at };
  } else if (result === 'CLAIMED' || result === 'ALREADY'
             || wbStatusChecked(p)) {
    WB_LAST_EVENT = {
      kind: 'ok',
      text: statusSuccessText(firstNum(
        p.credit, p.today_credit, p.daily_credit)),
      title: report,
      at,
    };
  } else if (WB_FAIL_RESULTS.indexOf(result) >= 0 || exit !== 0) {
    WB_LAST_EVENT = {
      kind: 'err', text: '签到失败，查看日志原因。', title: report, at,
    };
  } else if (result) {
    WB_LAST_EVENT = { kind: 'exception', title: report || result, at };
  } else {
    WB_LAST_EVENT = null;
  }
}

function renderWorkbuddyAccount() {
  if (pageMinimized('workbuddy')) return;
  const box = $('wbAccounts');
  if (!box) return;
  const doctor = WB_DOCTOR;
  const status = WB_STATUS;
  box.innerHTML = '';

  if (!doctor && !status) {
    traeEmpty(box, '正在读取 WorkBuddy 本机登录态…');
    const at = $('wbAccountAt');
    if (at) at.textContent = '尚未刷新';
    return;
  }

  const account = (doctor && doctor.account) || {};
  const fmt = (doctor && doctor.credential_format) || account.credential_format || '';
  const subParts = [];
  if (account.uin_masked) subParts.push('UIN ' + account.uin_masked);
  if (account.uid_masked) subParts.push('UID ' + account.uid_masked);
  if (account.domain) subParts.push(account.domain);

  let stateText = '待检测';
  let stateKind = 'warn';
  if (doctor) {
    if (doctor.result === 'AUTH_READY') {
      stateText = '已登录';
      stateKind = 'ok';
    } else if (doctor.result === 'NO_AUTH') {
      stateText = '未登录';
    } else if (doctor.result === 'AUTH_REJECTED') {
      stateText = '需重新登录';
      stateKind = 'err';
    } else {
      stateText = doctor.result || '登录态异常';
      stateKind = 'err';
    }
  } else if (status && status.result) {
    stateText = status.result === 'OK' || status.result === 'ALREADY'
      || status.result === 'CLAIMED' ? '已登录' : status.result;
    stateKind = stateText === '已登录' ? 'ok' : 'warn';
  }
  if (status && status.result === 'AUTH_REJECTED') {
    stateText = '需重新登录';
    stateKind = 'err';
  }

  const card = document.createElement('article');
  card.className = 'account-card' + (stateKind === 'ok' ? ' active' : '');

  const head = document.createElement('div');
  head.className = 'ta-head';
  const identity = document.createElement('div');
  identity.className = 'ta-identity';
  const name = document.createElement('div');
  name.className = 'ta-name';
  name.textContent = 'WorkBuddy 本机账号';
  name.title = name.textContent;
  const sub = document.createElement('div');
  sub.className = 'ta-sub';
  sub.textContent = subParts.join(' · ') || '等待读取账号摘要';
  sub.title = sub.textContent;
  identity.append(name, sub);
  head.append(accountAvatarElement('', 'WorkBuddy'), identity,
    accountStateElement(stateText, stateKind, doctor && doctor.report));
  card.appendChild(head);

  const credit = status ? firstNum(status.credit, status.today_credit,
    status.daily_credit) : null;
  const streak = status ? firstNum(status.streak_days) : null;
  const checked = wbClaimedToday();
  // 数据不是今天查的：数字当历史值展示，结论一律标成「待查询」，
  // 否则跨日之后卡片会顶着昨天的「已签到」不放。
  const fresh = status ? wbStatusFresh(status) : true;

  const badges = document.createElement('div');
  badges.className = 'ta-badges';
  badges.appendChild(accountRegionBadge(Object.assign({ region: 'CN' }, account)));
  badges.appendChild(traeBadge('WorkBuddy', 'member'));
  if (fmt) badges.appendChild(traeBadge(wbCredentialLabel(fmt), ''));
  card.appendChild(badges);

  const metrics = document.createElement('div');
  metrics.className = 'ta-metrics';
  metrics.appendChild(accountMetricElement('今日积分', credit,
    credit == null ? '尚未查询签到状态'
      : (!fresh ? '上次查询结果（今日未更新）'
        : (checked ? '今日已签到' : '今日未领取'))));
  metrics.appendChild(accountMetricElement('连签天数', streak,
    streak == null ? '尚未查询签到状态' : '连续签到'));
  metrics.appendChild(accountMetricElement('凭据', wbCredentialLabel(fmt),
    doctor && doctor.report ? doctor.report : '本地凭据格式', 'narrow'));
  card.appendChild(metrics);

  const meta = document.createElement('div');
  meta.className = 'ta-meta';
  const endpoint = account.endpoint || '';
  meta.textContent = '来源 本机 WorkBuddy 登录态'
    + (endpoint ? ' · ' + endpoint : '');
  meta.title = endpoint;
  card.appendChild(meta);

  const actions = document.createElement('div');
  actions.className = 'ta-actions';
  const claimLabel = checked ? '已签到' : '签到';
  actions.appendChild(accountActionButton(claimLabel,
    checked ? '今日已签到，无需重复领取'
      : '领取今日 WorkBuddy 签到积分（真实写操作，需二次确认）',
    (e) => wbAccountClaim(e.currentTarget), '', checked));
  actions.appendChild(accountActionButton('刷新', '重新读取 WorkBuddy 本机登录态与签到状态',
    refreshWorkbuddyAccount));
  actions.appendChild(accountActionButton('查询签到', '只重新查询 WorkBuddy 签到状态',
    refreshStatus));
  card.appendChild(actions);

  box.appendChild(card);
  const at = $('wbAccountAt');
  if (at) {
    // 跨日后的卡片仍在展示旧数据，时间要说清是「上次读取」，
    // 不能让「最近读取 11:34」把两天前的数字说成刚查的。
    at.textContent = status && !fresh
      ? '上次读取 ' + wbStatusAtText(status) + '（今日未更新）'
      : '最近读取 ' + new Date().toLocaleTimeString('zh-CN', { hour12: false });
  }
}

/* ---------- 成长中心任务 ---------- */

const TASK_TABS = {
  // accept_status 的服务端取值，completed 保留兼容
  todo: ['not_accepted', 'accepted', 'in_progress', 'completed'],
  done: ['claimed'],
};
const TASK_LABEL = {
  not_accepted: '待接单',
  accepted: '进行中',
  in_progress: '进行中',
  completed: '可领奖',
  claimed: '已领取',
};

let TASKS = [];
let TASK_TAB = 'todo';
let GROWTH = null;
let GROWTH_LOADING = false;

function renderTasks() {
  if (pageMinimized('workbuddy')) return;
  const box = $('tasklist');
  if (!box) return;
  const want = TASK_TABS[TASK_TAB];
  const list = TASKS.filter((t) => want.indexOf(t.status) >= 0);

  const cntTodo = $('cntTodo');
  if (cntTodo) cntTodo.textContent = TASKS.filter((t) => TASK_TABS.todo.indexOf(t.status) >= 0).length;
  const cntDone = $('cntDone');
  if (cntDone) cntDone.textContent = TASKS.filter((t) => TASK_TABS.done.indexOf(t.status) >= 0).length;

  box.innerHTML = '';
  if (!TASKS.length) {
    box.innerHTML = '<p class="empty">点击「刷新」拉取</p>';
    return;
  }
  if (!list.length) {
    box.innerHTML = '<p class="empty">这一类暂时没有任务</p>';
    return;
  }

  // 未完成按进度排前面，已完成按时间无所谓
  list.forEach((t) => box.appendChild(makeTaskNode(t)));
}

function makeTaskNode(t) {
  const el = document.createElement('div');
  el.className = 'task' + (TASK_TAB === 'done' ? ' done' : '');

  const top = document.createElement('div');
  top.className = 'task-top';

  const title = document.createElement('div');
  title.className = 'task-title';
  const name = document.createElement('span');
  name.textContent = t.title;
  name.title = t.title;
  title.appendChild(name);

  if (t.new) title.appendChild(makeTag('新', 'new'));
  if (t.buddy) title.appendChild(makeTag('Buddy', 'buddy'));
  if (t.locked) title.appendChild(makeTag('未解锁', 'locked'));

  const reward = document.createElement('div');
  reward.className = 'task-reward';
  const bits = [];
  if (t.credit) bits.push(t.credit + ' 积分');
  if (t.energy) bits.push(t.energy + ' 能量');
  reward.textContent = bits.join(' · ') || '—';

  top.append(title, reward);
  el.appendChild(top);

  if (t.desc) {
    const d = document.createElement('p');
    d.className = 'task-desc';
    d.textContent = t.desc;
    d.title = t.desc;
    el.appendChild(d);
  }

  // 进度条：有 current/target 才画
  if (t.current != null && t.target) {
    const pct = Math.min(100, Math.round((t.current / t.target) * 100));
    const bar = document.createElement('div');
    bar.className = 'bar' + (pct >= 100 ? ' full' : '');
    const fill = document.createElement('i');
    fill.style.width = pct + '%';
    bar.appendChild(fill);
    el.appendChild(bar);

    const label = document.createElement('div');
    label.className = 'bar-label';
    label.innerHTML = '<span>' + t.current + ' / ' + t.target + '</span>'
                    + '<span>' + pct + '%</span>';
    el.appendChild(label);
  }

  const tag = makeTag(TASK_LABEL[t.status] || t.status,
                      t.status === 'claimed' ? 'claimed' : '');
  title.appendChild(tag);
  return el;
}

function makeTag(text, cls) {
  const s = document.createElement('span');
  s.className = 'tag ' + (cls || '');
  s.textContent = text;
  return s;
}

/* ---------- 成长中心概览 ---------- */

const TRAVEL_LABEL = {
  idle: '待命',
  traveling: '旅行中',
  arrived: '已到达',
  unknown: '未知',
};
const REDEEM_LABEL = {
  available: '可兑换',
  claimed: '已兑换',
  locked: '未解锁',
  unknown: '未知',
};

function growthEta(arriveAt, serverNow) {
  if (arriveAt == null || serverNow == null) return '';
  const left = Number(arriveAt) - Number(serverNow);
  if (!Number.isFinite(left)) return '';
  if (left <= 0) return '已到达待领取';
  const minutes = Math.max(1, Math.round(left / 60));
  if (minutes < 60) return '约 ' + minutes + ' 分钟后回';
  return '约 ' + (left / 3600).toFixed(1) + ' 小时后回';
}

function growthTierLabel(tier) {
  const text = String(tier || '');
  return /^\d+d$/.test(text) ? text.slice(0, -1) + ' 天' : text;
}

function makeGrowthCard(label) {
  const el = document.createElement('div');
  el.className = 'growth-card';

  const head = document.createElement('div');
  head.className = 'growth-card-head';
  const name = document.createElement('span');
  name.className = 'growth-card-label';
  name.textContent = label;
  head.appendChild(name);
  el.appendChild(head);

  const value = document.createElement('div');
  value.className = 'growth-card-value';
  el.appendChild(value);

  const lines = document.createElement('div');
  lines.className = 'growth-card-lines';
  el.appendChild(lines);

  return { el, value, lines };
}

function addGrowthLine(card, text, cls) {
  if (!text) return;
  const p = document.createElement('p');
  p.className = 'growth-card-line' + (cls ? ' ' + cls : '');
  p.textContent = text;
  p.title = text;
  card.lines.appendChild(p);
}

function addGrowthBar(card, pct, left, right) {
  const safe = Math.max(0, Math.min(100, Number(pct) || 0));
  const bar = document.createElement('div');
  bar.className = 'bar' + (safe >= 100 ? ' full' : '');
  const fill = document.createElement('i');
  fill.style.width = safe + '%';
  bar.appendChild(fill);
  card.lines.appendChild(bar);

  const label = document.createElement('div');
  label.className = 'bar-label';
  const a = document.createElement('span');
  a.textContent = left || '';
  const b = document.createElement('span');
  b.textContent = right || '';
  label.append(a, b);
  card.lines.appendChild(label);
}

function renderGrowth(data, at) {
  if (pageMinimized('workbuddy')) return;
  const box = $('growthOverview');
  if (!box) return;
  data = (data && typeof data === 'object') ? data : {};
  GROWTH = data;
  box.innerHTML = '';

  const updated = $('growthUpdated');
  if (updated) updated.textContent = at ? '更新于 ' + at : '刚刚更新';

  const errors = Array.isArray(data.errors) ? data.errors : [];
  if (errors.length) {
    const err = document.createElement('p');
    err.className = 'growth-errors';
    err.textContent = '部分数据读取失败：' + errors.join('；');
    box.appendChild(err);
  }

  // 任务接口失败时保留上一次的任务列表，避免一次网络抖动把整栏清空。
  const tasksFailed = errors.some((e) => String(e).indexOf('/tasks') === 0);
  if (Array.isArray(data.tasks) && !tasksFailed) {
    TASKS = data.tasks;
    renderTasks();
  }

  // Buddy 旅行
  const travelCard = makeGrowthCard('Buddy 旅行');
  if (!data.travel) {
    travelCard.value.textContent = '—';
    addGrowthLine(travelCard, '未取到数据');
  } else {
    const travel = data.travel;
    const state = travel.state || 'unknown';
    travelCard.value.textContent = TRAVEL_LABEL[state] || state;
    if (state === 'traveling') {
      const eta = growthEta(travel.arrive_at, travel.server_now);
      addGrowthLine(travelCard, (travel.location ? '前往 ' + travel.location : '旅行中')
        + (eta ? ' · ' + eta : ''));
    } else if (state === 'arrived') {
      addGrowthLine(travelCard, '旅行礼物待领取');
    } else if (state === 'idle') {
      addGrowthLine(travelCard, travel.daily_limit_reached ? '今日派出名额已用完' : '今日可派出');
    } else {
      addGrowthLine(travelCard, '状态未知');
    }
    if (state !== 'idle') {
      addGrowthLine(travelCard, travel.daily_limit_reached ? '今日名额：已用完' : '今日名额：可用');
    }
    if (travel.reward_credit) addGrowthLine(travelCard, '待领礼物：+' + travel.reward_credit + ' 积分');
  }
  box.appendChild(travelCard.el);

  // 补登
  const streak = data.streak || {};
  const makeup = streak.makeup_cards || {};
  const makeupCard = makeGrowthCard('补登');
  if (!data.streak) {
    makeupCard.value.textContent = '—';
    addGrowthLine(makeupCard, '未取到数据');
  } else {
    const balance = firstNum(makeup.balance);
    const max = firstNum(makeup.max) || 4;
    makeupCard.value.textContent = (balance != null ? balance : '—') + ' / ' + max + ' 张';
    if (balance != null && balance > 0) {
      const dates = Array.isArray(streak.makeup_candidates) ? streak.makeup_candidates : [];
      if (dates.length) {
        addGrowthLine(makeupCard, '可补 ' + dates.length + ' 天 · 最近 ' + dates[0]);
      } else if (streak.makeup_error) {
        addGrowthLine(makeupCard, '可补日期读取失败', 'warn');
      } else {
        addGrowthLine(makeupCard, '暂无可补日期');
      }
      if (streak.makeup_error) addGrowthLine(makeupCard, streak.makeup_error, 'warn');
    } else if (balance === 0) {
      addGrowthLine(makeupCard, '暂无补登卡');
    } else {
      addGrowthLine(makeupCard, '未取到补登卡余额');
    }
    if (balance != null) {
      addGrowthBar(makeupCard, max ? (balance / max) * 100 : 0,
        balance + ' / ' + max, '上限 ' + max);
    }
  }
  box.appendChild(makeupCard.el);

  // 连登兑换
  const redeem = data.redeem || {};
  const redeemCard = makeGrowthCard('连登兑换');
  if (!data.streak && !data.redeem) {
    redeemCard.value.textContent = '—';
    addGrowthLine(redeemCard, '未取到数据');
  } else {
    const days = firstNum(streak.days);
    redeemCard.value.textContent = days != null ? '连签 ' + days + ' 天' : '—';
    const next = streak.next_tier;
    const remain = firstNum(streak.next_tier_remaining);
    if (next && remain != null) {
      addGrowthLine(redeemCard, '下一档 ' + growthTierLabel(next) + '，还差 ' + remain + ' 天');
      const target = parseInt(String(next), 10);
      if (days != null && target > 0) {
        addGrowthBar(redeemCard, (days / target) * 100,
          days + ' / ' + target, remain + ' 天后解锁');
      }
    } else if (days != null) {
      addGrowthLine(redeemCard, '已达最高档');
    }
    const tiers = Array.isArray(redeem.tiers) ? redeem.tiers : [];
    if (tiers.length) {
      addGrowthLine(redeemCard, tiers.map((t) =>
        (t.label || growthTierLabel(t.tier)) + ' '
        + (REDEEM_LABEL[t.status] || t.status || '未知')).join(' · '));
      const available = tiers.find((t) => t.status === 'available');
      if (available) {
        const bits = [];
        if (available.credit) bits.push('+' + available.credit + ' 积分');
        if (available.energy) bits.push('+' + available.energy + ' 能量');
        if (available.cards) bits.push('+' + available.cards + ' 补登卡');
        if (available.chances) bits.push('+' + available.chances + ' 抽奖');
        if (bits.length) addGrowthLine(redeemCard, '可兑奖励：' + bits.join(' · '));
      }
    } else {
      addGrowthLine(redeemCard, '未取到兑换档位');
    }
  }
  box.appendChild(redeemCard.el);

  // 抽奖
  const lotteryCard = makeGrowthCard('抽奖');
  if (!data.lottery) {
    lotteryCard.value.textContent = '—';
    addGrowthLine(lotteryCard, '未取到数据');
  } else {
    const chances = firstNum(data.lottery.balance);
    lotteryCard.value.textContent = chances != null ? chances + ' 次' : '—';
    addGrowthLine(lotteryCard, chances == null ? '未取到抽奖次数'
      : (chances > 0 ? '有 ' + chances + ' 次机会待使用' : '暂无抽奖机会'));
    addGrowthLine(lotteryCard, '每轮最多开 1 次 · 实物奖需手动填地址');
  }
  box.appendChild(lotteryCard.el);

  // Buddy 盲盒
  const buddyCard = makeGrowthCard('Buddy 盲盒');
  if (!data.buddy && !data.energy) {
    buddyCard.value.textContent = '—';
    addGrowthLine(buddyCard, '未取到数据');
  } else {
    const buddy = data.buddy || {};
    const energy = data.energy || {};
    const affordable = firstNum(buddy.affordable);
    const balance = firstNum(buddy.energy, energy.balance);
    const cost = firstNum(buddy.cost_per_open);
    const maxOpen = firstNum(buddy.max_open_count);
    buddyCard.value.textContent = affordable != null ? '可开 ' + affordable + ' 次' : '—';
    if (balance != null || cost != null) {
      addGrowthLine(buddyCard, '能量 ' + (balance != null ? balance : '—')
        + (cost != null ? ' / ' + cost : '')
        + (maxOpen != null ? ' · 单次最多 ' + maxOpen + ' 个' : ''));
    }
    if (balance != null && cost) {
      addGrowthBar(buddyCard, (balance / cost) * 100, balance + ' 能量', '单价 ' + cost);
    }
    if (affordable === 0) addGrowthLine(buddyCard, '能量不足，继续攒能量');
  }
  box.appendChild(buddyCard.el);
}

// status/doctor 与 growth 在后端共用 signin 锁：两者同时可见时，先等签到
// 查询跑完再拉成长中心，否则非阻塞加锁会失败，日志里多一条无意义的报错。
let CHECKIN_STARTED = false;
let CHECKIN_DONE = false;
let GROWTH_WANTED = false;

function maybeLoadGrowth() {
  if (pageMinimized('workbuddy')) return;
  if (!GROWTH_WANTED) return;
  if (CHECKIN_STARTED && !CHECKIN_DONE) return;
  loadGrowth(true);
}

function loadGrowth(silent) {
  if (pageMinimized('workbuddy') || GROWTH_LOADING) return;
  GROWTH_LOADING = true;
  const epoch = PAGE_EPOCH.workbuddy;
  const paneBtn = $('btnGrowthRefresh');
  if (paneBtn) paneBtn.disabled = true;
  call('growth')
    .then((r) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      if (!r || !r.ok) {
        appendLog('刷新成长中心失败：' + ((r && r.error) || '未知错误'), 'err');
        return;
      }
      renderGrowth(r.data || {}, r.at);
      const errors = (r.data && r.data.errors) || [];
      errors.forEach((e) => appendLog('成长中心部分数据读取失败：' + e, 'warn'));
      const changes = Array.isArray(r.changes) ? r.changes : [];
      if (changes.length) {
        appendLog('成长中心数据变化（' + (r.at || '') + '）：', 'meta');
        changes.forEach((line) => appendLog('  ' + line, 'info'));
      } else if (!silent && !errors.length) {
        appendLog('成长中心已刷新（' + (r.at || '')
          + (r.baseline ? '，首次建立基线' : '，数据无变化') + '）', 'meta');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      appendLog('刷新成长中心异常：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.workbuddy) return;
      GROWTH_LOADING = false;
      if (paneBtn) paneBtn.disabled = BUSY;
    });
}

/* ---------- 成长中心结果 ---------- */

/* ---------- 本月签到日历 ---------- */

/**
 * 用 checkin_dates 画本月日历。
 * 之前这里放的是"近 14 次查询"的柱状图，但每天的 daily_credit 是固定的，
 * 画出来就是 14 根一模一样的柱子，没有任何信息量——换成日历才说得通：
 * 哪天签了、哪天断了，一眼可见。
 *
 * checkin_dates 可能包含跨月历史，必须按完整 YYYY-MM 过滤；只比较「日」
 * 会让往月的 1 号把本月 1 号点亮，整月看起来都签过。
 */
function renderCalendar(d) {
  if (pageMinimized('workbuddy')) return;
  const box = $('cal');
  if (!box) return;
  const dates = Array.isArray(d.checkin_dates)
    ? d.checkin_dates.map((s) => String(s).slice(0, 10))
    : [];

  // 固定以本机今天所在月份为准（服务端返回的也是本地日历日）。
  const now = new Date();
  const year = now.getFullYear();
  const month = now.getMonth() + 1;
  const monthKey = year + '-' + String(month).padStart(2, '0');
  const monthDates = dates.filter((s) => s.slice(0, 7) === monthKey);
  const daySet = new Set(monthDates.map((s) => Number(s.slice(8, 10))));

  const first = new Date(year, month - 1, 1);
  const days = new Date(year, month, 0).getDate();
  const lead = first.getDay();                  // 周日为 0
  const rows = Math.ceil((lead + days) / 7);    // 当月实际占用的周数
  const today = now.getDate();

  box.innerHTML = '';

  const head = document.createElement('div');
  head.className = 'cal-head';
  ['日', '一', '二', '三', '四', '五', '六'].forEach((w) => {
    const s = document.createElement('span');
    s.textContent = w;
    head.appendChild(s);
  });
  box.appendChild(head);

  const grid = document.createElement('div');
  grid.className = 'cal-grid';
  grid.style.setProperty('--cal-rows', rows);
  for (let i = 0; i < lead; i++) {
    const ph = document.createElement('i');
    grid.appendChild(ph);
  }
  for (let dnum = 1; dnum <= days; dnum++) {
    const cell = document.createElement('div');
    cell.className = 'cal-day';
    cell.textContent = dnum;
    if (daySet.has(dnum)) cell.classList.add('on');
    if (dnum === today) cell.classList.add('today');
    grid.appendChild(cell);
  }
  box.appendChild(grid);

  // 页脚：本月签到天数 + 本周 7 点进度
  const foot = document.createElement('div');
  foot.className = 'cal-foot';

  const lg = document.createElement('span');
  lg.className = 'cal-legend';
  lg.innerHTML = '<b class="on"></b>已签到';
  foot.appendChild(lg);

  const monthCount = new Set(monthDates).size;
  const cnt = document.createElement('span');
  cnt.textContent = '本月 ' + monthCount + ' 天';
  foot.appendChild(cnt);

  const week = Array.isArray(d.week_progress) ? d.week_progress : [];
  const dots = document.createElement('span');
  dots.className = 'weekdots';
  for (let i = 0; i < 7; i++) {
    const b = document.createElement('b');
    if (week[i]) b.classList.add('on');
    b.title = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][i];
    dots.appendChild(b);
  }
  foot.appendChild(dots);
  box.appendChild(foot);
}

/* ---------- 后端事件 ---------- */

// 只有这些命令的输出是签到状态结构。growth 的输出是成长中心汇报
// （report / energy / streak_days…），字段并不完整；若交给 renderFromStatus，
// 顶部指标卡和签到详情会被覆盖成「—」。
const STATUS_ACTIONS = ['status', 'auto', 'claim', 'all'];

window.__onBackend = function (kind, data) {
  if (kind === 'log') {
    appendLog(data);

  } else if (kind === 'theme') {
    // 系统主题变化：只有「跟随系统」模式才改页面；手动选过亮/暗时保持不动。
    updateSystemTheme(!!data.dark);

  } else if (kind === 'qoder_log') {
    appendQoderLog(data);

  } else if (kind === 'qoder_done') {
    onQoderDone(data);

  } else if (kind === 'trae_log') {
    appendTraeLog(data);

  } else if (kind === 'trae_done') {
    onTraeDone(data);

  } else if (kind === 'wbai_log') {
    appendWbaiLog(data);

  } else if (kind === 'wbai_done') {
    onWbaiDone(data);

  } else if (kind === 'minimax_log') {
    appendMinimaxLog(data);

  } else if (kind === 'minimax_done') {
    onMinimaxDone(data);

  } else if (kind === 'doubao_log') {
    appendDoubaoLog(data);

  } else if (kind === 'doubao_done') {
    onDoubaoDone(data);

  } else if (kind === 'service_alert') {
    // 恢复流程（重新导入 / 重试）的进度：写进对应模块的日志，并刷新提示。
    const alertKind = data && data.kind;
    const target = TASK_ALERT_TARGETS[alertKind];
    if (target && data.report && !pageMinimized(alertKind)) {
      target.log((data.stage === 'done' ? '【计划任务】恢复结果：'
        : '【计划任务】') + data.report);
    }
    loadServiceAlerts();

  } else if (kind === 'done') {
    if (pageMinimized('workbuddy')) return;
    const p = data.payload;
    if (data.action === 'doctor') {
      renderFromDoctor(p);
    } else if (p && STATUS_ACTIONS.indexOf(data.action) >= 0) {
      // 领取 / 自动签到先记下本轮结论，再渲染状态：后续 status 查询若只
      // 返回「今天还没签」，也不会把刚发生的失败或成功悄悄覆盖掉。
      if (data.action === 'claim' || data.action === 'auto'
          || data.action === 'all') {
        recordWbOutcome(p, data.exit);
        wbSideState();
      }
      // status / auto / claim / all 的签到字段结构一致，统一走同一个渲染。
      // 成长中心的细项由 loadGrowth() 单独渲染。
      renderFromStatus(p);
    }
    setBusy(false);
    if (data.exit === 0) {
      setBadge('就绪', 'ok');
      appendLog('执行成功（' + data.action + '）', 'ok');
    } else {
      setBadge('exit=' + data.exit, 'err');
      appendLog('执行失败，退出码 ' + data.exit, 'err');
    }
    // 成长中心命令可能改变旅行、补登卡、连登、抽奖或能量；跑完立即重拉一次，
    // 让概览与日志都反映最新状态。
    if (data.action === 'auto' || data.action === 'growth') {
      loadGrowth(true);
    }
  }
};

/* ---------- 交互 ---------- */

let BUSY = false;
let PENDING = null;      // 等待二次确认的动作 {key, btn}

// 各面板标题栏上的刷新按钮；命令执行期间统一禁用，避免重复触发。
const PANE_REFRESH_BUTTONS = ['btnGrowthRefresh', 'btnStatusRefresh', 'btnCalRefresh', 'btnWbAccountRefresh', 'btnWbImport'];

function setPaneRefreshDisabled(on) {
  PANE_REFRESH_BUTTONS.forEach((id) => {
    const b = $(id);
    if (b) b.disabled = on || (id === 'btnGrowthRefresh' && GROWTH_LOADING);
  });
}

function setBusy(on) {
  if (pageMinimized('workbuddy')) return;
  BUSY = on;
  if (typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#actGroup .btn').forEach((b) => {
      if (!b.classList.contains('confirm')) b.disabled = on;
    });
  }
  setPaneRefreshDisabled(on);
  if (on) wbSetDot('busy', '', '正在执行…');
  else wbSideState();
  setBadge(on ? '执行中…' : '就绪', on ? 'busy' : 'ok');
}

/** 标题栏刷新：重新查询签到状态（同时更新签到状态与本月签到两栏）。 */
function refreshStatus() {
  if (pageMinimized('workbuddy') || BUSY) return;
  run('status');
}

/** WorkBuddy 账号刷新：先重读登录态，再查签到状态，卡片与指标一起更新。 */
function refreshWorkbuddyAccount() {
  if (pageMinimized('workbuddy') || BUSY) return;
  runSeries(['doctor', 'status']);
}

/** 重新导入本机 WorkBuddy 账号：重读凭据后立即刷新账号卡片与签到状态。 */
function importWorkbuddyAccount(btn) {
  if (pageMinimized('workbuddy') || BUSY) return;
  const epoch = PAGE_EPOCH.workbuddy;
  const button = btn || $('btnWbImport');
  if (button) button.disabled = true;
  appendLog('正在重新导入 WorkBuddy 账号并刷新凭据…', 'cmd');
  return call('workbuddy_import')
    .then((r) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      if (!r || r.ok === false) {
        const reason = (r && (r.report || r.error)) || '未知错误';
        appendLog('导入 WorkBuddy 账号失败：' + reason, 'err');
        wbSetDot('exception', reason);
        return;
      }
      appendLog('导入 WorkBuddy 账号：'
        + (r.report || '已重新读取本机登录态'), 'ok');
      refreshWorkbuddyAccount();
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      appendLog('导入 WorkBuddy 账号调用失败：' + e, 'err');
      wbSetDot('exception', String(e));
    })
    .finally(() => {
      if (epoch === PAGE_EPOCH.workbuddy && button) button.disabled = false;
    });
}

function resetWbAccountPending() {
  if (!WB_ACCOUNT_PENDING) return;
  const btn = WB_ACCOUNT_PENDING;
  const checked = wbClaimedToday();
  if (btn) {
    btn.classList.remove('confirm');
    btn.textContent = checked ? '已签到' : '签到';
    btn.disabled = checked;
  }
  WB_ACCOUNT_PENDING = null;
}

/** 账号卡片签到：claim 为真实写操作，沿用二次确认；成功后补一次 status。 */
function wbAccountClaim(btn) {
  if (!btn || pageMinimized('workbuddy') || BUSY) return;
  if (wbClaimedToday()) return;
  const epoch = PAGE_EPOCH.workbuddy;
  if (WB_ACCOUNT_PENDING !== btn) {
    resetWbAccountPending();
    WB_ACCOUNT_PENDING = btn;
    btn.classList.add('confirm');
    btn.textContent = '确认签到？';
    appendLog('待确认：再次点击「确认签到」会真实领取今日 WorkBuddy 积分', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.workbuddy && WB_ACCOUNT_PENDING === btn) {
        resetWbAccountPending();
      }
    }, 8000);
    return;
  }
  resetWbAccountPending();
  appendLog('已确认执行：领取今日 WorkBuddy 签到积分', 'warn');
  runSeries(['claim', 'status']);
}

function run(action) {
  if (pageMinimized('workbuddy') || BUSY) return;
  const epoch = PAGE_EPOCH.workbuddy;
  setBusy(true);
  call('run', action)
    .then((r) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      if (r && !r.ok) {
        appendLog('[' + new Date().toLocaleTimeString('zh-CN') + '] ' + r.error, 'err');
        setBusy(false);
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      appendLog('调用后端失败：' + e, 'err');
      setBusy(false);
    });
}

/** 串行执行：后端同一时刻只允许一个任务。 */
function runSeries(actions, done) {
  if (pageMinimized('workbuddy')) return;
  const epoch = PAGE_EPOCH.workbuddy;
  const queue = actions.slice();
  const step = () => {
    if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
    if (!queue.length) {
      if (typeof done === 'function') done();
      return;
    }
    run(queue.shift());
    const wait = () => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      if (!BUSY) step();
      else setTimeout(wait, 150);
    };
    setTimeout(wait, 250);
  };
  step();
}

/* ---------- 动作按钮 ---------- */

// 按钮区下方的提示行：默认文案来自 HTML；悬停/聚焦某个命令按钮时改成
// 展示它的完整功能描述，移开（或失焦）后还原。原生 tooltip（title）保留
// 作为兜底，但描述较长，只有这行能一眼看全。
const DEFAULT_HINT = $('actionHint').textContent;

function showHint(text) {
  const h = $('actionHint');
  if (!h) return;
  h.textContent = text || DEFAULT_HINT;
  h.classList.toggle('show', !!text);
}

// 个别动作需要连续执行两条命令：签到后补一次只读 status，
// 让顶部指标与本月日历立即反映刚领取的积分。
const ACTION_CHAINS = {
  claim: ['claim', 'status'],
};

function invokeAction(action) {
  if (pageMinimized('workbuddy')) return;
  const chain = ACTION_CHAINS[action.key];
  if (chain) {
    runSeries(chain);
    return;
  }
  run(action.key);
}

function buildActions(list) {
  if (pageMinimized('workbuddy')) return;
  const box = $('actGroup');
  if (!box) return;
  box.innerHTML = '';

  list.forEach((a) => {
    const b = document.createElement('button');
    b.className = 'btn ' + (a.write ? 'act' : 'primary');
    b.id = 'act-' + a.key;
    b.title = a.desc;
    b.textContent = a.label;
    b.addEventListener('mouseenter', () => showHint(a.desc));
    b.addEventListener('mouseleave', () => showHint());
    b.addEventListener('focus', () => showHint(a.desc));
    b.addEventListener('blur', () => showHint());
    b.addEventListener('click', () => onActionClick(a, b));
    box.appendChild(b);
  });
}

function onActionClick(action, btn) {
  if (pageMinimized('workbuddy')) return;
  const epoch = PAGE_EPOCH.workbuddy;
  // 已在等待确认且点的是同一个按钮 -> 确认执行
  if (PENDING && PENDING.key === action.key) {
    btn.classList.remove('confirm');
    PENDING = null;
    btn.textContent = action.label;
    appendLog('已确认执行：' + action.desc, 'warn');
    invokeAction(action);
    return;
  }
  // 点别的按钮：取消上一个待确认
  resetPending();

  if (!action.write) {
    invokeAction(action);
    return;
  }

  // 写操作二次确认
  PENDING = { key: action.key, btn: btn };
  btn.classList.add('confirm');
  btn.textContent = '确认执行？';
  appendLog('待确认：' + action.desc + '（再次点击该按钮以执行）', 'warn');
  setTimeout(() => {
    if (epoch === PAGE_EPOCH.workbuddy && PENDING) resetPending();
  }, 8000);
}

function resetPending() {
  if (!PENDING) return;
  const btn = PENDING.btn;
  if (btn) {
    btn.classList.remove('confirm');
    if (state.actions) {
      const a = state.actions.find((x) => x.key === PENDING.key);
      if (a) btn.textContent = a.label;
    }
  }
  PENDING = null;
}

/* ---------- 脚本服务（Windows 计划任务） ---------- */

const SVC_STATE_LABEL = {
  Ready: '就绪',
  Running: '运行中',
  Disabled: '已停用',
  Queued: '排队中',
  Unknown: '未知',
};

const SVC_BUTTONS = {
  install: 'btnSvcInstall',
  uninstall: 'btnSvcUninstall',
  enable: 'btnSvcEnable',
  disable: 'btnSvcDisable',
  run: 'btnSvcRun',
  stop: 'btnSvcStop',
};

const SVC_ACTION_LABEL = {
  install: '安装 / 修复',
  uninstall: '卸载',
  enable: '启用',
  disable: '停用',
  run: '立即运行',
  stop: '停止',
};

// 只有会改变任务注册状态的操作需要二次确认；启用/停用/运行/停止可随时恢复
const SVC_CONFIRM = { install: true, uninstall: true };

let SERVICE = null;
let SVC_BUSY = false;
let SVC_PENDING = null;
let SVC_TIMER = null;
let SVC_REFRESHING = false;
let SVC_REFRESH_SEQ = 0;

function svcResultText(code) {
  if (code === null || code === undefined || code === '') return '—';
  if (code === 0) return '成功';
  const known = {
    267009: '正在运行',
    267010: '已禁用',
    267011: '尚未运行',
    267014: '已终止',
  };
  if (known[code]) return known[code];
  let n = Number(code);
  if (!Number.isFinite(n)) return String(code);
  if (n < 0) n = n >>> 0;
  return '0x' + n.toString(16).toUpperCase();
}

function makeServiceNode(t) {
  const el = document.createElement('div');
  el.className = 'svc-task';

  const top = document.createElement('div');
  top.className = 'svc-task-top';

  const name = document.createElement('span');
  name.className = 'svc-name';
  name.textContent = t.name;
  name.title = t.action || t.name;

  const tag = document.createElement('span');
  let stateText = '未安装';
  let stateCls = 'locked';
  if (t.installed) {
    stateText = SVC_STATE_LABEL[t.state] || t.state || '未知';
    stateCls = t.state === 'Running' ? 'buddy' : (t.enabled ? 'claimed' : 'locked');
  }
  tag.className = 'tag ' + stateCls;
  tag.textContent = stateText;

  top.append(name, tag);
  el.appendChild(top);

  const line1 = document.createElement('p');
  line1.className = 'svc-line';
  line1.textContent = (t.when || '—') + ' · ' + (t.what || '');
  // 排期 + 空闲补跑的说明比卡片宽，悬停给出全文
  line1.title = line1.textContent;
  el.appendChild(line1);

  const line2 = document.createElement('p');
  line2.className = 'svc-line';
  if (t.installed) {
    const parts = ['上次 ' + (t.last_run || '尚未运行'),
                   '结果 ' + svcResultText(t.last_result)];
    if (t.next_run) parts.push('下次 ' + t.next_run);
    line2.textContent = parts.join(' · ');
    // 触发时刻是随机生成的，实际排期放进 title，避免第一行被 6 个时间挤爆
    const jitter = (t.times && t.times.length)
      ? '随机时刻 ' + t.times.join(' / ') : '';
    const once = (t.once && t.once.length)
      ? '睡眠前补跑 ' + t.once.map((s) => s.slice(11, 16)).join(' / ') : '';
    line2.title = [t.action, t.last_run, t.next_run, jitter, once,
      t.idle ? '空闲补跑：当次 + 睡眠倒计时内随机 2 次' : '']
      .filter(Boolean).join('\n');
  } else {
    line2.textContent = '点击「安装 / 修复」创建此任务';
  }
  el.appendChild(line2);
  return el;
}

/* ---------- 计划任务失败提示（三张卡片共用） ----------
 *
 * 安装/读取失败时不能只在日志面板留一行：之前失败后卡片直接退回「未安装」，
 * 用户看到的就是「点了没反应」。这里在卡片上明确给出「是什么问题」和
 * 「下一步怎么办」，原始报错折叠进「技术详情」备查。
 */

const SERVICE_HINT = {
  'python-missing': '缺失 Python 3 运行环境。请安装 Python 3（python.org 下载，'
    + '或命令行 winget install -e --id Python.Python.3.12），'
    + '装完回到本页重试即可，不必重启控制台。',
  'access-denied': 'Windows 拒绝写入计划任务。请确认安全软件没有拦截 schtasks；'
    + '仍失败时用同一个账号打开「管理员 PowerShell」重试。',
  'no-powershell': '系统缺少 PowerShell。请在「启用或关闭 Windows 功能」中'
    + '确认 Windows PowerShell 未被移除。',
  'timeout': 'PowerShell 操作超时。请稍后重试；反复超时请检查安全软件是否拖慢系统。',
  'target-missing': '找不到任务要运行的程序。请确认控制台 exe 与 signin.py / '
    + 'qoder_signin.py / trae_signin.py / minimax_signin.py / doubao_signin.py 在同一目录。',
  'verify-failed': '任务写入后回读失败。请到「任务计划程序」确认同名任务是否被占用。',
  'ps-failed': 'PowerShell 执行失败。请展开「技术详情」查看原始报错后重试。',
  'file-missing': '缺少脚本文件。请把对应的 signin 脚本与控制台 exe 放在同一目录。',
  'unsupported': '计划任务只能注册在 Windows 上，请换到 Windows 机器使用控制台。',
  'ipc-failed': '界面与后台通信失败。请重试一次；仍失败可重启控制台。',
  'status-failed': '读取计划任务状态失败。请点「刷新状态」重试。',
  'unknown': '请展开「技术详情」复制报错后重试；仍失败可到 GitHub 提交 issue。',
};

const SVC_ALERTS = {};

/* 计划任务在后台跑失败后写下的记录（后端 service-alerts）。
 * 与 SVC_ALERTS 分开存：前者是「安装/读取失败」的即时反馈，后者是
 * 「昨夜 00:05 签到失败了、重试结果如何」。记录在用户点「知道了」或
 * 后续计划任务成功（后端自动清除）前保留，并按状态分级着色：
 *   info —— 已自动恢复；warn —— 当日失败、仍有后续重试；
 *   err  —— 跨日仍未恢复，需要处理。 */
const TASK_ALERTS = {};
const TASK_ALERT_TARGETS = {
  workbuddy: {
    el: 'svcAlert',
    log: (text) => appendLog(text, 'err'),
    dot: (level) => wbSetDot(level || 'err', '计划任务执行失败，详见日志'),
  },
  qoder: {
    el: 'qsvcAlert',
    log: (text) => appendQoderLog(text, 'err'),
    dot: (level) => qoderSetDot(level || 'err', '计划任务执行失败，详见日志'),
  },
  trae: {
    el: 'tsvcAlert',
    log: (text) => appendTraeLog(text, 'err'),
    dot: (level) => traeSetDot(level || 'err', '计划任务执行失败，详见日志'),
  },
  'workbuddy-ai': {
    el: 'wbaiSvcAlert',
    log: (text) => appendWbaiLog(text, 'err'),
    dot: (level) => wbaiSetDot(level || 'err', '计划任务执行失败，详见日志'),
  },
  minimax: {
    el: 'msvcAlert',
    log: (text) => appendMinimaxLog(text, 'err'),
    dot: (level) => minimaxSetDot(level || 'err', '计划任务执行失败，详见日志'),
  },
  doubao: {
    el: 'dsvcAlert',
    log: (text) => appendDoubaoLog(text, 'err'),
    dot: (level) => doubaoSetDot(level || 'err', '计划任务执行失败，详见日志'),
  },
};
const ALERT_EL_KIND = { svcAlert: 'workbuddy', qsvcAlert: 'qoder', tsvcAlert: 'trae',
  wbaiSvcAlert: 'workbuddy-ai', msvcAlert: 'minimax', dsvcAlert: 'doubao' };
const ANNOUNCED_ALERTS = new Set();

/* 状态卡片分级：自动恢复降为 info；当日未恢复仍可交给后续计划点重试，
 * 用 warn；跨日仍未恢复才保留红色 err，避免一次瞬时失败常驻红条。 */
function taskAlertLevel(item) {
  if (item && item.recovered === true) return 'info';
  const when = String((item && item.at) || '').slice(0, 10);
  if (when && when < traeLocalDate()) return 'err';
  return 'warn';
}

function taskAlertInfo(kind, item) {
  const recovered = item.recovered === true;
  const when = item.at || '';
  const name = item.task || '计划任务';
  const info = {
    level: taskAlertLevel(item),
    title: (recovered ? name + ' 已自动恢复' : name + ' 签到失败')
      + (when ? '（' + when + '）' : ''),
    hint: item.report || '计划任务执行失败，详见日志。',
    detail: '',
    actions: [],
  };
  const extra = [];
  if (item.reimport_report) {
    extra.push('重新导入本机登录态：' + item.reimport_report);
  }
  if (item.retry_report) {
    extra.push('自动重试：' + item.retry_report);
  }
  info.extra = extra;
  info.actions.push({
    label: recovered ? '再试一次' : '重新导入并重试',
    onClick: () => taskAlertRetry(kind),
  });
  info.actions.push({
    label: '知道了',
    onClick: () => taskAlertAck(kind),
  });
  return info;
}

async function loadServiceAlerts(items) {
  let list = items;
  if (!list) {
    const r = await call('service_alerts');
    list = (r && r.items) || [];
  }
  const seen = new Set();
  list.forEach((item) => {
    if (!item || !item.kind) return;
    TASK_ALERTS[item.kind] = item;
    seen.add(item.kind);
    announceTaskAlert(item);
  });
  Object.keys(TASK_ALERTS).forEach((kind) => {
    if (!seen.has(kind)) delete TASK_ALERTS[kind];
  });
  Object.keys(ALERT_EL_KIND).forEach((elId) => {
    if (!pageMinimized(ALERT_EL_KIND[elId])) paintServiceAlert(elId);
  });
}

/* 同一条记录只往日志里播报一次；20 秒轮询不该刷屏。 */
function announceTaskAlert(item) {
  const key = item.kind + '|' + (item.at || '') + '|' + (item.stage || '');
  if (ANNOUNCED_ALERTS.has(key)) return;
  const target = TASK_ALERT_TARGETS[item.kind];
  if (!target) return;
  // 页面已最小化时日志与状态点都随根页面一起清掉：先不标记已播报，
  // 等页面恢复后下一轮轮询再补进日志与状态点。
  if (pageMinimized(item.kind)) return;
  ANNOUNCED_ALERTS.add(key);
  target.log('【计划任务】' + (item.task || item.kind) + '：'
    + (item.report || '执行失败'));
  if (item.recovered === true) {
    target.log('【计划任务】重新导入登录态后重试成功');
  } else if (item.retry_report) {
    target.log('【计划任务】重试未成功：' + item.retry_report);
  }
  const level = taskAlertLevel(item);
  if (level !== 'info') target.dot(level);
}

async function taskAlertRetry(kind) {
  const target = TASK_ALERT_TARGETS[kind];
  const r = await call('service_alert_retry', kind);
  if (pageMinimized(kind)) return;
  if (!r || r.ok === false) {
    if (target) target.log('【计划任务】无法重试：' + ((r && r.error) || '未知错误'));
    return;
  }
  if (target) target.log('【计划任务】正在重新导入登录态并重试…');
}

async function taskAlertAck(kind) {
  await call('service_alert_ack', kind);
  delete TASK_ALERTS[kind];
  const target = TASK_ALERT_TARGETS[kind];
  if (target) paintServiceAlert(target.el);
}

function setServiceAlert(elId, result) {
  if (result && result.ok === false) {
    SVC_ALERTS[elId] = {
      title: result.error || result.message || '操作失败',
      hint: result.hint || SERVICE_HINT[result.code] || SERVICE_HINT.unknown,
      detail: result.detail || '',
      fromStatus: false,
    };
  } else if (!result) {
    delete SVC_ALERTS[elId];
  }
  paintServiceAlert(elId);
}

function syncServiceAlert(elId, status, what) {
  const stored = SVC_ALERTS[elId];
  if (status && status.ok === false) {
    SVC_ALERTS[elId] = {
      title: what + '失败：' + (status.error || '未知错误'),
      hint: status.hint || SERVICE_HINT[status.code] || SERVICE_HINT['status-failed'],
      detail: status.detail || '',
      fromStatus: true,
    };
  } else if (stored && stored.fromStatus) {
    // 状态恢复后清掉「读取失败」，但不覆盖安装失败的提示（它还没被解决）
    delete SVC_ALERTS[elId];
  }
  paintServiceAlert(elId);
}

function paintServiceAlert(elId) {
  const el = $(elId);
  if (!el) return;
  const kind = ALERT_EL_KIND[elId];
  const task = kind ? TASK_ALERTS[kind] : null;
  const info = task ? taskAlertInfo(kind, task) : SVC_ALERTS[elId];
  el.textContent = '';
  const level = (info && info.level) || 'err';
  el.className = info ? 'svc-alert ' + level : 'svc-alert';
  if (!info) {
    el.hidden = true;
    return;
  }
  el.hidden = false;

  const title = document.createElement('strong');
  title.textContent = info.title;
  el.appendChild(title);

  const hint = document.createElement('span');
  hint.className = 'svc-alert-hint';
  hint.textContent = info.hint;
  el.appendChild(hint);

  (info.extra || []).forEach((text) => {
    const line = document.createElement('span');
    line.className = 'svc-alert-extra';
    line.textContent = text;
    el.appendChild(line);
  });

  if (info.detail) {
    const box = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = '技术详情';
    const code = document.createElement('code');
    code.textContent = info.detail;
    box.appendChild(summary);
    box.appendChild(code);
    el.appendChild(box);
  }

  // 计划任务失败提示带操作：重新导入并重试 / 知道了。
  if (info.actions && info.actions.length) {
    const row = document.createElement('div');
    row.className = 'svc-alert-actions';
    info.actions.forEach((action) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'mini-btn';
      btn.textContent = action.label;
      if (typeof btn.addEventListener === 'function') {
        btn.addEventListener('click', action.onClick);
      }
      row.appendChild(btn);
    });
    el.appendChild(row);
  }
}

function renderService(s) {
  if (pageMinimized('workbuddy')) return;
  SERVICE = s || {};
  const supported = SERVICE.supported !== false;
  const ok = SERVICE.ok !== false;
  const tasks = SERVICE.tasks || [];

  const pill = $('svcState');
  if (!pill) return;
  let pillText = '未检测';
  let pillKind = '';
  if (!supported) {
    pillText = '仅 Windows';
    pillKind = 'warn';
  } else if (!ok) {
    pillText = '读取失败';
    pillKind = 'err';
  } else if (SERVICE.running) {
    pillText = '运行中';
    pillKind = 'busy';
  } else if (SERVICE.installed && SERVICE.enabled) {
    pillText = '已启用';
    pillKind = 'ok';
  } else if (SERVICE.installed) {
    const enabledCount = tasks.filter((t) => t.installed && t.enabled).length;
    pillText = enabledCount ? '部分停用' : '已停用';
    pillKind = 'warn';
  } else if (SERVICE.installed_count) {
    pillText = '部分安装';
    pillKind = 'warn';
  } else {
    pillText = '未安装';
  }
  pill.textContent = pillText;
  pill.className = 'svc-pill ' + pillKind;

  const summary = $('svcSummary');
  if (summary) {
    if (!supported) {
      summary.textContent = '脚本服务使用 Windows 计划任务，当前平台不支持。';
    } else if (!ok) {
      summary.textContent = '状态读取失败：' + (SERVICE.error || '未知错误');
    } else if (!SERVICE.installed_count) {
      summary.textContent = '尚未安装后台任务。点击「安装 / 修复」创建两个计划任务；'
        + '任务由 Windows 托管，不需要保持控制台打开。';
    } else if (SERVICE.installed && SERVICE.enabled) {
      summary.textContent = '两个计划任务均已安装并启用'
        + (SERVICE.next_run ? '，下次运行 ' + SERVICE.next_run : '')
        + '；机器空闲时还会在睡眠倒计时内补跑（当次 + 随机 2 次）。';
    } else if (SERVICE.installed) {
      const enabledCount = tasks.filter((t) => t.installed && t.enabled).length;
      summary.textContent = enabledCount
        ? '两个计划任务均已安装，但有任务被停用；点击「启用」恢复按计划运行。'
        : '两个计划任务均已安装，但当前被停用；启用后会按计划自动运行。';
    } else {
      summary.textContent = '仅安装了 ' + SERVICE.installed_count
        + ' / 2 个计划任务，点击「安装 / 修复」补齐。';
    }
  }

  syncServiceAlert('svcAlert', (supported && !ok) ? SERVICE : null,
    '读取计划任务状态');

  const box = $('svcTasks');
  if (box) {
    box.innerHTML = '';
    tasks.forEach((t) => box.appendChild(makeServiceNode(t)));
  }

  const log = $('svcLog');
  if (log) {
    if (SERVICE.log && SERVICE.log.line) {
      log.textContent = '最近日志 ' + (SERVICE.log.at || '') + ' · ' + SERVICE.log.line;
      log.title = (SERVICE.log.path || '') + '\n' + SERVICE.log.line;
    } else {
      log.textContent = '';
      log.title = '';
    }
  }

  const installed = !!SERVICE.installed_count;
  const allEnabled = !!SERVICE.installed && !!SERVICE.enabled;
  const anyEnabled = tasks.some((t) => t.installed && t.enabled);
  const canUse = supported && ok && !SVC_BUSY;

  const setBtn = (id, disabled) => {
    const b = $(id);
    if (b) b.disabled = disabled;
  };
  setBtn('btnSvcInstall', !canUse);
  setBtn('btnSvcEnable', !canUse || !installed || allEnabled);
  setBtn('btnSvcDisable', !canUse || !installed || !anyEnabled);
  setBtn('btnSvcRun', !canUse || !installed || !anyEnabled);
  setBtn('btnSvcStop', !canUse || !SERVICE.running);
  setBtn('btnSvcUninstall', !canUse || !installed);
  setBtn('btnSvcRefresh', SVC_BUSY);
}

function setServiceBusy(on) {
  if (pageMinimized('workbuddy')) return;
  SVC_BUSY = on;
  const pill = $('svcState');
  if (pill && on) {
    pill.textContent = '处理中…';
    pill.className = 'svc-pill busy';
  }
  Object.keys(SVC_BUTTONS).forEach((key) => {
    if (!on) return;
    const b = $(SVC_BUTTONS[key]);
    if (b) b.disabled = true;
  });
  const refresh = $('btnSvcRefresh');
  if (refresh) refresh.disabled = on;
  if (!on) renderService(SERVICE || {});
}

function resetSvcPending() {
  if (!SVC_PENDING) return;
  const btn = $(SVC_BUTTONS[SVC_PENDING]);
  if (btn) {
    btn.classList.remove('confirm');
    if (btn.dataset.label) {
      btn.textContent = btn.dataset.label;
      delete btn.dataset.label;
    }
  }
  SVC_PENDING = null;
}

function scheduleServicePoll() {
  if (SVC_TIMER != null) clearPageTimer(SVC_TIMER);
  SVC_TIMER = null;
  if (pageMinimized('workbuddy')) return;
  const epoch = PAGE_EPOCH.workbuddy;
  const delay = (SERVICE && SERVICE.running) ? 20000 : 180000;
  SVC_TIMER = setTimeout(() => {
    SVC_TIMER = null;
    if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
    // 页面不可见、或停在 Qoder 页时不做无用查询：每次刷新都要起 PowerShell
    if (document.hidden || CURRENT_PAGE !== 'workbuddy') {
      scheduleServicePoll();
      return;
    }
    refreshService(true).finally(scheduleServicePoll);
  }, delay);
}

function refreshService(silent) {
  if (pageMinimized('workbuddy') || SVC_BUSY || SVC_REFRESHING) return Promise.resolve();
  SVC_REFRESHING = true;
  const epoch = PAGE_EPOCH.workbuddy;
  const seq = ++SVC_REFRESH_SEQ;
  const refreshBtn = $('btnSvcRefresh');
  if (refreshBtn) refreshBtn.disabled = true;
  return call('service_status')
    .then((s) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      if (seq !== SVC_REFRESH_SEQ) return;
      renderService(s);
      if (!silent && s && s.ok === false) {
        appendLog('读取脚本服务状态失败：' + (s.error || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      if (seq !== SVC_REFRESH_SEQ) return;
      renderService({ supported: true, ok: false, error: String(e), tasks: [] });
      appendLog('读取脚本服务状态异常：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.workbuddy) return;
      SVC_REFRESHING = false;
      if (seq === SVC_REFRESH_SEQ) {
        const b = $('btnSvcRefresh');
        if (b) b.disabled = SVC_BUSY;
      }
    });
}

function serviceAction(action) {
  if (SVC_BUSY || pageMinimized('workbuddy')) return;
  const btn = $(SVC_BUTTONS[action]);
  if (!btn) return;
  const epoch = PAGE_EPOCH.workbuddy;
  const label = SVC_ACTION_LABEL[action] || action;

  if (SVC_CONFIRM[action] && SVC_PENDING !== action) {
    resetSvcPending();
    SVC_PENDING = action;
    if (!btn.dataset) btn.dataset = {};
    btn.dataset.label = btn.textContent;
    btn.classList.add('confirm');
    btn.textContent = '确认' + label + '？';
    appendLog('待确认：' + label + '脚本服务（再次点击按钮执行）', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.workbuddy && SVC_PENDING) resetSvcPending();
    }, 8000);
    return;
  }

  resetSvcPending();
  setServiceBusy(true);
  appendLog('脚本服务：' + label + '…', 'cmd');

  call('service_action', action)
    .then((r) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      if (r && r.ok) {
        setServiceAlert('svcAlert', null);
        appendLog('脚本服务：' + (r.message || (label + '完成')), 'ok');
      } else {
        setServiceAlert('svcAlert', r || { ok: false, error: '操作失败' });
        appendLog('脚本服务：' + ((r && (r.error || r.message)) || '操作失败'), 'err');
      }
      if (r && r.status) {
        SVC_REFRESH_SEQ++;          // 丢弃操作前发出的旧状态响应
        renderService(r.status);
      } else {
        return refreshService(true);
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.workbuddy || pageMinimized('workbuddy')) return;
      setServiceAlert('svcAlert', { ok: false, error: '调用后台失败：' + e,
        code: 'ipc-failed' });
      appendLog('脚本服务调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.workbuddy) return;
      SVC_BUSY = false;
      refreshService(true).finally(() => setServiceBusy(false));
    });
}

/* ---------- Qoder CN 监控 ---------- */

const QODER_RESULT_LABEL = {
  OK: '已登录',
  CLAIMED: '已领取',
  ALREADY: '本周期已领取',
  INACTIVE: '当前无活动',
  PENDING: '活动未开放',
  DRY_RUN: '仅预览',
  NO_AUTH: '未登录',
  AUTH_ERROR: '登录态异常',
  AUTH_REJECTED: '需重新登录',
  FORBIDDEN: '无资格',
  NETWORK: '网络异常',
  TIMEOUT: '请求超时',
  ERROR: '查询失败',
};

const QODER_SVC_BUTTONS = {
  install: 'btnQSvcInstall',
  uninstall: 'btnQSvcUninstall',
  enable: 'btnQSvcEnable',
  disable: 'btnQSvcDisable',
  run: 'btnQSvcRun',
  stop: 'btnQSvcStop',
};

let QODER_DATA = null;
let QODER_SERVICE = null;
let QODER_BUSY = false;
let QODER_PENDING = null;
let QODER_LAST_EVENT = null;
let QODER_SVC_BUSY = false;
let QODER_SVC_PENDING = null;
let QODER_SVC_REFRESHING = false;
let QODER_SVC_TIMER = null;
let QODER_SVC_SEQ = 0;

function qoderNum(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function qoderSum(list, key) {
  let total = null;
  list.forEach((item) => {
    const n = qoderNum(item[key]);
    if (n !== null) total = (total || 0) + n;
  });
  return total;
}

function qoderExpiry(value) {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString('zh-CN', { hour12: false });
}

function setQoderDd(index, value, title) {
  const dds = $('qKv') ? $('qKv').querySelectorAll('dd') : [];
  const dd = dds[index];
  if (!dd) return;
  dd.textContent = value == null || value === '' ? '—' : String(value);
  dd.title = title || '';
}

function qoderSetDot(kind, detail, text) {
  return paintSideEvent('qoderDot', 'qoderSideHint',
    { kind, title: detail, text });
}

function renderQoderAccount(status, doctor) {
  if (pageMinimized('qoder')) return;
  const box = $('qoderAccounts');
  if (!box) return;
  const at = $('qoderAccountAt');
  box.innerHTML = '';

  if (!status && !doctor) {
    traeEmpty(box, QODER_DATA && QODER_DATA.error
      ? 'Qoder 账号不可用：' + QODER_DATA.error
      : '尚未读取到 Qoder CN 账号，可点击「刷新监控」重试');
    if (at) at.textContent = '尚未刷新';
    return;
  }

  const account = (doctor && doctor.account) || {};
  const isEnv = !!(doctor && doctor.token_source === 'env');
  const display = account.name
    || (isEnv ? 'Qoder CN 环境变量' : 'Qoder CN 本机账号');
  const subParts = [];
  if (account.id) subParts.push('UID ' + account.id);
  if (account.email_masked) subParts.push(account.email_masked);
  else if (account.phone_masked) subParts.push(account.phone_masked);
  if (isEnv) subParts.push('QODER_TOKEN');
  else if (doctor) subParts.push('桌面端登录态');

  let stateText = '待检测';
  let stateKind = 'warn';
  if (doctor) {
    if (doctor.result === 'OK') {
      stateText = '已登录';
      stateKind = 'ok';
    } else if (doctor.result === 'NO_AUTH') {
      stateText = '未登录';
    } else if (doctor.result === 'AUTH_REJECTED') {
      stateText = '需重新登录';
      stateKind = 'err';
    } else {
      stateText = QODER_RESULT_LABEL[doctor.result] || doctor.result || '登录态异常';
      stateKind = 'err';
    }
  } else if (status && status.result === 'OK') {
    stateText = '已登录';
    stateKind = 'ok';
  }
  if (status && status.result === 'AUTH_REJECTED') {
    stateText = '需重新登录';
    stateKind = 'err';
  }

  const card = document.createElement('article');
  card.className = 'account-card' + (stateKind === 'ok' ? ' active' : '');

  const head = document.createElement('div');
  head.className = 'ta-head';
  const identity = document.createElement('div');
  identity.className = 'ta-identity';
  const name = document.createElement('div');
  name.className = 'ta-name';
  name.textContent = display;
  name.title = display;
  const sub = document.createElement('div');
  sub.className = 'ta-sub';
  sub.textContent = subParts.join(' · ') || 'Qoder CN 本机账号';
  sub.title = sub.textContent;
  identity.append(name, sub);
  head.append(accountAvatarElement(account.avatar_url, display), identity,
    accountStateElement(stateText, stateKind, doctor && doctor.report));
  card.appendChild(head);

  const campaigns = qoderBenefitCampaigns(status);
  const todo = campaigns.filter((c) => c.status === 'CLAIMABLE');
  const claimed = campaigns.filter((c) => c.status === 'CLAIMED');
  const credits = todo.length ? qoderSum(todo, 'credits')
    : (claimed.length ? qoderSum(claimed, 'credits') : null);
  let creditsHint = status ? '当前没有可领取活动' : '尚未查询活动';
  if (todo.length) creditsHint = '本周期可领取 · ' + todo.length + ' 项';
  else if (claimed.length) creditsHint = '本周期已领取 · ' + claimed.length + ' 项';
  else if (status && status.report) creditsHint = status.report;

  const badges = document.createElement('div');
  badges.className = 'ta-badges';
  badges.appendChild(accountRegionBadge(doctor || { region: 'CN' }));
  badges.appendChild(traeBadge(isEnv ? '环境变量' : 'Qoder CN',
    isEnv ? 'warn' : 'member'));
  card.appendChild(badges);

  const metrics = document.createElement('div');
  metrics.className = 'ta-metrics';
  metrics.appendChild(accountMetricElement('可领取 Credits', credits, creditsHint));
  metrics.appendChild(accountMetricElement('令牌到期',
    doctor && doctor.token_expires_at
      ? qoderExpiry(doctor.token_expires_at).split(' ')[0] : '未记录',
    doctor && doctor.token_expires_at
      ? '到期 ' + qoderExpiry(doctor.token_expires_at) : '未读取到令牌到期时间',
    'narrow'));
  metrics.appendChild(accountMetricElement('设备',
    doctor ? (doctor.device_identity ? '已获取' : '未获取') : '—',
    doctor && doctor.device_component
      ? String(doctor.device_component).split(/[\\/]/).pop() : '设备组件未找到',
    'narrow'));
  card.appendChild(metrics);

  const meta = document.createElement('div');
  meta.className = 'ta-meta';
  const source = isEnv ? '环境变量 QODER_TOKEN'
    : (doctor && doctor.auth_dir
      ? String(doctor.auth_dir).split(/[\\/]/).filter(Boolean).pop()
      : '桌面端登录态');
  meta.textContent = '来源 ' + source
    + (QODER_DATA && QODER_DATA.at ? ' · 最近检测 ' + QODER_DATA.at : '');
  meta.title = (doctor && doctor.auth_dir) || source;
  card.appendChild(meta);

  const actions = document.createElement('div');
  actions.className = 'ta-actions';
  const checked = qoderClaimedToday(status);
  actions.appendChild(accountActionButton(checked ? '已签到' : '签到',
    checked ? '本周期已签到，无需重复领取'
      : '领取今日 Qoder Credits（真实写操作，需二次确认）',
    qoderClaim, '', QODER_BUSY || checked));
  actions.appendChild(accountActionButton('刷新', '重新查询 Qoder 账号与活动',
    () => refreshQoder(false), '', QODER_BUSY));
  card.appendChild(actions);

  box.appendChild(card);
  if (at) at.textContent = QODER_DATA && QODER_DATA.at
    ? '最近检测 ' + QODER_DATA.at : '尚未刷新';
}

function renderQoderCards(status, doctor) {
  if (pageMinimized('qoder')) return;
  const campaigns = qoderBenefitCampaigns(status);
  const todo = campaigns.filter((c) => c.status === 'CLAIMABLE');
  const claimed = campaigns.filter((c) => c.status === 'CLAIMED');
  const todoCredits = qoderSum(todo, 'credits');
  const claimedCredits = qoderSum(claimed, 'credits');
  const keys = (list) => list.map((c) => c.campaign || '?').join('、');

  let credits = null;
  let creditsHint = '当前没有可领取活动';
  if (todo.length) {
    credits = todoCredits;
    creditsHint = '本周期可领取 · ' + keys(todo);
  } else if (claimed.length) {
    credits = claimedCredits;
    creditsHint = '本周期已领取 · ' + keys(claimed);
  } else if (status && status.report) {
    creditsHint = status.report;
  }
  setCard('qCredits', 'qCreditsHint', credits, creditsHint);

  const result = status && status.result;
  const stateText = result ? (QODER_RESULT_LABEL[result] || result) : '—';
  let stateHint = (status && status.report) || '等待查询';
  if (todo.length) stateHint = '可领取 ' + todo.length + ' 项';
  else if (claimed.length) stateHint = '本周期已领取 ' + claimed.length + ' 项';
  setCard('qState', 'qStateHint',
    stateText === '已登录' && (todo.length || claimed.length)
      ? (todo.length ? '可领取' : '已领取') : stateText,
    stateHint);

  let tokenText = '—';
  let tokenHint = '等待体检';
  if (doctor) {
    if (doctor.result === 'OK') {
      tokenText = doctor.token_expires_at ? '有效' : '可读取';
      tokenHint = doctor.token_expires_at
        ? '到期 ' + qoderExpiry(doctor.token_expires_at)
        : (doctor.report || '桌面端登录态');
    } else {
      tokenText = QODER_RESULT_LABEL[doctor.result] || doctor.result || '异常';
      tokenHint = doctor.report || '';
    }
  }
  setCard('qToken', 'qTokenHint', tokenText, tokenHint);

  setQoderDd(0, (doctor && doctor.auth_dir) || '—',
    (doctor && doctor.auth_dir) || '');
  setQoderDd(1, doctor && doctor.token_source === 'env'
    ? '环境变量 QODER_TOKEN' : '桌面端登录态');
  setQoderDd(2, doctor ? qoderExpiry(doctor.token_expires_at) : '—');
  setQoderDd(3, doctor && doctor.device_identity ? '已获取' : '未获取');
  setQoderDd(4, doctor && doctor.device_component
    ? String(doctor.device_component).split(/[\\/]/).pop() : '未找到',
    (doctor && doctor.device_component) || '');
  setQoderDd(5, QODER_DATA && QODER_DATA.at ? QODER_DATA.at : '—');
}

function qoderCampaignTag(campaign) {
  if (!campaign.active) return ['非活动期', 'locked'];
  if (campaign.action && campaign.action !== 'CLAIM_BENEFIT')
    return ['非签到活动', 'locked'];
  if (campaign.status === 'CLAIMABLE') return ['可领取', 'buddy'];
  if (campaign.status === 'CLAIMED') return ['已领取', 'claimed'];
  return [campaign.status || '未知', 'locked'];
}

function renderQoderCampaigns(status) {
  if (pageMinimized('qoder')) return;
  const box = $('qCampaigns');
  if (!box) return;
  const campaigns = (status && status.campaigns) || [];
  box.innerHTML = '';
  if (!campaigns.length) {
    box.innerHTML = '<p class="empty">当前没有活动记录（活动可能已结束，或登录态需要刷新）</p>';
    return;
  }

  campaigns.forEach((c) => {
    const el = document.createElement('div');
    el.className = 'qcamp' + (c.action === 'CLAIM_BENEFIT'
      && c.status === 'CLAIMED' ? ' claimed' : '');

    const top = document.createElement('div');
    top.className = 'qcamp-top';

    const key = document.createElement('span');
    key.className = 'qcamp-key';
    key.textContent = c.campaign || '?';

    const reward = document.createElement('span');
    reward.className = 'qcamp-reward';
    reward.textContent = c.credits == null ? '—' : c.credits + ' Credits';

    top.append(key, reward);
    el.appendChild(top);

    const tagRow = document.createElement('div');
    tagRow.className = 'task-top';
    const tagInfo = qoderCampaignTag(c);
    const tag = document.createElement('span');
    tag.className = 'tag ' + tagInfo[1];
    tag.textContent = tagInfo[0];
    tagRow.appendChild(tag);
    el.appendChild(tagRow);

    const meta = document.createElement('p');
    meta.className = 'qcamp-meta';
    const parts = [];
    if (c.action) parts.push(c.action);
    if (c.window) parts.push(c.window);
    parts.push(c.active ? '活动进行中' : '不在领取窗口');
    meta.textContent = parts.join(' · ');
    el.appendChild(meta);

    box.appendChild(el);
  });
}

function appendQoderLog(text, kind) {
  if (pageMinimized('qoder')) return;
  const box = $('qoderLog');
  if (!box) return;
  kind = kind || classify(text);
  const spec = LOG_KINDS[kind] || LOG_KINDS.info;
  const row = document.createElement('div');
  row.className = 'line t-' + kind;

  const ico = document.createElement('span');
  ico.className = 'ico';
  ico.textContent = spec.ico;

  const txt = document.createElement('span');
  txt.className = 'txt';
  txt.textContent = text;

  row.append(ico, txt);
  box.appendChild(row);
  while (box.childElementCount > 400) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function renderQoderLog(log) {
  if (pageMinimized('qoder')) return;
  const box = $('qoderLog');
  if (!box) return;
  box.innerHTML = '';
  const lines = (log && log.lines) || [];
  lines.forEach((line) => appendQoderLog(line));
  const at = $('qoderLogAt');
  if (at) at.textContent = log && log.at ? '最近写入 ' + log.at : '尚无日志';
}

/* Qoder 状态点：绿=登录态可用，黄=已安装未登录，灰=未安装，红=登录态失效。
 * 注意：doctor 只验证「本机有没有可解密的凭据」，Qoder 桌面端没运行也能
 * 通过；所以这里必须同时看后端下发的 desktop.installed——卸载后残留的
 * 凭据不能把灰点画成绿点。唯一例外是显式配置了 QODER_TOKEN。 */
function qoderDotState(status, doctor, healthy, desktop) {
  let kind = '';
  let title = '尚未检测 Qoder 登录态';

  if (healthy) {
    kind = 'ok';
    title = 'Qoder 登录态可读';
  } else if (doctor && doctor.result === 'OK') {
    kind = 'ok';
    title = doctor.report || 'Qoder 登录态可读';
  } else if (doctor && doctor.result === 'NO_AUTH') {
    kind = 'warn';
    const dir = desktopPath('qoder');
    title = '已安装但未登录 Qoder CN' + (dir ? ' · ' + dir : '');
  } else if (doctor && doctor.result === 'AUTH_REJECTED') {
    kind = 'err';
    title = 'Qoder CN 登录态已失效，请重新登录';
  } else if (status && status.result) {
    kind = status.result === 'OK' ? 'ok' : 'warn';
    title = status.report || QODER_RESULT_LABEL[status.result] || status.result;
  }

  if (desktop && desktop.installed === false && desktop.running !== true) {
    // 卸载后残留的登录态仍可能通过 doctor：那是「凭据还在」，不是
    // 「Qoder 可用」。只有用户显式配了 QODER_TOKEN 才算真的能连。
    if (!(doctor && doctor.token_source === 'env')) {
      return { kind: 'off', missing: true,
               title: '本机未检测到 Qoder CN 桌面端（残留登录态不算连接成功）' };
    }
    if (kind === 'ok') {
      return { kind: 'ok', missing: false,
               title: '通过环境变量 QODER_TOKEN 连接 · 本机未安装桌面端' };
    }
  }
  if (kind === 'ok') {
    title += (desktop && desktop.running)
      ? ' · 桌面端运行中'
      : ' · 桌面端未运行，使用已缓存登录态';
  }
  return { kind, missing: false, title };
}

/** 只有 CLAIM_BENEFIT 活动才代表"领积分签到"：VIEW_DETAILS 之类
 *  的活动即使 claimStatus=CLAIMED 也不能算今日已签到。 */
function qoderBenefitCampaigns(status) {
  return ((status && status.campaigns) || [])
    .filter((c) => c && c.action === 'CLAIM_BENEFIT' && c.active);
}

function qoderCampaignSummary(status) {
  const active = qoderBenefitCampaigns(status);
  return {
    active,
    todo: active.filter((c) => c.status === 'CLAIMABLE'),
    claimed: active.filter((c) => c.status === 'CLAIMED'),
  };
}

function qoderClaimed(status) {
  if (!status) return false;
  const result = String(status.result || '').toUpperCase();
  if (result === 'CLAIMED' || result === 'ALREADY') return true;
  const summary = qoderCampaignSummary(status);
  return summary.todo.length === 0 && summary.claimed.length > 0;
}

/** 账号卡片用：当天领取成功过就保持「已签到」。 */
function qoderClaimedToday(status) {
  return qoderClaimed(status)
    || !!(QODER_LAST_EVENT && QODER_LAST_EVENT.kind === 'ok'
          && isToday(QODER_LAST_EVENT.at));
}

const QODER_FAIL_RESULTS = ['AUTH_REJECTED', 'FORBIDDEN', 'NETWORK',
  'TIMEOUT', 'ERROR', 'AUTH_ERROR', 'UNKNOWN'];

/** 侧边栏 Qoder 最新事件：图形和文字来自同一份领取结论。 */
function qoderSideEvent(status, doctor, healthy) {
  if (desktopMissing('qoder') && !(doctor && doctor.token_source === 'env')) {
    return { kind: 'off', text: '未安装',
             title: '本机未检测到 Qoder CN 桌面端（残留登录态不算连接成功）' };
  }

  const result = String((status && status.result) || '').toUpperCase();
  if (result === 'NO_AUTH') {
    return { kind: 'warn', text: '未登录',
             title: (status && status.report) || '已安装但未登录 Qoder CN' };
  }
  if (QODER_FAIL_RESULTS.indexOf(result) >= 0) {
    return { kind: 'err', text: '签到失败，查看日志原因。',
             title: (status && status.report)
               || QODER_RESULT_LABEL[result] || result };
  }

  const summary = qoderCampaignSummary(status);
  if (qoderClaimed(status)) {
    return {
      kind: 'ok',
      text: statusSuccessText(qoderSum(summary.claimed, 'credits')),
      title: (status && status.report) || 'Qoder 本周期已领取',
    };
  }

  // status 查询成功只说明「当前还可领取 / 没有活动」，不能盖掉今天
  // 刚发生的领取失败或成功结论。
  if (QODER_LAST_EVENT && isToday(QODER_LAST_EVENT.at)) {
    if (QODER_LAST_EVENT.kind === 'err'
        || QODER_LAST_EVENT.kind === 'exception'
        || QODER_LAST_EVENT.kind === 'ok') {
      return QODER_LAST_EVENT;
    }
  }

  if (status) {
    if (result === 'INACTIVE') {
      return { kind: 'warn', text: '领取活动未开启。',
               title: status.report || result };
    }
    if (summary.todo.length) {
      return {
        kind: 'warn',
        text: '今日尚未领取，点击签到领取 Credits。',
        title: '可领取：'
          + summary.todo.map((c) => c.campaign || '?').join('、'),
      };
    }
    if (result === 'OK' || result === 'CLAIMED' || result === 'ALREADY') {
      return { kind: 'warn', text: '当前没有可领取活动。',
               title: status.report || '当前没有可领取活动' };
    }
    return { kind: 'exception',
             title: status.report || ('未识别的领取状态：' + result) };
  }

  if (doctor) {
    const dr = String(doctor.result || '').toUpperCase();
    if (dr === 'NO_AUTH') {
      return { kind: 'warn', text: '未登录',
               title: doctor.report || '已安装但未登录 Qoder CN' };
    }
    if (dr === 'AUTH_REJECTED') {
      return { kind: 'err', text: '签到失败，查看日志原因。',
               title: doctor.report || 'Qoder CN 登录态已失效' };
    }
    if (dr === 'OK') {
      return { kind: 'warn', text: '已登录，尚未领取今日 Credits。',
               title: healthy ? 'Qoder 登录态可读' : (doctor.report || 'Qoder 登录态可读') };
    }
    if (dr === 'AUTH_ERROR' || dr === 'ERROR') {
      return { kind: 'exception', title: doctor.report || dr };
    }
    return { kind: 'exception',
             title: doctor.report || ('未识别的登录状态：' + dr) };
  }

  return { kind: 'busy', text: '正在检测…',
           title: '尚未检测 Qoder 登录态' };
}

function qoderSideState(status, doctor, healthy) {
  if (pageMinimized('qoder')) return;
  const event = qoderSideEvent(status, doctor, healthy);
  qoderSetDot(event.kind, event.title, event.text);
}

/** 记录 Qoder 本轮领取结果；当天有效。 */
function recordQoderOutcome(payload, exit, error) {
  const p = payload && typeof payload === 'object' ? payload : {};
  const result = String(p.result || '').toUpperCase();
  const report = p.report || p.error || error || result;
  const at = Date.now();

  if (result === 'NO_AUTH') {
    QODER_LAST_EVENT = { kind: 'warn', text: '未登录', title: report, at };
  } else if (result === 'INACTIVE' || result === 'PENDING') {
    QODER_LAST_EVENT = { kind: 'warn', text: '领取活动未开启。', title: report, at };
  } else if (result === 'CLAIMED' || result === 'ALREADY') {
    QODER_LAST_EVENT = {
      kind: 'ok', text: statusSuccessText(p.credits), title: report, at,
    };
  } else if (QODER_FAIL_RESULTS.indexOf(result) >= 0
             || (exit !== 0 && result !== 'INACTIVE')) {
    QODER_LAST_EVENT = {
      kind: 'err', text: '签到失败，查看日志原因。', title: report, at,
    };
  } else if (result) {
    QODER_LAST_EVENT = { kind: 'exception', title: report || result, at };
  } else {
    QODER_LAST_EVENT = null;
  }
}

function renderQoder(data) {
  if (pageMinimized('qoder')) return;
  QODER_DATA = data || {};
  applyDesktopInfo({ qoder: QODER_DATA.desktop });
  const ok = QODER_DATA.ok !== false;
  const status = QODER_DATA.status || null;
  const doctor = QODER_DATA.doctor || null;

  if (!ok) {
    setCard('qCredits', 'qCreditsHint', '—', '无法读取');
    setCard('qState', 'qStateHint', '不可用',
      QODER_DATA.error || '请检查 qoder_signin.py 是否存在');
    setCard('qToken', 'qTokenHint', '—', '—');
    renderQoderAccount(null, null);
    renderQoderCampaigns(null);
    renderQoderLog(QODER_DATA.log);
    // 监控组件缺失或读取失败都属于异常，统一用蓝圈感叹号；具体原因
    // 放在 title / 日志里，事件文案按需求使用固定兜底句。
    qoderSetDot(QODER_DATA.busy ? 'busy' : 'exception',
      QODER_DATA.busy
        ? '领取正在执行'
        : (QODER_DATA.error || 'Qoder 监控不可用'),
      QODER_DATA.busy ? '正在领取…' : STATUS_DEFAULT_TEXT.exception);
    if (!QODER_DATA.busy) {
      appendQoderLog('Qoder 监控不可用：' + (QODER_DATA.error || '未知错误'), 'err');
    }
    return;
  }

  renderQoderCards(status, doctor);
  renderQoderAccount(status, doctor);
  renderQoderCampaigns(status);
  renderQoderLog(QODER_DATA.log);
  qoderSideState(status, doctor, !!QODER_DATA.healthy);
  if (QODER_DATA.errors && QODER_DATA.errors.length) {
    QODER_DATA.errors.forEach((line) => appendQoderLog(line, 'warn'));
  }
}

function refreshQoder(silent) {
  if (pageMinimized('qoder') || QODER_LOADING) return Promise.resolve();
  QODER_LOADING = true;
  const epoch = PAGE_EPOCH.qoder;
  const btns = [$('btnQoderRefresh'), $('btnQoderAccountRefresh'), $('btnQoderImport')];
  btns.forEach((b) => { if (b) b.disabled = true; });
  if (!QODER_DATA) {
    qoderSetDot('busy', '正在检测 Qoder CN 登录态并同步活动', '正在检测…');
  }
  if (!silent) appendQoderLog('正在读取 Qoder 账号、活动与日志…', 'meta');
  return call('qoder_monitor')
    .then((data) => {
      if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
      QODER_LOADED = true;
      QODER_AT = Date.now();
      renderQoder(data);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
      QODER_LOADED = true;
      QODER_AT = Date.now();
      renderQoder({ ok: false, error: String(e) });
      appendQoderLog('刷新 Qoder 监控失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.qoder) return;
      QODER_LOADING = false;
      btns.forEach((b) => { if (b) b.disabled = false; });
    });
}

/** 重新导入本机 Qoder 账号：重读凭据后刷新账号与活动。 */
function importQoderAccount(btn) {
  if (pageMinimized('qoder') || QODER_LOADING || QODER_BUSY) return;
  const epoch = PAGE_EPOCH.qoder;
  const button = btn || $('btnQoderImport');
  if (button) button.disabled = true;
  appendQoderLog('正在重新导入 Qoder CN 账号并刷新凭据…', 'cmd');
  return call('qoder_import')
    .then((r) => {
      if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
      if (!r || r.ok === false) {
        const reason = (r && (r.report || r.error)) || '未知错误';
        appendQoderLog('导入 Qoder 账号失败：' + reason, 'err');
        qoderSetDot('exception', reason);
      } else {
        appendQoderLog('导入 Qoder 账号：'
          + (r.report || '已重新读取本机登录态'), 'ok');
      }
      return refreshQoder(false);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
      appendQoderLog('导入 Qoder 账号调用失败：' + e, 'err');
      qoderSetDot('exception', String(e));
    })
    .finally(() => {
      if (button) button.disabled = false;
    });
}

function qoderResetClaim() {
  if (!QODER_PENDING) return;
  const { btn, label } = QODER_PENDING;
  if (btn) {
    btn.classList.remove('confirm');
    btn.textContent = label;
  }
  QODER_PENDING = null;
}

function qoderSetClaimBusy(on) {
  if (pageMinimized('qoder')) return;
  QODER_BUSY = on;
  const top = $('btnQoderClaim');
  if (top) top.disabled = on;
  const importer = $('btnQoderImport');
  if (importer) importer.disabled = on;
  const checked = qoderClaimedToday(QODER_DATA && QODER_DATA.status);
  if (typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#qoderAccounts .mini-btn').forEach((b) => {
      if (b.textContent === '签到' || b.textContent === '已签到') {
        b.disabled = on || checked;
      } else {
        b.disabled = on;
      }
    });
  }
}

function qoderClaim(eventOrBtn) {
  if (pageMinimized('qoder') || QODER_BUSY) return;
  const epoch = PAGE_EPOCH.qoder;
  let btn = eventOrBtn;
  if (btn && btn.currentTarget) btn = btn.currentTarget;   // 顶栏按钮的事件对象
  if (!btn) btn = $('btnQoderClaim');
  if (!btn) return;
  const label = btn.id === 'btnQoderClaim' ? '领取今日 Credits'
    : (qoderClaimedToday(QODER_DATA && QODER_DATA.status) ? '已签到' : '签到');
  const confirming = btn.id === 'btnQoderClaim';
  const confirmText = confirming ? '确认领取？点此执行' : '确认签到？点此执行';
  const confirmLog = confirming
    ? '待确认：再次点击「确认领取」会真实调用 Qoder 领取接口'
    : '待确认：再次点击「确认签到」会真实调用 Qoder 领取接口';

  if (!QODER_PENDING || QODER_PENDING.btn !== btn) {
    qoderResetClaim();
    QODER_PENDING = { btn, label };
    btn.classList.add('confirm');
    btn.textContent = confirmText;
    appendQoderLog(confirmLog, 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.qoder) qoderResetClaim();
    }, 8000);
    return;
  }

  qoderResetClaim();
  qoderSetClaimBusy(true);
  qoderSetDot('busy', '', '正在领取…');
  appendQoderLog('正在领取 Qoder 今日 Credits…', 'cmd');
  call('qoder_claim')
    .then((r) => {
      if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
      if (r && !r.ok) {
        qoderSetClaimBusy(false);
        appendQoderLog('领取未启动：' + (r.error || '未知错误'), 'err');
        refreshQoder(true);
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
      qoderSetClaimBusy(false);
      appendQoderLog('领取调用失败：' + e, 'err');
    });
}

function onQoderDone(data) {
  if (pageMinimized('qoder')) return;
  qoderResetClaim();
  qoderSetClaimBusy(false);
  if (data) recordQoderOutcome(data.payload, data.exit, data.error);
  const btn = $('btnQoderClaim');
  if (btn) {
    btn.textContent = '领取今日 Credits';
    btn.classList.remove('confirm');
  }
  if (data && data.payload) {
    const result = data.payload.result || '';
    const report = data.payload.report || result;
    appendQoderLog((QODER_RESULT_LABEL[result] || result || '完成') + '：' + report,
      data.exit === 0 ? 'ok' : 'warn');
  } else if (data && data.error) {
    appendQoderLog('领取异常：' + data.error, 'err');
  }
  if (data && data.log) renderQoderLog(data.log);
  refreshQoder(true);
  refreshQoderService(true);
}

function renderQoderService(s) {
  if (pageMinimized('qoder')) return;
  QODER_SERVICE = s || {};
  const supported = QODER_SERVICE.supported !== false;
  const ok = QODER_SERVICE.ok !== false;
  const tasks = QODER_SERVICE.tasks || [];
  const task = tasks[0] || {};

  const pill = $('qsvcState');
  if (!pill) return;
  let pillText = '未检测';
  let pillKind = '';
  if (!supported) {
    pillText = '仅 Windows';
    pillKind = 'warn';
  } else if (!ok) {
    pillText = '读取失败';
    pillKind = 'err';
  } else if (QODER_SERVICE.running) {
    pillText = '运行中';
    pillKind = 'busy';
  } else if (QODER_SERVICE.installed && QODER_SERVICE.enabled) {
    pillText = '已启用';
    pillKind = 'ok';
  } else if (QODER_SERVICE.installed) {
    pillText = '已停用';
    pillKind = 'warn';
  } else {
    pillText = '未安装';
  }
  pill.textContent = pillText;
  pill.className = 'svc-pill ' + pillKind;

  const summary = $('qsvcSummary');
  if (summary) {
    if (!supported) {
      summary.textContent = 'Qoder 计划任务使用 Windows 任务计划程序，当前平台不支持。';
    } else if (!ok) {
      summary.textContent = '状态读取失败：' + (QODER_SERVICE.error || '未知错误');
    } else if (!QODER_SERVICE.installed) {
      summary.textContent = '尚未安装 QoderDailyCredits。点击「安装 / 修复」创建独立任务；'
        + '它不会改动 WorkBuddy 的两个任务。';
    } else if (QODER_SERVICE.enabled) {
      summary.textContent = 'QoderDailyCredits 已启用'
        + (QODER_SERVICE.next_run ? '，下次运行 ' + QODER_SERVICE.next_run : '') + '。';
    } else {
      summary.textContent = 'QoderDailyCredits 已安装但被停用；点击「启用」恢复自动领取。';
    }
  }

  syncServiceAlert('qsvcAlert', (supported && !ok) ? QODER_SERVICE : null,
    '读取 Qoder 计划任务状态');

  const box = $('qsvcTasks');
  if (box) {
    box.innerHTML = '';
    tasks.forEach((t) => box.appendChild(makeServiceNode(t)));
  }

  const log = $('qsvcLog');
  if (log) {
    if (QODER_SERVICE.log && QODER_SERVICE.log.line) {
      log.textContent = '最近日志 ' + (QODER_SERVICE.log.at || '') + ' · '
        + QODER_SERVICE.log.line;
      log.title = (QODER_SERVICE.log.path || '') + '\n' + QODER_SERVICE.log.line;
    } else {
      log.textContent = '';
      log.title = '';
    }
  }

  let taskText = '—';
  let taskHint = '未检测';
  if (!supported) {
    taskText = '仅 Windows';
    taskHint = '计划任务管理不可用';
  } else if (!ok) {
    taskText = '读取失败';
    taskHint = QODER_SERVICE.error || '';
  } else if (!task.installed) {
    taskText = '未安装';
    taskHint = '点击「安装 / 修复」创建 QoderDailyCredits';
  } else if (task.state === 'Running') {
    taskText = '运行中';
    taskHint = '上次 ' + (task.last_run || '尚未运行');
  } else if (task.enabled) {
    taskText = '已启用';
    taskHint = task.next_run ? '下次 ' + task.next_run : '等待调度';
  } else {
    taskText = '已停用';
    taskHint = '点击「启用」恢复自动领取';
  }
  setCard('qTask', 'qTaskHint', taskText, taskHint);

  const installed = !!QODER_SERVICE.installed_count;
  const anyEnabled = tasks.some((t) => t.installed && t.enabled);
  const canUse = supported && ok && !QODER_SVC_BUSY;

  const setBtn = (id, disabled) => {
    const b = $(id);
    if (b) b.disabled = disabled;
  };
  setBtn('btnQSvcInstall', !canUse);
  setBtn('btnQSvcEnable', !canUse || !installed || !!QODER_SERVICE.enabled);
  setBtn('btnQSvcDisable', !canUse || !installed || !anyEnabled);
  setBtn('btnQSvcRun', !canUse || !installed || !anyEnabled);
  setBtn('btnQSvcStop', !canUse || !QODER_SERVICE.running);
  setBtn('btnQSvcUninstall', !canUse || !installed);
  setBtn('btnQSvcRefresh', QODER_SVC_BUSY);
}

function setQoderServiceBusy(on) {
  if (pageMinimized('qoder')) return;
  QODER_SVC_BUSY = on;
  const pill = $('qsvcState');
  if (pill && on) {
    pill.textContent = '处理中…';
    pill.className = 'svc-pill busy';
  }
  Object.keys(QODER_SVC_BUTTONS).forEach((key) => {
    if (!on) return;
    const b = $(QODER_SVC_BUTTONS[key]);
    if (b) b.disabled = true;
  });
  const refresh = $('btnQSvcRefresh');
  if (refresh) refresh.disabled = on;
  if (!on) renderQoderService(QODER_SERVICE || {});
}

function resetQoderSvcPending() {
  if (!QODER_SVC_PENDING) return;
  const btn = $(QODER_SVC_BUTTONS[QODER_SVC_PENDING]);
  if (btn) {
    btn.classList.remove('confirm');
    if (btn.dataset.label) {
      btn.textContent = btn.dataset.label;
      delete btn.dataset.label;
    }
  }
  QODER_SVC_PENDING = null;
}

function qoderLabel(action) {
  return {
    install: '安装 / 修复',
    uninstall: '卸载',
    enable: '启用',
    disable: '停用',
    run: '立即运行',
    stop: '停止',
  }[action] || action;
}

function qoderServiceAction(action) {
  if (QODER_SVC_BUSY || pageMinimized('qoder')) return;
  const btn = $(QODER_SVC_BUTTONS[action]);
  if (!btn) return;
  const epoch = PAGE_EPOCH.qoder;
  const label = qoderLabel(action);

  if ((action === 'install' || action === 'uninstall')
      && QODER_SVC_PENDING !== action) {
    resetQoderSvcPending();
    QODER_SVC_PENDING = action;
    if (!btn.dataset) btn.dataset = {};
    btn.dataset.label = btn.textContent;
    btn.classList.add('confirm');
    btn.textContent = '确认' + label + '？';
    appendQoderLog('待确认：' + label + ' Qoder 计划任务（再次点击按钮执行）', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.qoder && QODER_SVC_PENDING) resetQoderSvcPending();
    }, 8000);
    return;
  }

  resetQoderSvcPending();
  setQoderServiceBusy(true);
  appendQoderLog('Qoder 计划任务：' + label + '…', 'cmd');
  call('qoder_service_action', action)
    .then((r) => {
      if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
      if (r && r.ok) {
        setServiceAlert('qsvcAlert', null);
        appendQoderLog('Qoder 计划任务：' + (r.message || (label + '完成')), 'ok');
      } else {
        setServiceAlert('qsvcAlert', r || { ok: false, error: '操作失败' });
        appendQoderLog('Qoder 计划任务：'
          + ((r && (r.error || r.message)) || '操作失败'), 'err');
      }
      if (r && r.status) renderQoderService(r.status);
      else return refreshQoderService(true);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
      setServiceAlert('qsvcAlert', { ok: false, error: '调用后台失败：' + e,
        code: 'ipc-failed' });
      appendQoderLog('Qoder 计划任务调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.qoder) return;
      QODER_SVC_BUSY = false;
      refreshQoderService(true).finally(() => setQoderServiceBusy(false));
    });
}

function refreshQoderService(silent) {
  if (pageMinimized('qoder') || QODER_SVC_BUSY || QODER_SVC_REFRESHING) {
    return Promise.resolve();
  }
  QODER_SVC_REFRESHING = true;
  const epoch = PAGE_EPOCH.qoder;
  const seq = ++QODER_SVC_SEQ;
  const btn = $('btnQSvcRefresh');
  if (btn) btn.disabled = true;
  return call('qoder_service_status')
    .then((s) => {
      if (epoch !== PAGE_EPOCH.qoder || seq !== QODER_SVC_SEQ) return;
      if (pageMinimized('qoder')) return;
      renderQoderService(s);
      if (!silent && s && s.ok === false) {
        appendQoderLog('读取 Qoder 计划任务失败：' + (s.error || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.qoder || seq !== QODER_SVC_SEQ) return;
      if (pageMinimized('qoder')) return;
      renderQoderService({ supported: true, ok: false, error: String(e), tasks: [] });
      appendQoderLog('读取 Qoder 计划任务异常：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.qoder) return;
      QODER_SVC_REFRESHING = false;
      if (seq === QODER_SVC_SEQ) {
        const refresh = $('btnQSvcRefresh');
        if (refresh) refresh.disabled = QODER_SVC_BUSY;
      }
    });
}

function scheduleQoderServicePoll() {
  if (QODER_SVC_TIMER) clearPageTimer(QODER_SVC_TIMER);
  QODER_SVC_TIMER = null;
  if (pageMinimized('qoder')) return;
  const epoch = PAGE_EPOCH.qoder;
  const delay = (QODER_SERVICE && QODER_SERVICE.running) ? 20000 : 180000;
  QODER_SVC_TIMER = setTimeout(() => {
    QODER_SVC_TIMER = null;
    if (epoch !== PAGE_EPOCH.qoder || pageMinimized('qoder')) return;
    if (document.hidden || CURRENT_PAGE !== 'qoder') {
      scheduleQoderServicePoll();
      return;
    }
    refreshQoderService(true).finally(scheduleQoderServicePoll);
  }, delay);
}

/* ---------- Trae 多账号监控 ---------- */

const TRAE_RESULT_LABEL = {
  OK: '成功',
  ALREADY: '今日已签到',
  CLAIMED: '签到成功',
  PARTIAL: '部分成功',
  NO_ACCOUNT: '没有账号',
  NO_AUTH: '登录态失效',
  NO_CLIENT: '未找到客户端',
  NO_CHANGE: '没有变化',
  AUTH_ERROR: '登录态异常',
  ERROR: '失败',
};

const TRAE_SVC_BUTTONS = {
  install: 'btnTSvcInstall',
  uninstall: 'btnTSvcUninstall',
  enable: 'btnTSvcEnable',
  disable: 'btnTSvcDisable',
  run: 'btnTSvcRun',
  stop: 'btnTSvcStop',
};

const TRAE_SVC_ACTION_LABEL = {
  install: '安装 / 修复',
  uninstall: '卸载',
  enable: '启用',
  disable: '停用',
  run: '立即运行',
  stop: '停止',
};

const TRAE_SVC_CONFIRM = { install: true, uninstall: true };
const TRAE_OFFSETS = [0, 2, 5, 9, 13];

let TRAE_DATA = null;
let TRAE_SERVICE = null;
let TRAE_BUSY = false;
let TRAE_BUSY_LABEL = '';
let TRAE_PENDING = false;
let TRAE_LAST_EVENT = null;
let TRAE_EDIT_ID = null;
let TRAE_ACCOUNT_PENDING = null;
let TRAE_SVC_BUSY = false;
let TRAE_SVC_PENDING = null;
let TRAE_SVC_REFRESHING = false;
let TRAE_SVC_TIMER = null;
let TRAE_SVC_SEQ = 0;
let TRAE_USAGE_DAYS_SET = false;
let TRAE_EXPIRING = [];
let TRAE_EXPIRING_ACCOUNT = null;

function traeNum(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function traeFmt(value, digits) {
  const n = traeNum(value);
  if (n === null) return '—';
  const places = typeof digits === 'number' ? digits : 2;
  return n.toLocaleString('zh-CN', {
    minimumFractionDigits: 0,
    maximumFractionDigits: places,
  });
}

/**
 * 顶部「剩余积分」只显示整数部分。
 * Windows 文本缩放 140% 时，卡片内容宽约 104px，完整的 3,509.69 需要
 * 约 120px，会被省略号截成 3,50…；4/5 位整数在 30px 字号下仍能完整
 * 显示。完整小数放在悬停提示里，账号卡片继续显示精确值。
 */
function traeFmtWhole(value) {
  const n = traeNum(value);
  if (n === null) return '—';
  return Math.trunc(n).toLocaleString('zh-CN');
}

function traeLocalDate() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
}

function traeTimeText(ms) {
  const n = traeNum(ms);
  if (n === null || n <= 0) return '—';
  const d = new Date(n);
  if (Number.isNaN(d.getTime())) return String(ms);
  return d.toLocaleString('zh-CN', { hour12: false });
}

function traeSetDot(kind, detail, text) {
  return paintSideEvent('traeDot', 'traeSideHint',
    { kind, title: detail, text });
}

function traeActive(data) {
  const source = data || TRAE_DATA || {};
  const accounts = source.accounts || [];
  return accounts.find((a) => a.id === source.active_id) || accounts[0] || null;
}

function traeAccountById(id) {
  const accounts = (TRAE_DATA && TRAE_DATA.accounts) || [];
  return accounts.find((a) => a.id === id) || null;
}

function traeToday() {
  return (TRAE_DATA && TRAE_DATA.history && TRAE_DATA.history.today)
    || traeLocalDate();
}

function traeIsChecked(account, today) {
  if (!account) return false;
  if (account.last_checkin === today) return true;
  const status = account.last_status || {};
  return status.checked_in === true
    && String(status.at || '').slice(0, 10) === today;
}

function traeAccountGain(account, today) {
  if (!account) return 0;
  if (TRAE_DATA && TRAE_DATA.active_id === account.id
      && TRAE_DATA.history
      && TRAE_DATA.history.today === today) {
    return traeNum(TRAE_DATA.history.today_credits) || 0;
  }
  const status = account.last_status || {};
  if (!status.checked_in) return 0;
  let gained = traeNum(status.credits) || 0;
  if (account.is_member) gained += traeNum(status.extra_credits) || 0;
  return gained;
}

function traeSourceLabel(source) {
  if (!source) return '手动添加';
  if (/solo/i.test(source)) return 'TRAE SOLO 客户端';
  if (/trae cn/i.test(source)) return 'Trae CN 客户端';
  if (/trae/i.test(source)) return 'Trae 客户端';
  return source;
}

function traeResultLabel(result) {
  return TRAE_RESULT_LABEL[result] || result || '完成';
}

function traeEmpty(box, text) {
  if (!box) return;
  box.innerHTML = '';
  const p = document.createElement('p');
  p.className = 'empty';
  p.textContent = text;
  box.appendChild(p);
}

function traeBadge(text, kind) {
  const el = document.createElement('span');
  el.className = 'ta-badge' + (kind ? ' ' + kind : '');
  el.textContent = text;
  return el;
}

function accountInitial(value) {
  const text = String(value == null ? '' : value).trim();
  return text ? Array.from(text)[0].toUpperCase() : 'A';
}

function accountAvatarElement(url, display) {
  const el = document.createElement('span');
  el.className = 'ta-avatar';
  const initial = accountInitial(display);
  if (url) {
    const img = document.createElement('img');
    img.alt = '';
    img.loading = 'lazy';
    img.referrerPolicy = 'no-referrer';
    img.src = url;
    img.addEventListener('error', () => {
      img.remove();
      el.textContent = initial;
    });
    el.appendChild(img);
  } else {
    el.textContent = initial;
  }
  return el;
}

function accountStateElement(text, kind, title) {
  const el = document.createElement('span');
  el.className = 'ta-state' + (kind ? ' ' + kind : '');
  el.textContent = text;
  el.title = title || '';
  return el;
}

function accountMetricElement(label, value, hint, cls) {
  const item = document.createElement('div');
  item.className = 'ta-metric' + (cls ? ' ' + cls : '');
  const key = document.createElement('span');
  key.textContent = label;
  const val = document.createElement('b');
  val.textContent = value == null || value === '' ? '—' : String(value);
  val.title = hint || '';
  item.append(key, val);
  return item;
}

function accountRegionInfo(account) {
  const region = String((account && account.region) || '').toUpperCase();
  // 旧缓存可能只有 label / 没有 region；默认按国内展示，避免空区域被
  // 误判成国际后出现「橙色国内」这种自相矛盾的徽标。
  const intl = !!region && region !== 'CN';
  const kind = (account && account.region_kind) || (intl ? 'intl' : 'cn');
  const label = (account && account.region_label) || (intl ? '国际' : '国内');
  return { region, kind, label, host: (account && account.host) || '' };
}

function accountRegionBadge(account) {
  const info = accountRegionInfo(account);
  const el = traeBadge(info.label, 'region-' + info.kind);
  el.title = info.host ? info.label + ' · ' + info.host : info.label;
  return el;
}

function accountActionButton(label, title, onClick, extraClass, disabled) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'mini-btn' + (extraClass ? ' ' + extraClass : '');
  btn.textContent = label;
  btn.title = title || label;
  btn.disabled = !!disabled;
  if (typeof onClick === 'function' && typeof btn.addEventListener === 'function') {
    btn.addEventListener('click', onClick);
  }
  return btn;
}

/* Trae 状态点：绿=账号登录态可用，黄=未配置/部分过期，灰=本机没装，红=全部失效。 */
function traeDotState(data, desktop) {
  if (desktop && desktop.installed === false && desktop.running !== true) {
    return { kind: 'off', missing: true, title: '本机未检测到 Trae 桌面端' };
  }
  if (!data) {
    return { kind: '', missing: false, title: '尚未检测 Trae 登录态' };
  }
  if (data.ok === false) {
    return { kind: 'err', missing: false,
             title: data.error || 'Trae 监控不可用' };
  }
  const accounts = data.accounts || [];
  const enabled = accounts.filter((a) => a.enabled);
  if (!accounts.length) {
    return { kind: 'warn', missing: false, title: '未添加 Trae 账号' };
  }
  if (!enabled.length) {
    return { kind: 'warn', missing: false, title: 'Trae 账号均已停用' };
  }
  const broken = enabled.filter((a) => a.token_expired && !a.has_session);
  if (broken.length === enabled.length) {
    return { kind: 'err', missing: false, title: '全部账号登录态已过期' };
  }
  if (broken.length) {
    return { kind: 'warn', missing: false,
             title: broken.length + ' 个账号登录态已过期' };
  }
  return { kind: 'ok', missing: false,
           title: 'Trae 登录态可用 · ' + enabled.length + ' 个启用账号' };
}

/** 侧边栏 Trae 最新事件：直接反映今日签到进度或最近一次失败。 */
function traeSideEvent() {
  if (desktopMissing('trae')) {
    return { kind: 'off', text: '未安装',
             title: '本机未检测到 Trae 桌面端' };
  }
  const data = TRAE_DATA;
  if (!data) {
    return { kind: 'busy', text: '正在检测…',
             title: '尚未检测 Trae 登录态' };
  }
  if (data.ok === false) {
    return { kind: 'exception',
             title: data.error || 'Trae 监控不可用' };
  }
  if (TRAE_BUSY) {
    return {
      kind: 'busy',
      text: TRAE_BUSY_LABEL ? TRAE_BUSY_LABEL + '…' : '任务执行中…',
      title: TRAE_BUSY_LABEL || 'Trae 任务正在执行',
    };
  }

  const accounts = data.accounts || [];
  const enabled = accounts.filter((a) => a.enabled);
  if (!accounts.length) {
    return { kind: 'warn', text: '未登录',
             title: '尚未导入 Trae 账号' };
  }
  if (!enabled.length) {
    return { kind: 'warn', text: '未登录',
             title: 'Trae 账号均已停用' };
  }

  const history = data.history || null;
  const today = (history && history.today) || traeToday();
  const checked = enabled.filter((a) => traeIsChecked(a, today));
  if (checked.length >= enabled.length) {
    return {
      kind: 'ok',
      text: statusSuccessText(history && history.today_credits),
      title: '今日已签 ' + checked.length + '/' + enabled.length,
    };
  }

  if (TRAE_LAST_EVENT && isToday(TRAE_LAST_EVENT.at)) {
    if (TRAE_LAST_EVENT.kind === 'err'
        || TRAE_LAST_EVENT.kind === 'exception'
        || TRAE_LAST_EVENT.kind === 'ok') {
      return TRAE_LAST_EVENT;
    }
  }

  const broken = enabled.filter((a) => a.token_expired && !a.has_session);
  if (broken.length === enabled.length) {
    return { kind: 'err', text: '签到失败，查看日志原因。',
             title: '全部账号登录态已过期' };
  }
  if (broken.length) {
    return { kind: 'err', text: '签到失败，查看日志原因。',
             title: broken.length + ' 个账号登录态已过期' };
  }
  if (checked.length) {
    return {
      kind: 'warn',
      text: '部分账号尚未签到。',
      title: '今日已签 ' + checked.length + '/' + enabled.length,
    };
  }
  return { kind: 'warn', text: '今日尚未签到，点击一键签到。',
           title: '今日已签 0/' + enabled.length };
}

function traeSideState() {
  if (pageMinimized('trae')) return;
  const event = traeSideEvent();
  traeSetDot(event.kind, event.title, event.text);
}

/** 记录 Trae 一键签到结果；当天有效。 */
function recordTraeOutcome(kind, payload, exit, error) {
  if (pageMinimized('trae') || kind !== 'checkin') return;
  const p = payload && typeof payload === 'object' ? payload : {};
  const result = String(p.result || '').toUpperCase();
  const report = p.report || p.error || error || result;
  const at = Date.now();

  if (result === 'NO_ACCOUNT' || result === 'NO_AUTH' || result === 'NO_CLIENT') {
    TRAE_LAST_EVENT = { kind: 'warn', text: '未登录', title: report, at };
  } else if (result === 'OK' || result === 'ALREADY'
             || result === 'CLAIMED' || result === 'NO_CHANGE') {
    TRAE_LAST_EVENT = {
      kind: 'ok',
      text: statusSuccessText(p.total_gained),
      title: report,
      at,
    };
  } else if (result === 'PARTIAL' || result === 'ERROR'
             || exit !== 0) {
    TRAE_LAST_EVENT = {
      kind: 'err', text: '签到失败，查看日志原因。', title: report, at,
    };
  } else if (result) {
    TRAE_LAST_EVENT = { kind: 'exception', title: report || result, at };
  } else {
    TRAE_LAST_EVENT = null;
  }
}

function renderTraeCards(data) {
  if (pageMinimized('trae')) return;
  const active = traeActive(data);
  const history = data.history || null;
  const accounts = data.accounts || [];
  const enabled = accounts.filter((a) => a.enabled);
  const today = (history && history.today) || traeToday();
  const checked = enabled.filter((a) => traeIsChecked(a, today)).length;

  if (!active) {
    setCard('tToday', 'tTodayHint', '—', '添加账号后显示');
    setCard('tRemaining', 'tRemainingHint', '—', '添加账号后显示');
  } else {
    const todayCredits = history ? history.today_credits : 0;
    setCard('tToday', 'tTodayHint', traeFmt(todayCredits),
      traeIsChecked(active, today) ? '主号今日已签到' : '主号今日未签到');
    const exactRemaining = traeFmt(active.remaining, 4);
    setCard('tRemaining', 'tRemainingHint', traeFmtWhole(active.remaining),
      active.display + (accounts.length > 1 ? ' · 共 ' + accounts.length + ' 个账号' : ''),
      exactRemaining === '—' ? '' : '完整值 ' + exactRemaining);
  }

  setCard('tAccounts', 'tAccountsHint', enabled.length,
    '共 ' + accounts.length + ' 个账号 · 今日已签 ' + checked + ' 个');
}

function renderTraeAccounts(data) {
  if (pageMinimized('trae')) return;
  const box = $('traeAccounts');
  if (!box) return;
  const accounts = data.accounts || [];
  box.innerHTML = '';

  if (!accounts.length) {
    const clients = data.clients || [];
    if (clients.length) {
      const names = clients.map((c) => c.name).join('、');
      traeEmpty(box, '检测到本机客户端（' + names + '），但尚未导入登录态。'
        + '点击「导入账号」，或「添加账号」粘贴 Token / 会话 Cookie。');
    } else {
      traeEmpty(box, '还没有 Trae 账号。安装并登录 Trae 桌面端后可导入账号，'
        + '也可以直接粘贴 Cloud-IDE-JWT Token 或 X-Cloudide-Session。');
    }
    return;
  }

  const today = traeToday();
  accounts.forEach((account) => {
    const checked = traeIsChecked(account, today);
    const status = account.last_status || {};
    const card = document.createElement('article');
    card.className = 'account-card trae-account'
      + (account.active ? ' active' : '')
      + (account.enabled ? '' : ' disabled');

    const head = document.createElement('div');
    head.className = 'ta-head';

    const display = account.display || account.name || 'Trae';
    const avatar = accountAvatarElement(account.avatar_url, display);

    const identity = document.createElement('div');
    identity.className = 'ta-identity';
    const name = document.createElement('div');
    name.className = 'ta-name';
    name.textContent = display;
    name.title = display;
    const sub = document.createElement('div');
    sub.className = 'ta-sub';
    sub.textContent = traeSourceLabel(account.source)
      + (account.mobile_masked ? ' · ' + account.mobile_masked : '');
    identity.append(name, sub);

    let stateText = checked ? '今日已签' : '待签到';
    let stateKind = checked ? 'ok' : 'warn';
    if (!account.enabled) {
      stateText = '已停用';
      stateKind = 'off';
    } else if (status.code !== undefined && status.code !== null && status.code !== 0
               && status.code !== '' && Number(status.code) !== 0) {
      stateText = '登录态异常';
      stateKind = 'err';
    }
    const state = accountStateElement(stateText, stateKind, status.message || '');

    head.append(avatar, identity, state);
    card.appendChild(head);

    const badges = document.createElement('div');
    badges.className = 'ta-badges';
    badges.appendChild(accountRegionBadge(account));
    if (account.active) badges.appendChild(traeBadge('主号', 'main'));
    if (account.is_member) badges.appendChild(traeBadge('会员', 'member'));
    if (account.is_student) badges.appendChild(traeBadge('学生', 'student'));
    if (account.token_expired) {
      badges.appendChild(traeBadge(account.has_session ? 'Token 可续期' : '需重新登录',
        account.has_session ? 'warn' : 'err'));
    }
    if (badges.childElementCount) card.appendChild(badges);

    const metrics = document.createElement('div');
    metrics.className = 'ta-metrics';
    metrics.appendChild(accountMetricElement('剩余积分', traeFmt(account.remaining),
      account.remaining == null ? '尚未刷新剩余积分' : '最近一次查询结果'));
    metrics.appendChild(accountMetricElement('今日获得', '+' + traeFmt(traeAccountGain(account, today)),
      checked ? '来自今日签到记录' : '今日尚未签到'));
    metrics.appendChild(accountMetricElement('Token 到期',
      account.token_expiry ? String(account.token_expiry).slice(0, 10) : '未记录',
      account.token_expiry || 'Token 中没有到期时间', 'narrow'));
    card.appendChild(metrics);

    const meta = document.createElement('div');
    meta.className = 'ta-meta';
    const metaParts = [
      '设备 ' + (account.device_id_masked || '—'),
      '最近签到 ' + (account.last_checkin || '—'),
    ];
    meta.textContent = metaParts.join(' · ');
    card.appendChild(meta);

    const actions = document.createElement('div');
    actions.className = 'ta-actions';
    const addAction = (action, label, title, extraClass, disabled) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'mini-btn' + (extraClass ? ' ' + extraClass : '');
      btn.dataset.traeAction = action;
      btn.dataset.traeId = account.id;
      const armed = TRAE_ACCOUNT_PENDING
        && TRAE_ACCOUNT_PENDING.action === action
        && TRAE_ACCOUNT_PENDING.id === account.id;
      btn.textContent = armed
        ? (action === 'remove' ? '确认删除？'
          : action === 'renew_device' ? '确认换设备？' : '确认签到？')
        : label;
      if (armed) btn.classList.add('confirm');
      btn.title = title || label;
      btn.disabled = !!disabled || TRAE_BUSY;
      actions.appendChild(btn);
      return btn;
    };

    addAction('checkin', checked ? '已签到' : '签到',
      checked ? '今天已经签到' : '立即签到这个账号',
      '', !account.enabled || checked || !account.has_token && !account.has_session);
    addAction('refresh', '刷新', '查询状态、资料和剩余积分');
    if (!account.active) addAction('activate', '设为主号', '切换主号，用于日历与用量统计');
    addAction('edit', '编辑', '修改备注名、会员标记或启用状态');
    addAction('renew_device', '换设备', '重新生成 16 位数字设备号，可能影响服务端风控');
    addAction('toggle', account.enabled ? '停用' : '启用',
      account.enabled ? '保留账号但不再自动签到' : '恢复自动签到');
    addAction('remove', '删除', '从本机删除这个账号（需要二次确认）', 'danger');

    card.appendChild(actions);
    box.appendChild(card);
  });
}

function renderTraeKv(data) {
  if (pageMinimized('trae')) return;
  const kv = $('traeKv');
  if (!kv) return;
  const active = traeActive(data);
  const history = data.history || null;
  const today = (history && history.today) || traeToday();
  const checked = history ? history.today_checked : (active ? traeIsChecked(active, today) : false);
  const rows = [
    checked ? '是' : '否',
    traeFmt(history ? history.today_credits : 0),
    history ? history.streak + ' 天' : '—',
    history ? history.month_signed_days + ' 天' : '—',
    active ? traeFmt(active.remaining) : '—',
    active ? active.display : '—',
  ];
  const dds = kv.querySelectorAll('dd');
  dds.forEach((dd, i) => {
    dd.textContent = rows[i] == null || rows[i] === '' ? '—' : String(rows[i]);
    dd.title = rows[i] == null ? '' : String(rows[i]);
  });
  const at = $('traeCheckinAt');
  if (at) at.textContent = data.at ? '本地记录 · ' + data.at : '尚未查询';
}

function renderTraeCalendar(data) {
  if (pageMinimized('trae')) return;
  const box = $('traeCal');
  if (!box) return;
  const active = traeActive(data);
  const history = data.history || null;
  const at = $('traeCalAt');
  if (!active || !history) {
    traeEmpty(box, '添加账号并签到后显示本月日历');
    if (at) at.textContent = '尚未查询';
    return;
  }

  const today = history.today || traeLocalDate();
  const parts = today.split('-').map(Number);
  const year = parts[0];
  const month = parts[1];
  const first = new Date(year, month - 1, 1);
  const days = new Date(year, month, 0).getDate();
  const lead = first.getDay();
  const rows = Math.ceil((lead + days) / 7);
  const signed = new Set((history.signed_dates || []).map(String));
  const prefix = today.slice(0, 7);

  box.innerHTML = '';
  const head = document.createElement('div');
  head.className = 'cal-head';
  ['日', '一', '二', '三', '四', '五', '六'].forEach((w) => {
    const s = document.createElement('span');
    s.textContent = w;
    head.appendChild(s);
  });
  box.appendChild(head);

  const grid = document.createElement('div');
  grid.className = 'cal-grid';
  grid.style.setProperty('--cal-rows', rows);
  for (let i = 0; i < lead; i++) grid.appendChild(document.createElement('i'));
  const pad = (n) => String(n).padStart(2, '0');
  for (let d = 1; d <= days; d++) {
    const iso = year + '-' + pad(month) + '-' + pad(d);
    const cell = document.createElement('div');
    cell.className = 'cal-day';
    cell.textContent = d;
    if (signed.has(iso)) cell.classList.add('on');
    if (iso === today) cell.classList.add('today');
    if (iso > today) cell.classList.add('future');
    cell.title = iso + (signed.has(iso) ? ' · 已签到' : ' · 未签到');
    grid.appendChild(cell);
  }
  box.appendChild(grid);

  const foot = document.createElement('div');
  foot.className = 'cal-foot';
  const legend = document.createElement('span');
  legend.className = 'cal-legend';
  const dot = document.createElement('b');
  dot.className = 'on';
  legend.append(dot, '已签到');
  const count = document.createElement('span');
  const monthCount = (history.signed_dates || [])
    .filter((s) => String(s).startsWith(prefix)).length;
  count.textContent = '本月 ' + monthCount + ' 天 · 连签 ' + (history.streak || 0) + ' 天';
  const week = document.createElement('span');
  week.className = 'weekdots';
  (history.week_progress || []).forEach((on, i) => {
    const b = document.createElement('b');
    if (on) b.classList.add('on');
    b.title = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][i];
    week.appendChild(b);
  });
  foot.append(legend, count, week);
  box.appendChild(foot);
  if (at) at.textContent = active.display + ' · ' + today;
}

function traeTable(headers, rows, emptyText) {
  const wrap = document.createElement('div');
  wrap.className = 'trae-table-wrap';
  if (!rows.length) {
    const p = document.createElement('p');
    p.className = 'empty';
    p.textContent = emptyText;
    wrap.appendChild(p);
    return wrap;
  }

  const table = document.createElement('table');
  table.className = 'trae-table';
  const thead = document.createElement('thead');
  const tr = document.createElement('tr');
  headers.forEach((text) => {
    const th = document.createElement('th');
    th.textContent = text;
    tr.appendChild(th);
  });
  thead.appendChild(tr);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  rows.forEach((row) => {
    const bodyRow = document.createElement('tr');
    row.forEach((value, index) => {
      const td = document.createElement('td');
      const cell = value && typeof value === 'object' ? value : { text: value };
      td.textContent = cell.text == null || cell.text === '' ? '—' : String(cell.text);
      if (cell.title) td.title = cell.title;
      if (cell.cls) td.className = cell.cls;
      if (index === row.length - 1 && cell.ellipsis) td.classList.add('ellipsis');
      bodyRow.appendChild(td);
    });
    tbody.appendChild(bodyRow);
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
  return wrap;
}

function renderTraeHistory(data) {
  if (pageMinimized('trae')) return;
  const box = $('traeHistory');
  if (!box) return;
  const active = traeActive(data);
  const history = data.history || null;
  const records = (history && history.records) || [];
  const at = $('traeHistoryAt');

  if (!active) {
    traeEmpty(box, '签到成功后会自动写入 SQLite 历史');
    if (at) at.textContent = '尚无记录';
    return;
  }
  if (!records.length) {
    traeEmpty(box, '主号还没有签到记录。第一次签到成功后会写入本地 SQLite。');
    if (at) at.textContent = active.display + ' · 尚无记录';
    return;
  }

  box.innerHTML = '';
  records.forEach((record) => {
    const row = document.createElement('div');
    row.className = 'trae-hist-row';
    const date = document.createElement('span');
    date.className = 'trae-hist-date';
    date.textContent = (record.date || '—') + ' ' + (record.time || '');
    const name = document.createElement('span');
    name.className = 'trae-hist-name';
    name.textContent = record.account_name || active.display;
    name.title = name.textContent;
    if (record.is_member) {
      const member = document.createElement('small');
      member.textContent = '会员';
      name.appendChild(member);
    }
    const credit = document.createElement('span');
    credit.className = 'trae-hist-credit';
    credit.textContent = '+' + traeFmt(record.credits);
    row.append(date, name, credit);
    box.appendChild(row);
  });
  if (at) at.textContent = active.display + ' · ' + records.length + ' 条';
}

function renderTraeUsage(data) {
  if (pageMinimized('trae')) return;
  const active = traeActive(data);
  const usage = data.usage || null;
  const summary = $('traeUsageSummary');
  const models = $('traeModels');
  const sessions = $('traeSessions');
  const at = $('traeUsageAt');
  const expiring = $('traeExpiring');
  if (!summary || !models || !sessions) return;

  if (!active) {
    TRAE_EXPIRING = [];
    TRAE_EXPIRING_ACCOUNT = null;
  } else if (TRAE_EXPIRING_ACCOUNT && TRAE_EXPIRING_ACCOUNT !== active.id) {
    TRAE_EXPIRING = [];
    TRAE_EXPIRING_ACCOUNT = null;
  }
  if (active && usage && Array.isArray(usage.expiring)) {
    TRAE_EXPIRING = usage.expiring;
    TRAE_EXPIRING_ACCOUNT = active.id;
  }

  if (!active) {
    traeEmpty(summary, '添加 Trae 账号后显示用量');
    models.innerHTML = '';
    sessions.innerHTML = '';
    if (expiring) {
      expiring.textContent = '';
      expiring.className = 'trae-expiring';
    }
    if (at) at.textContent = '尚未同步';
    return;
  }

  if (!TRAE_USAGE_DAYS_SET && usage && usage.days) {
    const select = $('traeUsageDays');
    if (select) select.value = String(usage.days);
  }

  summary.innerHTML = '';
  if (!usage || !usage.has_data) {
    traeEmpty(summary, '本地还没有用量记录。选择天数后点击「同步用量」，'
      + '会从 Trae 拉取主号的会话、Token 与缓存命中数据。');
    models.innerHTML = '';
    sessions.innerHTML = '';
  } else {
    const stats = [
      ['会话数', traeFmt(usage.sessions_count, 0), '近 ' + usage.days + ' 天'],
      ['消耗积分', traeFmt(usage.credits), 'Credits'],
      ['输入 Token', traeFmt(usage.input_token, 0), '含缓存读取'],
      ['输出 Token', traeFmt(usage.output_token, 0), '模型生成'],
      ['缓存命中', traeFmt(usage.cache_rate, 1) + '%', '只读缓存占比'],
    ];
    stats.forEach(([label, value, hint]) => {
      const item = document.createElement('div');
      item.className = 'trae-stat';
      const key = document.createElement('span');
      key.textContent = label;
      const val = document.createElement('b');
      val.textContent = value;
      const note = document.createElement('small');
      note.textContent = hint;
      item.append(key, val, note);
      summary.appendChild(item);
    });

    const modelRows = (usage.models || []).map((m) => ([
      m.model || '未知模型',
      traeFmt(m.sessions, 0),
      traeFmt(m.credits),
      traeFmt(m.input_token, 0),
      traeFmt(m.output_token, 0),
      traeFmt(m.cache_read_token, 0),
    ]));
    models.innerHTML = '';
    const modelsTitle = document.createElement('h3');
    modelsTitle.className = 'trae-table-title';
    modelsTitle.textContent = '按模型';
    models.appendChild(modelsTitle);
    models.appendChild(traeTable(
      ['模型', '会话', '积分', '输入', '输出', '缓存读'],
      modelRows, '近 ' + usage.days + ' 天没有模型用量'));

    const sessionRows = (usage.sessions || []).map((s) => ([
      traeTimeText(s.usage_time),
      s.model || '—',
      traeFmt(s.credits),
      traeFmt(s.input_token, 0) + ' / ' + traeFmt(s.output_token, 0),
      {
        text: s.preview || '—',
        title: s.preview || '',
        ellipsis: true,
      },
    ]));
    sessions.innerHTML = '';
    const sessionsTitle = document.createElement('h3');
    sessionsTitle.className = 'trae-table-title';
    sessionsTitle.textContent = '最近会话';
    sessions.appendChild(sessionsTitle);
    sessions.appendChild(traeTable(
      ['时间', '模型', '积分', '输入 / 输出', '摘要'],
      sessionRows, '近 ' + usage.days + ' 天没有会话记录'));
  }

  if (at) {
    at.textContent = usage && usage.at
      ? (usage.account && usage.account.name ? usage.account.name + ' · ' : '')
        + usage.at
      : (active.last_usage_at ? '本地缓存 · 最近同步 ' + active.last_usage_at : '尚未同步');
  }

  if (expiring) {
    expiring.className = 'trae-expiring';
    expiring.innerHTML = '';
    if (!TRAE_EXPIRING.length) {
      expiring.textContent = '近期没有即将过期的积分包。';
    } else {
      const label = document.createElement('b');
      label.textContent = '即将过期：';
      expiring.appendChild(label);
      TRAE_EXPIRING.forEach((item, index) => {
        if (index) expiring.appendChild(document.createTextNode('；'));
        const span = document.createElement('span');
        const when = traeTimeText(item.expire_time);
        span.textContent = (item.name || '积分包') + ' '
          + traeFmt(item.credits) + ' 分 · ' + when
          + (item.expired ? '（已过期）' : '');
        span.className = item.expired ? 'expired' : 'soon';
        expiring.appendChild(span);
      });
    }
  }
}

function appendTraeLog(text, kind) {
  if (pageMinimized('trae')) return;
  const box = $('traeLog');
  if (!box) return;
  kind = kind || classify(text);
  const spec = LOG_KINDS[kind] || LOG_KINDS.info;
  const row = document.createElement('div');
  row.className = 'line t-' + kind;

  const ico = document.createElement('span');
  ico.className = 'ico';
  ico.textContent = spec.ico;

  const txt = document.createElement('span');
  txt.className = 'txt';
  txt.textContent = text;

  row.append(ico, txt);
  box.appendChild(row);
  while (box.childElementCount > 400) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function renderTraeLog(log) {
  if (pageMinimized('trae')) return;
  const box = $('traeLog');
  if (!box) return;
  box.innerHTML = '';
  ((log && log.lines) || []).forEach((line) => appendTraeLog(line));
  const at = $('traeLogAt');
  if (at) at.textContent = log && log.at ? '最近写入 ' + log.at : '尚无日志';
}

function renderTrae(data) {
  if (pageMinimized('trae')) return;
  TRAE_DATA = data || {};
  applyDesktopInfo({ trae: TRAE_DATA.desktop });
  const ok = TRAE_DATA.ok !== false;

  if (!ok) {
    setCard('tToday', 'tTodayHint', '—', '无法读取');
    setCard('tRemaining', 'tRemainingHint', '—', '无法读取');
    setCard('tAccounts', 'tAccountsHint', '—', '无法读取');
    traeSideState();
    traeEmpty($('traeAccounts'),
      'Trae 监控不可用：' + (TRAE_DATA.error || '未知错误'));
    traeEmpty($('traeCal'), 'Trae 监控不可用');
    traeEmpty($('traeUsageSummary'), 'Trae 监控不可用');
    traeEmpty($('traeHistory'), 'Trae 监控不可用');
    const models = $('traeModels');
    if (models) models.innerHTML = '';
    const sessions = $('traeSessions');
    if (sessions) sessions.innerHTML = '';
    const expiring = $('traeExpiring');
    if (expiring) expiring.textContent = '';
    renderTraeLog(TRAE_DATA.log);
    if (!TRAE_DATA.busy && TRAE_DATA.error) {
      appendTraeLog('Trae 监控不可用：' + TRAE_DATA.error, 'err');
    }
    setTraeAvailability(false);
    return;
  }

  const active = traeActive(TRAE_DATA);
  const history = TRAE_DATA.history || null;
  renderTraeCards(TRAE_DATA);
  renderTraeAccounts(TRAE_DATA);
  renderTraeKv(TRAE_DATA);
  renderTraeCalendar(TRAE_DATA);
  renderTraeHistory(TRAE_DATA);
  renderTraeUsage(TRAE_DATA);
  renderTraeLog(TRAE_DATA.log);

  const select = $('traeUsageDays');
  const settings = TRAE_DATA.settings || {};
  if (select && !TRAE_USAGE_DAYS_SET) {
    select.value = String((history && history.days) || (TRAE_DATA.usage && TRAE_DATA.usage.days)
      || settings.usage_days || 7);
  }
  const accountsAt = $('traeAccountsAt');
  if (accountsAt) {
    accountsAt.textContent = TRAE_DATA.at
      ? '刷新于 ' + TRAE_DATA.at
      : '尚未刷新';
  }
  const hint = $('traeHint');
  if (hint) {
    hint.textContent = '刷新监控只读；一键签到与账号操作会真实改动本地账号或服务端签到状态。'
      + (active ? ' 当前主号：' + active.display : '');
    hint.title = TRAE_DATA.data_dir ? '数据目录：' + TRAE_DATA.data_dir : '';
  }

  setTraeAvailability(true);
  if (TRAE_DATA.busy) {
    TRAE_BUSY = true;
    TRAE_BUSY_LABEL = '任务执行中';
    setTraeBusy(true, TRAE_BUSY_LABEL);
  }
  traeSideState();
}

function refreshTrae(silent) {
  if (pageMinimized('trae') || TRAE_LOADING) return Promise.resolve();
  TRAE_LOADING = true;
  const epoch = PAGE_EPOCH.trae;
  const btn = $('btnTraeRefresh');
  if (btn) btn.disabled = true;
  if (!TRAE_DATA) {
    traeSetDot('busy', '正在检测 Trae 本机登录态并同步账号', '正在检测…');
  }
  if (!silent) appendTraeLog('正在读取 Trae 账号、签到历史、用量与日志…', 'meta');
  return call('trae_monitor')
    .then((data) => {
      if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
      if (data && data.busy && TRAE_DATA && !(data.accounts || []).length) {
        TRAE_DATA.log = data.log || TRAE_DATA.log;
        TRAE_DATA.busy = true;
        renderTraeLog(TRAE_DATA.log);
        traeSideState();
        return;
      }
      TRAE_LOADED = true;
      TRAE_AT = Date.now();
      renderTrae(data);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
      TRAE_LOADED = true;
      TRAE_AT = Date.now();
      renderTrae({ ok: false, error: String(e), log: null });
      appendTraeLog('刷新 Trae 监控失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.trae) return;
      TRAE_LOADING = false;
      if (btn) btn.disabled = false;
    });
}

function setTraeAvailability(on) {
  if (pageMinimized('trae')) return;
  const ids = ['btnTraeCheckin', 'btnTraeImport', 'btnTraeAdd',
    'btnTraeSettings', 'btnTraeAccountsRefresh', 'btnTraeUsage'];
  ids.forEach((id) => {
    const btn = $(id);
    if (btn) btn.disabled = !on;
  });
  if (!on && typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#traeAccounts [data-trae-action]').forEach((b) => {
      b.disabled = true;
    });
  }
}

function setTraeBusy(on, label) {
  if (pageMinimized('trae')) return;
  TRAE_BUSY = !!on;
  TRAE_BUSY_LABEL = on ? (label || '处理中') : '';
  const ids = ['btnTraeCheckin', 'btnTraeImport', 'btnTraeAdd',
    'btnTraeSettings', 'btnTraeAccountsRefresh', 'btnTraeUsage'];
  const available = !!(TRAE_DATA && TRAE_DATA.ok !== false);
  ids.forEach((id) => {
    const btn = $(id);
    if (btn) btn.disabled = !available || on;
  });
  if (typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#traeAccounts [data-trae-action]').forEach((b) => {
      b.disabled = on;
    });
  }
  if (on) traeSetDot('busy', TRAE_BUSY_LABEL || 'Trae 任务正在执行',
    (TRAE_BUSY_LABEL || '任务执行中') + '…');
  else traeSideState();
}

function traeResetCheckin() {
  if (!TRAE_PENDING) return;
  const btn = $('btnTraeCheckin');
  if (btn) {
    btn.classList.remove('confirm');
    btn.textContent = '一键签到';
  }
  TRAE_PENDING = false;
}

function traeCheckin() {
  if (pageMinimized('trae') || TRAE_BUSY) return;
  const epoch = PAGE_EPOCH.trae;
  const btn = $('btnTraeCheckin');
  if (!TRAE_PENDING) {
    TRAE_PENDING = true;
    if (btn) {
      btn.classList.add('confirm');
      btn.textContent = '确认签到？点此执行';
    }
    appendTraeLog('待确认：再次点击会真实调用 Trae 签到接口，逐个账号签到', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.trae) traeResetCheckin();
    }, 8000);
    return;
  }
  traeResetCheckin();
  startTraeTask('checkin', null);
}

function startTraeTask(kind, accountId, days) {
  if (pageMinimized('trae') || TRAE_BUSY) return;
  const epoch = PAGE_EPOCH.trae;
  const labels = {
    checkin: '正在签到',
    refresh: '正在刷新账号状态',
    usage: '正在同步用量',
    import: '正在导入账号',
  };
  const label = labels[kind] || kind;
  setTraeBusy(true, label + '…');
  appendTraeLog(label + '…', 'cmd');

  let request;
  if (kind === 'checkin') request = call('trae_checkin', accountId || null);
  else if (kind === 'refresh') request = call('trae_refresh', accountId || null);
  else if (kind === 'usage') request = call('trae_usage', accountId || null, days || null);
  else if (kind === 'import') request = call('trae_import');
  else request = Promise.reject(new Error('未知操作：' + kind));

  return request
    .then((r) => {
      if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
      if (r && r.ok === false) {
        setTraeBusy(false);
        appendTraeLog('未能启动：' + (r.error || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
      setTraeBusy(false);
      appendTraeLog(label + '调用失败：' + e, 'err');
    });
}

function traeRefreshAccounts() {
  if (pageMinimized('trae')) return;
  if (!(TRAE_DATA && (TRAE_DATA.accounts || []).length)) {
    appendTraeLog('还没有 Trae 账号，请先导入账号或添加账号', 'warn');
    return;
  }
  startTraeTask('refresh', null);
}

function traeImport() {
  if (pageMinimized('trae')) return;
  startTraeTask('import', null);
}

function traeSyncUsage() {
  if (pageMinimized('trae')) return;
  if (!(TRAE_DATA && (TRAE_DATA.accounts || []).length)) {
    appendTraeLog('还没有 Trae 账号，无法同步用量', 'warn');
    return;
  }
  const select = $('traeUsageDays');
  const days = select ? Number(select.value) : 7;
  const active = traeActive(TRAE_DATA);
  if (!active) return;
  startTraeTask('usage', active.id, Number.isFinite(days) ? days : null);
}

function resetTraeAccountPending() {
  if (!TRAE_ACCOUNT_PENDING) return;
  TRAE_ACCOUNT_PENDING = null;
  if (TRAE_DATA) renderTraeAccounts(TRAE_DATA);
}

function traeAccountAction(action, id) {
  if (pageMinimized('trae') || TRAE_BUSY) return;
  const epoch = PAGE_EPOCH.trae;
  const account = traeAccountById(id);
  if (!account) return;

  if (action === 'edit') {
    openTraeAccountDialog(account);
    return;
  }
  if (action === 'refresh') {
    startTraeTask('refresh', id);
    return;
  }
  if (action === 'checkin' || action === 'remove'
      || action === 'renew_device') {
    if (!TRAE_ACCOUNT_PENDING
        || TRAE_ACCOUNT_PENDING.action !== action
        || TRAE_ACCOUNT_PENDING.id !== id) {
      TRAE_ACCOUNT_PENDING = { action, id };
      renderTraeAccounts(TRAE_DATA);
      appendTraeLog('待确认：再次点击「'
        + (action === 'remove' ? '确认删除'
          : action === 'renew_device' ? '确认换设备' : '确认签到')
        + '」会修改本地 Trae 账号或服务端签到状态', 'warn');
      setTimeout(() => {
        if (epoch === PAGE_EPOCH.trae) resetTraeAccountPending();
      }, 8000);
      return;
    }
    TRAE_ACCOUNT_PENDING = null;
  }
  if (action === 'checkin') {
    startTraeTask('checkin', id);
    return;
  }

  let actionName = action;
  let payload = null;
  if (action === 'toggle') {
    actionName = 'update';
    payload = { enabled: !account.enabled };
  }
  if (action === 'activate') actionName = 'activate';

  setTraeBusy(true, '正在保存账号设置…');
  call('trae_account_action', actionName, id, payload)
    .then((r) => {
      if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
      if (r && r.ok) {
        appendTraeLog('账号「' + (account.display || '') + '」：'
          + (r.report || '操作完成'), 'ok');
      } else {
        appendTraeLog('账号操作失败：' + ((r && (r.error || r.report)) || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
      appendTraeLog('账号操作调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.trae) return;
      setTraeBusy(false);
      refreshTrae(true);
    });
}

function onTraeDone(data) {
  if (pageMinimized('trae')) return;
  const kind = data && data.kind ? data.kind : '';
  const payload = data && data.payload ? data.payload : null;
  recordTraeOutcome(kind, payload, data && data.exit, data && data.error);
  setTraeBusy(false);
  traeResetCheckin();

  if (payload && kind === 'usage' && Array.isArray(payload.expiring)) {
    TRAE_EXPIRING = payload.expiring;
    TRAE_EXPIRING_ACCOUNT = payload.account && payload.account.id
      ? payload.account.id : null;
  }

  if (payload) {
    const result = payload.result || payload.report || '完成';
    const text = (TRAE_RESULT_LABEL[result] || result) + '：'
      + (payload.report || payload.message || '');
    appendTraeLog(text, data.exit === 0 ? 'ok' : 'warn');
    if (kind === 'import' && (payload.added !== undefined || payload.updated !== undefined)) {
      appendTraeLog('本机导入：新增 ' + (payload.added || 0)
        + ' 个，更新 ' + (payload.updated || 0) + ' 个', 'meta');
    }
    (payload.accounts || []).forEach((row) => {
      if (!row || typeof row !== 'object') return;
      const mark = row.ok ? '✔' : '✖';
      const gained = row.gained ? ' +' + row.gained : '';
      const remaining = row.remaining !== undefined && row.remaining !== null
        ? '（剩余 ' + row.remaining + '）' : '';
      appendTraeLog('  ' + mark + ' ' + (row.name || '账号') + gained
        + remaining + ' ' + (row.message || ''), row.ok ? 'ok' : 'warn');
    });
  } else if (data && data.error) {
    appendTraeLog('Trae 操作异常：' + data.error, 'err');
  }

  if (data && data.log) renderTraeLog(data.log);
  refreshTrae(true);
  refreshTraeService(true).finally(scheduleTraeServicePoll);
}

function renderTraeService(s) {
  if (pageMinimized('trae')) return;
  TRAE_SERVICE = s || {};
  const supported = TRAE_SERVICE.supported !== false;
  const ok = TRAE_SERVICE.ok !== false;
  const tasks = TRAE_SERVICE.tasks || [];
  const task = tasks[0] || {};

  const pill = $('tsvcState');
  if (!pill) return;
  let pillText = '未检测';
  let pillKind = '';
  if (!supported) {
    pillText = '仅 Windows';
    pillKind = 'warn';
  } else if (!ok) {
    pillText = '读取失败';
    pillKind = 'err';
  } else if (TRAE_SERVICE.running) {
    pillText = '运行中';
    pillKind = 'busy';
  } else if (TRAE_SERVICE.installed && TRAE_SERVICE.enabled) {
    pillText = '已启用';
    pillKind = 'ok';
  } else if (TRAE_SERVICE.installed) {
    pillText = '已停用';
    pillKind = 'warn';
  } else {
    pillText = '未安装';
  }
  pill.textContent = pillText;
  pill.className = 'svc-pill ' + pillKind;

  const summary = $('tsvcSummary');
  const autoTime = (TRAE_DATA && TRAE_DATA.settings && TRAE_DATA.settings.auto_time) || '08:05';
  if (summary) {
    if (!supported) {
      summary.textContent = 'Trae 计划任务使用 Windows 任务计划程序，当前平台不支持。';
    } else if (!ok) {
      summary.textContent = '状态读取失败：' + (TRAE_SERVICE.error || '未知错误');
    } else if (!TRAE_SERVICE.installed) {
      summary.textContent = '尚未安装 TraeDailyCheckin。点击「安装 / 修复」创建独立任务，'
        + '默认从 ' + autoTime + ' 起每天运行 5 次；不会改动 WorkBuddy / Qoder 的任务。';
    } else if (TRAE_SERVICE.enabled) {
      summary.textContent = 'TraeDailyCheckin 已启用'
        + (TRAE_SERVICE.next_run ? '，下次运行 ' + TRAE_SERVICE.next_run : '')
        + '。';
    } else {
      summary.textContent = 'TraeDailyCheckin 已安装但被停用；点击「启用」恢复自动签到。';
    }
  }

  const box = $('tsvcTasks');
  if (box) {
    box.innerHTML = '';
    tasks.forEach((t) => box.appendChild(makeServiceNode(t)));
  }

  const log = $('tsvcLog');
  if (log) {
    if (TRAE_SERVICE.log && TRAE_SERVICE.log.line) {
      log.textContent = '最近日志 ' + (TRAE_SERVICE.log.at || '') + ' · '
        + TRAE_SERVICE.log.line;
      log.title = (TRAE_SERVICE.log.path || '') + '\n' + TRAE_SERVICE.log.line;
    } else {
      log.textContent = '';
      log.title = '';
    }
  }

  syncServiceAlert('tsvcAlert', (supported && !ok) ? TRAE_SERVICE : null,
    '读取 Trae 计划任务状态');

  let taskText = '—';
  let taskHint = '未检测';
  if (!supported) {
    taskText = '仅 Windows';
    taskHint = '计划任务管理不可用';
  } else if (!ok) {
    taskText = '读取失败';
    taskHint = TRAE_SERVICE.error || '';
  } else if (!task.installed) {
    taskText = '未安装';
    taskHint = '点击「安装 / 修复」创建 TraeDailyCheckin';
  } else if (task.state === 'Running') {
    taskText = '运行中';
    taskHint = '上次 ' + (task.last_run || '尚未运行');
  } else if (task.enabled) {
    taskText = '已启用';
    taskHint = task.next_run ? '下次 ' + task.next_run : '等待调度';
  } else {
    taskText = '已停用';
    taskHint = '点击「启用」恢复自动签到';
  }
  setCard('tTask', 'tTaskHint', taskText, taskHint);
  if (TRAE_DATA) traeSideState();

  const installed = !!TRAE_SERVICE.installed_count;
  const anyEnabled = tasks.some((t) => t.installed && t.enabled);
  const canUse = supported && ok && !TRAE_SVC_BUSY;

  const setBtn = (id, disabled) => {
    const b = $(id);
    if (b) b.disabled = disabled;
  };
  setBtn('btnTSvcInstall', !canUse);
  setBtn('btnTSvcEnable', !canUse || !installed || !!TRAE_SERVICE.enabled);
  setBtn('btnTSvcDisable', !canUse || !installed || !anyEnabled);
  setBtn('btnTSvcRun', !canUse || !installed || !anyEnabled);
  setBtn('btnTSvcStop', !canUse || !TRAE_SERVICE.running);
  setBtn('btnTSvcUninstall', !canUse || !installed);
  setBtn('btnTSvcRefresh', TRAE_SVC_BUSY);
}

function setTraeServiceBusy(on) {
  if (pageMinimized('trae')) return;
  TRAE_SVC_BUSY = on;
  const pill = $('tsvcState');
  if (pill && on) {
    pill.textContent = '处理中…';
    pill.className = 'svc-pill busy';
  }
  Object.keys(TRAE_SVC_BUTTONS).forEach((key) => {
    if (!on) return;
    const b = $(TRAE_SVC_BUTTONS[key]);
    if (b) b.disabled = true;
  });
  const refresh = $('btnTSvcRefresh');
  if (refresh) refresh.disabled = on;
  if (!on) renderTraeService(TRAE_SERVICE || {});
}

function resetTraeSvcPending() {
  if (!TRAE_SVC_PENDING) return;
  const btn = $(TRAE_SVC_BUTTONS[TRAE_SVC_PENDING]);
  if (btn) {
    btn.classList.remove('confirm');
    if (btn.dataset.label) {
      btn.textContent = btn.dataset.label;
      delete btn.dataset.label;
    }
  }
  TRAE_SVC_PENDING = null;
}

function traeServiceAction(action) {
  if (TRAE_SVC_BUSY || pageMinimized('trae')) return;
  const btn = $(TRAE_SVC_BUTTONS[action]);
  if (!btn) return;
  const epoch = PAGE_EPOCH.trae;
  const label = TRAE_SVC_ACTION_LABEL[action] || action;

  if (TRAE_SVC_CONFIRM[action] && TRAE_SVC_PENDING !== action) {
    resetTraeSvcPending();
    TRAE_SVC_PENDING = action;
    if (!btn.dataset) btn.dataset = {};
    btn.dataset.label = btn.textContent;
    btn.classList.add('confirm');
    btn.textContent = '确认' + label + '？';
    appendTraeLog('待确认：' + label + ' Trae 计划任务（再次点击按钮执行）', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.trae && TRAE_SVC_PENDING) resetTraeSvcPending();
    }, 8000);
    return;
  }

  resetTraeSvcPending();
  setTraeServiceBusy(true);
  appendTraeLog('Trae 计划任务：' + label + '…', 'cmd');
  call('trae_service_action', action)
    .then((r) => {
      if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
      if (r && r.ok) {
        setServiceAlert('tsvcAlert', null);
        appendTraeLog('Trae 计划任务：' + (r.message || (label + '完成')), 'ok');
      } else {
        setServiceAlert('tsvcAlert', r || { ok: false, error: '操作失败' });
        appendTraeLog('Trae 计划任务：'
          + ((r && (r.error || r.message)) || '操作失败'), 'err');
      }
      if (r && r.status) renderTraeService(r.status);
      else return refreshTraeService(true);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
      setServiceAlert('tsvcAlert', { ok: false, error: '调用后台失败：' + e,
        code: 'ipc-failed' });
      appendTraeLog('Trae 计划任务调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.trae) return;
      TRAE_SVC_BUSY = false;
      refreshTraeService(true).finally(() => setTraeServiceBusy(false));
    });
}

function refreshTraeService(silent) {
  if (pageMinimized('trae') || TRAE_SVC_BUSY || TRAE_SVC_REFRESHING) {
    return Promise.resolve();
  }
  TRAE_SVC_REFRESHING = true;
  const epoch = PAGE_EPOCH.trae;
  const seq = ++TRAE_SVC_SEQ;
  const btn = $('btnTSvcRefresh');
  if (btn) btn.disabled = true;
  return call('trae_service_status')
    .then((s) => {
      if (epoch !== PAGE_EPOCH.trae || seq !== TRAE_SVC_SEQ) return;
      if (pageMinimized('trae')) return;
      renderTraeService(s);
      if (!silent && s && s.ok === false) {
        appendTraeLog('读取 Trae 计划任务失败：' + (s.error || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.trae || seq !== TRAE_SVC_SEQ) return;
      if (pageMinimized('trae')) return;
      renderTraeService({ supported: true, ok: false, error: String(e), tasks: [] });
      appendTraeLog('读取 Trae 计划任务异常：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.trae) return;
      TRAE_SVC_REFRESHING = false;
      if (seq === TRAE_SVC_SEQ) {
        const refresh = $('btnTSvcRefresh');
        if (refresh) refresh.disabled = TRAE_SVC_BUSY;
      }
    });
}

function scheduleTraeServicePoll() {
  if (TRAE_SVC_TIMER) clearPageTimer(TRAE_SVC_TIMER);
  TRAE_SVC_TIMER = null;
  if (pageMinimized('trae')) return;
  const epoch = PAGE_EPOCH.trae;
  const delay = (TRAE_SERVICE && TRAE_SERVICE.running) ? 20000 : 180000;
  TRAE_SVC_TIMER = setTimeout(() => {
    TRAE_SVC_TIMER = null;
    if (epoch !== PAGE_EPOCH.trae || pageMinimized('trae')) return;
    if (document.hidden || CURRENT_PAGE !== 'trae') {
      scheduleTraeServicePoll();
      return;
    }
    refreshTraeService(true).finally(scheduleTraeServicePoll);
  }, delay);
}

function openTraeAccountDialog(account) {
  TRAE_EDIT_ID = account ? account.id : null;
  const dialog = $('traeAccountDialog');
  if (!dialog) return;
  $('traeAccountTitle').textContent = account ? '编辑 Trae 账号' : '添加 Trae 账号';
  $('traeAccountHint').textContent = account
    ? '修改备注名、会员标记或启用状态。登录凭证不在此处回显。'
    : '支持 Cloud-IDE-JWT Token，或 X-Cloudide-Session 会话 Cookie；'
      + '两者同时粘贴时优先使用 Token。';
  $('traeCredentialField').hidden = !!account;
  $('traeCredential').value = '';
  $('traeAccountName').value = account ? (account.name || '') : '';
  $('traeAccountMember').checked = account ? !!account.is_member : false;
  $('traeAccountEnabled').checked = account ? !!account.enabled : true;
  $('traeAccountError').textContent = '';
  $('btnTraeAccountSave').disabled = false;
  dialog.showModal();
  setTimeout(() => {
    if (account) $('traeAccountName').focus();
    else $('traeCredential').focus();
  }, 30);
}

function closeTraeAccountDialog() {
  const dialog = $('traeAccountDialog');
  if (dialog && dialog.open) dialog.close();
  TRAE_EDIT_ID = null;
}

function setTraeFormBusy(formId, saveId, on, label) {
  const form = $(formId);
  const save = $(saveId);
  if (form) {
    form.querySelectorAll('input, textarea, button').forEach((el) => {
      if (el !== save) el.disabled = on;
    });
  }
  if (save) {
    save.disabled = on;
    if (on) {
      save.dataset.label = save.textContent;
      save.textContent = label || '保存中…';
    } else if (save.dataset.label) {
      save.textContent = save.dataset.label;
      delete save.dataset.label;
    }
  }
}

async function submitTraeAccount(event) {
  event.preventDefault();
  const error = $('traeAccountError');
  error.textContent = '';
  const name = $('traeAccountName').value.trim();
  const member = $('traeAccountMember').checked;
  const enabled = $('traeAccountEnabled').checked;

  if (TRAE_EDIT_ID) {
    setTraeFormBusy('traeAccountForm', 'btnTraeAccountSave', true);
    try {
      const r = await call('trae_account_action', 'update', TRAE_EDIT_ID,
        { name, enabled, is_member: member });
      if (!r || !r.ok) {
        error.textContent = (r && (r.error || r.report)) || '保存失败';
        return;
      }
      appendTraeLog('账号「' + (name || '未命名') + '」设置已保存', 'ok');
      closeTraeAccountDialog();
      refreshTrae(true);
    } catch (e) {
      error.textContent = '调用失败：' + e;
    } finally {
      setTraeFormBusy('traeAccountForm', 'btnTraeAccountSave', false);
    }
    return;
  }

  const credential = $('traeCredential').value.trim();
  if (!credential) {
    error.textContent = '请粘贴 Cloud-IDE-JWT Token 或 X-Cloudide-Session 会话 Cookie';
    $('traeCredential').focus();
    return;
  }

  setTraeFormBusy('traeAccountForm', 'btnTraeAccountSave', true, '验证中…');
  try {
    let r = await call('trae_account_action', 'add', null,
      { credential, name });
    if (!r || !r.ok) {
      error.textContent = (r && (r.error || r.report)) || '添加失败';
      return;
    }
    const account = r.account || {};
    if (account.id && (!!account.is_member !== member || !!account.enabled !== enabled)) {
      const update = await call('trae_account_action', 'update', account.id,
        { name, enabled, is_member: member });
      if (!update || !update.ok) {
        error.textContent = (update && (update.error || update.report))
          || '账号已添加，但保存会员 / 启用状态失败';
        return;
      }
    }
    appendTraeLog('账号「' + (name || account.display || '新账号') + '」已添加', 'ok');
    closeTraeAccountDialog();
    refreshTrae(true);
  } catch (e) {
    error.textContent = '调用失败：' + e;
  } finally {
    setTraeFormBusy('traeAccountForm', 'btnTraeAccountSave', false);
  }
}

function openTraeSettings() {
  const dialog = $('traeSettingsDialog');
  if (!dialog) return;
  const settings = (TRAE_DATA && TRAE_DATA.settings) || {};
  $('traeAutoTime').value = settings.auto_time || '08:05';
  $('traeInterval').value = settings.interval_seconds == null
    ? 5 : settings.interval_seconds;
  $('traeUsageDefaultDays').value = settings.usage_days || 7;
  $('traeFeishu').value = '';
  $('traeFeishuState').textContent = settings.feishu_configured
    ? '已配置飞书 Webhook（不会回显）。留空保持不变。'
    : '尚未配置飞书推送；填写后，签到结果会推送到群机器人。';
  $('traeSettingsError').textContent = '';
  $('btnTraeSettingsSave').disabled = false;
  dialog.showModal();
  setTimeout(() => $('traeAutoTime').focus(), 30);
}

function closeTraeSettings() {
  const dialog = $('traeSettingsDialog');
  if (dialog && dialog.open) dialog.close();
}

async function submitTraeSettings(event) {
  event.preventDefault();
  const error = $('traeSettingsError');
  error.textContent = '';
  const autoTime = $('traeAutoTime').value;
  if (!autoTime) {
    error.textContent = '请选择自动签到时间';
    return;
  }
  const payload = {
    auto_time: autoTime,
    interval_seconds: Number($('traeInterval').value),
    usage_days: Number($('traeUsageDefaultDays').value),
  };
  const feishu = $('traeFeishu').value.trim();
  if (feishu) payload.feishu_webhook = feishu;

  setTraeFormBusy('traeSettingsForm', 'btnTraeSettingsSave', true);
  try {
    const r = await call('trae_update_settings', payload);
    if (!r || !r.ok) {
      error.textContent = (r && (r.error || r.report)) || '保存失败';
      return;
    }
    if (TRAE_DATA && r.settings) TRAE_DATA.settings = r.settings;
    appendTraeLog('Trae 设置已保存'
      + (payload.feishu_webhook ? '，飞书 Webhook 已更新' : ''), 'ok');
    closeTraeSettings();
    refreshTrae(true);
  } catch (e) {
    error.textContent = '调用失败：' + e;
  } finally {
    setTraeFormBusy('traeSettingsForm', 'btnTraeSettingsSave', false);
  }
}

async function clearTraeFeishu() {
  const state = $('traeFeishuState');
  const error = $('traeSettingsError');
  error.textContent = '';
  setTraeFormBusy('traeSettingsForm', 'btnTraeSettingsSave', true, '清除中…');
  try {
    const r = await call('trae_update_settings', { feishu_webhook: '' });
    if (!r || !r.ok) {
      error.textContent = (r && (r.error || r.report)) || '清除失败';
      return;
    }
    if (TRAE_DATA && r.settings) TRAE_DATA.settings = r.settings;
    if (state) state.textContent = '已清除飞书 Webhook。';
    appendTraeLog('飞书 Webhook 已清除', 'ok');
  } catch (e) {
    error.textContent = '调用失败：' + e;
  } finally {
    setTraeFormBusy('traeSettingsForm', 'btnTraeSettingsSave', false);
  }
}

/* ---------- WorkBuddy AI 版（独立凭据 / 计划任务 / 本月历史 / 多账号） ---------- */

const WBAI_RESULT_LABEL = {
  CLAIMED: '签到成功',
  ALREADY: '今日已签到',
  CHECKED: '已签到',
  OK: '成功',
  ALL: '多账号完成',
  GROWTH: '成长中心',
  NO_ACCOUNT: '没有账号',
  NO_ACCOUNTS: '没有账号',
  NO_AUTH: '未登录',
  NO_CLIENT: '未找到客户端',
  AUTH_REJECTED: '登录态被拒绝',
  EXPIRED: '登录态过期',
  MISSING: '凭据缺失',
  DEFERRED: '时间不足',
  SKIPPED: '已跳过',
  INACTIVE: '活动未开启',
  NO_CHANGE: '没有变化',
  ERROR: '失败',
};
const WBAI_BROKEN_RESULTS = ['EXPIRED', 'MISSING', 'AUTH_REJECTED', 'UID_MISMATCH'];

const WBAI_SVC_BUTTONS = {
  install: 'btnWbaiSvcInstall',
  uninstall: 'btnWbaiSvcUninstall',
  enable: 'btnWbaiSvcEnable',
  disable: 'btnWbaiSvcDisable',
  run: 'btnWbaiSvcRun',
  stop: 'btnWbaiSvcStop',
};

const WBAI_SVC_ACTION_LABEL = {
  install: '安装 / 修复',
  uninstall: '卸载',
  enable: '启用',
  disable: '停用',
  run: '立即运行',
  stop: '停止',
};

const WBAI_SVC_CONFIRM = { install: true, uninstall: true };

let WBAI_DATA = null;
let WBAI_SERVICE = null;
let WBAI_BUSY = false;
let WBAI_BUSY_LABEL = '';
let WBAI_PENDING = null;
let WBAI_LAST_EVENT = null;
let WBAI_ACCOUNT_PENDING = null;
let WBAI_SVC_BUSY = false;
let WBAI_SVC_PENDING = null;
let WBAI_SVC_REFRESHING = false;
let WBAI_SVC_TIMER = null;
let WBAI_SVC_SEQ = 0;
let WBAI_FILTER = '__all__';

function wbaiSetDot(kind, detail, text) {
  return paintSideEvent('wbaiDot', 'wbaiSideHint', { kind, title: detail, text });
}

function wbaiToday() {
  return (WBAI_DATA && WBAI_DATA.today) || traeLocalDate();
}

function wbaiLocalMonth() {
  return String(traeLocalDate()).slice(0, 7);
}

function wbaiActive(data) {
  const source = data || WBAI_DATA || {};
  const accounts = source.accounts || [];
  return accounts.find((a) => a.name === source.active) || accounts[0] || null;
}

function wbaiAccountByName(name) {
  const accounts = (WBAI_DATA && WBAI_DATA.accounts) || [];
  return accounts.find((a) => a.name === name) || null;
}

function wbaiIsChecked(account, today) {
  if (!account) return false;
  return (account.days || []).some((day) => day && day.date === today);
}

function wbaiCredentialBroken(account) {
  if (!account) return false;
  if (account.credential_exists === false) return true;
  return WBAI_BROKEN_RESULTS.indexOf(String(account.last_result || '').toUpperCase()) >= 0;
}

function wbaiResultLabel(result) {
  const key = String(result || '').toUpperCase();
  return WBAI_RESULT_LABEL[key] || result || '完成';
}

function wbaiDisplayName(name, uid) {
  const text = String(name == null ? '' : name).trim();
  if (!text || /^uid:/i.test(text) || /^current$/i.test(text)) return '客户端当前登录';
  const hint = String(uid == null ? '' : uid).trim();
  if (hint) return 'UID ' + hint;
  return text;
}

function wbaiAccountUid(name) {
  const accounts = (WBAI_DATA && WBAI_DATA.accounts) || [];
  const hit = accounts.find((a) => a && a.name === name);
  if (hit && hit.uid) return hit.uid;
  const history = (WBAI_DATA && WBAI_DATA.history && WBAI_DATA.history.accounts) || [];
  const fromHistory = history.find((a) => a && (a.name === name || a.key === name));
  return (fromHistory && fromHistory.uid) || '';
}

function wbaiShortTime(value) {
  if (!value) return '—';
  return String(value).replace('T', ' ').slice(0, 16);
}

function wbaiMonthDates(data) {
  const hist = (data && data.history) || {};
  const month = /^\d{4}-\d{2}$/.test(String(hist.month || ''))
    ? String(hist.month) : wbaiLocalMonth();
  const dates = new Set();
  (hist.accounts || []).forEach((acc) => {
    (acc.days || []).forEach((day) => {
      if (day && day.date && String(day.date).slice(0, 7) === month) {
        dates.add(String(day.date).slice(0, 10));
      }
    });
  });
  return dates;
}

function wbaiTodayCredit(data, today) {
  const events = (data && data.history && data.history.events) || [];
  let total = 0;
  events.forEach((e) => {
    if (e && e.date === today) total += traeNum(e.credit) || 0;
  });
  return total;
}

function wbaiLocalChecked(data, today) {
  const events = (data && data.history && data.history.events) || [];
  return events.some((e) => e && e.date === today);
}

function wbaiTodayFailure() {
  const last = WBAI_LAST_EVENT;
  if (last && isToday(last.at)
      && (last.kind === 'err' || last.kind === 'exception')) {
    return last;
  }
  return null;
}

/** 侧边栏 WorkBuddy AI 版最新事件：反映今日签到进度或最近一次失败。 */
function wbaiSideEvent() {
  if (desktopMissing('workbuddy-ai')) {
    return { kind: 'off', text: '未安装',
             title: '本机未检测到 WorkBuddy AI 版桌面端' };
  }
  const data = WBAI_DATA;
  if (!data) {
    return { kind: 'busy', text: '正在检测…',
             title: '尚未检测 WorkBuddy AI 版登录态' };
  }
  if (data.ok === false) {
    return { kind: 'exception',
             title: data.error || 'WorkBuddy AI 版监控不可用' };
  }
  if (WBAI_BUSY) {
    return {
      kind: 'busy',
      text: WBAI_BUSY_LABEL ? WBAI_BUSY_LABEL + '…' : '任务执行中…',
      title: WBAI_BUSY_LABEL || 'WorkBuddy AI 版任务正在执行',
    };
  }

  const accounts = data.accounts || [];
  const today = data.today || wbaiToday();
  const local = data.local || {};
  if (!accounts.length) {
    if (!local.found) {
      return { kind: 'warn', text: '未登录',
               title: '未找到 WorkBuddy AI 版本机登录凭据' };
    }
    if (wbaiLocalChecked(data, today)) {
      return {
        kind: 'ok',
        text: statusSuccessText(wbaiTodayCredit(data, today)),
        title: 'AI 版本机账号今日已签到',
      };
    }
    const failure = wbaiTodayFailure();
    if (failure) return failure;
    return { kind: 'warn', text: '今日尚未签到，点击一键签到。',
             title: 'AI 版本机账号今日尚未签到' };
  }

  const checked = accounts.filter((a) => wbaiIsChecked(a, today));
  if (checked.length >= accounts.length) {
    return {
      kind: 'ok',
      text: statusSuccessText(wbaiTodayCredit(data, today)),
      title: '今日已签 ' + checked.length + '/' + accounts.length,
    };
  }
  const failure = wbaiTodayFailure();
  if (failure) return failure;

  const broken = accounts.filter((a) => wbaiCredentialBroken(a));
  if (broken.length === accounts.length) {
    return { kind: 'err', text: '签到失败，查看日志原因。',
             title: '全部 AI 版账号凭据不可用' };
  }
  if (broken.length) {
    return { kind: 'err', text: '签到失败，查看日志原因。',
             title: broken.length + ' 个 AI 版账号凭据不可用' };
  }
  if (checked.length) {
    return {
      kind: 'warn',
      text: '部分账号尚未签到。',
      title: '今日已签 ' + checked.length + '/' + accounts.length,
    };
  }
  return { kind: 'warn', text: '今日尚未签到，点击一键签到。',
           title: '今日已签 0/' + accounts.length };
}

function wbaiSideState() {
  if (pageMinimized('workbuddy-ai')) return;
  const event = wbaiSideEvent();
  wbaiSetDot(event.kind, event.title, event.text);
}

/** 记录 AI 版签到 / 成长中心结果；当天有效。 */
function recordWbaiOutcome(action, payload, exit, error) {
  if (pageMinimized('workbuddy-ai')) return;
  if (action !== 'claim' && action !== 'auto' && action !== 'growth') return;
  const p = payload && typeof payload === 'object' ? payload : {};
  const result = String(p.result || '').toUpperCase();
  const report = p.report || p.error || error || result;
  const at = Date.now();

  if (action === 'growth') {
    if (result === 'GROWTH' && exit === 0) {
      WBAI_LAST_EVENT = { kind: 'ok', text: '成长中心已完成。', title: report, at };
    } else if (exit !== 0 || result === 'ERROR' || result === 'PARTIAL') {
      WBAI_LAST_EVENT = { kind: 'err', text: '成长中心失败，查看日志原因。',
                          title: report, at };
    } else if (result) {
      WBAI_LAST_EVENT = { kind: 'exception', title: report || result, at };
    } else {
      WBAI_LAST_EVENT = null;
    }
    return;
  }

  if (result === 'NO_ACCOUNT' || result === 'NO_ACCOUNTS'
      || result === 'NO_AUTH' || result === 'NO_CLIENT') {
    WBAI_LAST_EVENT = { kind: 'warn', text: '未登录', title: report, at };
  } else if (result === 'OK' || result === 'ALREADY'
             || result === 'CLAIMED' || result === 'NO_CHANGE'
             || (result === 'ALL' && exit === 0)) {
    const credit = p.credits_gained != null ? p.credits_gained
      : (p.credit != null ? p.credit : p.today_credit);
    WBAI_LAST_EVENT = {
      kind: 'ok',
      text: statusSuccessText(credit),
      title: report,
      at,
    };
  } else if (result === 'PARTIAL' || result === 'ERROR'
             || result === 'ALL' || exit !== 0) {
    WBAI_LAST_EVENT = {
      kind: 'err', text: '签到失败，查看日志原因。', title: report, at,
    };
  } else if (result) {
    WBAI_LAST_EVENT = { kind: 'exception', title: report || result, at };
  } else {
    WBAI_LAST_EVENT = null;
  }
}

function renderWbaiCards(data) {
  if (pageMinimized('workbuddy-ai')) return;
  const accounts = data.accounts || [];
  const local = data.local || {};
  const history = data.history || null;
  const today = data.today || wbaiToday();
  const checked = accounts.filter((a) => wbaiIsChecked(a, today)).length;
  const monthDates = wbaiMonthDates(data);

  if (accounts.length) {
    setCard('wbaToday', 'wbaTodayHint', checked + ' / ' + accounts.length,
      checked >= accounts.length ? '全部账号今日已签到'
        : (checked ? '仍有账号待签到' : '今日尚未签到'));
  } else if (local.found) {
    const done = wbaiLocalChecked(data, today);
    setCard('wbaToday', 'wbaTodayHint', done ? '已签' : '未签',
      '客户端当前登录账号' + (local.uid_masked ? ' · UID ' + local.uid_masked : ''));
  } else {
    setCard('wbaToday', 'wbaTodayHint', '—', '未登录');
  }

  setCard('wbaMonth', 'wbaMonthHint', monthDates.size + ' 天',
    (history && history.month ? history.month : wbaiLocalMonth())
      + (accounts.length ? ' · ' + accounts.length + ' 个账号' : ' · 当前登录'));

  const active = wbaiActive(data);
  if (accounts.length) {
    const localOnly = accounts.length === 1 && !!accounts[0].local;
    setCard('wbaAccounts', 'wbaAccountsHint', accounts.length,
      localOnly ? '本机登录态'
        : (active ? '当前主号：' + wbaiDisplayName(active.name, active.uid)
          : '尚未指定主号'));
  } else if (local.found) {
    const sync = data.local_sync || {};
    if (sync.ok === false) {
      setCard('wbaAccounts', 'wbaAccountsHint', 0, '本机登录态自动添加失败');
    } else {
      setCard('wbaAccounts', 'wbaAccountsHint', 0, '检测到本机登录态，刷新监控会自动识别并添加');
    }
  } else {
    setCard('wbaAccounts', 'wbaAccountsHint', 0, '未登录');
  }
}

function wbaiAccountButton(action, name, label, title, extraClass, disabled, confirmText) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'mini-btn' + (extraClass ? ' ' + extraClass : '');
  btn.dataset.wbaiAction = action;
  btn.dataset.wbaiName = name;
  const armed = WBAI_ACCOUNT_PENDING
    && WBAI_ACCOUNT_PENDING.action === action
    && WBAI_ACCOUNT_PENDING.name === name;
  btn.textContent = armed ? (confirmText || '确认？') : label;
  if (armed) btn.classList.add('confirm');
  btn.title = title || label;
  btn.disabled = !!disabled || WBAI_BUSY;
  return btn;
}

function renderWbaiAccounts(data) {
  if (pageMinimized('workbuddy-ai')) return;
  const box = $('wbaiAccounts');
  if (!box) return;
  const accounts = data.accounts || [];
  const local = data.local || {};
  const today = data.today || wbaiToday();
  box.innerHTML = '';

  if (!accounts.length) {
    if (local.found) {
      const sync = data.local_sync || {};
      if (sync.ok === false) {
        traeEmpty(box, '检测到本机登录态，但自动识别失败：'
          + (sync.report || sync.error || '未知原因'));
      } else {
        traeEmpty(box, '检测到本机 AI 版登录态'
          + (local.region_label ? '（' + local.region_label + '）' : '')
          + '；刷新监控会自动识别并加入账号列表。');
      }
    } else {
      traeEmpty(box, '还没有 WorkBuddy AI 版账号。先登录 AI 版桌面端，'
        + '再点击「导入账号」或「刷新监控」；检测到本机登录态后会自动识别并添加，'
        + 'AI 版凭据与国内版完全独立。');
    }
    return;
  }

  accounts.forEach((account) => {
    const checked = wbaiIsChecked(account, today);
    const broken = wbaiCredentialBroken(account);
    const card = document.createElement('article');
    card.className = 'account-card wbai-account' + (account.active ? ' active' : '');

    const head = document.createElement('div');
    head.className = 'ta-head';

    const displayName = wbaiDisplayName(account.name, account.uid) || 'AI 账号';
    const avatar = document.createElement('span');
    avatar.className = 'ta-avatar';
    avatar.textContent = accountInitial(displayName);

    const identity = document.createElement('div');
    identity.className = 'ta-identity';
    const name = document.createElement('div');
    name.className = 'ta-name';
    name.textContent = displayName;
    name.title = name.textContent;
    const sub = document.createElement('div');
    sub.className = 'ta-sub';
    const subParts = [];
    if (account.uid && displayName !== 'UID ' + account.uid) {
      subParts.push('UID ' + account.uid);
    } else if (!account.uid) {
      subParts.push('未记录 UID');
    }
    if (account.endpoint) subParts.push(account.endpoint);
    sub.textContent = subParts.join(' · ') || 'WorkBuddy AI 版账号';
    identity.append(name, sub);

    let stateText = checked ? '今日已签' : '待签到';
    let stateKind = checked ? 'ok' : 'warn';
    if (account.credential_exists === false) {
      stateText = '凭据缺失';
      stateKind = 'err';
    } else if (broken) {
      stateText = '登录态异常';
      stateKind = 'err';
    }
    const state = accountStateElement(stateText, stateKind,
      account.last_result ? '最近结果：' + wbaiResultLabel(account.last_result) : '');

    head.append(avatar, identity, state);
    card.appendChild(head);

    const badges = document.createElement('div');
    badges.className = 'ta-badges';
    badges.appendChild(traeBadge('AI 版', 'region-ai'));
    if (account.local) {
      badges.appendChild(traeBadge('本机登录', 'warn'));
    } else if (account.active) {
      badges.appendChild(traeBadge('主号', 'main'));
    }
    if (account.credential_exists === false) {
      badges.appendChild(traeBadge('需重新登录', 'err'));
    } else if (broken) {
      badges.appendChild(traeBadge('登录态异常', 'warn'));
    }
    if (badges.childElementCount) card.appendChild(badges);

    const monthDays = account.month_days != null
      ? account.month_days : (account.days || []).length;
    const metrics = document.createElement('div');
    metrics.className = 'ta-metrics';
    metrics.appendChild(accountMetricElement('本月签到', monthDays + ' 天', '本月已签到天数'));
    metrics.appendChild(accountMetricElement('今日', checked ? '已签' : '待签',
      checked ? '今日已签到' : '今日尚未签到'));
    metrics.appendChild(accountMetricElement('凭据到期',
      account.expires_at ? String(account.expires_at).slice(0, 10) : '未记录',
      account.expires_at || '凭据中没有到期时间', 'narrow'));
    card.appendChild(metrics);

    const meta = document.createElement('div');
    meta.className = 'ta-meta';
    if (account.local) {
      meta.textContent = '本机客户端当前登录态；刷新监控或点击「导入账号」会自动识别并保存。';
    } else {
      meta.textContent = '最近结果 ' + (account.last_result ? wbaiResultLabel(account.last_result) : '尚未运行')
        + ' · 最近运行 ' + wbaiShortTime(account.last_run_at);
    }
    card.appendChild(meta);

    const actions = document.createElement('div');
    actions.className = 'ta-actions';
    const claimLabel = checked ? '已签到' : '签到';
    actions.appendChild(wbaiAccountButton('claim', account.name, claimLabel,
      checked ? '今日已签到，无需重复领取'
        : '领取' + (account.local ? '本机 AI 版登录态账号' : '该账号')
          + '的今日 WorkBuddy AI 版签到积分（真实写操作，需二次确认）',
      '', checked, '确认签到？'));
    actions.appendChild(wbaiAccountButton('refresh', account.name, '刷新',
      account.local
        ? '重新读取 WorkBuddy AI 版本机登录态与签到状态'
        : '重新读取该账号凭据并查询签到状态'));
    actions.appendChild(wbaiAccountButton('status', account.name, '查询签到',
      account.local
        ? '只重新查询 WorkBuddy AI 版本机登录态签到状态'
        : '只重新查询该账号的 WorkBuddy AI 版签到状态'));
    if (!account.local && !account.active) {
      actions.appendChild(wbaiAccountButton('use', account.name, '设为主号',
        '切换主号，用于「刷新状态」与日历默认展示'));
    }
    card.appendChild(actions);
    box.appendChild(card);
  });
}

function renderWbaiKv(data) {
  if (pageMinimized('workbuddy-ai')) return;
  const kv = $('wbaiKv');
  if (!kv) return;
  const accounts = data.accounts || [];
  const local = data.local || {};
  const history = data.history || {};
  const today = data.today || wbaiToday();
  const checked = accounts.filter((a) => wbaiIsChecked(a, today)).length;
  let todayText = '—';
  if (accounts.length) {
    todayText = checked >= accounts.length ? '是' : (checked ? '部分' : '否');
  } else if (local.found) {
    todayText = wbaiLocalChecked(data, today) ? '是' : '否';
  }
  const active = accounts.find((a) => a.name === data.active) || null;
  const rows = [
    todayText,
    traeFmt(wbaiTodayCredit(data, today)),
    wbaiMonthDates(data).size + ' 天',
    accounts.length + ' 个',
    data.active ? wbaiDisplayName(data.active, active && active.uid) : '—',
    local.found
      ? ((local.region_label || '可用') + (local.error ? ' · 异常' : ''))
      : (local.error ? '读取失败' : '未找到'),
  ];
  const dds = kv.querySelectorAll('dd');
  dds.forEach((dd, i) => {
    const value = rows[i];
    dd.textContent = value == null || value === '' ? '—' : String(value);
    dd.title = value == null ? '' : String(value);
  });
  const at = $('wbaiCalAt');
  if (at) {
    const month = /^\d{4}-\d{2}$/.test(String(history.month || ''))
      ? String(history.month) : wbaiLocalMonth();
    at.textContent = month + (data.at ? ' · ' + data.at : '');
  }
}

function syncWbaiAccountFilter(select, data) {
  const keys = [];
  const labels = {};
  const add = (key, label) => {
    if (!key || keys.indexOf(key) >= 0) return;
    keys.push(key);
    labels[key] = label || wbaiDisplayName(key);
  };
  (data.accounts || []).forEach((a) => add(a.name, wbaiDisplayName(a.name, a.uid)));
  ((data.history && data.history.accounts) || []).forEach((a) => {
    const key = a.name || a.key;
    add(key, wbaiDisplayName(key, a.uid));
  });
  if (WBAI_FILTER !== '__all__' && keys.indexOf(WBAI_FILTER) < 0) {
    WBAI_FILTER = '__all__';
  }
  select.innerHTML = '';
  const all = document.createElement('option');
  all.value = '__all__';
  all.textContent = '全部账号';
  select.appendChild(all);
  keys.forEach((key) => {
    const opt = document.createElement('option');
    opt.value = key;
    opt.textContent = labels[key] || key;
    select.appendChild(opt);
  });
  select.value = WBAI_FILTER;
}

function renderWbaiCalendar(data) {
  if (pageMinimized('workbuddy-ai')) return;
  const box = $('wbaiCal');
  if (!box) return;
  const select = $('wbaiCalAccount');
  if (select) syncWbaiAccountFilter(select, data);
  if (!data.history) {
    traeEmpty(box, '刷新监控或登录本机账号后显示本月签到日历');
    const at = $('wbaiCalAt');
    if (at) at.textContent = '尚未查询';
    return;
  }
  const history = data.history;
  const month = /^\d{4}-\d{2}$/.test(String(history.month || ''))
    ? String(history.month) : wbaiLocalMonth();
  const year = Number(month.slice(0, 4));
  const mon = Number(month.slice(5, 7));
  const first = new Date(year, mon - 1, 1);
  const days = new Date(year, mon, 0).getDate();
  const lead = first.getDay();
  const rows = Math.ceil((lead + days) / 7);
  const today = data.today || traeLocalDate();
  const signed = new Set();

  (history.accounts || []).forEach((acc) => {
    const key = acc.name || acc.key;
    if (WBAI_FILTER !== '__all__' && key !== WBAI_FILTER) return;
    (acc.days || []).forEach((day) => {
      if (day && day.date && String(day.date).slice(0, 7) === month) {
        signed.add(String(day.date).slice(0, 10));
      }
    });
  });

  box.innerHTML = '';
  const head = document.createElement('div');
  head.className = 'cal-head';
  ['日', '一', '二', '三', '四', '五', '六'].forEach((w) => {
    const s = document.createElement('span');
    s.textContent = w;
    head.appendChild(s);
  });
  box.appendChild(head);

  const grid = document.createElement('div');
  grid.className = 'cal-grid';
  grid.style.setProperty('--cal-rows', rows);
  for (let i = 0; i < lead; i++) grid.appendChild(document.createElement('i'));
  const pad = (n) => String(n).padStart(2, '0');
  for (let d = 1; d <= days; d++) {
    const iso = year + '-' + pad(mon) + '-' + pad(d);
    const cell = document.createElement('div');
    cell.className = 'cal-day';
    cell.textContent = d;
    if (signed.has(iso)) cell.classList.add('on');
    if (iso === today) cell.classList.add('today');
    if (iso > today) cell.classList.add('future');
    cell.title = iso + (signed.has(iso) ? ' · 已签到' : ' · 未签到');
    grid.appendChild(cell);
  }
  box.appendChild(grid);

  const foot = document.createElement('div');
  foot.className = 'cal-foot';
  const legend = document.createElement('span');
  legend.className = 'cal-legend';
  const dot = document.createElement('b');
  dot.className = 'on';
  legend.append(dot, '已签到');
  const count = document.createElement('span');
  count.textContent = '本月 ' + signed.size + ' 天 · '
    + (WBAI_FILTER === '__all__'
      ? '全部账号' : wbaiDisplayName(WBAI_FILTER, wbaiAccountUid(WBAI_FILTER)));
  foot.append(legend, count);
  box.appendChild(foot);
}

function renderWbaiHistory(data) {
  if (pageMinimized('workbuddy-ai')) return;
  const box = $('wbaiHistory');
  if (!box) return;
  const history = data.history || {};
  const events = (history.events || []).filter(
    (e) => e && (WBAI_FILTER === '__all__' || e.account === WBAI_FILTER));
  const rows = events.map((e) => ([
    e.date || '—',
    wbaiDisplayName(e.account, wbaiAccountUid(e.account)),
    wbaiResultLabel(e.result),
    e.credit == null || e.credit === '' ? '—' : '+' + traeFmt(e.credit),
    e.at ? (String(e.at).slice(11, 19) || String(e.at)) : '—',
  ]));
  box.innerHTML = '';
  box.appendChild(traeTable(['日期', '账号', '结果', '积分', '时间'], rows,
    WBAI_FILTER === '__all__'
      ? '本月还没有签到记录；签到成功后会自动写入本地历史。'
      : '该账号本月还没有签到记录。'));
  const at = $('wbaiHistoryAt');
  if (at) {
    const month = /^\d{4}-\d{2}$/.test(String(history.month || ''))
      ? String(history.month) : wbaiLocalMonth();
    at.textContent = month + ' · ' + rows.length + ' 条';
  }
}

function appendWbaiLog(text, kind) {
  if (pageMinimized('workbuddy-ai')) return;
  const box = $('wbaiLog');
  if (!box) return;
  kind = kind || classify(text);
  const spec = LOG_KINDS[kind] || LOG_KINDS.info;
  const row = document.createElement('div');
  row.className = 'line t-' + kind;

  const ico = document.createElement('span');
  ico.className = 'ico';
  ico.textContent = spec.ico;

  const txt = document.createElement('span');
  txt.className = 'txt';
  txt.textContent = text;

  row.append(ico, txt);
  box.appendChild(row);
  while (box.childElementCount > 400) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function renderWbaiLog(log) {
  if (pageMinimized('workbuddy-ai')) return;
  const box = $('wbaiLog');
  if (!box) return;
  box.innerHTML = '';
  ((log && log.lines) || []).forEach((line) => appendWbaiLog(line));
  const at = $('wbaiLogAt');
  if (at) at.textContent = log && log.at ? '最近写入 ' + log.at : '尚无日志';
}

function renderWbai(data) {
  if (pageMinimized('workbuddy-ai')) return;
  WBAI_DATA = data || {};
  applyDesktopInfo({ 'workbuddy-ai': WBAI_DATA.desktop });
  const ok = WBAI_DATA.ok !== false;

  if (!ok) {
    WBAI_BUSY = false;
    WBAI_BUSY_LABEL = '';
    setCard('wbaToday', 'wbaTodayHint', '—', '无法读取');
    setCard('wbaMonth', 'wbaMonthHint', '—', '无法读取');
    setCard('wbaAccounts', 'wbaAccountsHint', '—', '无法读取');
    wbaiSideState();
    traeEmpty($('wbaiAccounts'),
      'WorkBuddy AI 版监控不可用：' + (WBAI_DATA.error || '未知错误'));
    traeEmpty($('wbaiCal'), 'WorkBuddy AI 版监控不可用');
    traeEmpty($('wbaiHistory'), 'WorkBuddy AI 版监控不可用');
    renderWbaiLog(WBAI_DATA.log);
    if (!WBAI_DATA.busy && WBAI_DATA.error) {
      appendWbaiLog('WorkBuddy AI 版监控不可用：' + WBAI_DATA.error, 'err');
    }
    setWbaiAvailability(false);
    return;
  }

  renderWbaiCards(WBAI_DATA);
  renderWbaiAccounts(WBAI_DATA);
  renderWbaiKv(WBAI_DATA);
  renderWbaiCalendar(WBAI_DATA);
  renderWbaiHistory(WBAI_DATA);
  renderWbaiLog(WBAI_DATA.log);

  const accountsAt = $('wbaiAccountsAt');
  if (accountsAt) {
    accountsAt.textContent = WBAI_DATA.at ? '刷新于 ' + WBAI_DATA.at : '尚未刷新';
  }
  const hint = $('wbaiHint');
  if (hint) {
    const active = wbaiActive(WBAI_DATA);
    hint.textContent = 'AI 版使用独立凭据、账号目录与计划任务；刷新监控会扫描本机登录态并'
      + '自动识别添加账号，一键签到与成长中心会真实改动服务端状态。'
      + (active ? (active.local
        ? ' 当前使用本机登录态；刷新监控或点击「导入账号」会自动识别并保存。'
        : ' 当前主号：' + wbaiDisplayName(active.name, active.uid)) : '');
    hint.title = WBAI_DATA.directory ? 'AI 版数据目录：' + WBAI_DATA.directory : '';
  }

  setWbaiAvailability(true);
  if (WBAI_DATA.busy) {
    WBAI_BUSY = true;
    WBAI_BUSY_LABEL = '任务执行中';
    setWbaiBusy(true, WBAI_BUSY_LABEL);
  } else if (WBAI_BUSY) {
    setWbaiBusy(false);
  }
  wbaiSideState();
}

function refreshWbai(silent) {
  if (pageMinimized('workbuddy-ai') || WBAI_LOADING) return Promise.resolve();
  WBAI_LOADING = true;
  const epoch = PAGE_EPOCH['workbuddy-ai'];
  const btn = $('btnWbaiRefresh');
  if (btn) btn.disabled = true;
  if (!WBAI_DATA) {
    wbaiSetDot('busy', '正在检测 WorkBuddy AI 版本机登录态并同步账号', '正在检测…');
  }
  if (!silent) appendWbaiLog('正在读取 WorkBuddy AI 版账号、本月签到历史与日志…', 'meta');
  return call('workbuddy_ai_monitor')
    .then((data) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
      if (data && data.busy && WBAI_DATA && !(data.accounts || []).length) {
        WBAI_DATA.log = data.log || WBAI_DATA.log;
        WBAI_DATA.busy = true;
        renderWbaiLog(WBAI_DATA.log);
        wbaiSideState();
        return;
      }
      WBAI_LOADED = true;
      WBAI_AT = Date.now();
      renderWbai(data);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
      WBAI_LOADED = true;
      WBAI_AT = Date.now();
      renderWbai({ ok: false, error: String(e), log: null });
      appendWbaiLog('刷新 WorkBuddy AI 版监控失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai']) return;
      WBAI_LOADING = false;
      if (btn) btn.disabled = false;
    });
}

function setWbaiAvailability(on) {
  if (pageMinimized('workbuddy-ai')) return;
  const ids = ['btnWbaiClaim', 'btnWbaiGrowth', 'btnWbaiImport',
    'btnWbaiAccountsRefresh'];
  ids.forEach((id) => {
    const btn = $(id);
    if (btn) btn.disabled = !on;
  });
  if (!on && typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#wbaiAccounts [data-wbai-action]').forEach((b) => {
      b.disabled = true;
    });
  }
}

function setWbaiBusy(on, label) {
  if (pageMinimized('workbuddy-ai')) return;
  WBAI_BUSY = !!on;
  WBAI_BUSY_LABEL = on ? (label || '处理中') : '';
  const ids = ['btnWbaiClaim', 'btnWbaiGrowth', 'btnWbaiImport',
    'btnWbaiAccountsRefresh'];
  const available = !!(WBAI_DATA && WBAI_DATA.ok !== false);
  ids.forEach((id) => {
    const btn = $(id);
    if (btn) btn.disabled = !available || on;
  });
  if (typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#wbaiAccounts [data-wbai-action]').forEach((b) => {
      if (on || !available) {
        b.disabled = true;
        return;
      }
      const action = b.dataset.wbaiAction;
      const account = wbaiAccountByName(b.dataset.wbaiName);
      b.disabled = action === 'claim' && wbaiIsChecked(account, wbaiToday());
    });
  }
  if (on) {
    wbaiSetDot('busy', WBAI_BUSY_LABEL || 'WorkBuddy AI 版任务正在执行',
      (WBAI_BUSY_LABEL || '任务执行中') + '…');
  } else {
    wbaiSideState();
  }
}

function wbaiPendingButton(action) {
  return $(action === 'growth' ? 'btnWbaiGrowth' : 'btnWbaiClaim');
}

function wbaiResetPending() {
  if (!WBAI_PENDING) return;
  const action = WBAI_PENDING;
  const btn = wbaiPendingButton(action);
  if (btn) {
    btn.classList.remove('confirm');
    btn.textContent = action === 'growth' ? '成长中心' : '一键签到';
  }
  WBAI_PENDING = null;
}

function wbaiAction(action) {
  if (pageMinimized('workbuddy-ai') || WBAI_BUSY) return;
  if (WBAI_DATA && WBAI_DATA.ok === false) return;
  const epoch = PAGE_EPOCH['workbuddy-ai'];
  const btn = wbaiPendingButton(action);
  if (WBAI_PENDING !== action) {
    wbaiResetPending();
    WBAI_PENDING = action;
    if (btn) {
      btn.classList.add('confirm');
      btn.textContent = action === 'growth' ? '确认领取？点此执行' : '确认签到？点此执行';
    }
    appendWbaiLog('待确认：再次点击会真实调用 WorkBuddy AI 版'
      + (action === 'growth' ? '成长中心接口，逐个账号领取积分' : '签到接口，逐个账号签到'), 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH['workbuddy-ai']) wbaiResetPending();
    }, 8000);
    return;
  }
  wbaiResetPending();
  // 签到按钮按已绑定账号轮转（auto 逐个查询/补签并顺带跑成长中心）；
  // 成长中心按钮只调用 growth，避免重复执行整套签到。
  wbaiRun(action === 'growth' ? 'growth' : 'auto');
}

function wbaiRun(action, account) {
  if (pageMinimized('workbuddy-ai') || WBAI_BUSY) return;
  const epoch = PAGE_EPOCH['workbuddy-ai'];
  const labels = {
    status: '正在刷新状态',
    claim: '正在签到',
    auto: '正在签到',
    growth: '正在领取成长中心',
    refresh: '正在刷新账号',
  };
  const label = labels[action] || action;
  setWbaiBusy(true, label);
  appendWbaiLog(label + '…', 'cmd');
  const target = typeof account === 'string' ? account.trim() : '';
  const request = target
    ? call('workbuddy_ai_run', action, target)
    : call('workbuddy_ai_run', action);
  return request
    .then((r) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
      if (r && r.ok === false) {
        setWbaiBusy(false);
        appendWbaiLog('未能启动：' + (r.error || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
      setWbaiBusy(false);
      appendWbaiLog(label + '调用失败：' + e, 'err');
    });
}

function wbaiRefreshAccounts() {
  if (pageMinimized('workbuddy-ai') || WBAI_BUSY) return;
  const data = WBAI_DATA || {};
  const accounts = data.accounts || [];
  const local = data.local || {};
  if (!accounts.length && !local.found) {
    appendWbaiLog('还没有 AI 版账号；请先登录 WorkBuddy AI 版桌面端，刷新监控会自动识别并添加', 'warn');
    return;
  }
  wbaiRun('status');
}

function wbaiImport() {
  if (pageMinimized('workbuddy-ai') || WBAI_BUSY) return;
  const epoch = PAGE_EPOCH['workbuddy-ai'];
  setWbaiBusy(true, '正在导入账号');
  appendWbaiLog('正在读取本机 WorkBuddy AI 版登录态…', 'cmd');
  return call('workbuddy_ai_import')
    .then((r) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
      if (r && r.ok) {
        appendWbaiLog('导入账号：' + (r.report || '完成'), 'ok');
      } else {
        appendWbaiLog('导入账号失败：' + ((r && (r.error || r.report)) || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
      appendWbaiLog('导入账号调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai']) return;
      setWbaiBusy(false);
      refreshWbai(true);
    });
}

function resetWbaiAccountPending() {
  if (!WBAI_ACCOUNT_PENDING) return;
  WBAI_ACCOUNT_PENDING = null;
  if (WBAI_DATA) renderWbaiAccounts(WBAI_DATA);
}

function wbaiAccountAction(action, name) {
  if (pageMinimized('workbuddy-ai') || WBAI_BUSY || !name) return;
  const epoch = PAGE_EPOCH['workbuddy-ai'];
  const account = wbaiAccountByName(name);
  if (!account) return;
  const displayName = wbaiDisplayName(name, account.uid);
  const target = account.local ? '' : account.name;

  if (action === 'use') {
    setWbaiBusy(true, '正在切换主号');
    call('workbuddy_ai_account_action', action, name)
      .then((r) => {
        if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
        if (r && r.ok) {
          appendWbaiLog('切换主号「' + displayName + '」：'
            + (r.report || '操作完成'), 'ok');
        } else {
          appendWbaiLog('账号操作失败：'
            + ((r && (r.error || r.report)) || '未知错误'), 'err');
        }
      })
      .catch((e) => {
        if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
        appendWbaiLog('账号操作调用失败：' + e, 'err');
      })
      .finally(() => {
        if (epoch !== PAGE_EPOCH['workbuddy-ai']) return;
        setWbaiBusy(false);
        refreshWbai(true);
      });
    return;
  }

  if (action === 'claim') {
    if (wbaiIsChecked(account, wbaiToday())) return;
    if (!WBAI_ACCOUNT_PENDING
        || WBAI_ACCOUNT_PENDING.action !== action
        || WBAI_ACCOUNT_PENDING.name !== name) {
      WBAI_ACCOUNT_PENDING = { action, name };
      if (WBAI_DATA) renderWbaiAccounts(WBAI_DATA);
      appendWbaiLog('待确认：再次点击「确认签到」会真实领取 AI 版账号「'
        + displayName + '」的今日签到积分', 'warn');
      setTimeout(() => {
        if (epoch === PAGE_EPOCH['workbuddy-ai']) resetWbaiAccountPending();
      }, 8000);
      return;
    }
    resetWbaiAccountPending();
    appendWbaiLog('已确认签到「' + displayName + '」', 'warn');
    wbaiRun('claim', target);
    return;
  }

  if (action === 'refresh' || action === 'status') {
    wbaiRun(action, target);
  }
}

function onWbaiDone(data) {
  if (pageMinimized('workbuddy-ai')) return;
  const action = data && data.action ? data.action : '';
  const payload = data && data.payload ? data.payload : null;
  recordWbaiOutcome(action, payload, data && data.exit, data && data.error);
  setWbaiBusy(false);
  wbaiResetPending();

  if (payload) {
    const result = String(payload.result || '').toUpperCase();
    const label = wbaiResultLabel(result);
    const text = (label && label !== result ? label + '：' : '')
      + (payload.report || payload.message || '');
    appendWbaiLog(text, data.exit === 0 ? 'ok' : 'warn');
    (payload.accounts || []).forEach((row) => {
      if (!row || typeof row !== 'object') return;
      const rowResult = String(row.result || '').toUpperCase();
      const okRow = row.code === 0 && ['ERROR', 'AUTH_REJECTED', 'NO_AUTH', 'EXPIRED']
        .indexOf(rowResult) < 0;
      const rowName = row.account
        ? wbaiDisplayName(row.account, wbaiAccountUid(row.account)) : '账号';
      appendWbaiLog('  ' + (okRow ? '✔' : '✖') + ' ' + rowName
        + ' ' + wbaiResultLabel(rowResult) + ' ' + (row.report || ''),
        okRow ? 'ok' : 'warn');
    });
  } else if (data && data.error) {
    appendWbaiLog('WorkBuddy AI 版操作异常：' + data.error, 'err');
  }

  if (data && data.log) renderWbaiLog(data.log);
  refreshWbai(true);
  refreshWbaiService(true).finally(scheduleWbaiServicePoll);
}

function renderWbaiService(s) {
  if (pageMinimized('workbuddy-ai')) return;
  WBAI_SERVICE = s || {};
  const supported = WBAI_SERVICE.supported !== false;
  const ok = WBAI_SERVICE.ok !== false;
  const tasks = WBAI_SERVICE.tasks || [];

  const pill = $('wbaiSvcState');
  if (!pill) return;
  let pillText = '未检测';
  let pillKind = '';
  if (!supported) {
    pillText = '仅 Windows';
    pillKind = 'warn';
  } else if (!ok) {
    pillText = '读取失败';
    pillKind = 'err';
  } else if (WBAI_SERVICE.running) {
    pillText = '运行中';
    pillKind = 'busy';
  } else if (WBAI_SERVICE.installed && WBAI_SERVICE.enabled) {
    pillText = '已启用';
    pillKind = 'ok';
  } else if (WBAI_SERVICE.installed) {
    pillText = '已停用';
    pillKind = 'warn';
  } else {
    pillText = '未安装';
  }
  pill.textContent = pillText;
  pill.className = 'svc-pill ' + pillKind;

  const summary = $('wbaiSvcSummary');
  if (summary) {
    if (!supported) {
      summary.textContent = 'WorkBuddy AI 版计划任务使用 Windows 任务计划程序，当前平台不支持。';
    } else if (!ok) {
      summary.textContent = '状态读取失败：' + (WBAI_SERVICE.error || '未知错误');
    } else if (!WBAI_SERVICE.installed) {
      summary.textContent = '尚未安装 WorkBuddyAIAutoSignin / WorkBuddyAIGrowthPoll。'
        + '点击「安装 / 修复」创建 AI 版独立任务；不会改动国内版 / Qoder / Trae 的任务。';
    } else if (WBAI_SERVICE.enabled) {
      summary.textContent = 'WorkBuddy AI 版计划任务已启用'
        + (WBAI_SERVICE.next_run ? '，下次运行 ' + WBAI_SERVICE.next_run : '')
        + '。';
    } else {
      summary.textContent = 'WorkBuddy AI 版计划任务已安装但未全部启用；点击「启用」恢复自动签到。';
    }
  }

  const box = $('wbaiSvcTasks');
  if (box) {
    box.innerHTML = '';
    tasks.forEach((t) => box.appendChild(makeServiceNode(t)));
  }

  const log = $('wbaiSvcLog');
  if (log) {
    if (WBAI_SERVICE.log && WBAI_SERVICE.log.line) {
      log.textContent = '最近日志 ' + (WBAI_SERVICE.log.at || '') + ' · '
        + WBAI_SERVICE.log.line;
      log.title = (WBAI_SERVICE.log.path || '') + '\n' + WBAI_SERVICE.log.line;
    } else {
      log.textContent = '';
      log.title = '';
    }
  }

  syncServiceAlert('wbaiSvcAlert', (supported && !ok) ? WBAI_SERVICE : null,
    '读取 WorkBuddy AI 版计划任务状态');

  let taskText = '—';
  let taskHint = '未检测';
  if (!supported) {
    taskText = '仅 Windows';
    taskHint = '计划任务管理不可用';
  } else if (!ok) {
    taskText = '读取失败';
    taskHint = WBAI_SERVICE.error || '';
  } else if (!WBAI_SERVICE.installed) {
    taskText = '未安装';
    taskHint = '点击「安装 / 修复」创建 AI 版计划任务';
  } else if (WBAI_SERVICE.running) {
    taskText = '运行中';
    taskHint = '上次 ' + (WBAI_SERVICE.last_run || '尚未运行');
  } else if (WBAI_SERVICE.enabled) {
    taskText = '已启用';
    taskHint = WBAI_SERVICE.next_run ? '下次 ' + WBAI_SERVICE.next_run : '等待调度';
  } else {
    taskText = '已停用';
    taskHint = '点击「启用」恢复自动签到';
  }
  setCard('wbaTask', 'wbaTaskHint', taskText, taskHint);
  if (WBAI_DATA) wbaiSideState();

  const installed = !!WBAI_SERVICE.installed_count;
  const anyEnabled = tasks.some((t) => t.installed && t.enabled);
  const canUse = supported && ok && !WBAI_SVC_BUSY;

  const setBtn = (id, disabled) => {
    const b = $(id);
    if (b) b.disabled = disabled;
  };
  setBtn('btnWbaiSvcInstall', !canUse);
  setBtn('btnWbaiSvcEnable', !canUse || !installed || !!WBAI_SERVICE.enabled);
  setBtn('btnWbaiSvcDisable', !canUse || !installed || !anyEnabled);
  setBtn('btnWbaiSvcRun', !canUse || !installed || !anyEnabled);
  setBtn('btnWbaiSvcStop', !canUse || !WBAI_SERVICE.running);
  setBtn('btnWbaiSvcUninstall', !canUse || !installed);
  setBtn('btnWbaiSvcRefresh', WBAI_SVC_BUSY);
}

function setWbaiServiceBusy(on) {
  if (pageMinimized('workbuddy-ai')) return;
  WBAI_SVC_BUSY = on;
  const pill = $('wbaiSvcState');
  if (pill && on) {
    pill.textContent = '处理中…';
    pill.className = 'svc-pill busy';
  }
  Object.keys(WBAI_SVC_BUTTONS).forEach((key) => {
    if (!on) return;
    const b = $(WBAI_SVC_BUTTONS[key]);
    if (b) b.disabled = true;
  });
  const refresh = $('btnWbaiSvcRefresh');
  if (refresh) refresh.disabled = on;
  if (!on) renderWbaiService(WBAI_SERVICE || {});
}

function resetWbaiSvcPending() {
  if (!WBAI_SVC_PENDING) return;
  const btn = $(WBAI_SVC_BUTTONS[WBAI_SVC_PENDING]);
  if (btn) {
    btn.classList.remove('confirm');
    if (btn.dataset.label) {
      btn.textContent = btn.dataset.label;
      delete btn.dataset.label;
    }
  }
  WBAI_SVC_PENDING = null;
}

function wbaiServiceAction(action) {
  if (WBAI_SVC_BUSY || pageMinimized('workbuddy-ai')) return;
  const btn = $(WBAI_SVC_BUTTONS[action]);
  if (!btn) return;
  const epoch = PAGE_EPOCH['workbuddy-ai'];
  const label = WBAI_SVC_ACTION_LABEL[action] || action;

  if (WBAI_SVC_CONFIRM[action] && WBAI_SVC_PENDING !== action) {
    resetWbaiSvcPending();
    WBAI_SVC_PENDING = action;
    if (!btn.dataset) btn.dataset = {};
    btn.dataset.label = btn.textContent;
    btn.classList.add('confirm');
    btn.textContent = '确认' + label + '？';
    appendWbaiLog('待确认：' + label + ' WorkBuddy AI 版计划任务（再次点击按钮执行）', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH['workbuddy-ai'] && WBAI_SVC_PENDING) resetWbaiSvcPending();
    }, 8000);
    return;
  }

  resetWbaiSvcPending();
  setWbaiServiceBusy(true);
  appendWbaiLog('WorkBuddy AI 版计划任务：' + label + '…', 'cmd');
  call('workbuddy_ai_service_action', action)
    .then((r) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
      if (r && r.ok) {
        setServiceAlert('wbaiSvcAlert', null);
        appendWbaiLog('WorkBuddy AI 版计划任务：'
          + (r.message || (label + '完成')), 'ok');
      } else {
        setServiceAlert('wbaiSvcAlert', r || { ok: false, error: '操作失败' });
        appendWbaiLog('WorkBuddy AI 版计划任务：'
          + ((r && (r.error || r.message)) || '操作失败'), 'err');
      }
      if (r && r.status) renderWbaiService(r.status);
      else return refreshWbaiService(true);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
      setServiceAlert('wbaiSvcAlert', { ok: false, error: '调用后台失败：' + e,
        code: 'ipc-failed' });
      appendWbaiLog('WorkBuddy AI 版计划任务调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai']) return;
      WBAI_SVC_BUSY = false;
      refreshWbaiService(true).finally(() => setWbaiServiceBusy(false));
    });
}

function refreshWbaiService(silent) {
  if (pageMinimized('workbuddy-ai') || WBAI_SVC_BUSY || WBAI_SVC_REFRESHING) {
    return Promise.resolve();
  }
  WBAI_SVC_REFRESHING = true;
  const epoch = PAGE_EPOCH['workbuddy-ai'];
  const seq = ++WBAI_SVC_SEQ;
  const btn = $('btnWbaiSvcRefresh');
  if (btn) btn.disabled = true;
  return call('workbuddy_ai_service_status')
    .then((s) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || seq !== WBAI_SVC_SEQ) return;
      if (pageMinimized('workbuddy-ai')) return;
      renderWbaiService(s);
      if (!silent && s && s.ok === false) {
        appendWbaiLog('读取 WorkBuddy AI 版计划任务失败：'
          + (s.error || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai'] || seq !== WBAI_SVC_SEQ) return;
      if (pageMinimized('workbuddy-ai')) return;
      renderWbaiService({ supported: true, ok: false, error: String(e), tasks: [] });
      appendWbaiLog('读取 WorkBuddy AI 版计划任务异常：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH['workbuddy-ai']) return;
      WBAI_SVC_REFRESHING = false;
      if (seq === WBAI_SVC_SEQ) {
        const refresh = $('btnWbaiSvcRefresh');
        if (refresh) refresh.disabled = WBAI_SVC_BUSY;
      }
    });
}

function scheduleWbaiServicePoll() {
  if (WBAI_SVC_TIMER) clearPageTimer(WBAI_SVC_TIMER);
  WBAI_SVC_TIMER = null;
  if (pageMinimized('workbuddy-ai')) return;
  const epoch = PAGE_EPOCH['workbuddy-ai'];
  const delay = (WBAI_SERVICE && WBAI_SERVICE.running) ? 20000 : 180000;
  WBAI_SVC_TIMER = setTimeout(() => {
    WBAI_SVC_TIMER = null;
    if (epoch !== PAGE_EPOCH['workbuddy-ai'] || pageMinimized('workbuddy-ai')) return;
    if (document.hidden || CURRENT_PAGE !== 'workbuddy-ai') {
      scheduleWbaiServicePoll();
      return;
    }
    refreshWbaiService(true).finally(scheduleWbaiServicePoll);
  }, delay);
}

/* ---------- MiniMax Code 监控 ---------- */

const MINIMAX_RESULT_LABEL = {
  OK: '已登录',
  ALREADY: '今日已签到',
  CLAIMED: '签到成功',
  DRY_RUN: '仅预览',
  NO_AUTH: '未登录',
  AUTH_ERROR: '登录态异常',
  AUTH_REJECTED: '需重新登录',
  AUTH_REQUIRED: '需重新登录',
  AUTH_READONLY_EXPIRED: '登录态过期',
  FORBIDDEN: '无资格',
  NETWORK: '网络异常',
  TIMEOUT: '请求超时',
  FAILED: '签到失败',
  ERROR: '查询失败',
};

const MINIMAX_FAIL_RESULTS = [
  'AUTH_REJECTED', 'AUTH_REQUIRED', 'AUTH_READONLY_EXPIRED', 'FORBIDDEN',
  'NETWORK', 'TIMEOUT', 'ERROR', 'AUTH_ERROR', 'FAILED',
];

const MINIMAX_SVC_BUTTONS = {
  install: 'btnMSvcInstall',
  uninstall: 'btnMSvcUninstall',
  enable: 'btnMSvcEnable',
  disable: 'btnMSvcDisable',
  run: 'btnMSvcRun',
  stop: 'btnMSvcStop',
};

const MINIMAX_SVC_ACTION_LABEL = {
  install: '安装 / 修复',
  uninstall: '卸载',
  enable: '启用',
  disable: '停用',
  run: '立即运行',
  stop: '停止',
};

const MINIMAX_SVC_CONFIRM = { install: true, uninstall: true };

let MINIMAX_DATA = null;
let MINIMAX_SERVICE = null;
let MINIMAX_BUSY = false;
let MINIMAX_PENDING = null;
let MINIMAX_LAST_EVENT = null;
let MINIMAX_SVC_BUSY = false;
let MINIMAX_SVC_PENDING = null;
let MINIMAX_SVC_REFRESHING = false;
let MINIMAX_SVC_TIMER = null;
let MINIMAX_SVC_SEQ = 0;

function minimaxNum(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function minimaxFmt(value) {
  const n = minimaxNum(value);
  return n === null ? '—' : n.toLocaleString('zh-CN');
}

function minimaxSetDot(kind, detail, text) {
  return paintSideEvent('minimaxDot', 'minimaxSideHint',
    { kind, title: detail, text });
}

function minimaxTodayLabel(value) {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString('zh-CN', { hour12: false });
}

function minimaxPanelToday(panel) {
  if (!panel) return null;
  if (panel.today && typeof panel.today === 'object') return panel.today;
  const days = Array.isArray(panel.days) ? panel.days : [];
  return days.find((day) => day && day.isToday) || null;
}

function minimaxTodayPoints(panel) {
  const today = minimaxPanelToday(panel);
  if (!today) return null;
  return (Number(today.points) || 0) + (Number(today.bonusPoints) || 0);
}

function minimaxClaimed(status) {
  const today = minimaxPanelToday(status && status.panel);
  return !!(today && Number(today.status) === 3);
}

function minimaxClaimable(status) {
  const panel = status && status.panel;
  if (!panel) return false;
  return !!panel.claimable;
}

function minimaxCredits(status) {
  const credits = status && status.credits;
  return credits && typeof credits === 'object' ? credits : null;
}

function minimaxSourceText(source) {
  if (source === 'env') return '环境变量 MINIMAX_TOKEN';
  if (source === 'client') return 'MiniMax Code 桌面端登录态';
  if (source === 'legacy' || /legacy|appdata|leveldb|config/i.test(String(source || ''))) {
    return '旧版 MiniMax 登录态';
  }
  if (!source) return '—';
  return String(source);
}

/** MiniMax 是否已有可用登录态证据。
 *  MiniMax 除了桌面端还支持环境变量与旧版本地登录态，桌面端探测失败时
 *  不能用「未安装」覆盖 status / doctor / 当天领取成功这些真实证据。 */
function minimaxHasAuth(status, doctor) {
  if (doctor && (doctor.token_source || doctor.credential_path
      || doctor.credential_format
      || String(doctor.result || '').toUpperCase() === 'OK')) {
    return true;
  }
  if (status && (status.source || status.token_source
      || ['OK', 'DRY_RUN', 'CLAIMED', 'ALREADY'].indexOf(
        String(status.result || '').toUpperCase()) >= 0)) {
    return true;
  }
  return !!(MINIMAX_LAST_EVENT && MINIMAX_LAST_EVENT.kind === 'ok'
    && isToday(MINIMAX_LAST_EVENT.at));
}

/** 侧边栏 MiniMax 最新事件：图形和文字来自同一份查询 / 领取结论。 */
function minimaxSideEvent(data) {
  const info = data || MINIMAX_DATA || {};
  const status = info.status || null;
  const doctor = info.doctor || null;
  if (desktopMissing('minimax') && !minimaxHasAuth(status, doctor)) {
    return { kind: 'off', text: '未安装',
             title: '本机未检测到 MiniMax Code 桌面端' };
  }
  if (!data && !MINIMAX_DATA) {
    return { kind: 'busy', text: '正在检测…',
             title: '尚未检测 MiniMax Code 登录态' };
  }
  if (info.ok === false) {
    return { kind: 'exception', title: info.error || 'MiniMax 监控不可用' };
  }
  if (info.busy || MINIMAX_BUSY) {
    return { kind: 'busy', text: '正在领取…', title: 'MiniMax 签到正在执行' };
  }

  const result = String((status && status.result) || '').toUpperCase();
  const doctorResult = String((doctor && doctor.result) || '').toUpperCase();
  if (result === 'NO_AUTH' || (!status && doctorResult === 'NO_AUTH')) {
    return { kind: 'warn', text: '未登录',
             title: (status && status.report) || (doctor && doctor.report)
               || '尚未登录 MiniMax Code' };
  }
  if (MINIMAX_FAIL_RESULTS.indexOf(result) >= 0) {
    return { kind: 'err', text: '签到失败，查看日志原因。',
             title: (status && status.report) || result };
  }
  if (result === 'DRY_RUN') {
    return { kind: 'warn', text: (status && status.report) || '仅预览',
             title: (status && status.report) || '仅预览' };
  }

  const panel = status && status.panel;
  if (status && panel) {
    if (minimaxClaimed(status)) {
      return {
        kind: 'ok',
        text: statusSuccessText(minimaxTodayPoints(panel)),
        title: status.report || status.description || 'MiniMax 今日已签到',
      };
    }
    if (MINIMAX_LAST_EVENT && isToday(MINIMAX_LAST_EVENT.at)) {
      if (MINIMAX_LAST_EVENT.kind === 'err'
          || MINIMAX_LAST_EVENT.kind === 'exception'
          || MINIMAX_LAST_EVENT.kind === 'ok') {
        return MINIMAX_LAST_EVENT;
      }
    }
    const today = minimaxPanelToday(panel);
    if (minimaxClaimable(status)) {
      return {
        kind: 'warn',
        text: '今日尚未领取，点击签到领取积分。',
        title: status.report || status.description || '今日可领取签到积分',
      };
    }
    if (today) {
      return {
        kind: 'warn',
        text: '今日暂不可领取。',
        title: status.report || status.description || '签到面板显示今日不可领取',
      };
    }
    return { kind: 'exception',
             title: status.report || status.description || '签到面板缺少今日记录' };
  }

  if (MINIMAX_LAST_EVENT && isToday(MINIMAX_LAST_EVENT.at)) {
    if (MINIMAX_LAST_EVENT.kind === 'err'
        || MINIMAX_LAST_EVENT.kind === 'exception'
        || MINIMAX_LAST_EVENT.kind === 'ok') {
      return MINIMAX_LAST_EVENT;
    }
  }
  if (doctor) {
    if (doctorResult === 'AUTH_REJECTED' || doctorResult === 'AUTH_REQUIRED') {
      return { kind: 'err', text: '签到失败，查看日志原因。',
               title: doctor.report || 'MiniMax Code 登录态已失效' };
    }
    if (doctorResult === 'AUTH_ERROR' || doctorResult === 'ERROR') {
      return { kind: 'exception', title: doctor.report || doctorResult };
    }
    if (doctorResult === 'OK') {
      return { kind: 'warn', text: '已登录，尚未签到。',
               title: doctor.report || 'MiniMax Code 登录态可读' };
    }
    return { kind: 'exception',
             title: doctor.report || ('未识别的登录状态：' + doctorResult) };
  }
  return { kind: 'exception', title: 'MiniMax 状态不可用' };
}

function minimaxSideState() {
  if (pageMinimized('minimax')) return;
  const event = minimaxSideEvent();
  minimaxSetDot(event.kind, event.title, event.text);
}

/** 记录 MiniMax 本次领取结果；当天有效。 */
function recordMinimaxOutcome(payload, exit, error) {
  const p = payload && typeof payload === 'object' ? payload : {};
  const result = String(p.result || '').toUpperCase();
  const report = p.report || p.error || error || result;
  const at = Date.now();
  if (result === 'NO_AUTH') {
    MINIMAX_LAST_EVENT = { kind: 'warn', text: '未登录', title: report, at };
  } else if (result === 'CLAIMED' || result === 'ALREADY') {
    MINIMAX_LAST_EVENT = {
      kind: 'ok', text: statusSuccessText(p.points), title: report, at,
    };
  } else if (result === 'DRY_RUN') {
    MINIMAX_LAST_EVENT = { kind: 'warn', text: '仅预览，未真实领取。', title: report, at };
  } else if (MINIMAX_FAIL_RESULTS.indexOf(result) >= 0 || exit !== 0) {
    MINIMAX_LAST_EVENT = {
      kind: 'err', text: '签到失败，查看日志原因。', title: report, at,
    };
  } else if (result) {
    MINIMAX_LAST_EVENT = { kind: 'exception', title: report || result, at };
  } else {
    MINIMAX_LAST_EVENT = null;
  }
}

function setMinimaxDd(index, value, title) {
  const dds = $('minimaxKv') ? $('minimaxKv').querySelectorAll('dd') : [];
  const dd = dds[index];
  if (!dd) return;
  dd.textContent = value == null || value === '' ? '—' : String(value);
  dd.title = title || '';
}

function renderMinimaxCards(status, doctor) {
  if (pageMinimized('minimax')) return;
  const panel = status && status.panel;
  const today = minimaxPanelToday(panel);
  const credits = minimaxCredits(status);
  const result = String((status && status.result) || '').toUpperCase();
  const doctorResult = String((doctor && doctor.result) || '').toUpperCase();

  let stateText = '—';
  let stateHint = '等待查询';
  if (status) {
    if (result === 'NO_AUTH') {
      stateText = '未登录';
    } else if (result === 'OK' && panel) {
      if (minimaxClaimed(status)) stateText = '今日已签到';
      else if (minimaxClaimable(status)) stateText = '可领取';
      else if (today) stateText = '暂不可领取';
      else stateText = '面板异常';
    } else {
      stateText = MINIMAX_RESULT_LABEL[result] || result || '异常';
    }
    stateHint = status.report || status.description || status.error || '';
  } else if (doctor) {
    stateText = doctorResult === 'OK' ? '未签到' : (MINIMAX_RESULT_LABEL[doctorResult] || doctorResult || '—');
    stateHint = doctor.report || '';
  }
  setCard('mState', 'mStateHint', stateText, stateHint);

  if (today) {
    const points = minimaxTodayPoints(panel);
    setCard('mToday', 'mTodayHint', points == null ? '—' : points,
      '第 ' + (today.dayNo || '?') + ' 天'
        + (today.bonusPoints ? ' · 含奖励 ' + today.bonusPoints + ' 分' : ''));
  } else {
    setCard('mToday', 'mTodayHint', '—',
      status ? '签到面板没有今日记录' : '等待查询');
  }

  if (credits) {
    const parts = [];
    if (credits.todayCount != null) parts.push('今日入账 ' + credits.todayCount + ' 笔');
    if (credits.count != null) parts.push('账本 ' + credits.count + ' 条');
    setCard('mCredits', 'mCreditsHint', minimaxFmt(credits.remaining),
      parts.join(' · ') || '积分账本');
  } else if (panel) {
    const claimedDays = Number(panel.claimedDays) || 0;
    setCard('mCredits', 'mCreditsHint', minimaxFmt(panel.totalPoints),
      '本周期已签 ' + claimedDays + ' 天');
  } else {
    setCard('mCredits', 'mCreditsHint', '—',
      status ? '积分账本不可用' : '等待查询');
  }

  const source = (status && status.source) || (doctor && doctor.token_source);
  const region = (status && status.region) || (doctor && doctor.region) || '';
  const buildEnv = (status && status.build_env) || (doctor && doctor.build_env) || '';
  const format = doctor && doctor.credential_format;
  const expires = (doctor && doctor.token_expires_at)
    || (status && status.token_expires_at) || '';
  const credentialPath = (doctor && doctor.credential_path)
    || (doctor && doctor.looked_in && doctor.looked_in[0]) || '';
  setMinimaxDd(0, minimaxSourceText(source), (doctor && doctor.token_source) || source || '');
  setMinimaxDd(1, [region, buildEnv].filter(Boolean).join(' / ') || '—');
  setMinimaxDd(2, format === 'oauth' ? 'OAuth 凭据'
    : (format === 'legacy-jwt' ? '旧版 JWT' : (format || '—')));
  setMinimaxDd(3, expires || '—');
  setMinimaxDd(4, credentialPath || '—', credentialPath);
  setMinimaxDd(5, MINIMAX_DATA && MINIMAX_DATA.at ? MINIMAX_DATA.at : '—');
}

function renderMinimaxAccount(status, doctor) {
  if (pageMinimized('minimax')) return;
  const box = $('minimaxAccounts');
  if (!box) return;
  const at = $('minimaxAccountAt');
  box.innerHTML = '';

  if (!status && !doctor) {
    traeEmpty(box, MINIMAX_DATA && MINIMAX_DATA.error
      ? 'MiniMax 账号不可用：' + MINIMAX_DATA.error
      : '尚未读取到 MiniMax Code 登录态，可点击「刷新监控」重试');
    if (at) at.textContent = '尚未刷新';
    return;
  }

  const envToken = !!(doctor && doctor.token_source === 'env');
  const source = (status && status.source) || (doctor && doctor.token_source) || '';
  const display = envToken ? 'MiniMax Code 环境变量' : 'MiniMax Code';
  const subParts = [];
  const region = (status && status.region) || (doctor && doctor.region) || '';
  const buildEnv = (status && status.build_env) || (doctor && doctor.build_env) || '';
  if (region) subParts.push(String(region).toUpperCase());
  if (buildEnv) subParts.push(String(buildEnv));
  if (doctor && doctor.user_id) subParts.push('UID ' + doctor.user_id);
  if (envToken) subParts.push('MINIMAX_TOKEN');
  else if (source === 'client') subParts.push('桌面端 OAuth');
  else if (source) subParts.push(minimaxSourceText(source));

  let stateText = '待检测';
  let stateKind = 'warn';
  const doctorResult = String((doctor && doctor.result) || '').toUpperCase();
  const statusResult = String((status && status.result) || '').toUpperCase();
  if (doctor) {
    if (doctorResult === 'OK') {
      stateText = '已登录';
      stateKind = 'ok';
    } else if (doctorResult === 'NO_AUTH') {
      stateText = '未登录';
    } else if (doctorResult === 'AUTH_REJECTED' || doctorResult === 'AUTH_REQUIRED') {
      stateText = '需重新登录';
      stateKind = 'err';
    } else {
      stateText = MINIMAX_RESULT_LABEL[doctorResult] || doctorResult || '登录态异常';
      stateKind = 'err';
    }
  } else if (statusResult === 'OK') {
    stateText = '已登录';
    stateKind = 'ok';
  }
  if (MINIMAX_FAIL_RESULTS.indexOf(statusResult) >= 0) {
    stateText = MINIMAX_RESULT_LABEL[statusResult] || statusResult;
    stateKind = 'err';
  }

  const card = document.createElement('article');
  card.className = 'account-card' + (stateKind === 'ok' ? ' active' : '');

  const head = document.createElement('div');
  head.className = 'ta-head';
  const identity = document.createElement('div');
  identity.className = 'ta-identity';
  const name = document.createElement('div');
  name.className = 'ta-name';
  name.textContent = display;
  name.title = display;
  const sub = document.createElement('div');
  sub.className = 'ta-sub';
  sub.textContent = subParts.join(' · ') || 'MiniMax Code 本机账号';
  sub.title = sub.textContent;
  identity.append(name, sub);
  head.append(accountAvatarElement(null, display), identity,
    accountStateElement(stateText, stateKind, (doctor && doctor.report) || ''));
  card.appendChild(head);

  const badges = document.createElement('div');
  badges.className = 'ta-badges';
  if (region) {
    badges.appendChild(traeBadge(String(region).toUpperCase() === 'CN' ? '国内' : '国际',
      String(region).toUpperCase() === 'CN' ? 'region-cn' : 'region-intl'));
  }
  if (envToken) badges.appendChild(traeBadge('环境变量', 'warn'));
  badges.appendChild(traeBadge(
    doctor && doctor.credential_format === 'legacy-jwt' ? '旧版 JWT' : 'OAuth',
    doctor && doctor.credential_format === 'legacy-jwt' ? 'warn' : 'member'));
  if (doctor && doctor.has_refresh_token) badges.appendChild(traeBadge('可自动续期', 'student'));
  card.appendChild(badges);

  const panel = status && status.panel;
  const today = minimaxPanelToday(panel);
  const credits = minimaxCredits(status);
  const metrics = document.createElement('div');
  metrics.className = 'ta-metrics';
  const todayText = status && panel
    ? (minimaxClaimed(status) ? '已签到'
      : (minimaxClaimable(status) ? '可领取' : (today ? '不可领取' : '—')))
    : '—';
  metrics.appendChild(accountMetricElement('今日状态', todayText,
    (status && (status.report || status.description)) || '尚未查询签到面板'));
  metrics.appendChild(accountMetricElement('可用积分',
    credits ? minimaxFmt(credits.remaining) : '—',
    credits ? '积分账本' : '积分账本不可用'));
  metrics.appendChild(accountMetricElement('令牌到期',
    expiresDate(doctor && doctor.token_expires_at) || expiresDate(status && status.token_expires_at) || '未记录',
    (doctor && doctor.token_expires_at) || (status && status.token_expires_at) || '未读取到令牌到期时间',
    'narrow'));
  card.appendChild(metrics);

  const meta = document.createElement('div');
  meta.className = 'ta-meta';
  const metaSource = minimaxSourceText(source);
  meta.textContent = '来源 ' + metaSource
    + (MINIMAX_DATA && MINIMAX_DATA.at ? ' · 最近检测 ' + MINIMAX_DATA.at : '');
  meta.title = (doctor && doctor.credential_path) || metaSource;
  card.appendChild(meta);

  const actions = document.createElement('div');
  actions.className = 'ta-actions';
  const checked = minimaxClaimed(status)
    || !!(MINIMAX_LAST_EVENT && MINIMAX_LAST_EVENT.kind === 'ok'
          && isToday(MINIMAX_LAST_EVENT.at));
  actions.appendChild(accountActionButton(checked ? '已签到' : '签到',
    checked ? '今日已签到，无需重复领取'
      : '领取今日 MiniMax 积分（真实写操作，需二次确认）',
    minimaxClaim, '', MINIMAX_BUSY || checked));
  actions.appendChild(accountActionButton('刷新', '重新查询 MiniMax 登录态与签到面板',
    () => refreshMinimax(false), '', MINIMAX_BUSY));
  card.appendChild(actions);

  box.appendChild(card);
  if (at) at.textContent = MINIMAX_DATA && MINIMAX_DATA.at
    ? '最近检测 ' + MINIMAX_DATA.at : '尚未刷新';
}

function expiresDate(value) {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value).split(' ')[0];
  return d.toLocaleDateString('zh-CN');
}

function minimaxDayTag(day) {
  if (!day) return ['未知', 'locked'];
  if (day.status === 3) return ['已领取', 'claimed'];
  if (day.status === 2) return ['可领取', 'buddy'];
  if (day.status === 1) return ['未开始', 'locked'];
  return ['不可用', 'locked'];
}

function renderMinimaxDays(status) {
  if (pageMinimized('minimax')) return;
  const box = $('minimaxDays');
  if (!box) return;
  const at = $('minimaxPanelAt');
  const panel = status && status.panel;
  const days = panel && Array.isArray(panel.days) ? panel.days : [];
  box.innerHTML = '';
  if (!days.length) {
    traeEmpty(box, status && status.panel
      ? '签到面板里没有日期记录'
      : '当前没有签到面板数据（可能未登录或查询失败）');
    if (at) at.textContent = status && status.day ? status.day : '尚未查询';
    return;
  }
  days.forEach((day) => {
    const el = document.createElement('div');
    el.className = 'qcamp' + (day.status === 3 ? ' claimed' : '');
    const top = document.createElement('div');
    top.className = 'qcamp-top';
    const key = document.createElement('span');
    key.className = 'qcamp-key';
    key.textContent = '第 ' + (day.dayNo || '?') + ' 天' + (day.isToday ? ' · 今天' : '');
    const reward = document.createElement('span');
    reward.className = 'qcamp-reward';
    const base = Number(day.points) || 0;
    const bonus = Number(day.bonusPoints) || 0;
    reward.textContent = '+' + base + (bonus ? ' + ' + bonus : '') + ' 分';
    top.append(key, reward);
    el.appendChild(top);

    const tagRow = document.createElement('div');
    tagRow.className = 'task-top';
    const tagInfo = minimaxDayTag(day);
    const tag = document.createElement('span');
    tag.className = 'tag ' + tagInfo[1];
    tag.textContent = tagInfo[0];
    tagRow.appendChild(tag);
    el.appendChild(tagRow);

    const meta = document.createElement('p');
    meta.className = 'qcamp-meta';
    meta.textContent = (status && status.time_zone) || 'Asia/Shanghai';
    el.appendChild(meta);
    box.appendChild(el);
  });
  if (at) at.textContent = (status && status.report) || status.day || '已同步';
}

function appendMinimaxLog(text, kind) {
  if (pageMinimized('minimax')) return;
  const box = $('minimaxLog');
  if (!box) return;
  kind = kind || classify(text);
  const spec = LOG_KINDS[kind] || LOG_KINDS.info;
  const row = document.createElement('div');
  row.className = 'line t-' + kind;
  const ico = document.createElement('span');
  ico.className = 'ico';
  ico.textContent = spec.ico;
  const txt = document.createElement('span');
  txt.className = 'txt';
  txt.textContent = text;
  row.append(ico, txt);
  box.appendChild(row);
  while (box.childElementCount > 400) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function renderMinimaxLog(log) {
  if (pageMinimized('minimax')) return;
  const box = $('minimaxLog');
  if (!box) return;
  box.innerHTML = '';
  ((log && log.lines) || []).forEach((line) => appendMinimaxLog(line));
  const at = $('minimaxLogAt');
  if (at) at.textContent = log && log.at ? '最近写入 ' + log.at : '尚无日志';
}

function renderMinimax(data) {
  if (pageMinimized('minimax')) return;
  MINIMAX_DATA = data || {};
  applyDesktopInfo({ minimax: MINIMAX_DATA.desktop });
  const ok = MINIMAX_DATA.ok !== false;
  const status = MINIMAX_DATA.status || null;
  const doctor = MINIMAX_DATA.doctor || null;
  if (!ok) {
    setCard('mState', 'mStateHint', '不可用',
      MINIMAX_DATA.error || '请检查 minimax_signin.py 是否存在');
    setCard('mToday', 'mTodayHint', '—', '无法读取');
    setCard('mCredits', 'mCreditsHint', '—', '无法读取');
    renderMinimaxAccount(null, null);
    renderMinimaxDays(null);
    renderMinimaxLog(MINIMAX_DATA.log);
    const event = minimaxSideEvent(MINIMAX_DATA);
    minimaxSetDot(event.kind, event.title, event.text);
    setMinimaxAvailability(false);
    if (!MINIMAX_DATA.busy) {
      appendMinimaxLog('MiniMax 监控不可用：' + (MINIMAX_DATA.error || '未知错误'), 'err');
    }
    return;
  }
  renderMinimaxCards(status, doctor);
  renderMinimaxAccount(status, doctor);
  renderMinimaxDays(status);
  renderMinimaxLog(MINIMAX_DATA.log);
  const hint = $('minimaxHint');
  if (hint) {
    hint.textContent = '刷新监控只读；领取按钮会真实调用 MiniMax 接口，并用积分账本复核是否入账。'
      + (status && status.time_zone ? ' 时区：' + status.time_zone : '');
    hint.title = MINIMAX_DATA.path ? '脚本路径：' + MINIMAX_DATA.path : '';
  }
  setMinimaxAvailability(true);
  if (MINIMAX_DATA.busy) {
    MINIMAX_BUSY = true;
    setMinimaxClaimBusy(true);
  } else if (MINIMAX_BUSY) {
    setMinimaxClaimBusy(false);
  }
  minimaxSideState();
  if (MINIMAX_DATA.errors && MINIMAX_DATA.errors.length) {
    MINIMAX_DATA.errors.forEach((line) => appendMinimaxLog(line, 'warn'));
  }
}

function refreshMinimax(silent) {
  if (pageMinimized('minimax') || MINIMAX_LOADING) return Promise.resolve();
  MINIMAX_LOADING = true;
  const epoch = PAGE_EPOCH.minimax;
  const btns = [$('btnMinimaxRefresh'), $('btnMinimaxAccountRefresh')];
  btns.forEach((b) => { if (b) b.disabled = true; });
  if (!MINIMAX_DATA) {
    minimaxSetDot('busy', '正在检测 MiniMax Code 登录态并同步签到面板', '正在检测…');
  }
  if (!silent) appendMinimaxLog('正在读取 MiniMax Code 登录态、签到面板与积分账本…', 'meta');
  return call('minimax_monitor')
    .then((data) => {
      if (epoch !== PAGE_EPOCH.minimax || pageMinimized('minimax')) return;
      MINIMAX_LOADED = true;
      MINIMAX_AT = Date.now();
      renderMinimax(data);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.minimax || pageMinimized('minimax')) return;
      MINIMAX_LOADED = true;
      MINIMAX_AT = Date.now();
      renderMinimax({ ok: false, error: String(e), log: null });
      appendMinimaxLog('刷新 MiniMax 监控失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.minimax) return;
      MINIMAX_LOADING = false;
      btns.forEach((b) => { if (b) b.disabled = false; });
    });
}

function minimaxResetClaim() {
  if (!MINIMAX_PENDING) return;
  const { btn, label } = MINIMAX_PENDING;
  if (btn) {
    btn.classList.remove('confirm');
    btn.textContent = label;
  }
  MINIMAX_PENDING = null;
}

function setMinimaxAvailability(on) {
  if (pageMinimized('minimax')) return;
  const claim = $('btnMinimaxClaim');
  if (claim) claim.disabled = !on;
  if (typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#minimaxAccounts .mini-btn').forEach((b) => {
      b.disabled = !on || b.textContent === '已签到';
    });
  }
}

function setMinimaxClaimBusy(on) {
  if (pageMinimized('minimax')) return;
  MINIMAX_BUSY = !!on;
  const available = !(MINIMAX_DATA && MINIMAX_DATA.ok === false);
  const top = $('btnMinimaxClaim');
  if (top) top.disabled = !!on || !available;
  const refresh = $('btnMinimaxRefresh');
  if (refresh) refresh.disabled = !!on;
  if (typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#minimaxAccounts .mini-btn').forEach((b) => {
      if (b.textContent === '签到' || b.textContent === '已签到') {
        b.disabled = !!on || !available || b.textContent === '已签到';
      } else {
        b.disabled = !!on || !available;
      }
    });
  }
  if (on) minimaxSetDot('busy', 'MiniMax 签到正在执行', '正在领取…');
  else minimaxSideState();
}

function minimaxClaim(eventOrBtn) {
  if (pageMinimized('minimax') || MINIMAX_BUSY) return;
  if (MINIMAX_DATA && MINIMAX_DATA.ok === false) return;
  const epoch = PAGE_EPOCH.minimax;
  let btn = eventOrBtn;
  if (btn && btn.currentTarget) btn = btn.currentTarget;
  if (!btn) btn = $('btnMinimaxClaim');
  if (!btn) return;
  const label = btn.id === 'btnMinimaxClaim' ? '领取今日积分'
    : (minimaxClaimed(MINIMAX_DATA && MINIMAX_DATA.status) ? '已签到' : '签到');
  const confirming = btn.id === 'btnMinimaxClaim';
  const confirmText = confirming ? '确认领取？点此执行' : '确认签到？点此执行';
  const confirmLog = confirming
    ? '待确认：再次点击「确认领取」会真实调用 MiniMax 签到接口'
    : '待确认：再次点击「确认签到」会真实调用 MiniMax 签到接口';

  if (!MINIMAX_PENDING || MINIMAX_PENDING.btn !== btn) {
    minimaxResetClaim();
    MINIMAX_PENDING = { btn, label };
    btn.classList.add('confirm');
    btn.textContent = confirmText;
    appendMinimaxLog(confirmLog, 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.minimax) minimaxResetClaim();
    }, 8000);
    return;
  }

  minimaxResetClaim();
  setMinimaxClaimBusy(true);
  if (btn && btn.id !== 'btnMinimaxClaim') btn.disabled = true;
  appendMinimaxLog('正在签到 MiniMax Code…', 'cmd');
  call('minimax_claim')
    .then((r) => {
      if (epoch !== PAGE_EPOCH.minimax || pageMinimized('minimax')) return;
      if (r && !r.ok) {
        setMinimaxClaimBusy(false);
        appendMinimaxLog('签到未启动：' + (r.error || '未知错误'), 'err');
        refreshMinimax(true);
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.minimax || pageMinimized('minimax')) return;
      setMinimaxClaimBusy(false);
      appendMinimaxLog('签到调用失败：' + e, 'err');
    });
}

function onMinimaxDone(data) {
  if (pageMinimized('minimax')) return;
  minimaxResetClaim();
  setMinimaxClaimBusy(false);
  if (data) recordMinimaxOutcome(data.payload, data.exit, data.error);
  const btn = $('btnMinimaxClaim');
  if (btn) {
    btn.textContent = '领取今日积分';
    btn.classList.remove('confirm');
  }
  if (data && data.payload) {
    const result = String(data.payload.result || '').toUpperCase();
    const report = data.payload.report || result;
    appendMinimaxLog((MINIMAX_RESULT_LABEL[result] || result || '完成') + '：' + report,
      data.exit === 0 ? 'ok' : 'warn');
  } else if (data && data.error) {
    appendMinimaxLog('签到异常：' + data.error, 'err');
  }
  if (data && data.log) renderMinimaxLog(data.log);
  minimaxSideState();
  refreshMinimax(true);
  refreshMinimaxService(true);
}

function renderMinimaxService(s) {
  if (pageMinimized('minimax')) return;
  MINIMAX_SERVICE = s || {};
  const supported = MINIMAX_SERVICE.supported !== false;
  const ok = MINIMAX_SERVICE.ok !== false;
  const tasks = MINIMAX_SERVICE.tasks || [];
  const task = tasks[0] || {};

  const pill = $('msvcState');
  if (!pill) return;
  let pillText = '未检测';
  let pillKind = '';
  if (!supported) {
    pillText = '仅 Windows';
    pillKind = 'warn';
  } else if (!ok) {
    pillText = '读取失败';
    pillKind = 'err';
  } else if (MINIMAX_SERVICE.running) {
    pillText = '运行中';
    pillKind = 'busy';
  } else if (MINIMAX_SERVICE.installed && MINIMAX_SERVICE.enabled) {
    pillText = '已启用';
    pillKind = 'ok';
  } else if (MINIMAX_SERVICE.installed) {
    pillText = '已停用';
    pillKind = 'warn';
  } else {
    pillText = '未安装';
  }
  pill.textContent = pillText;
  pill.className = 'svc-pill ' + pillKind;

  const summary = $('msvcSummary');
  if (summary) {
    if (!supported) {
      summary.textContent = 'MiniMax 计划任务使用 Windows 任务计划程序，当前平台不支持。';
    } else if (!ok) {
      summary.textContent = '状态读取失败：' + (MINIMAX_SERVICE.error || '未知错误');
    } else if (!MINIMAX_SERVICE.installed) {
      summary.textContent = '尚未安装 MinimaxDailyCheckin。点击「安装 / 修复」创建独立任务；'
        + '默认从 08:05 起每天随机运行 8 次，不会改动其他平台的任务。';
    } else if (MINIMAX_SERVICE.enabled) {
      summary.textContent = 'MinimaxDailyCheckin 已启用'
        + (MINIMAX_SERVICE.next_run ? '，下次运行 ' + MINIMAX_SERVICE.next_run : '') + '。';
    } else {
      summary.textContent = 'MinimaxDailyCheckin 已安装但被停用；点击「启用」恢复自动签到。';
    }
  }

  syncServiceAlert('msvcAlert', (supported && !ok) ? MINIMAX_SERVICE : null,
    '读取 MiniMax 计划任务状态');

  const box = $('msvcTasks');
  if (box) {
    box.innerHTML = '';
    tasks.forEach((t) => box.appendChild(makeServiceNode(t)));
  }

  const log = $('msvcLog');
  if (log) {
    if (MINIMAX_SERVICE.log && MINIMAX_SERVICE.log.line) {
      log.textContent = '最近日志 ' + (MINIMAX_SERVICE.log.at || '') + ' · '
        + MINIMAX_SERVICE.log.line;
      log.title = (MINIMAX_SERVICE.log.path || '') + '\n' + MINIMAX_SERVICE.log.line;
    } else {
      log.textContent = '';
      log.title = '';
    }
  }

  let taskText = '—';
  let taskHint = '未检测';
  if (!supported) {
    taskText = '仅 Windows';
    taskHint = '计划任务管理不可用';
  } else if (!ok) {
    taskText = '读取失败';
    taskHint = MINIMAX_SERVICE.error || '';
  } else if (!task.installed) {
    taskText = '未安装';
    taskHint = '点击「安装 / 修复」创建 MinimaxDailyCheckin';
  } else if (task.state === 'Running') {
    taskText = '运行中';
    taskHint = '上次 ' + (task.last_run || '尚未运行');
  } else if (task.enabled) {
    taskText = '已启用';
    taskHint = task.next_run ? '下次 ' + task.next_run : '等待调度';
  } else {
    taskText = '已停用';
    taskHint = '点击「启用」恢复自动签到';
  }
  setCard('mTask', 'mTaskHint', taskText, taskHint);

  const installed = !!MINIMAX_SERVICE.installed_count;
  const anyEnabled = tasks.some((t) => t.installed && t.enabled);
  const canUse = supported && ok && !MINIMAX_SVC_BUSY;
  const setBtn = (id, disabled) => {
    const b = $(id);
    if (b) b.disabled = disabled;
  };
  setBtn('btnMSvcInstall', !canUse);
  setBtn('btnMSvcEnable', !canUse || !installed || !!MINIMAX_SERVICE.enabled);
  setBtn('btnMSvcDisable', !canUse || !installed || !anyEnabled);
  setBtn('btnMSvcRun', !canUse || !installed || !anyEnabled);
  setBtn('btnMSvcStop', !canUse || !MINIMAX_SERVICE.running);
  setBtn('btnMSvcUninstall', !canUse || !installed);
  setBtn('btnMSvcRefresh', MINIMAX_SVC_BUSY);
}

function setMinimaxServiceBusy(on) {
  if (pageMinimized('minimax')) return;
  MINIMAX_SVC_BUSY = on;
  const pill = $('msvcState');
  if (pill && on) {
    pill.textContent = '处理中…';
    pill.className = 'svc-pill busy';
  }
  Object.keys(MINIMAX_SVC_BUTTONS).forEach((key) => {
    if (!on) return;
    const b = $(MINIMAX_SVC_BUTTONS[key]);
    if (b) b.disabled = true;
  });
  const refresh = $('btnMSvcRefresh');
  if (refresh) refresh.disabled = on;
  if (!on) renderMinimaxService(MINIMAX_SERVICE || {});
}

function resetMinimaxSvcPending() {
  if (!MINIMAX_SVC_PENDING) return;
  const btn = $(MINIMAX_SVC_BUTTONS[MINIMAX_SVC_PENDING]);
  if (btn) {
    btn.classList.remove('confirm');
    if (btn.dataset.label) {
      btn.textContent = btn.dataset.label;
      delete btn.dataset.label;
    }
  }
  MINIMAX_SVC_PENDING = null;
}

function minimaxServiceAction(action) {
  if (MINIMAX_SVC_BUSY || pageMinimized('minimax')) return;
  const btn = $(MINIMAX_SVC_BUTTONS[action]);
  if (!btn) return;
  const epoch = PAGE_EPOCH.minimax;
  const label = MINIMAX_SVC_ACTION_LABEL[action] || action;

  if (MINIMAX_SVC_CONFIRM[action] && MINIMAX_SVC_PENDING !== action) {
    resetMinimaxSvcPending();
    MINIMAX_SVC_PENDING = action;
    if (!btn.dataset) btn.dataset = {};
    btn.dataset.label = btn.textContent;
    btn.classList.add('confirm');
    btn.textContent = '确认' + label + '？';
    appendMinimaxLog('待确认：' + label + ' MiniMax 计划任务（再次点击按钮执行）', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.minimax && MINIMAX_SVC_PENDING) resetMinimaxSvcPending();
    }, 8000);
    return;
  }

  resetMinimaxSvcPending();
  setMinimaxServiceBusy(true);
  appendMinimaxLog('MiniMax 计划任务：' + label + '…', 'cmd');
  call('minimax_service_action', action)
    .then((r) => {
      if (epoch !== PAGE_EPOCH.minimax || pageMinimized('minimax')) return;
      if (r && r.ok) {
        setServiceAlert('msvcAlert', null);
        appendMinimaxLog('MiniMax 计划任务：' + (r.message || (label + '完成')), 'ok');
      } else {
        setServiceAlert('msvcAlert', r || { ok: false, error: '操作失败' });
        appendMinimaxLog('MiniMax 计划任务：'
          + ((r && (r.error || r.message)) || '操作失败'), 'err');
      }
      if (r && r.status) renderMinimaxService(r.status);
      else return refreshMinimaxService(true);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.minimax || pageMinimized('minimax')) return;
      setServiceAlert('msvcAlert', { ok: false, error: '调用后台失败：' + e,
        code: 'ipc-failed' });
      appendMinimaxLog('MiniMax 计划任务调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.minimax) return;
      MINIMAX_SVC_BUSY = false;
      refreshMinimaxService(true).finally(() => setMinimaxServiceBusy(false));
    });
}

function refreshMinimaxService(silent) {
  if (pageMinimized('minimax') || MINIMAX_SVC_BUSY || MINIMAX_SVC_REFRESHING) {
    return Promise.resolve();
  }
  MINIMAX_SVC_REFRESHING = true;
  const epoch = PAGE_EPOCH.minimax;
  const seq = ++MINIMAX_SVC_SEQ;
  const btn = $('btnMSvcRefresh');
  if (btn) btn.disabled = true;
  return call('minimax_service_status')
    .then((s) => {
      if (epoch !== PAGE_EPOCH.minimax || seq !== MINIMAX_SVC_SEQ) return;
      if (pageMinimized('minimax')) return;
      renderMinimaxService(s);
      if (!silent && s && s.ok === false) {
        appendMinimaxLog('读取 MiniMax 计划任务失败：' + (s.error || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.minimax || seq !== MINIMAX_SVC_SEQ) return;
      if (pageMinimized('minimax')) return;
      renderMinimaxService({ supported: true, ok: false, error: String(e), tasks: [] });
      appendMinimaxLog('读取 MiniMax 计划任务异常：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.minimax) return;
      MINIMAX_SVC_REFRESHING = false;
      if (seq === MINIMAX_SVC_SEQ) {
        const refresh = $('btnMSvcRefresh');
        if (refresh) refresh.disabled = MINIMAX_SVC_BUSY;
      }
    });
}

function scheduleMinimaxServicePoll() {
  if (MINIMAX_SVC_TIMER) clearPageTimer(MINIMAX_SVC_TIMER);
  MINIMAX_SVC_TIMER = null;
  if (pageMinimized('minimax')) return;
  const epoch = PAGE_EPOCH.minimax;
  const delay = (MINIMAX_SERVICE && MINIMAX_SERVICE.running) ? 20000 : 180000;
  MINIMAX_SVC_TIMER = setTimeout(() => {
    MINIMAX_SVC_TIMER = null;
    if (epoch !== PAGE_EPOCH.minimax || pageMinimized('minimax')) return;
    if (document.hidden || CURRENT_PAGE !== 'minimax') {
      scheduleMinimaxServicePoll();
      return;
    }
    refreshMinimaxService(true).finally(scheduleMinimaxServicePoll);
  }, delay);
}

/* ---------- 豆包多账号监控 ---------- */

const DOUBAO_RESULT_LABEL = {
  OK: '正常',
  CLAIMED: '签到成功',
  ALREADY: '今日已签到',
  NO_TASK: '没有签到任务',
  DRY_RUN: '仅预览',
  NO_AUTH: '未登录',
  AUTH_REJECTED: '登录态失效',
  AUTH_ERROR: '登录态异常',
  FORBIDDEN: '无权限',
  NETWORK: '网络异常',
  TIMEOUT: '请求超时',
  ERROR: '失败',
  FAILED: '失败',
};

const DOUBAO_FAIL_RESULTS = [
  'AUTH_REJECTED', 'AUTH_ERROR', 'FORBIDDEN', 'NETWORK', 'TIMEOUT',
  'ERROR', 'FAILED',
];

const DOUBAO_SVC_BUTTONS = {
  install: 'btnDSvcInstall',
  uninstall: 'btnDSvcUninstall',
  enable: 'btnDSvcEnable',
  disable: 'btnDSvcDisable',
  run: 'btnDSvcRun',
  stop: 'btnDSvcStop',
};

const DOUBAO_SVC_ACTION_LABEL = {
  install: '安装 / 修复',
  uninstall: '卸载',
  enable: '启用',
  disable: '停用',
  run: '立即运行',
  stop: '停止',
};

const DOUBAO_SVC_CONFIRM = { install: true, uninstall: true };

let DOUBAO_DATA = null;
let DOUBAO_SERVICE = null;
let DOUBAO_BUSY = false;
let DOUBAO_PENDING = false;
let DOUBAO_LAST_EVENT = null;
let DOUBAO_EDIT_ID = null;
let DOUBAO_ACCOUNT_PENDING = null;
let DOUBAO_SVC_BUSY = false;
let DOUBAO_SVC_PENDING = null;
let DOUBAO_SVC_REFRESHING = false;
let DOUBAO_SVC_TIMER = null;
let DOUBAO_SVC_SEQ = 0;

function doubaoSetDot(kind, detail, text) {
  return paintSideEvent('doubaoDot', 'doubaoSideHint',
    { kind, title: detail, text });
}

function doubaoNum(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function doubaoFmt(value) {
  const n = doubaoNum(value);
  return n === null ? '—' : n.toLocaleString('zh-CN');
}

function doubaoSourceLabel(source) {
  if (!source) return '未知来源';
  if (source === 'manual') return '手动添加';
  if (source === 'env') return '环境变量';
  if (source === 'import') return '本机导入';
  if (/doubao/i.test(source)) return '豆包客户端';
  if (/chrome/i.test(source)) return 'Chrome';
  if (/edge/i.test(source)) return 'Edge';
  if (/brave/i.test(source)) return 'Brave';
  return String(source);
}

function doubaoStoredMap() {
  const map = {};
  const stored = (DOUBAO_DATA && DOUBAO_DATA.accounts) || [];
  stored.forEach((item) => {
    if (item && item.id) map[item.id] = item;
  });
  return map;
}

/** 合并 status.per_account、doctor.account_list 与本地账号库，界面只展示公开字段。 */
function doubaoRows(data) {
  const source = data || DOUBAO_DATA || {};
  const status = source.status || null;
  const doctor = source.doctor || null;
  const stored = {};
  (source.accounts || []).forEach((item) => {
    if (item && item.id) stored[item.id] = item;
  });
  const merged = {};
  const order = [];
  const touch = (row) => {
    if (!row || !row.id) return null;
    if (!merged[row.id]) {
      merged[row.id] = { id: row.id, name: '', source: '', state: 'unknown' };
      order.push(row.id);
    }
    return merged[row.id];
  };
  ((status && status.per_account) || []).forEach((row) => {
    const target = touch(row);
    if (!target) return;
    Object.assign(target, row);
    target.seen = true;
  });
  ((doctor && doctor.account_list) || []).forEach((row) => {
    const target = touch(row);
    if (!target) return;
    if (!target.name && row.name) target.name = row.name;
    if (!target.source && row.source) target.source = row.source;
    target.has_session = !!row.has_session;
    if (!target.seen) target.state = row.has_session ? 'unknown' : 'auth_invalid';
  });
  Object.keys(stored).forEach((id) => {
    const row = stored[id];
    const target = touch(row);
    if (!target) return;
    target.stored = true;
    target.added_at = row.added_at || '';
    target.updated_at = row.updated_at || '';
    if (!target.name) target.name = row.name || row.id;
    if (!target.source) target.source = row.source || '';
  });
  return order.map((id) => {
    const row = merged[id];
    if (!row.name) row.name = row.id || '豆包账号';
    if (row.stored === undefined && stored[row.id]) row.stored = true;
    return row;
  });
}

function doubaoOkRows(rows) {
  return (rows || []).filter((row) => row && row.ok === true);
}

function doubaoTrackedRows(rows) {
  const list = (rows || []).filter((row) => row && row.ok === true);
  if (list.length) return list;
  return (rows || []).filter((row) => row && row.seen && row.state !== 'no_task');
}

function doubaoTodayPoints(rows) {
  let total = 0;
  (rows || []).forEach((row) => {
    if (row && row.ok === true && row.checked_in) {
      total += doubaoNum(row.reward_amount) || 0;
    }
  });
  if (!total && DOUBAO_LAST_EVENT && DOUBAO_LAST_EVENT.kind === 'ok'
      && isToday(DOUBAO_LAST_EVENT.at)) {
    total = doubaoNum(DOUBAO_LAST_EVENT.points) || 0;
  }
  return total;
}

function doubaoStreak(rows) {
  let best = null;
  (rows || []).forEach((row) => {
    if (!row || row.ok !== true) return;
    const days = doubaoNum(row.continuous_days);
    if (days !== null && (best === null || days > best)) best = days;
  });
  return best;
}

function doubaoSuccessText(points) {
  const amount = doubaoNum(points);
  if (amount !== null && amount > 0) {
    return '今天已签到，成功领取' + amount + '额度！';
  }
  return '今天已签到，成功领取额度！';
}

/** 侧边栏豆包最新事件：图形和文字来自同一份查询 / 领取结论。 */
function doubaoSideEvent(data) {
  const info = data || DOUBAO_DATA || {};
  const status = info.status || null;
  const doctor = info.doctor || null;
  if (!data && !DOUBAO_DATA) {
    return { kind: 'busy', text: '正在检测…', title: '尚未检测豆包登录态' };
  }
  if (info.ok === false) {
    return { kind: 'exception', title: info.error || '豆包监控不可用' };
  }
  if (info.busy || DOUBAO_BUSY) {
    return { kind: 'busy', text: '正在签到…', title: '豆包签到正在执行' };
  }
  const rows = doubaoRows(info);
  const loggedIn = !!(status && (status.logged_in || status.checked_in))
    || rows.some((row) => row.ok === true || row.state === 'checked_in'
      || row.state === 'claimable');
  if (status) {
    const result = String(status.result || '').toUpperCase();
    if (result === 'NO_AUTH') {
      return { kind: 'warn', text: '未登录',
               title: status.report || '没有可用的豆包登录态' };
    }
    if (DOUBAO_FAIL_RESULTS.indexOf(result) >= 0) {
      return { kind: 'err', text: '签到失败，查看日志原因。',
               title: status.report || result };
    }
    if (status.no_task && !loggedIn) {
      return { kind: 'warn', text: '当前没有每日签到任务。',
               title: status.report || '豆包账号里没有每日签到任务' };
    }
    if (status.checked_in) {
      return {
        kind: 'ok',
        text: doubaoSuccessText(doubaoTodayPoints(rows)),
        title: status.report || '豆包账号今日均已签到',
      };
    }
    if (DOUBAO_LAST_EVENT && isToday(DOUBAO_LAST_EVENT.at)) {
      if (DOUBAO_LAST_EVENT.kind === 'err'
          || DOUBAO_LAST_EVENT.kind === 'exception'
          || DOUBAO_LAST_EVENT.kind === 'ok') {
        return DOUBAO_LAST_EVENT;
      }
    }
    if (loggedIn) {
      const tracked = doubaoTrackedRows(rows);
      const checked = tracked.filter((row) => row.checked_in).length;
      if (checked > 0 && checked < tracked.length) {
        return { kind: 'warn', text: '部分账号尚未签到。',
                 title: '今日已签 ' + checked + '/' + tracked.length };
      }
      if (status.result === 'OK' && status.no_task) {
        return { kind: 'warn', text: '当前没有每日签到任务。',
                 title: status.report || '豆包账号里没有每日签到任务' };
      }
      return { kind: 'warn', text: '今日尚未签到，点击一键签到。',
               title: status.report || '豆包今日尚未签到' };
    }
    return { kind: 'warn', text: '未登录',
             title: status.report || '没有可用的豆包登录态' };
  }
  if (doctor) {
    const dr = String(doctor.result || '').toUpperCase();
    if (dr === 'NO_AUTH') {
      return { kind: 'warn', text: '未登录', title: doctor.report || '未找到豆包登录态' };
    }
    if (dr === 'AUTH_REJECTED' || dr === 'AUTH_ERROR') {
      return { kind: 'err', text: '签到失败，查看日志原因。',
               title: doctor.report || '豆包登录态异常' };
    }
    if (dr === 'OK') {
      return { kind: 'warn', text: '已登录，尚未签到。',
               title: doctor.report || '豆包登录态可读' };
    }
    return { kind: 'exception', title: doctor.report || dr };
  }
  return { kind: 'busy', text: '正在检测…', title: '尚未检测豆包登录态' };
}

function doubaoSetSideState() {
  if (pageMinimized('doubao')) return;
  const event = doubaoSideEvent();
  doubaoSetDot(event.kind, event.title, event.text);
}

/** 记录豆包本次签到结果；当天有效。 */
function recordDoubaoOutcome(payload, exit, error) {
  const p = payload && typeof payload === 'object' ? payload : {};
  const result = String(p.result || '').toUpperCase();
  const report = p.report || p.error || error || result;
  const at = Date.now();
  if (result === 'NO_AUTH') {
    DOUBAO_LAST_EVENT = { kind: 'warn', text: '未登录', title: report, at };
  } else if (result === 'CLAIMED' || result === 'ALREADY') {
    DOUBAO_LAST_EVENT = {
      kind: 'ok', text: doubaoSuccessText(p.points), title: report,
      points: p.points, at,
    };
  } else if (result === 'NO_TASK') {
    DOUBAO_LAST_EVENT = { kind: 'warn', text: '当前没有每日签到任务。', title: report, at };
  } else if (result === 'DRY_RUN') {
    DOUBAO_LAST_EVENT = { kind: 'warn', text: '仅预览，未真实签到。', title: report, at };
  } else if (DOUBAO_FAIL_RESULTS.indexOf(result) >= 0 || exit !== 0) {
    DOUBAO_LAST_EVENT = { kind: 'err', text: '签到失败，查看日志原因。', title: report, at };
  } else if (result) {
    DOUBAO_LAST_EVENT = { kind: 'exception', title: report || result, at };
  } else {
    DOUBAO_LAST_EVENT = null;
  }
}

function setDoubaoDd(index, value, title) {
  const dds = $('doubaoKv') ? $('doubaoKv').querySelectorAll('dd') : [];
  const dd = dds[index];
  if (!dd) return;
  dd.textContent = value == null || value === '' ? '—' : String(value);
  dd.title = title || '';
}

function renderDoubaoCards(data) {
  if (pageMinimized('doubao')) return;
  const status = data.status || null;
  const doctor = data.doctor || null;
  const rows = doubaoRows(data);
  const tracked = doubaoTrackedRows(rows);
  const checked = tracked.filter((row) => row.checked_in).length;
  const total = tracked.length;

  let stateText = '—';
  let stateHint = '等待查询';
  if (status) {
    const result = String(status.result || '').toUpperCase();
    if (result === 'NO_AUTH') {
      stateText = '未登录';
    } else if (status.no_task && !status.logged_in) {
      stateText = '无签到任务';
    } else if (status.checked_in) {
      stateText = '今日已签到';
    } else if (status.logged_in) {
      stateText = '待签到';
    } else {
      stateText = DOUBAO_RESULT_LABEL[result] || result || '异常';
    }
    stateHint = status.report || status.error || '';
  } else if (doctor) {
    const dr = String(doctor.result || '').toUpperCase();
    stateText = dr === 'OK' ? '未签到' : (DOUBAO_RESULT_LABEL[dr] || dr || '—');
    stateHint = doctor.report || '';
  }
  setCard('dState', 'dStateHint', stateText, stateHint);

  if (status && (status.result === 'OK' || status.logged_in)) {
    const points = doubaoTodayPoints(rows);
    setCard('dPoints', 'dPointsHint', points,
      total ? '已签 ' + checked + '/' + total + ' 个账号' : '今日签到奖励额度');
  } else {
    setCard('dPoints', 'dPointsHint', '—',
      status ? '查询失败或未登录' : '等待查询');
  }

  const streak = doubaoStreak(rows);
  setCard('dStreak', 'dStreakHint', streak == null ? '—' : streak,
    streak == null ? '暂无连续签到记录' : '最长连续签到天数');

  setDoubaoDd(0, status ? (status.checked_in ? '是'
    : (status.logged_in ? '否' : '—')) : '—');
  setDoubaoDd(1, status && (status.result === 'OK' || status.logged_in)
    ? doubaoTodayPoints(rows) : '—');
  setDoubaoDd(2, streak == null ? '—' : streak + ' 天');
  setDoubaoDd(3, rows.length ? rows.length + ' 个' : '—');
  setDoubaoDd(4, doctor
    ? (doctor.result === 'OK' ? '可读取' : (DOUBAO_RESULT_LABEL[doctor.result] || doctor.result || '异常'))
    : '—', (doctor && doctor.report) || '');
  setDoubaoDd(5, data.at || '—');
}

function doubaoStateLabel(row) {
  const state = String((row && row.state) || '');
  if (state === 'checked_in') return ['今日已签', 'ok'];
  if (state === 'claimable') return ['待签到', 'warn'];
  if (state === 'no_task') return ['无签到任务', 'off'];
  if (state === 'auth_invalid') return ['登录态失效', 'err'];
  if (state === 'error') return ['查询异常', 'err'];
  if (row && row.has_session === false) return ['缺少会话', 'err'];
  if (row && row.has_session) return ['已登录', 'ok'];
  return ['待检测', 'warn'];
}

function renderDoubaoAccounts(data) {
  if (pageMinimized('doubao')) return;
  const box = $('doubaoAccounts');
  if (!box) return;
  const at = $('doubaoAccountsAt');
  const rows = doubaoRows(data);
  box.innerHTML = '';

  if (!rows.length) {
    traeEmpty(box, '还没有豆包账号。登录豆包电脑版或 Chrome / Edge / Brave 后点击'
      + '「从本机导入」，也可以点击「添加账号」粘贴 Cookie。');
    if (at) at.textContent = data && data.at ? '刷新于 ' + data.at : '尚未刷新';
    return;
  }

  rows.forEach((row) => {
    const card = document.createElement('article');
    card.className = 'account-card trae-account'
      + (row.ok === true && row.checked_in ? ' active' : '');

    const head = document.createElement('div');
    head.className = 'ta-head';
    const display = row.name || row.id || '豆包账号';
    const identity = document.createElement('div');
    identity.className = 'ta-identity';
    const name = document.createElement('div');
    name.className = 'ta-name';
    name.textContent = display;
    name.title = display;
    const sub = document.createElement('div');
    sub.className = 'ta-sub';
    const subParts = [doubaoSourceLabel(row.source)];
    if (row.has_session) subParts.push('会话有效');
    else if (row.has_session === false) subParts.push('缺少 sessionid');
    sub.textContent = subParts.join(' · ');
    sub.title = sub.textContent;
    identity.append(name, sub);
    const info = doubaoStateLabel(row);
    head.append(accountAvatarElement(null, display), identity,
      accountStateElement(info[0], info[1], row.error || row.message || ''));
    card.appendChild(head);

    const badges = document.createElement('div');
    badges.className = 'ta-badges';
    badges.appendChild(traeBadge(doubaoSourceLabel(row.source),
      row.stored ? 'member' : 'warn'));
    if (row.state === 'no_task' && row.kinds && row.kinds.length) {
      badges.appendChild(traeBadge('任务: ' + row.kinds.join('/'), 'warn'));
    }
    if (row.stored) badges.appendChild(traeBadge('已保存', 'student'));
    card.appendChild(badges);

    const metrics = document.createElement('div');
    metrics.className = 'ta-metrics';
    metrics.appendChild(accountMetricElement('连续签到',
      row.continuous_days != null ? row.continuous_days + ' 天' : '—',
      '连续签到天数'));
    metrics.appendChild(accountMetricElement('今日奖励',
      row.reward_amount != null ? '+' + doubaoFmt(row.reward_amount) : '—',
      '每日签到奖励额度'));
    metrics.appendChild(accountMetricElement('累计额度',
      row.total_amount != null ? doubaoFmt(row.total_amount) : '—',
      '当前累计体验额度', 'narrow'));
    card.appendChild(metrics);

    const meta = document.createElement('div');
    meta.className = 'ta-meta';
    const idText = row.id ? String(row.id) : '—';
    meta.textContent = 'ID ' + (idText.length > 16 ? idText.slice(0, 16) + '…' : idText)
      + (row.updated_at ? ' · 更新 ' + row.updated_at : '');
    meta.title = row.error || row.message || idText;
    card.appendChild(meta);

    if (row.stored) {
      const actions = document.createElement('div');
      actions.className = 'ta-actions';
      const armed = DOUBAO_ACCOUNT_PENDING
        && DOUBAO_ACCOUNT_PENDING.id === row.id;
      const rename = document.createElement('button');
      rename.type = 'button';
      rename.className = 'mini-btn';
      rename.dataset.doubaoAction = 'rename';
      rename.dataset.doubaoId = row.id;
      rename.textContent = '改名';
      rename.title = '修改豆包账号备注名';
      rename.disabled = DOUBAO_BUSY;
      actions.appendChild(rename);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'mini-btn danger' + (armed ? ' confirm' : '');
      remove.dataset.doubaoAction = 'remove';
      remove.dataset.doubaoId = row.id;
      remove.textContent = armed && DOUBAO_ACCOUNT_PENDING.action === 'remove'
        ? '确认删除？' : '删除';
      remove.title = '从本机删除这个豆包账号（需要二次确认）';
      remove.disabled = DOUBAO_BUSY;
      actions.appendChild(remove);
      card.appendChild(actions);
    }

    box.appendChild(card);
  });
  if (at) at.textContent = data && data.at ? '刷新于 ' + data.at : '尚未刷新';
}

function renderDoubaoDetail(data) {
  if (pageMinimized('doubao')) return;
  const box = $('doubaoDetail');
  if (!box) return;
  const at = $('doubaoDetailAt');
  const rows = doubaoRows(data);
  box.innerHTML = '';
  if (!rows.length) {
    traeEmpty(box, '当前没有账号状态记录（可能尚未登录或查询失败）');
    if (at) at.textContent = data && data.at ? data.at : '尚未查询';
    return;
  }
  rows.forEach((row) => {
    const el = document.createElement('div');
    el.className = 'qcamp' + (row.ok === true && row.checked_in ? ' claimed' : '');
    const top = document.createElement('div');
    top.className = 'qcamp-top';
    const key = document.createElement('span');
    key.className = 'qcamp-key';
    key.textContent = row.name || row.id || '豆包账号';
    const reward = document.createElement('span');
    reward.className = 'qcamp-reward';
    if (row.reward_amount != null) reward.textContent = '+' + doubaoFmt(row.reward_amount);
    else if (row.continuous_days != null) reward.textContent = '连签 ' + row.continuous_days + ' 天';
    else reward.textContent = '';
    top.append(key, reward);
    el.appendChild(top);

    const tagRow = document.createElement('div');
    tagRow.className = 'task-top';
    const info = doubaoStateLabel(row);
    const tag = document.createElement('span');
    tag.className = 'tag ' + (info[1] === 'ok' ? 'claimed' : info[1] === 'err' ? 'locked' : 'buddy');
    tag.textContent = info[0];
    tagRow.appendChild(tag);
    el.appendChild(tagRow);

    const meta = document.createElement('p');
    meta.className = 'qcamp-meta';
    meta.textContent = [
      doubaoSourceLabel(row.source),
      row.message || row.error || '',
      row.kinds && row.kinds.length ? '现有任务：' + row.kinds.join('/') : '',
    ].filter(Boolean).join(' · ');
    el.appendChild(meta);
    box.appendChild(el);
  });
  if (at) at.textContent = data && data.at ? data.at : '已同步';
}

function appendDoubaoLog(text, kind) {
  if (pageMinimized('doubao')) return;
  const box = $('doubaoLog');
  if (!box) return;
  kind = kind || classify(text);
  const spec = LOG_KINDS[kind] || LOG_KINDS.info;
  const row = document.createElement('div');
  row.className = 'line t-' + kind;
  const ico = document.createElement('span');
  ico.className = 'ico';
  ico.textContent = spec.ico;
  const txt = document.createElement('span');
  txt.className = 'txt';
  txt.textContent = text;
  row.append(ico, txt);
  box.appendChild(row);
  while (box.childElementCount > 400) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function renderDoubaoLog(log) {
  if (pageMinimized('doubao')) return;
  const box = $('doubaoLog');
  if (!box) return;
  box.innerHTML = '';
  ((log && log.lines) || []).forEach((line) => appendDoubaoLog(line));
  const at = $('doubaoLogAt');
  if (at) at.textContent = log && log.at ? '最近写入 ' + log.at : '尚无日志';
}

function renderDoubao(data) {
  if (pageMinimized('doubao')) return;
  DOUBAO_DATA = data || {};
  applyDesktopInfo({ doubao: DOUBAO_DATA.desktop });
  const ok = DOUBAO_DATA.ok !== false;
  if (!ok) {
    setCard('dState', 'dStateHint', '不可用',
      DOUBAO_DATA.error || '请检查 doubao_signin.py 是否存在');
    setCard('dPoints', 'dPointsHint', '—', '无法读取');
    setCard('dStreak', 'dStreakHint', '—', '无法读取');
    renderDoubaoAccounts(null);
    renderDoubaoDetail(null);
    renderDoubaoLog(DOUBAO_DATA.log);
    const event = doubaoSideEvent(DOUBAO_DATA);
    doubaoSetDot(event.kind, event.title, event.text);
    if (!DOUBAO_DATA.busy) {
      appendDoubaoLog('豆包监控不可用：' + (DOUBAO_DATA.error || '未知错误'), 'err');
    }
    setDoubaoAvailability(false);
    return;
  }
  renderDoubaoCards(DOUBAO_DATA);
  renderDoubaoAccounts(DOUBAO_DATA);
  renderDoubaoDetail(DOUBAO_DATA);
  renderDoubaoLog(DOUBAO_DATA.log);
  const hint = $('doubaoHint');
  if (hint) {
    const rows = doubaoRows(DOUBAO_DATA);
    hint.textContent = '刷新监控只读；一键签到与账号操作会真实改动本地账号或服务端签到状态，'
      + 'Cookie 加密保存在本机且不会回显。'
      + (rows.length ? ' 当前共 ' + rows.length + ' 个账号。' : '');
    hint.title = DOUBAO_DATA.path ? '脚本路径：' + DOUBAO_DATA.path : '';
  }
  setDoubaoAvailability(true);
  if (DOUBAO_DATA.busy) {
    DOUBAO_BUSY = true;
    setDoubaoBusy(true, '任务执行中…');
  } else if (DOUBAO_BUSY) {
    setDoubaoBusy(false);
  }
  doubaoSetSideState();
  if (DOUBAO_DATA.errors && DOUBAO_DATA.errors.length) {
    DOUBAO_DATA.errors.forEach((line) => appendDoubaoLog(line, 'warn'));
  }
}

function refreshDoubao(silent) {
  if (pageMinimized('doubao') || DOUBAO_LOADING) return Promise.resolve();
  DOUBAO_LOADING = true;
  const epoch = PAGE_EPOCH.doubao;
  const btn = $('btnDoubaoRefresh');
  if (btn) btn.disabled = true;
  if (!DOUBAO_DATA) {
    doubaoSetDot('busy', '正在检测豆包账号与登录态', '正在检测…');
  }
  if (!silent) appendDoubaoLog('正在读取豆包账号、签到状态与日志…', 'meta');
  return call('doubao_monitor')
    .then((data) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      if (data && data.busy && DOUBAO_DATA
          && !(doubaoRows(data) || []).length) {
        DOUBAO_DATA.log = data.log || DOUBAO_DATA.log;
        DOUBAO_DATA.busy = true;
        renderDoubaoLog(DOUBAO_DATA.log);
        doubaoSetSideState();
        return;
      }
      DOUBAO_LOADED = true;
      DOUBAO_AT = Date.now();
      renderDoubao(data);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      DOUBAO_LOADED = true;
      DOUBAO_AT = Date.now();
      renderDoubao({ ok: false, error: String(e), log: null });
      appendDoubaoLog('刷新豆包监控失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.doubao) return;
      DOUBAO_LOADING = false;
      if (btn) btn.disabled = false;
    });
}

function setDoubaoAvailability(on) {
  if (pageMinimized('doubao')) return;
  const ids = ['btnDoubaoCheckin', 'btnDoubaoImport', 'btnDoubaoAdd',
    'btnDoubaoAccountsRefresh'];
  ids.forEach((id) => {
    const btn = $(id);
    if (btn) btn.disabled = !on;
  });
  if (!on && typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#doubaoAccounts [data-doubao-action]').forEach((b) => {
      b.disabled = true;
    });
  }
}

function setDoubaoBusy(on, label) {
  if (pageMinimized('doubao')) return;
  DOUBAO_BUSY = !!on;
  const ids = ['btnDoubaoCheckin', 'btnDoubaoImport', 'btnDoubaoAdd',
    'btnDoubaoAccountsRefresh'];
  const available = !!(DOUBAO_DATA && DOUBAO_DATA.ok !== false);
  ids.forEach((id) => {
    const btn = $(id);
    if (btn) btn.disabled = !available || !!on;
  });
  if (typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#doubaoAccounts [data-doubao-action]').forEach((b) => {
      b.disabled = !!on || !available;
    });
  }
  if (on) {
    doubaoSetDot('busy', label || '豆包任务正在执行', '正在签到…');
  } else {
    doubaoSetSideState();
  }
}

function doubaoResetCheckin() {
  if (!DOUBAO_PENDING) return;
  const btn = $('btnDoubaoCheckin');
  if (btn) {
    btn.classList.remove('confirm');
    btn.textContent = '一键签到';
  }
  DOUBAO_PENDING = false;
}

function doubaoCheckin() {
  if (pageMinimized('doubao') || DOUBAO_BUSY) return;
  if (DOUBAO_DATA && DOUBAO_DATA.ok === false) return;
  const epoch = PAGE_EPOCH.doubao;
  const btn = $('btnDoubaoCheckin');
  if (!DOUBAO_PENDING) {
    DOUBAO_PENDING = true;
    if (btn) {
      btn.classList.add('confirm');
      btn.textContent = '确认签到？点此执行';
    }
    appendDoubaoLog('待确认：再次点击会真实调用豆包签到接口，逐个账号签到', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.doubao) doubaoResetCheckin();
    }, 8000);
    return;
  }
  doubaoResetCheckin();
  setDoubaoBusy(true, '正在签到…');
  appendDoubaoLog('正在签到豆包账号…', 'cmd');
  call('doubao_claim')
    .then((r) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      if (r && r.ok === false) {
        setDoubaoBusy(false);
        appendDoubaoLog('签到未启动：' + (r.error || '未知错误'), 'err');
        refreshDoubao(true);
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      setDoubaoBusy(false);
      appendDoubaoLog('签到调用失败：' + e, 'err');
    });
}

function onDoubaoDone(data) {
  if (pageMinimized('doubao')) return;
  doubaoResetCheckin();
  setDoubaoBusy(false);
  if (data) recordDoubaoOutcome(data.payload, data.exit, data.error);
  const btn = $('btnDoubaoCheckin');
  if (btn) {
    btn.textContent = '一键签到';
    btn.classList.remove('confirm');
  }
  const payload = data && data.payload ? data.payload : null;
  if (payload) {
    const result = String(payload.result || '').toUpperCase();
    appendDoubaoLog((DOUBAO_RESULT_LABEL[result] || result || '完成') + '：'
      + (payload.report || payload.message || ''),
      data.exit === 0 ? 'ok' : 'warn');
    (payload.per_account || []).forEach((row) => {
      if (!row || typeof row !== 'object') return;
      const mark = row.ok ? '✔' : '✖';
      const gained = row.points ? ' +' + row.points : '';
      appendDoubaoLog('  ' + mark + ' ' + (row.name || '账号') + gained
        + ' ' + (row.message || row.outcome || ''), row.ok ? 'ok' : 'warn');
    });
  } else if (data && data.error) {
    appendDoubaoLog('签到异常：' + data.error, 'err');
  }
  if (data && data.log) renderDoubaoLog(data.log);
  doubaoSetSideState();
  refreshDoubao(true);
  refreshDoubaoService(true);
}

function doubaoImport(btn) {
  if (pageMinimized('doubao') || DOUBAO_BUSY || DOUBAO_LOADING) return Promise.resolve();
  const epoch = PAGE_EPOCH.doubao;
  const button = btn || $('btnDoubaoImport');
  if (button) button.disabled = true;
  appendDoubaoLog('正在扫描本机豆包客户端 / 浏览器 Cookie 并导入账号…', 'cmd');
  return call('doubao_import')
    .then((r) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      if (!r || r.ok === false) {
        const reason = (r && (r.report || r.error)) || '未找到可导入的豆包登录态';
        appendDoubaoLog('导入豆包账号：' + reason, r && r.result === 'NO_AUTH' ? 'warn' : 'err');
      } else {
        appendDoubaoLog('导入豆包账号：' + (r.report || '完成'), 'ok');
        appendDoubaoLog('本机导入：新增 ' + ((r.imported || []).length)
          + ' 个，更新 ' + ((r.updated || []).length) + ' 个', 'meta');
      }
      if (r && r.errors && r.errors.length) {
        r.errors.forEach((item) => {
          const text = item && typeof item === 'object'
            ? [item.label, item.error].filter(Boolean).join('：') || JSON.stringify(item)
            : String(item);
          appendDoubaoLog('  ' + text, 'warn');
        });
      }
      return refreshDoubao(true);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      appendDoubaoLog('导入豆包账号调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.doubao || !button) return;
      const available = !(DOUBAO_DATA && DOUBAO_DATA.ok === false);
      button.disabled = DOUBAO_BUSY || !available;
    });
}

function doubaoAccountAction(action, id) {
  if (pageMinimized('doubao') || DOUBAO_BUSY) return;
  const rows = doubaoRows(DOUBAO_DATA);
  const account = rows.find((row) => row.id === id);
  if (!account) return;
  if (action === 'rename') {
    openDoubaoAccountDialog(account);
    return;
  }
  if (action !== 'remove') return;
  const epoch = PAGE_EPOCH.doubao;
  if (!DOUBAO_ACCOUNT_PENDING || DOUBAO_ACCOUNT_PENDING.action !== 'remove'
      || DOUBAO_ACCOUNT_PENDING.id !== id) {
    DOUBAO_ACCOUNT_PENDING = { action: 'remove', id };
    renderDoubaoAccounts(DOUBAO_DATA);
    appendDoubaoLog('待确认：再次点击「确认删除」会从本机删除豆包账号「'
      + (account.name || id) + '」', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.doubao) {
        DOUBAO_ACCOUNT_PENDING = null;
        renderDoubaoAccounts(DOUBAO_DATA);
      }
    }, 8000);
    return;
  }
  DOUBAO_ACCOUNT_PENDING = null;
  renderDoubaoAccounts(DOUBAO_DATA);
  setDoubaoBusy(true, '正在删除账号…');
  call('doubao_account_action', 'remove', id, null)
    .then((r) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      if (r && r.ok) {
        appendDoubaoLog('账号「' + (account.name || id) + '」：'
          + (r.report || '已删除'), 'ok');
      } else {
        appendDoubaoLog('删除账号失败：' + ((r && (r.error || r.report)) || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      appendDoubaoLog('删除账号调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.doubao) return;
      setDoubaoBusy(false);
      refreshDoubao(true);
    });
}

function openDoubaoAccountDialog(account) {
  DOUBAO_EDIT_ID = account ? account.id : null;
  const dialog = $('doubaoAccountDialog');
  if (!dialog) return;
  const editing = !!account;
  const title = $('doubaoAccountTitle');
  if (title) title.textContent = editing ? '重命名豆包账号' : '添加豆包账号';
  const hint = $('doubaoAccountHint');
  if (hint) {
    hint.textContent = editing
      ? '修改豆包账号备注名。Cookie 与设备标识不会在此处回显。'
      : '粘贴 doubao.com 的 Cookie（至少包含 sessionid）；Cookie 会加密保存在本机，界面不会回显。';
  }
  const cookieField = $('doubaoCookieField');
  if (cookieField) cookieField.hidden = editing;
  const seedField = $('doubaoSeedField');
  if (seedField) seedField.hidden = editing;
  const cookie = $('doubaoCookie');
  if (cookie) cookie.value = '';
  const name = $('doubaoAccountName');
  if (name) name.value = editing ? (account.name || '') : '';
  const seed = $('doubaoSeed');
  if (seed) seed.value = '';
  const error = $('doubaoAccountError');
  if (error) error.textContent = '';
  const save = $('btnDoubaoAccountSave');
  if (save) save.disabled = false;
  dialog.showModal();
  setTimeout(() => {
    if (editing) { if (name) name.focus(); }
    else if (cookie) cookie.focus();
  }, 30);
}

function closeDoubaoAccountDialog() {
  const dialog = $('doubaoAccountDialog');
  if (dialog && dialog.open) dialog.close();
  DOUBAO_EDIT_ID = null;
}

function setDoubaoFormBusy(formId, saveId, on, label) {
  const form = $(formId);
  const save = $(saveId);
  if (form) {
    form.querySelectorAll('input, textarea, button').forEach((el) => {
      if (el !== save) el.disabled = on;
    });
  }
  if (save) {
    save.disabled = on;
    if (on) {
      save.dataset.label = save.textContent;
      save.textContent = label || '保存中…';
    } else if (save.dataset.label) {
      save.textContent = save.dataset.label;
      delete save.dataset.label;
    }
  }
}

async function submitDoubaoAccount(event) {
  event.preventDefault();
  const error = $('doubaoAccountError');
  if (error) error.textContent = '';
  const nameInput = $('doubaoAccountName');
  const name = nameInput ? nameInput.value.trim() : '';

  if (DOUBAO_EDIT_ID) {
    if (!name) {
      if (error) error.textContent = '请输入备注名';
      if (nameInput) nameInput.focus();
      return;
    }
    setDoubaoFormBusy('doubaoAccountForm', 'btnDoubaoAccountSave', true);
    try {
      const r = await call('doubao_account_action', 'rename', DOUBAO_EDIT_ID,
        { name });
      if (!r || !r.ok) {
        if (error) error.textContent = (r && (r.error || r.report)) || '保存失败';
        return;
      }
      appendDoubaoLog('账号已重命名为「' + name + '」', 'ok');
      closeDoubaoAccountDialog();
      refreshDoubao(true);
    } catch (e) {
      if (error) error.textContent = '调用失败：' + e;
    } finally {
      setDoubaoFormBusy('doubaoAccountForm', 'btnDoubaoAccountSave', false);
    }
    return;
  }

  const cookieInput = $('doubaoCookie');
  const cookie = cookieInput ? cookieInput.value.trim() : '';
  if (!cookie) {
    if (error) error.textContent = '请粘贴包含 sessionid 的豆包 Cookie';
    if (cookieInput) cookieInput.focus();
    return;
  }
  const seedInput = $('doubaoSeed');
  const seed = seedInput ? seedInput.value.trim() : '';
  setDoubaoFormBusy('doubaoAccountForm', 'btnDoubaoAccountSave', true, '验证中…');
  try {
    const r = await call('doubao_account_action', 'add', null,
      { cookie, name, seed });
    if (!r || !r.ok) {
      if (error) error.textContent = (r && (r.error || r.report)) || '添加失败';
      return;
    }
    const account = r.account || {};
    appendDoubaoLog('账号「' + (name || account.name || '新账号') + '」已添加', 'ok');
    closeDoubaoAccountDialog();
    refreshDoubao(true);
  } catch (e) {
    if (error) error.textContent = '调用失败：' + e;
  } finally {
    setDoubaoFormBusy('doubaoAccountForm', 'btnDoubaoAccountSave', false);
  }
}

function renderDoubaoService(s) {
  if (pageMinimized('doubao')) return;
  DOUBAO_SERVICE = s || {};
  const supported = DOUBAO_SERVICE.supported !== false;
  const ok = DOUBAO_SERVICE.ok !== false;
  const tasks = DOUBAO_SERVICE.tasks || [];
  const task = tasks[0] || {};

  const pill = $('dsvcState');
  if (!pill) return;
  let pillText = '未检测';
  let pillKind = '';
  if (!supported) {
    pillText = '仅 Windows';
    pillKind = 'warn';
  } else if (!ok) {
    pillText = '读取失败';
    pillKind = 'err';
  } else if (DOUBAO_SERVICE.running) {
    pillText = '运行中';
    pillKind = 'busy';
  } else if (DOUBAO_SERVICE.installed && DOUBAO_SERVICE.enabled) {
    pillText = '已启用';
    pillKind = 'ok';
  } else if (DOUBAO_SERVICE.installed) {
    pillText = '已停用';
    pillKind = 'warn';
  } else {
    pillText = '未安装';
  }
  pill.textContent = pillText;
  pill.className = 'svc-pill ' + pillKind;

  const summary = $('dsvcSummary');
  if (summary) {
    if (!supported) {
      summary.textContent = '豆包计划任务使用 Windows 任务计划程序，当前平台不支持。';
    } else if (!ok) {
      summary.textContent = '状态读取失败：' + (DOUBAO_SERVICE.error || '未知错误');
    } else if (!DOUBAO_SERVICE.installed) {
      summary.textContent = '尚未安装 DoubaoDailyCheckin。点击「安装 / 修复」创建独立任务；'
        + '默认从 08:10 起每天随机运行 8 次，不会改动其他平台的任务。';
    } else if (DOUBAO_SERVICE.enabled) {
      summary.textContent = 'DoubaoDailyCheckin 已启用'
        + (DOUBAO_SERVICE.next_run ? '，下次运行 ' + DOUBAO_SERVICE.next_run : '') + '。';
    } else {
      summary.textContent = 'DoubaoDailyCheckin 已安装但被停用；点击「启用」恢复自动签到。';
    }
  }

  syncServiceAlert('dsvcAlert', (supported && !ok) ? DOUBAO_SERVICE : null,
    '读取豆包计划任务状态');

  const box = $('dsvcTasks');
  if (box) {
    box.innerHTML = '';
    tasks.forEach((t) => box.appendChild(makeServiceNode(t)));
  }

  const log = $('dsvcLog');
  if (log) {
    if (DOUBAO_SERVICE.log && DOUBAO_SERVICE.log.line) {
      log.textContent = '最近日志 ' + (DOUBAO_SERVICE.log.at || '') + ' · '
        + DOUBAO_SERVICE.log.line;
      log.title = (DOUBAO_SERVICE.log.path || '') + '\n' + DOUBAO_SERVICE.log.line;
    } else {
      log.textContent = '';
      log.title = '';
    }
  }

  let taskText = '—';
  let taskHint = '未检测';
  if (!supported) {
    taskText = '仅 Windows';
    taskHint = '计划任务管理不可用';
  } else if (!ok) {
    taskText = '读取失败';
    taskHint = DOUBAO_SERVICE.error || '';
  } else if (!task.installed) {
    taskText = '未安装';
    taskHint = '点击「安装 / 修复」创建 DoubaoDailyCheckin';
  } else if (task.state === 'Running') {
    taskText = '运行中';
    taskHint = '上次 ' + (task.last_run || '尚未运行');
  } else if (task.enabled) {
    taskText = '已启用';
    taskHint = task.next_run ? '下次 ' + task.next_run : '等待调度';
  } else {
    taskText = '已停用';
    taskHint = '点击「启用」恢复自动签到';
  }
  setCard('dTask', 'dTaskHint', taskText, taskHint);

  const installed = !!DOUBAO_SERVICE.installed_count;
  const anyEnabled = tasks.some((t) => t.installed && t.enabled);
  const canUse = supported && ok && !DOUBAO_SVC_BUSY;
  const setBtn = (id, disabled) => {
    const b = $(id);
    if (b) b.disabled = disabled;
  };
  setBtn('btnDSvcInstall', !canUse);
  setBtn('btnDSvcEnable', !canUse || !installed || !!DOUBAO_SERVICE.enabled);
  setBtn('btnDSvcDisable', !canUse || !installed || !anyEnabled);
  setBtn('btnDSvcRun', !canUse || !installed || !anyEnabled);
  setBtn('btnDSvcStop', !canUse || !DOUBAO_SERVICE.running);
  setBtn('btnDSvcUninstall', !canUse || !installed);
  setBtn('btnDSvcRefresh', DOUBAO_SVC_BUSY);
}

function setDoubaoServiceBusy(on) {
  if (pageMinimized('doubao')) return;
  DOUBAO_SVC_BUSY = on;
  const pill = $('dsvcState');
  if (pill && on) {
    pill.textContent = '处理中…';
    pill.className = 'svc-pill busy';
  }
  Object.keys(DOUBAO_SVC_BUTTONS).forEach((key) => {
    if (!on) return;
    const b = $(DOUBAO_SVC_BUTTONS[key]);
    if (b) b.disabled = true;
  });
  const refresh = $('btnDSvcRefresh');
  if (refresh) refresh.disabled = on;
  if (!on) renderDoubaoService(DOUBAO_SERVICE || {});
}

function resetDoubaoSvcPending() {
  if (!DOUBAO_SVC_PENDING) return;
  const btn = $(DOUBAO_SVC_BUTTONS[DOUBAO_SVC_PENDING]);
  if (btn) {
    btn.classList.remove('confirm');
    if (btn.dataset.label) {
      btn.textContent = btn.dataset.label;
      delete btn.dataset.label;
    }
  }
  DOUBAO_SVC_PENDING = null;
}

function doubaoServiceAction(action) {
  if (DOUBAO_SVC_BUSY || pageMinimized('doubao')) return;
  const btn = $(DOUBAO_SVC_BUTTONS[action]);
  if (!btn) return;
  const epoch = PAGE_EPOCH.doubao;
  const label = DOUBAO_SVC_ACTION_LABEL[action] || action;

  if (DOUBAO_SVC_CONFIRM[action] && DOUBAO_SVC_PENDING !== action) {
    resetDoubaoSvcPending();
    DOUBAO_SVC_PENDING = action;
    if (!btn.dataset) btn.dataset = {};
    btn.dataset.label = btn.textContent;
    btn.classList.add('confirm');
    btn.textContent = '确认' + label + '？';
    appendDoubaoLog('待确认：' + label + ' 豆包计划任务（再次点击按钮执行）', 'warn');
    setTimeout(() => {
      if (epoch === PAGE_EPOCH.doubao && DOUBAO_SVC_PENDING) resetDoubaoSvcPending();
    }, 8000);
    return;
  }

  resetDoubaoSvcPending();
  setDoubaoServiceBusy(true);
  appendDoubaoLog('豆包计划任务：' + label + '…', 'cmd');
  call('doubao_service_action', action)
    .then((r) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      if (r && r.ok) {
        setServiceAlert('dsvcAlert', null);
        appendDoubaoLog('豆包计划任务：' + (r.message || (label + '完成')), 'ok');
      } else {
        setServiceAlert('dsvcAlert', r || { ok: false, error: '操作失败' });
        appendDoubaoLog('豆包计划任务：'
          + ((r && (r.error || r.message)) || '操作失败'), 'err');
      }
      if (r && r.status) renderDoubaoService(r.status);
      else return refreshDoubaoService(true);
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
      setServiceAlert('dsvcAlert', { ok: false, error: '调用后台失败：' + e,
        code: 'ipc-failed' });
      appendDoubaoLog('豆包计划任务调用失败：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.doubao) return;
      DOUBAO_SVC_BUSY = false;
      refreshDoubaoService(true).finally(() => setDoubaoServiceBusy(false));
    });
}

function refreshDoubaoService(silent) {
  if (pageMinimized('doubao') || DOUBAO_SVC_BUSY || DOUBAO_SVC_REFRESHING) {
    return Promise.resolve();
  }
  DOUBAO_SVC_REFRESHING = true;
  const epoch = PAGE_EPOCH.doubao;
  const seq = ++DOUBAO_SVC_SEQ;
  const btn = $('btnDSvcRefresh');
  if (btn) btn.disabled = true;
  return call('doubao_service_status')
    .then((s) => {
      if (epoch !== PAGE_EPOCH.doubao || seq !== DOUBAO_SVC_SEQ) return;
      if (pageMinimized('doubao')) return;
      renderDoubaoService(s);
      if (!silent && s && s.ok === false) {
        appendDoubaoLog('读取豆包计划任务失败：' + (s.error || '未知错误'), 'err');
      }
    })
    .catch((e) => {
      if (epoch !== PAGE_EPOCH.doubao || seq !== DOUBAO_SVC_SEQ) return;
      if (pageMinimized('doubao')) return;
      renderDoubaoService({ supported: true, ok: false, error: String(e), tasks: [] });
      appendDoubaoLog('读取豆包计划任务异常：' + e, 'err');
    })
    .finally(() => {
      if (epoch !== PAGE_EPOCH.doubao) return;
      DOUBAO_SVC_REFRESHING = false;
      if (seq === DOUBAO_SVC_SEQ) {
        const refresh = $('btnDSvcRefresh');
        if (refresh) refresh.disabled = DOUBAO_SVC_BUSY;
      }
    });
}

function scheduleDoubaoServicePoll() {
  if (DOUBAO_SVC_TIMER) clearPageTimer(DOUBAO_SVC_TIMER);
  DOUBAO_SVC_TIMER = null;
  if (pageMinimized('doubao')) return;
  const epoch = PAGE_EPOCH.doubao;
  const delay = (DOUBAO_SERVICE && DOUBAO_SERVICE.running) ? 20000 : 180000;
  DOUBAO_SVC_TIMER = setTimeout(() => {
    DOUBAO_SVC_TIMER = null;
    if (epoch !== PAGE_EPOCH.doubao || pageMinimized('doubao')) return;
    if (document.hidden || CURRENT_PAGE !== 'doubao') {
      scheduleDoubaoServicePoll();
      return;
    }
    refreshDoubaoService(true).finally(scheduleDoubaoServicePoll);
  }, delay);
}

/* ---------- 存活心跳 ---------- */

// 每 5 秒一次，等上一次 Promise 落地后才排下一次。UI 线程或 WebView2
// 卡住时这个 Promise 不会返回，心跳自然停止；后端看门狗据此判定界面
// 已死并强制退出，避免卡死窗口把整个桌面的窗口切换一起拖住。
let BEAT_STOPPED = false;

function startHeartbeat(api) {
  const tick = async () => {
    if (BEAT_STOPPED) return;
    try { await api.heartbeat(); } catch (e) { /* 看门狗负责收尾 */ }
    if (!BEAT_STOPPED) setTimeout(tick, 5000);
  };
  setTimeout(tick, 3000);
}

window.addEventListener('beforeunload', () => { BEAT_STOPPED = true; });

/* ---------- 分区懒加载 ---------- */

/* 启动时只渲染 bootstrap 带回来的缓存数据；网络查询与 PowerShell 调用
 * 都推迟到对应区块进入视口时。原因：这些动作全发生在首帧之后，缩短不了
 * WebView2 初始化那段固定等待，但它们在窗口很小、或停在 Qoder 页时
 * 完全是白干的——尤其脚本服务每次刷新都要起一次 PowerShell。
 *
 * 按数据源分组而不是按卡片一张一张拉：顶部四张卡共用同一次 status/doctor
 * 查询，拆开只会增加往返和后端锁竞争，并不会更快。
 */
const LAZY_SECTIONS = [];
let LAZY_OBSERVER = null;
let LAZY_RESIZE_BOUND = false;

function lazyKick() {
  if (!LAZY_SECTIONS.length || pageMinimized('workbuddy')) return;
  // 预取边距：滚动到附近就提前加载，避免用户看到空面板
  const margin = 240;
  const viewport = window.innerHeight || 800;
  LAZY_SECTIONS.forEach((section) => {
    if (section.done) return;
    const el = section.el;
    // 找不到元素时按可见处理（fail-open），避免改版后区块永远不加载
    let visible = true;
    if (el) {
      const rect = el.getBoundingClientRect();
      // 区块所在页面被切走（hidden）时 rect 全为 0，等切回来再判定
      const hasBox = rect.width > 0 || rect.height > 0;
      visible = hasBox && rect.top < viewport + margin && rect.bottom > -margin;
    }
    if (!visible) return;
    section.done = true;
    if (LAZY_OBSERVER && el) LAZY_OBSERVER.unobserve(el);
    try {
      section.run();
    } catch (e) {
      appendLog('懒加载区块失败（' + section.key + '）：' + e, 'err');
      try { window.__errs.push('懒加载失败：' + section.key + '：' + e); } catch (err) {}
    }
  });
}

function whenVisible(key, el, run) {
  if (pageMinimized('workbuddy')) return null;
  const section = { key, el, run, done: false };
  LAZY_SECTIONS.push(section);

  if (el && typeof IntersectionObserver === 'function') {
    if (!LAZY_OBSERVER) {
      LAZY_OBSERVER = new IntersectionObserver(() => lazyKick(),
        { rootMargin: '240px 0px' });
    }
    LAZY_OBSERVER.observe(el);
  }
  if (!LAZY_RESIZE_BOUND && typeof window.addEventListener === 'function') {
    // 窗口从很小拉到很大、或从 Qoder 页切回来时，观察器之外的兜底判定
    window.addEventListener('resize', lazyKick);
    // 窗口被显示出来（visibilityState 变化）时再判一次：隐藏期间
    // IntersectionObserver 可能不派发回调，rect 判定不受影响但这里保险
    if (typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', lazyKick);
    }
    LAZY_RESIZE_BOUND = true;
  }
  setTimeout(lazyKick, 0);            // 首帧后再判一次，可见区块立即开跑
  return section;
}

/** 最小化 WorkBuddy 页面时断开懒加载观察器并清空挂起区块。 */
function resetWorkbuddyLazy() {
  LAZY_SECTIONS.forEach((section) => {
    if (LAZY_OBSERVER && section && section.el
        && typeof LAZY_OBSERVER.unobserve === 'function') {
      try { LAZY_OBSERVER.unobserve(section.el); } catch (e) { /* 忽略 */ }
    }
  });
  LAZY_SECTIONS.length = 0;
  if (LAZY_OBSERVER) {
    if (typeof LAZY_OBSERVER.disconnect === 'function') {
      try { LAZY_OBSERVER.disconnect(); } catch (e) { /* 忽略 */ }
    }
    LAZY_OBSERVER = null;
  }
}

/** 恢复 WorkBuddy 页面时重新登记三个按可见性触发的区块。 */
function setupWorkbuddyLazy(info) {
  if (pageMinimized('workbuddy')) return;
  if (LAZY_SECTIONS.length) return;
  const meta = info && typeof info === 'object' ? info : {};
  whenVisible('cards', $('cards'), () => {
    if (pageMinimized('workbuddy') || !meta.signin_exists) return;
    CHECKIN_STARTED = true;
    runSeries(['status', 'doctor'], () => {
      if (pageMinimized('workbuddy')) return;
      CHECKIN_DONE = true;
      maybeLoadGrowth();
    });
  });
  const pick = typeof document.querySelector === 'function'
    ? (selector) => document.querySelector(selector) : () => null;
  // 这两个区块只有 class 没有 id（$ 只查 id），必须用 querySelector。
  whenVisible('growth', pick('.pane-tasks'), () => {
    if (pageMinimized('workbuddy') || !meta.signin_exists) return;
    GROWTH_WANTED = true;
    maybeLoadGrowth();
  });
  whenVisible('service', pick('.pane-service'), () => {
    if (pageMinimized('workbuddy')) return;
    refreshService(true);
    scheduleServicePoll();
  });
}

/* ---------- Qoder / Trae 启动预取 ---------- */

/* WorkBuddy 首屏优先：Qoder / Trae 的账号检测与监控数据放到浏览器空闲时
 * 异步拉取，并按页错开，避免和首屏 status / doctor 抢网络与 UI 线程。
 * 这样用户第一次切到侧边栏页面时数据已经就绪，不需要再等一轮查询。
 */
function scheduleIntegrationPrefetch(info) {
  if (PAGE_PREFETCH_STARTED) return;
  PAGE_PREFETCH_STARTED = true;

  const jobs = [];
  if (info && info.qoder_exists) jobs.push({ key: 'Qoder', page: 'qoder', run: ensureQoder });
  if (info && info.trae_exists) jobs.push({ key: 'Trae', page: 'trae', run: ensureTrae });
  if (info && info.signin_exists) {
    jobs.push({ key: 'WorkBuddy AI 版', page: 'workbuddy-ai', run: ensureWbai });
  }
  if (info && info.minimax_exists) {
    jobs.push({ key: 'MiniMax Code', page: 'minimax', run: ensureMinimax });
  }
  if (info && info.doubao_exists) {
    jobs.push({ key: '豆包', page: 'doubao', run: ensureDoubao });
  }
  if (!jobs.length) return;

  let index = 0;
  const runNext = () => {
    if (index >= jobs.length) return;
    const job = jobs[index++];
    if (!pageMinimized(job.page)) {
      try {
        job.run();
      } catch (e) {
        appendLog('自动加载 ' + job.key + ' 监控失败：' + e, 'err');
      }
    }
    if (index < jobs.length) setTimeout(runNext, 1000);
  };

  const idle = (fn) => {
    if (typeof window.requestIdleCallback === 'function') {
      window.requestIdleCallback(fn, { timeout: 3000 });
    } else {
      setTimeout(fn, 1200);      // 旧版 WebView2 没有 requestIdleCallback
    }
  };
  idle(runNext);
}

/* ---------- 启动 ---------- */

async function boot(api) {
  loadMinPages();
  const info = await api.bootstrap();
  BOOT_INFO = info || {};

  // 主题：首屏已由 index.html 的内联脚本上色；这里用创建窗口前探测到的
  // 系统主题校准「跟随系统」模式，并同步三态菜单与按钮状态。
  const initialDark = typeof info.dark === 'boolean'
    ? info.dark : systemPrefersDark();
  applyThemeMode(state.themeMode, { systemDark: initialDark });
  if (info.accent) applyAccent(info.accent);
  // 先记住本机有没有装三个桌面端，后面每个模块的状态点都要用；
  // 这样「未安装」不会因为本地残留凭据被画成「已连接」。
  applyDesktopInfo(info.desktop);
  // 侧边栏头像换成各平台桌面端主程序图标；缺失时保留字母徽章。
  applyDesktopIcons(info.desktop_icons);

  $('env').textContent = 'Python ' + info.python + ' · ' + info.platform;
  $('env').title = info.executable;

  const sp = $('envSignin');
  sp.textContent = info.signin_exists ? 'signin.py 已找到' : 'signin.py 未找到';
  sp.classList.toggle('bad', !info.signin_exists);
  sp.title = info.signin;
  if (!info.signin_exists) {
    wbSetDot('exception', '缺少 signin.py，WorkBuddy 监控不可用');
    appendLog('未找到 signin.py。', 'err');
    appendLog('程序按以下顺序找过（都不存在）：', 'meta');
    (info.signin_searched || []).forEach((p) => appendLog('  ' + p, 'meta'));
    appendLog('解决办法：把 signin.py 放到 exe 同目录，'
      + '或设环境变量 WORKBUDDY_DEMO_SIGNIN 指向它的完整路径。', 'info');
  }

  // 先渲染上次的结果，界面立刻有数据
  const cached = info.cached || {};
  if (cached.doctor) {
    renderFromDoctor(cached.doctor.payload);
    appendLog('已载入上次体检结果（' + cached.doctor.at + '）', 'meta');
  }
  if (cached.status) {
    // 回填时必须带上采集时间：跨日之后这份数据只能当历史值，
    // 否则开机第一秒就又是一片「已签到」（见 renderFromStatus 的 fresh 判定）。
    renderFromStatus(cached.status.payload, cached.status.at);
    appendLog('已载入上次签到状态（' + cached.status.at
      + (wbStatusFresh(WB_STATUS) ? '' : '，非今日数据，等待重新检测') + '）', 'meta');
  }
  if (info.growth && info.growth.data) {
    renderGrowth(info.growth.data, info.growth.at);
    appendLog('已载入上次成长中心数据（' + (info.growth.at || '') + '）', 'meta');
  }

  if (info.history && info.history.length) {
    info.history.forEach((l) => appendLog(l));
  }

  // 动作按钮由后端下发的命令表生成
  state.actions = info.actions || [];
  buildActions(state.actions);
  appendLog('可用命令：' + state.actions.map((a) => a.key).join(' / '), 'meta');
  setBadge('就绪', 'ok');

  // 脚本服务状态独立刷新：计划任务可能被系统或其他工具改动。
  // 空闲时 3 分钟一次，任务运行中 20 秒一次；操作后也会立即刷新。
  // 频次不必太高：每次刷新都要起一次 PowerShell，纯属浪费。
  // 首次查询同样等区块可见再发起，见下方 whenVisible。

  // 各区块进入视口（或所在页面被切到前台）才发起自己的查询：
  //   指标卡     -> status + doctor（同一次数据源，含签到详情与本月日历）
  //   成长中心   -> growth
  //   脚本服务   -> 计划任务状态（每次都要起 PowerShell，最贵的一项）
  setupWorkbuddyLazy(info);
  // 跨日 / 休眠唤醒后补查今日状态：首屏那一次查完之后没有别的刷新点了，
  // 不加这一层的话窗口开着一夜，第二天的界面仍是昨天的「已签到」。
  startWbRecheckWatch();

  // 计划任务失败提示：启动即读一次（后端随 bootstrap 一起下发），
  // 之后 20 秒刷新一次。读的是本地 JSON，比每次起 PowerShell 便宜得多。
  loadServiceAlerts(info.alerts || []).catch(() => {});
  setInterval(() => {
    if (!document.hidden) loadServiceAlerts().catch(() => {});
  }, 20000);

  setPage(savedPage());

  // Qoder / Trae 不再等用户切页才开始检测：启动后按空闲时间自动预取。
  // 缺少对应脚本时跳过，避免把“文件不存在”误报成连接失败。
  scheduleIntegrationPrefetch(info);

  if (!info.qoder_exists) {
    qoderSetDot('exception', '缺少 qoder_signin.py，Qoder 监控不可用');
    appendLog('未找到 qoder_signin.py，Qoder 监控页不可用。', 'warn');
  }
  if (!info.trae_exists) {
    traeSetDot('exception', '缺少 trae_signin.py，Trae 监控不可用');
    setTraeAvailability(false);
    appendLog('未找到 trae_signin.py，Trae 监控页不可用。'
      + '请把脚本放到 exe 同目录。', 'warn');
  }
  if (!info.signin_exists) {
    wbaiSetDot('exception', '缺少 signin.py，WorkBuddy AI 版监控不可用');
    setWbaiAvailability(false);
  }
  if (!info.minimax_exists) {
    minimaxSetDot('exception', '缺少 minimax_signin.py，MiniMax 监控不可用');
    setMinimaxAvailability(false);
    appendLog('未找到 minimax_signin.py，MiniMax 监控页不可用。'
      + '请把脚本放到 exe 同目录。', 'warn');
  }
  if (!info.doubao_exists) {
    doubaoSetDot('exception', '缺少 doubao_signin.py，豆包监控不可用');
    setDoubaoAvailability(false);
    appendLog('未找到 doubao_signin.py，豆包监控页不可用。'
      + '请把脚本放到 exe 同目录。', 'warn');
  }

  // 缓存只是"先有个数看"，真实数据以各区块自己的查询为准（见上）。
  // Qoder / Trae 由 scheduleIntegrationPrefetch() 在空闲时自动预取；
  // 切回页面时若数据超过 TTL 再静默刷新。
  if (!info.signin_exists) {
    setBadge('缺少 signin.py', 'err');
  }

  // 用后端读到的系统主题/标题再校正一次
  try {
    const t = await api.system_theme();
    updateSystemTheme(!!t.dark);
    if (t.accent) applyAccent(t.accent);
    await api.native_title('Auto-Claim 控制台');
  } catch (e) {
    appendLog('主题同步失败（不影响使用）：' + (e && e.message || e), 'warn');
  }
}

function bindPageClick(id, handler) {
  const el = $(id);
  if (el) bindOnce(el, 'click', handler);
}

function bindPageServiceButtons(map, handler) {
  Object.keys(map).forEach((action) => {
    const btn = $(map[action]);
    if (btn) bindOnce(btn, 'click', () => handler(action));
  });
}

function bindWorkbuddyPage() {
  bindPageClick('btnCopy', copyLog);
  bindPageClick('btnGrowthRefresh', () => loadGrowth(false));
  bindPageClick('btnStatusRefresh', refreshStatus);
  bindPageClick('btnCalRefresh', refreshStatus);
  bindPageClick('btnWbImport', (e) => importWorkbuddyAccount(e && e.currentTarget));
  bindPageClick('btnWbAccountRefresh', refreshWorkbuddyAccount);
  bindPageClick('btnSvcRefresh', () => refreshService(false));
  bindPageServiceButtons(SVC_BUTTONS, serviceAction);
  const taskTabs = $('taskTabs');
  if (taskTabs) {
    bindOnce(taskTabs, 'click', (e) => {
      if (pageMinimized('workbuddy')) return;
      const btn = e && e.target && typeof e.target.closest === 'function'
        ? e.target.closest('.tab') : null;
      if (!btn || !btn.dataset) return;
      TASK_TAB = btn.dataset.tab;
      if (typeof taskTabs.querySelectorAll === 'function') {
        taskTabs.querySelectorAll('.tab').forEach((t) => {
          if (t && t.classList) t.classList.toggle('active', t === btn);
        });
      }
      renderTasks();
    });
  }
}

function bindQoderPage() {
  bindPageClick('btnQoderRefresh', () => refreshQoder(false));
  bindPageClick('btnQoderImport', (e) => importQoderAccount(e && e.currentTarget));
  bindPageClick('btnQoderAccountRefresh', () => refreshQoder(false));
  bindPageClick('btnQoderClaim', qoderClaim);
  bindPageClick('btnQoderLogClear', () => {
    const box = $('qoderLog');
    if (box) box.innerHTML = '';
    const at = $('qoderLogAt');
    if (at) at.textContent = '显示已清空';
  });
  bindPageClick('btnQSvcRefresh', () => refreshQoderService(false));
  bindPageServiceButtons(QODER_SVC_BUTTONS, qoderServiceAction);
}

function bindTraePage() {
  bindPageClick('btnTraeRefresh', () => refreshTrae(false));
  bindPageClick('btnTraeCheckin', traeCheckin);
  bindPageClick('btnTraeImport', traeImport);
  bindPageClick('btnTraeAdd', () => openTraeAccountDialog(null));
  bindPageClick('btnTraeSettings', openTraeSettings);
  bindPageClick('btnTraeAccountsRefresh', traeRefreshAccounts);
  bindPageClick('btnTraeUsage', traeSyncUsage);
  bindPageClick('btnTraeLogClear', () => {
    const box = $('traeLog');
    if (box) box.innerHTML = '';
    const at = $('traeLogAt');
    if (at) at.textContent = '显示已清空';
  });
  const days = $('traeUsageDays');
  if (days) {
    bindOnce(days, 'change', () => { TRAE_USAGE_DAYS_SET = true; });
  }
  const accounts = $('traeAccounts');
  if (accounts) {
    bindOnce(accounts, 'click', (e) => {
      if (pageMinimized('trae')) return;
      const btn = e && e.target && typeof e.target.closest === 'function'
        ? e.target.closest('[data-trae-action]') : null;
      if (!btn || btn.disabled || !btn.dataset) return;
      traeAccountAction(btn.dataset.traeAction, btn.dataset.traeId);
    });
  }
  bindPageClick('btnTSvcRefresh', () => refreshTraeService(false));
  bindPageServiceButtons(TRAE_SVC_BUTTONS, traeServiceAction);
}

function bindMinimaxPage() {
  bindPageClick('btnMinimaxRefresh', () => refreshMinimax(false));
  bindPageClick('btnMinimaxAccountRefresh', () => refreshMinimax(false));
  bindPageClick('btnMinimaxClaim', minimaxClaim);
  bindPageClick('btnMinimaxLogClear', () => {
    const box = $('minimaxLog');
    if (box) box.innerHTML = '';
    const at = $('minimaxLogAt');
    if (at) at.textContent = '显示已清空';
  });
  bindPageClick('btnMSvcRefresh', () => refreshMinimaxService(false));
  bindPageServiceButtons(MINIMAX_SVC_BUTTONS, minimaxServiceAction);
}

function bindDoubaoPage() {
  bindPageClick('btnDoubaoRefresh', () => refreshDoubao(false));
  bindPageClick('btnDoubaoCheckin', doubaoCheckin);
  bindPageClick('btnDoubaoImport', (e) => doubaoImport(e && e.currentTarget));
  bindPageClick('btnDoubaoAdd', () => openDoubaoAccountDialog(null));
  bindPageClick('btnDoubaoAccountsRefresh', () => refreshDoubao(false));
  bindPageClick('btnDoubaoLogClear', () => {
    const box = $('doubaoLog');
    if (box) box.innerHTML = '';
    const at = $('doubaoLogAt');
    if (at) at.textContent = '显示已清空';
  });
  const accounts = $('doubaoAccounts');
  if (accounts) {
    bindOnce(accounts, 'click', (e) => {
      if (pageMinimized('doubao')) return;
      const btn = e && e.target && typeof e.target.closest === 'function'
        ? e.target.closest('[data-doubao-action]') : null;
      if (!btn || btn.disabled || !btn.dataset) return;
      doubaoAccountAction(btn.dataset.doubaoAction, btn.dataset.doubaoId);
    });
  }
  bindPageClick('btnDSvcRefresh', () => refreshDoubaoService(false));
  bindPageServiceButtons(DOUBAO_SVC_BUTTONS, doubaoServiceAction);
}

function bindWbaiPage() {
  bindPageClick('btnWbaiRefresh', () => refreshWbai(false));
  bindPageClick('btnWbaiClaim', () => wbaiAction('claim'));
  bindPageClick('btnWbaiGrowth', () => wbaiAction('growth'));
  bindPageClick('btnWbaiImport', wbaiImport);
  bindPageClick('btnWbaiAccountsRefresh', wbaiRefreshAccounts);
  bindPageClick('btnWbaiLogClear', () => {
    const box = $('wbaiLog');
    if (box) box.innerHTML = '';
    const at = $('wbaiLogAt');
    if (at) at.textContent = '显示已清空';
  });
  const select = $('wbaiCalAccount');
  if (select) {
    bindOnce(select, 'change', (e) => {
      if (pageMinimized('workbuddy-ai')) return;
      WBAI_FILTER = (e && e.target && e.target.value) || '__all__';
      if (WBAI_DATA) {
        renderWbaiCalendar(WBAI_DATA);
        renderWbaiHistory(WBAI_DATA);
      }
    });
  }
  const accounts = $('wbaiAccounts');
  if (accounts) {
    bindOnce(accounts, 'click', (e) => {
      if (pageMinimized('workbuddy-ai')) return;
      const btn = e && e.target && typeof e.target.closest === 'function'
        ? e.target.closest('[data-wbai-action]') : null;
      if (!btn || btn.disabled || !btn.dataset) return;
      wbaiAccountAction(btn.dataset.wbaiAction, btn.dataset.wbaiName);
    });
  }
  bindPageClick('btnWbaiSvcRefresh', () => refreshWbaiService(false));
  bindPageServiceButtons(WBAI_SVC_BUTTONS, wbaiServiceAction);
}

function bindSideTabs() {
  sideTabs().forEach((tab) => {
    if (!tab || !tab.dataset) return;
    bindOnce(tab, 'click', () => {
      const page = tab.dataset.page;
      if (PENDING_MIN_PAGE) closeMinimizeConfirm();
      if (PENDING_RESTORE_PAGE) closeRestoreConfirm();
      if (pageMinimized(page)) return;
      setPage(page);
    });
    bindOnce(tab, 'contextmenu', (event) => {
      if (event && typeof event.preventDefault === 'function') event.preventDefault();
      const page = tab.dataset.page;
      if (!PAGE_META[page] || pageMinimized(page)) return;
      openMinimizeConfirm(page);
    });
  });
  PAGE_ORDER.forEach((page) => {
    const refs = sideConfirmFor(page);
    if (!refs) return;
    if (refs.yes) {
      bindOnce(refs.yes, 'click', (event) => {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        confirmMinimizePage(page);
      });
    }
    if (refs.no) {
      bindOnce(refs.no, 'click', (event) => {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        closeMinimizeConfirm(page);
        const tab = findSideTab(page);
        if (tab && typeof tab.focus === 'function') tab.focus();
      });
    }
    if (refs.panel) {
      bindOnce(refs.panel, 'contextmenu', (event) => {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
      });
    }
  });
}

function bindGlobalControls() {
  const themeToggle = $('themeToggle');
  if (themeToggle) bindOnce(themeToggle, 'click', toggleThemeMenu);
  const themeMenu = $('themeMenu');
  if (themeMenu) {
    bindOnce(themeMenu, 'click', (e) => {
      const option = e && e.target && typeof e.target.closest === 'function'
        ? e.target.closest('[data-theme-mode]') : null;
      if (option) chooseThemeMode(option.dataset.themeMode);
    });
  }

  // 底部最小化图标的气泡确认按钮（位于 <main> 之外的常驻元素）。
  const restoreRefs = restoreTipRefs();
  if (restoreRefs) {
    if (restoreRefs.yes) {
      bindOnce(restoreRefs.yes, 'click', (event) => {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (PENDING_RESTORE_PAGE) confirmRestorePage(PENDING_RESTORE_PAGE);
      });
    }
    if (restoreRefs.no) {
      bindOnce(restoreRefs.no, 'click', (event) => {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        const page = PENDING_RESTORE_PAGE;
        closeRestoreConfirm();
        if (page) {
          const mini = findSideMini(page);
          if (mini && typeof mini.focus === 'function') mini.focus();
        }
      });
    }
    if (restoreRefs.tip) {
      bindOnce(restoreRefs.tip, 'contextmenu', (event) => {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
      });
    }
  }

  document.addEventListener('click', (e) => {
    if (e && e.target && typeof e.target.closest === 'function'
        && !e.target.closest('#themePicker')) {
      setThemeMenu(false);
    }
    // 点击确认条以外区域即取消最小化确认，避免残留待确认状态。
    if (PENDING_MIN_PAGE && e && e.target
        && typeof e.target.closest === 'function'
        && !e.target.closest('.side-confirm')) {
      closeMinimizeConfirm();
    }
    // 点击气泡和底部图标本身以外区域即取消恢复确认。
    if (PENDING_RESTORE_PAGE && e && e.target
        && typeof e.target.closest === 'function'
        && !e.target.closest('.side-restore-tip')
        && !e.target.closest('.side-mini')) {
      closeRestoreConfirm();
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e && e.key === 'Escape' && PENDING_MIN_PAGE) {
      const page = PENDING_MIN_PAGE;
      closeMinimizeConfirm(page);
      const tab = findSideTab(page);
      if (tab && typeof tab.focus === 'function') tab.focus();
    }
    if (e && e.key === 'Escape' && PENDING_RESTORE_PAGE) {
      const page = PENDING_RESTORE_PAGE;
      closeRestoreConfirm(page);
      const mini = findSideMini(page);
      if (mini && typeof mini.focus === 'function') mini.focus();
    }
    const menu = $('themeMenu');
    if (!e || e.key !== 'Escape' || !menu || menu.hidden) return;
    setThemeMenu(false);
    const toggle = $('themeToggle');
    if (toggle && typeof toggle.focus === 'function') toggle.focus();
  });

  // Trae 的两个模态框位于 <main> 之外，属于全局常驻元素。
  const accountForm = $('traeAccountForm');
  if (accountForm) bindOnce(accountForm, 'submit', submitTraeAccount);
  bindPageClick('btnTraeAccountClose', closeTraeAccountDialog);
  bindPageClick('btnTraeAccountCancel', closeTraeAccountDialog);
  const accountDialog = $('traeAccountDialog');
  if (accountDialog) {
    bindOnce(accountDialog, 'click', (e) => {
      if (e && e.target === accountDialog) closeTraeAccountDialog();
    });
  }
  const settingsForm = $('traeSettingsForm');
  if (settingsForm) bindOnce(settingsForm, 'submit', submitTraeSettings);
  bindPageClick('btnTraeSettingsClose', closeTraeSettings);
  bindPageClick('btnTraeSettingsCancel', closeTraeSettings);
  bindPageClick('btnTraeFeishuClear', clearTraeFeishu);
  const settingsDialog = $('traeSettingsDialog');
  if (settingsDialog) {
    bindOnce(settingsDialog, 'click', (e) => {
      if (e && e.target === settingsDialog) closeTraeSettings();
    });
  }
  // 豆包账号对话框同样位于 <main> 之外。
  const doubaoForm = $('doubaoAccountForm');
  if (doubaoForm) bindOnce(doubaoForm, 'submit', submitDoubaoAccount);
  bindPageClick('btnDoubaoAccountClose', closeDoubaoAccountDialog);
  bindPageClick('btnDoubaoAccountCancel', closeDoubaoAccountDialog);
  const doubaoDialog = $('doubaoAccountDialog');
  if (doubaoDialog) {
    bindOnce(doubaoDialog, 'click', (e) => {
      if (e && e.target === doubaoDialog) closeDoubaoAccountDialog();
    });
  }

  // 全局兜底：任何未捕获异常都写到界面上，并让后端落盘。
  // 打包后没有控制台，不落盘的话这些异常事后完全无从追溯。
  function reportError(text) {
    try { window.__errs.push(text); } catch (e) {}
    appendLog(text, 'err');
    try {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.log_error) {
        window.pywebview.api.log_error(text);
      }
    } catch (e) { /* 落盘失败就算了，界面已经显示过了 */ }
  }

  window.addEventListener('error', (e) => {
    reportError('前端异常：' + (e.message || e)
      + ' @' + (e.filename || '') + ':' + (e.lineno || ''));
  });
  window.addEventListener('unhandledrejection', (e) => {
    reportError('未处理的 Promise 异常：'
      + ((e.reason && e.reason.message) || e.reason));
  });

  // pywebview 可能在 app.js 挂上监听之前就已经派发过 pywebviewready，
  // 那样就永远等不到、界面一直卡在「连接中…」。
  // 所以先探测现成的 api，探测不到再等事件——两条路都要覆盖。
  function ready() {
    if (state.ready) return;
    if (!window.pywebview || !window.pywebview.api) return;
    state.ready = true;                    // 防止并发重复初始化
    startHeartbeat(window.pywebview.api);
    boot(window.pywebview.api)
      .catch((e) => {
        appendLog('初始化失败：' + (e && e.message || e), 'err');
        setBadge('初始化失败', 'err');
      });
  }

  window.addEventListener('pywebviewready', ready);
  if (window.pywebview && window.pywebview.api) ready();
  else setTimeout(ready, 250);             // 兜底轮询一次
}

document.addEventListener('DOMContentLoaded', function () {
  // 在 boot() 写入任何动态数据之前给四个根页面拍静态快照，
  // 最小化清空 innerHTML 后可以据此恢复页面骨架。
  snapshotPages();
  // 恢复上次退出时保存的最小化模块，再绑定侧边栏和页面事件。
  loadMinPages();
  applySavedMinPages();
  // 首屏内联脚本已经上色，这里只同步菜单选中项
  applyThemeMode(state.themeMode);
  paintStaticDots();
  bindGlobalControls();
  bindSideTabs();
  PAGE_ORDER.forEach((page) => {
    if (PAGE_BUILT[page]) bindPageFor(page);
  });
});

/** 调后端接口的薄封装：pywebview 的 api 返回 Promise。 */
function call(method) {
  const args = Array.prototype.slice.call(arguments, 1);
  return Promise.resolve(window.pywebview.api[method].apply(null, args));
}