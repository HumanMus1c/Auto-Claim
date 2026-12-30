/* 侧边栏平台图标 / 右键最小化 / 根页面清理恢复回归测试。
 *
 * 用 Node 自带 vm 加载 app.js，配一个能模拟「清空 <main> 后重建子元素」的
 * 最小 DOM 桩，不引入 jsdom，也不启动 WebView2。
 */

'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const APP = path.join(__dirname, 'assets', 'app.js');
const INDEX = path.join(__dirname, 'assets', 'index.html');
const CSS = path.join(__dirname, 'assets', 'style.css');

const PAGES = ['workbuddy', 'workbuddy-ai', 'qoder', 'trae', 'minimax', 'doubao'];
const BADGE_LETTER = { workbuddy: 'W', 'workbuddy-ai': 'AI', qoder: 'Q', trae: 'T', minimax: 'M', doubao: 'D' };

function buttons(ids) {
  return ids.map((id) => '<button id="' + id + '"></button>').join('');
}

const PAGE_HTML = {
  workbuddy: buttons([
    'btnCopy', 'btnGrowthRefresh', 'btnStatusRefresh', 'btnCalRefresh',
    'btnWbImport', 'btnWbAccountRefresh', 'btnSvcRefresh', 'btnSvcInstall',
    'btnSvcUninstall', 'btnSvcEnable', 'btnSvcDisable', 'btnSvcRun',
    'btnSvcStop',
  ])
    + '<div id="actionHint">刷新可手动签到</div>'
    + '<div id="cards"></div>'
    + '<div id="taskTabs"></div>'
    + '<div id="actGroup"></div>'
    + '<div id="log"></div>'
    + '<section class="pane pane-tasks" id="tasksPane"></section>'
    + '<section class="pane pane-service" id="servicePane"></section>'
    + '<p id="svcAlert" hidden></p>'
    + '<span id="svcState"></span><span id="svcSummary"></span>'
    + '<div id="svcTasks"></div><p id="svcLog"></p>',
  qoder: buttons([
    'btnQoderRefresh', 'btnQoderImport', 'btnQoderAccountRefresh',
    'btnQoderClaim', 'btnQoderLogClear', 'btnQSvcRefresh', 'btnQSvcInstall',
    'btnQSvcUninstall', 'btnQSvcEnable', 'btnQSvcDisable', 'btnQSvcRun',
    'btnQSvcStop',
  ])
    + '<div id="qoderLog"></div><div id="qoderLogAt"></div>'
    + '<p id="qsvcAlert" hidden></p><span id="qsvcState"></span>'
    + '<span id="qsvcSummary"></span><div id="qsvcTasks"></div>'
    + '<p id="qsvcLog"></p>'
    + '<div id="qoderAccounts"></div>',
  trae: buttons([
    'btnTraeRefresh', 'btnTraeCheckin', 'btnTraeImport', 'btnTraeAdd',
    'btnTraeSettings', 'btnTraeAccountsRefresh', 'btnTraeUsage',
    'btnTraeLogClear', 'btnTSvcRefresh', 'btnTSvcInstall',
    'btnTSvcUninstall', 'btnTSvcEnable', 'btnTSvcDisable', 'btnTSvcRun',
    'btnTSvcStop',
  ])
    + '<div id="traeLog"></div><div id="traeLogAt"></div>'
    + '<p id="tsvcAlert" hidden></p><span id="tsvcState"></span>'
    + '<span id="tsvcSummary"></span><div id="tsvcTasks"></div>'
    + '<p id="tsvcLog"></p><div id="traeAccounts"></div>',
  'workbuddy-ai': buttons([
    'btnWbaiRefresh', 'btnWbaiClaim', 'btnWbaiGrowth', 'btnWbaiImport',
    'btnWbaiAccountsRefresh', 'btnWbaiLogClear', 'btnWbaiSvcRefresh',
    'btnWbaiSvcInstall', 'btnWbaiSvcUninstall', 'btnWbaiSvcEnable',
    'btnWbaiSvcDisable', 'btnWbaiSvcRun', 'btnWbaiSvcStop',
  ])
    + '<select id="wbaiCalAccount"></select>'
    + '<div id="wbaiLog"></div><div id="wbaiLogAt"></div>'
    + '<p id="wbaiSvcAlert" hidden></p><span id="wbaiSvcState"></span>'
    + '<span id="wbaiSvcSummary"></span><div id="wbaiSvcTasks"></div>'
    + '<p id="wbaiSvcLog"></p><div id="wbaiAccounts"></div>',
  minimax: buttons([
    'btnMinimaxRefresh', 'btnMinimaxClaim', 'btnMinimaxAccountRefresh',
    'btnMinimaxLogClear', 'btnMSvcRefresh', 'btnMSvcInstall',
    'btnMSvcUninstall', 'btnMSvcEnable', 'btnMSvcDisable', 'btnMSvcRun',
    'btnMSvcStop',
  ])
    + '<div id="minimaxLog"></div><div id="minimaxLogAt"></div>'
    + '<p id="msvcAlert" hidden></p><span id="msvcState"></span>'
    + '<span id="msvcSummary"></span><div id="msvcTasks"></div>'
    + '<p id="msvcLog"></p><div id="minimaxAccounts"></div>'
    + '<div id="minimaxPanelAt"></div><div id="minimaxDays"></div>'
    + '<div id="minimaxKv"></div>',
  doubao: buttons([
    'btnDoubaoRefresh', 'btnDoubaoCheckin', 'btnDoubaoImport', 'btnDoubaoAdd',
    'btnDoubaoAccountsRefresh', 'btnDoubaoLogClear', 'btnDSvcRefresh',
    'btnDSvcInstall', 'btnDSvcUninstall', 'btnDSvcEnable', 'btnDSvcDisable',
    'btnDSvcRun', 'btnDSvcStop',
  ])
    + '<div id="doubaoLog"></div><div id="doubaoLogAt"></div>'
    + '<p id="dsvcAlert" hidden></p><span id="dsvcState"></span>'
    + '<span id="dsvcSummary"></span><div id="dsvcTasks"></div>'
    + '<p id="dsvcLog"></p><div id="doubaoAccounts"></div>'
    + '<div id="doubaoDetail"></div><div id="doubaoKv"></div>',
};

function camelData(name) {
  return name.slice(5).replace(/-([a-z])/g, (m, c) => c.toUpperCase());
}

function getAttr(el, name) {
  if (name.startsWith('data-')) {
    const key = camelData(name);
    if (el.dataset && el.dataset[key] !== undefined) return String(el.dataset[key]);
  }
  if (el[name] !== undefined && el[name] !== null) return String(el[name]);
  return null;
}

function matches(el, selector) {
  if (!el || typeof selector !== 'string') return false;
  return selector.split(',').some((part) => {
    const tokens = part.trim().match(/#[\w-]+|\.[\w-]+|\[[^\]]+\]|[a-zA-Z][\w-]*/g) || [];
    if (!tokens.length) return false;
    return tokens.every((token) => {
      if (token[0] === '#') return el.id === token.slice(1);
      if (token[0] === '.') return el.classList.contains(token.slice(1));
      if (token[0] === '[') {
        const body = token.slice(1, -1);
        const eq = body.indexOf('=');
        if (eq < 0) return getAttr(el, body.trim()) !== null;
        const name = body.slice(0, eq).trim();
        let value = body.slice(eq + 1).trim();
        if ((value[0] === '"' && value[value.length - 1] === '"')
            || (value[0] === "'" && value[value.length - 1] === "'")) {
          value = value.slice(1, -1);
        }
        return getAttr(el, name) === value;
      }
      return el.tagName === token.toUpperCase();
    });
  });
}

function descendants(root, out) {
  out = out || [];
  if (!root || !root.children) return out;
  root.children.forEach((child) => {
    if (!child || typeof child !== 'object') return;
    out.push(child);
    descendants(child, out);
  });
  return out;
}

function queryAll(root, selector) {
  const result = [];
  selector.split(',').forEach((part) => {
    part = part.trim();
    if (!part) return;
    const pieces = part.split(/\s+/);
    if (pieces.length > 1) {
      let bases = [];
      if (root && root._isDocument && pieces[0][0] === '#') {
        const found = root.getElementById(pieces[0].slice(1));
        bases = found ? [found] : [];
      } else {
        bases = descendants(root).filter((node) => matches(node, pieces[0]));
      }
      let current = bases;
      pieces.slice(1).forEach((piece) => {
        const next = [];
        current.forEach((base) => {
          descendants(base).forEach((node) => {
            if (matches(node, piece) && next.indexOf(node) < 0) next.push(node);
          });
        });
        current = next;
      });
      current.forEach((node) => { if (result.indexOf(node) < 0) result.push(node); });
      return;
    }
    if (root && root._isDocument) {
      if (part[0] === '#') {
        const found = root.getElementById(part.slice(1));
        if (found) result.push(found);
      } else {
        const known = root._knownElements ? root._knownElements() : [];
        known.forEach((node) => {
          if (matches(node, part) && result.indexOf(node) < 0) result.push(node);
        });
      }
      return;
    }
    descendants(root).forEach((node) => {
      if (matches(node, part) && result.indexOf(node) < 0) result.push(node);
    });
  });
  return result;
}

function makeElement(tag, id) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    id: id || '',
    _text: '',
    _innerHTML: '',
    className: '',
    title: '',
    hidden: false,
    disabled: false,
    checked: false,
    open: false,
    value: '',
    draggable: true,
    scrollTop: 0,
    scrollHeight: 0,
    children: [],
    parentNode: null,
    dataset: {},
    style: { colorScheme: '', setProperty() {} },
    _handlers: {},
  };
  Object.defineProperty(el, 'textContent', {
    get() { return el._text; },
    set(value) {
      el._text = String(value == null ? '' : value);
      el.children = [];
      el._innerHTML = '';
    },
  });
  Object.defineProperty(el, 'innerHTML', {
    configurable: true,
    get() { return el._innerHTML; },
    set(value) {
      el._innerHTML = String(value == null ? '' : value);
      el.children = [];
      el._text = '';
    },
  });
  Object.defineProperty(el, 'childElementCount', {
    get() { return el.children.length; },
  });
  Object.defineProperty(el, 'firstChild', {
    get() { return el.children[0] || null; },
  });
  el.classList = {
    tokens() { return String(el.className || '').split(/\s+/).filter(Boolean); },
    add(...names) {
      const set = new Set(this.tokens());
      names.forEach((name) => set.add(name));
      el.className = Array.from(set).join(' ');
    },
    remove(...names) {
      el.className = this.tokens().filter((name) => names.indexOf(name) < 0).join(' ');
    },
    toggle(name, force) {
      const on = force === undefined ? !this.contains(name) : !!force;
      if (on) this.add(name);
      else this.remove(name);
      return on;
    },
    contains(name) { return this.tokens().indexOf(name) >= 0; },
    replace(oldName, newName) {
      if (!this.contains(oldName)) return false;
      el.className = this.tokens()
        .map((name) => (name === oldName ? newName : name)).join(' ');
      return true;
    },
  };
  el.appendChild = (child) => {
    if (child == null) return child;
    if (typeof child !== 'object') {
      el._text += String(child);
      return child;
    }
    if (child.parentNode) child.remove();
    child.parentNode = el;
    el.children.push(child);
    return child;
  };
  el.append = (...nodes) => {
    nodes.forEach((node) => {
      if (node == null) return;
      if (typeof node === 'object') el.appendChild(node);
      else el._text += String(node);
    });
  };
  el.removeChild = (child) => {
    const index = el.children.indexOf(child);
    if (index >= 0) {
      el.children.splice(index, 1);
      if (child) child.parentNode = null;
    }
    return child;
  };
  el.remove = () => {
    if (el.parentNode) el.parentNode.removeChild(el);
  };
  el.addEventListener = (name, fn) => {
    (el._handlers[name] = el._handlers[name] || []).push(fn);
  };
  el.removeEventListener = (name, fn) => {
    const list = el._handlers[name] || [];
    el._handlers[name] = list.filter((item) => item !== fn);
  };
  el.setAttribute = (name, value) => {
    const text = String(value);
    el[name] = text;
    if (name === 'class') el.className = text;
    if (name.startsWith('data-')) {
      el.dataset[camelData(name)] = text;
    }
  };
  el.getAttribute = (name) => getAttr(el, name);
  el.matches = (selector) => matches(el, selector);
  el.closest = (selector) => {
    let node = el;
    while (node && typeof node === 'object') {
      if (node.matches && node.matches(selector)) return node;
      node = node.parentNode;
    }
    return null;
  };
  el.querySelectorAll = (selector) => queryAll(el, selector);
  el.querySelector = (selector) => el.querySelectorAll(selector)[0] || null;
  el.focus = () => { el._focused = true; };
  el.showModal = () => { el.open = true; };
  el.close = () => { el.open = false; };
  el.getBoundingClientRect = () => ({
    width: 0, height: 0, top: 0, bottom: 0, left: 0, right: 0,
  });
  return el;
}

function parseSnapshot(html) {
  const out = [];
  const re = /<(\w+)([^>]*)>([^<]*)(?:<\/\1>)?/g;
  let match;
  while ((match = re.exec(html))) {
    const attrs = match[2];
    const idMatch = /\bid="([^"]+)"/.exec(attrs);
    if (!idMatch) continue;
    const classMatch = /\bclass="([^"]*)"/.exec(attrs);
    out.push({
      tag: match[1],
      id: idMatch[1],
      className: classMatch ? classMatch[1] : '',
      hidden: /\bhidden\b/.test(attrs),
      text: match[3] || '',
    });
  }
  return out;
}

function boot(options) {
  options = options || {};
  const elements = {};
  const timers = new Map();
  const intervals = new Map();
  let timerSeq = 1;

  const register = (tag, id, className) => {
    const node = makeElement(tag, id);
    if (className) node.className = className;
    if (id) elements[id] = node;
    return node;
  };

  const confirms = {};
  const tabs = PAGES.map((page) => {
    const tab = register('button', 'side' + page.replace(/(^|-)([a-z])/g,
      (m, dash, ch) => ch.toUpperCase()), 'side-tab' + (page === 'workbuddy' ? ' active' : ''));
    tab.dataset.page = page;
    tab['data-page'] = page;
    const badge = makeElement('span');
    badge.className = 'side-badge' + (page === 'workbuddy-ai' ? ' ai'
      : page === 'qoder' ? ' q' : page === 'trae' ? ' t'
        : page === 'minimax' ? ' m' : page === 'doubao' ? ' d' : '');
    badge.textContent = BADGE_LETTER[page];
    tab.appendChild(badge);

    const item = makeElement('div');
    item.className = 'side-item';
    item.dataset.sideItem = page;
    item.appendChild(tab);

    const panel = makeElement('div');
    panel.className = 'side-confirm';
    panel.dataset.page = page;
    panel.hidden = true;
    const title = makeElement('span');
    title.className = 'side-confirm-title';
    title.textContent = '是否最小化？';
    const yes = makeElement('button');
    yes.className = 'side-confirm-btn side-confirm-yes';
    yes.textContent = '确认';
    const no = makeElement('button');
    no.className = 'side-confirm-btn side-confirm-no';
    no.textContent = '取消';
    panel.appendChild(title);
    panel.appendChild(yes);
    panel.appendChild(no);
    item.appendChild(panel);
    confirms[page] = { item, panel, title, yes, no };
    return tab;
  });

  const legendRoot = makeElement('div');
  legendRoot.className = 'side-legend';
  const legendDots = ['ok', 'warn', 'off', 'err', 'exception'].map((state) => {
    const dot = makeElement('i');
    dot.className = 'side-dot ' + state;
    dot.dataset.state = state;
    legendRoot.appendChild(dot);
    return dot;
  });

  const dock = register('div', 'sideDock', 'side-dock');

  const restoreTipEl = register('div', 'sideRestoreTip', 'side-restore-tip');
  restoreTipEl.hidden = true;
  const restoreTipTitle = makeElement('span');
  restoreTipTitle.className = 'side-restore-title';
  restoreTipTitle.textContent = '是否恢复模块？';
  const restoreTipYes = makeElement('button');
  restoreTipYes.className = 'side-confirm-btn side-restore-yes';
  restoreTipYes.textContent = '确认';
  const restoreTipNo = makeElement('button');
  restoreTipNo.className = 'side-confirm-btn side-restore-no';
  restoreTipNo.textContent = '取消';
  restoreTipEl.appendChild(restoreTipTitle);
  restoreTipEl.appendChild(restoreTipYes);
  restoreTipEl.appendChild(restoreTipNo);
  const restoreTip = {
    tip: restoreTipEl,
    title: restoreTipTitle,
    yes: restoreTipYes,
    no: restoreTipNo,
  };

  const mains = {};
  function installPage(page, html) {
    const main = register('main', 'page-' + page, 'page');
    main.hidden = page !== 'workbuddy';
    let current = html;
    function populate(text) {
      parseSnapshot(text).forEach((spec) => {
        const node = makeElement(spec.tag, spec.id);
        if (spec.className) node.className = spec.className;
        if (spec.hidden) node.hidden = true;
        if (spec.text) node.textContent = spec.text;
        node.parentNode = main;
        main.children.push(node);
        elements[spec.id] = node;
      });
    }
    Object.defineProperty(main, 'innerHTML', {
      configurable: true,
      get() { return current; },
      set(value) {
        main.children.slice().forEach((child) => {
          if (child.id && elements[child.id] === child) delete elements[child.id];
          child.parentNode = null;
        });
        main.children = [];
        main._text = '';
        current = String(value == null ? '' : value);
        if (current) populate(current);
      },
    });
    populate(html);
    mains[page] = main;
  }
  PAGES.forEach((page) => installPage(page, PAGE_HTML[page]));

  // 页面外的静态控件 / 侧边栏状态点（与 <main> 生命周期无关）
  [
    ['div', 'badge'], ['div', 'env'], ['span', 'envSignin'],
    ['button', 'themeToggle'], ['div', 'themeMenu'], ['div', 'themePicker'],
    ['span', 'themeSystemState'], ['div', 'wbDot'], ['span', 'wbSideHint'],
    ['div', 'qoderDot'], ['span', 'qoderSideHint'],
    ['div', 'traeDot'], ['span', 'traeSideHint'],
    ['div', 'wbaiDot'], ['span', 'wbaiSideHint'],
    ['div', 'minimaxDot'], ['span', 'minimaxSideHint'],
    ['div', 'doubaoDot'], ['span', 'doubaoSideHint'],
    ['form', 'traeAccountForm'], ['button', 'btnTraeAccountClose'],
    ['button', 'btnTraeAccountCancel'], ['dialog', 'traeAccountDialog'],
    ['form', 'traeSettingsForm'], ['button', 'btnTraeSettingsClose'],
    ['button', 'btnTraeSettingsCancel'], ['button', 'btnTraeFeishuClear'],
    ['dialog', 'traeSettingsDialog'],
    ['form', 'doubaoAccountForm'], ['button', 'btnDoubaoAccountClose'],
    ['button', 'btnDoubaoAccountCancel'], ['dialog', 'doubaoAccountDialog'],
    ['input', 'doubaoCookie'], ['input', 'doubaoAccountName'],
    ['input', 'doubaoSeed'],
  ].forEach(([tag, id]) => {
    if (!elements[id]) register(tag, id);
  });

  const storage = Object.assign({}, options.storage || {});
  const localStorage = {
    getItem(key) {
      return Object.prototype.hasOwnProperty.call(storage, key)
        ? storage[key] : null;
    },
    setItem(key, value) { storage[key] = String(value); },
    removeItem(key) { delete storage[key]; },
  };
  const fakeSetTimeout = (fn, delay, ...args) => {
    const id = timerSeq++;
    timers.set(id, { id, fn, delay: Number(delay) || 0, args });
    return id;
  };
  const fakeClearTimeout = (id) => { timers.delete(id); };
  const fakeSetInterval = (fn, delay) => {
    const id = timerSeq++;
    intervals.set(id, { id, fn, delay: Number(delay) || 0 });
    return id;
  };
  const fakeClearInterval = (id) => { intervals.delete(id); };

  const document = {
    _isDocument: true,
    hidden: false,
    _handlers: {},
    documentElement: {
      dataset: {},
      style: { colorScheme: '', setProperty() {} },
    },
    body: makeElement('body'),
    _knownElements() { return Object.keys(elements).map((key) => elements[key]); },
    getElementById(id) { return elements[id] || null; },
    createElement(tag) { return makeElement(tag); },
    addEventListener(name, fn) {
      (document._handlers[name] = document._handlers[name] || []).push(fn);
    },
    querySelector(selector) {
      if (selector === '.side-legend') return legendRoot;
      return document.querySelectorAll(selector)[0] || null;
    },
    querySelectorAll(selector) {
      const s = String(selector || '').trim();
      if (s === '.side-tab') return tabs.slice();
      if (s === '.side-dot[data-state]') return legendDots.slice();
      return queryAll(document, s);
    },
  };

  const never = () => new Promise(() => {});
  const api = Object.assign({
    bootstrap: never,
    run: never,
    growth: never,
    service_status: never,
    service_action: never,
    service_alerts: () => Promise.resolve({ items: [] }),
    service_alert_retry: never,
    service_alert_ack: never,
    qoder_monitor: never,
    qoder_service_status: never,
    qoder_service_action: never,
    qoder_claim: never,
    qoder_import: never,
    trae_monitor: never,
    trae_service_status: never,
    trae_service_action: never,
    trae_checkin: never,
    trae_import: never,
    trae_refresh: never,
    trae_usage: never,
    trae_account_action: never,
    minimax_monitor: never,
    minimax_claim: never,
    minimax_service_status: never,
    minimax_service_action: never,
    doubao_monitor: never,
    doubao_claim: never,
    doubao_import: never,
    doubao_account_action: never,
    doubao_service_status: never,
    doubao_service_action: never,
    workbuddy_ai_monitor: never,
    workbuddy_ai_run: never,
    workbuddy_ai_account_action: never,
    workbuddy_ai_import: never,
    workbuddy_ai_service_status: never,
    workbuddy_ai_service_action: never,
    workbuddy_import: never,
    system_theme: () => Promise.resolve({ dark: false }),
    native_title: () => Promise.resolve(''),
    heartbeat: never,
    log_error: () => Promise.resolve(),
  }, options.api || {});

  const window = {
    __errs: [],
    _handlers: {},
    innerHeight: 800,
    addEventListener(name, fn) {
      (window._handlers[name] = window._handlers[name] || []).push(fn);
    },
    matchMedia() {
      return { matches: false, addEventListener() {}, addListener() {} };
    },
    localStorage,
    pywebview: undefined,
  };
  const context = {
    window,
    document,
    localStorage,
    navigator: {},
    console,
    setTimeout: fakeSetTimeout,
    clearTimeout: fakeClearTimeout,
    setInterval: fakeSetInterval,
    clearInterval: fakeClearInterval,
    Promise,
    Date,
    Number,
    String,
    Array,
    Object,
    JSON,
    Set,
  };
  window.window = window;
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(APP, 'utf8'), context, { filename: APP });

  const ready = { type: 'DOMContentLoaded', target: document, preventDefault() {} };
  (document._handlers.DOMContentLoaded || []).slice().forEach((fn) => fn(ready));
  window.pywebview = { api };

  return {
    el: (id) => elements[id] || null,
    main: (page) => mains[page],
    tab: (page) => tabs.find((t) => t.dataset.page === page),
    confirm: (page) => confirms[page],
    restoreTip,
    tabs,
    dock,
    minis: () => dock.children.slice(),
    document, window, context, api, storage, timers, intervals,
    documentElement: document.documentElement,
  };
}

function fire(h, target, type, extra) {
  const event = Object.assign({
    type,
    target,
    currentTarget: null,
    defaultPrevented: false,
    preventDefault() { event.defaultPrevented = true; },
    stopPropagation() { event._stopped = true; },
  }, extra || {});
  let node = target;
  while (node && typeof node === 'object') {
    event.currentTarget = node;
    const handlers = (node._handlers && node._handlers[type]) || [];
    handlers.slice().forEach((fn) => fn.call(node, event));
    if (event._stopped) break;
    node = node.parentNode;
  }
  return event;
}

function click(h, target) {
  return fire(h, target, 'click');
}

/* 模拟右键导航后点击卡片上的【确认】完成最小化。 */
function confirmMinimize(h, page) {
  const c = h.confirm(page);
  assert.ok(c, page + ' 应有二次确认条');
  assert.strictEqual(c.panel.hidden, true, '确认条初始应隐藏');
  const ev = fire(h, h.tab(page), 'contextmenu');
  assert.strictEqual(ev.defaultPrevented, true);
  assert.strictEqual(c.panel.hidden, false, page + ' 右键后应显示确认条');
  assert.strictEqual(c.item.classList.contains('confirming'), true);
  click(h, c.yes);
  return c;
}

async function flush(times) {
  const rounds = times || 8;
  for (let i = 0; i < rounds; i++) {
    await new Promise((resolve) => setImmediate(resolve));
  }
}

function nodeText(node) {
  if (node == null) return '';
  if (typeof node !== 'object') return String(node);
  let text = node._text || '';
  (node.children || []).forEach((child) => { text += nodeText(child); });
  return text;
}

function runTimers(h, predicate) {
  const entries = Array.from(h.timers.entries());
  entries.forEach(([id, entry]) => {
    if (!predicate(entry)) return;
    if (!h.timers.has(id)) return;
    h.timers.delete(id);
    entry.fn.apply(null, entry.args || []);
  });
}

function stateOf(h, expr) {
  return vm.runInContext(expr, h.context);
}

function testIconInjectionAndFallback() {
  const h = boot();
  const badge = (page) => h.tab(page).children[0];

  PAGES.forEach((page) => {
    const b = badge(page);
    assert.ok(b, page + ' 应有头像徽章');
    assert.strictEqual(b.classList.contains('has-icon'), false);
    assert.strictEqual(b.textContent, BADGE_LETTER[page]);
    assert.strictEqual(b.children.length, 0);
  });

  const icons = {
    workbuddy: 'data:image/png;base64,WFdE',
    'workbuddy-ai': '',
    qoder: 'data:image/png;base64,UU9E',
    trae: 123,
  };
  h.context.applyDesktopIcons(icons);

  const wbBadge = badge('workbuddy');
  assert.strictEqual(wbBadge.classList.contains('has-icon'), true);
  assert.strictEqual(wbBadge.children.length, 1);
  assert.strictEqual(wbBadge.children[0].tagName, 'IMG');
  assert.strictEqual(wbBadge.children[0].src, icons.workbuddy);
  assert.strictEqual(wbBadge.children[0].alt, '');
  assert.strictEqual(wbBadge.children[0].draggable, false);
  assert.strictEqual(wbBadge.children[0].getAttribute('aria-hidden'), 'true');
  assert.strictEqual(wbBadge.textContent, '');

  assert.strictEqual(badge('workbuddy-ai').classList.contains('has-icon'), false);
  assert.strictEqual(badge('workbuddy-ai').textContent, 'AI');
  assert.strictEqual(badge('workbuddy-ai').children.length, 0);

  assert.strictEqual(badge('qoder').classList.contains('has-icon'), true);
  assert.strictEqual(badge('qoder').children[0].src, icons.qoder);

  assert.strictEqual(badge('trae').classList.contains('has-icon'), false);
  assert.strictEqual(badge('trae').textContent, 'T');
  assert.strictEqual(badge('trae').children.length, 0);

  // 清空/缺失图标时恢复字母降级
  h.context.applyDesktopIcons({ workbuddy: null, qoder: '' });
  assert.strictEqual(wbBadge.classList.contains('has-icon'), false);
  assert.strictEqual(wbBadge.textContent, 'W');
  assert.strictEqual(wbBadge.children.length, 0);
  assert.strictEqual(badge('qoder').classList.contains('has-icon'), false);
  assert.strictEqual(badge('qoder').textContent, 'Q');

  // 底部最小化图标也使用平台图标，缺图标时退回字母
  h.context.applyDesktopIcons({ workbuddy: 'data:image/png;base64,WFdE' });
  h.context.minimizePage('qoder');
  h.context.minimizePage('workbuddy');
  const minis = h.minis();
  assert.deepStrictEqual(minis.map((m) => m.dataset.page), ['workbuddy', 'qoder']);
  assert.strictEqual(minis[0].children.length, 1);
  assert.strictEqual(minis[0].children[0].tagName, 'IMG');
  assert.strictEqual(minis[0].children[0].src, 'data:image/png;base64,WFdE');
  assert.strictEqual(minis[1].children.length, 0);
  assert.strictEqual(minis[1].textContent, 'Q');
}

function testRightClickMinimizeConfirmAndDockOrder() {
  const h = boot();
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');
  assert.strictEqual(h.dock.children.length, 0);
  assert.ok(h.main('qoder').innerHTML.includes('btnQoderRefresh'));

  const qoderTab = h.tab('qoder');
  const qoderConfirm = h.confirm('qoder');
  assert.strictEqual(qoderConfirm.panel.hidden, true);
  assert.strictEqual(qoderConfirm.item.classList.contains('confirming'), false);

  // 右键只展开确认条，不直接最小化
  const ev = fire(h, qoderTab, 'contextmenu');
  assert.strictEqual(ev.defaultPrevented, true);
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), 'qoder');
  assert.strictEqual(qoderConfirm.panel.hidden, false);
  assert.strictEqual(qoderConfirm.item.classList.contains('confirming'), true);
  assert.strictEqual(qoderConfirm.title.textContent, '是否最小化？');
  assert.deepStrictEqual(qoderConfirm.panel.children.map((c) => c.textContent),
    ['是否最小化？', '确认', '取消']);
  assert.strictEqual(qoderConfirm.no._focused, true, '默认聚焦【取消】');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');
  assert.ok(!stateOf(h, 'MIN_PAGES.qoder'));
  assert.strictEqual(qoderTab.hidden, false);
  assert.strictEqual(qoderConfirm.item.hidden, false);
  assert.strictEqual(h.minis().length, 0);
  assert.ok(h.main('qoder').innerHTML.includes('btnQoderRefresh'));
  assert.ok(h.el('btnQoderRefresh'));

  // 点击【取消】：关闭确认条，页面与导航保持原样
  click(h, qoderConfirm.no);
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), null);
  assert.strictEqual(qoderConfirm.panel.hidden, true);
  assert.strictEqual(qoderConfirm.item.classList.contains('confirming'), false);
  assert.strictEqual(qoderTab._focused, true, '取消后焦点回到导航卡片');
  assert.ok(!stateOf(h, 'MIN_PAGES.qoder'));
  assert.strictEqual(h.minis().length, 0);
  assert.ok(h.main('qoder').innerHTML.includes('btnQoderRefresh'));
  assert.ok(h.el('btnQoderRefresh'));

  // 再次右键并点击【确认】：真正最小化并清理页面
  fire(h, qoderTab, 'contextmenu');
  assert.strictEqual(qoderConfirm.panel.hidden, false);
  click(h, qoderConfirm.yes);
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), null);
  assert.strictEqual(qoderConfirm.panel.hidden, true);
  assert.strictEqual(qoderConfirm.item.classList.contains('confirming'), false);
  assert.strictEqual(qoderConfirm.item.hidden, true);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy',
    '最小化非当前页不应切换当前页');
  assert.strictEqual(qoderTab.hidden, true);
  assert.strictEqual(qoderTab.classList.contains('active'), false);
  assert.strictEqual(stateOf(h, 'MIN_PAGES.qoder'), true);
  assert.strictEqual(h.main('qoder').innerHTML, '');
  assert.strictEqual(h.main('qoder').children.length, 0);
  assert.strictEqual(h.el('btnQoderRefresh'), null, '页面子元素应随 DOM 清理');
  assert.strictEqual(h.dock.children.length, 1);
  const mini = h.dock.children[0];
  assert.strictEqual(mini.dataset.page, 'qoder');
  assert.ok(mini.title.includes('Qoder CN') && mini.title.includes('已最小化'));
  assert.ok(String(mini.getAttribute('aria-label')).includes('已最小化'));

  // 隐藏后的 tab 左键点击无效；对已最小化项重复右键无副作用
  fire(h, qoderTab, 'click');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');
  fire(h, qoderTab, 'contextmenu');
  assert.strictEqual(qoderConfirm.panel.hidden, true);
  assert.strictEqual(h.dock.children.length, 1);

  // 乱序最小化（每次均需确认），底部图标仍按 workbuddy → workbuddy-ai → qoder → trae 顺序排列
  confirmMinimize(h, 'trae');
  confirmMinimize(h, 'workbuddy-ai');
  assert.deepStrictEqual(h.minis().map((m) => m.dataset.page),
    ['workbuddy-ai', 'qoder', 'trae']);

  // 最小化当前 WorkBuddy 页后切到下一个可见页，再清掉其余页才是全部隐藏
  confirmMinimize(h, 'workbuddy');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'minimax');
  confirmMinimize(h, 'minimax');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'doubao');
  confirmMinimize(h, 'doubao');
  assert.deepStrictEqual(h.minis().map((m) => m.dataset.page), PAGES);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), '');
  PAGES.forEach((page) => {
    assert.strictEqual(h.main(page).hidden, true);
    assert.strictEqual(h.main(page).children.length, 0);
    assert.strictEqual(h.tab(page).hidden, true);
    assert.strictEqual(h.confirm(page).item.hidden, true);
    assert.strictEqual(h.confirm(page).panel.hidden, true);
    assert.strictEqual(h.tab(page).classList.contains('active'), false);
  });
}

function testMinimizeConfirmCancelEscapeAndSwitch() {
  const h = boot();

  // 同时只允许一个待确认卡片：右键另一个导航会转移确认条
  fire(h, h.tab('qoder'), 'contextmenu');
  assert.strictEqual(h.confirm('qoder').panel.hidden, false);
  fire(h, h.tab('trae'), 'contextmenu');
  assert.strictEqual(h.confirm('qoder').panel.hidden, true);
  assert.strictEqual(h.confirm('qoder').item.classList.contains('confirming'), false);
  assert.strictEqual(h.confirm('trae').panel.hidden, false);
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), 'trae');

  // 同一项重复右键保持展开，不切换状态
  fire(h, h.tab('trae'), 'contextmenu');
  assert.strictEqual(h.confirm('trae').panel.hidden, false);
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), 'trae');

  // Esc 取消确认并把焦点还给导航卡片
  h.el('themeMenu').hidden = true;
  fire(h, h.document, 'keydown', { key: 'Escape' });
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), null);
  assert.strictEqual(h.confirm('trae').panel.hidden, true);
  assert.strictEqual(h.tab('trae')._focused, true);
  assert.ok(!stateOf(h, 'MIN_PAGES.trae'));

  // 点击确认条外部区域取消确认
  fire(h, h.tab('workbuddy-ai'), 'contextmenu');
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), 'workbuddy-ai');
  fire(h, h.document, 'click', { target: h.main('trae') });
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), null);
  assert.strictEqual(h.confirm('workbuddy-ai').panel.hidden, true);

  // 点击确认条本身不关闭
  fire(h, h.tab('workbuddy-ai'), 'contextmenu');
  fire(h, h.document, 'click', { target: h.confirm('workbuddy-ai').title });
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), 'workbuddy-ai');
  assert.strictEqual(h.confirm('workbuddy-ai').panel.hidden, false);

  // 待确认时左键点击其他导航：取消确认并正常切页
  click(h, h.tab('qoder'));
  assert.strictEqual(stateOf(h, 'PENDING_MIN_PAGE'), null);
  assert.strictEqual(h.confirm('workbuddy-ai').panel.hidden, true);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'qoder');
  assert.strictEqual(stateOf(h, "MIN_PAGES['workbuddy-ai']"), undefined);

  // 未处于待确认状态时 confirmMinimizePage 不生效
  assert.strictEqual(h.context.confirmMinimizePage('workbuddy-ai'), false);
  assert.ok(!stateOf(h, "MIN_PAGES['workbuddy-ai']"));
  // 右键确认条本身不触发浏览器菜单
  const panelEv = fire(h, h.confirm('workbuddy-ai').panel, 'contextmenu');
  assert.strictEqual(panelEv.defaultPrevented, true);
  assert.strictEqual(h.confirm('workbuddy-ai').panel.hidden, true);
}

function testRestoreConfirmBubbleInteractions() {
  const h = boot();
  const tip = h.restoreTip;
  assert.strictEqual(tip.tip.hidden, true);
  assert.strictEqual(tip.title.textContent, '是否恢复模块？');
  assert.deepStrictEqual(tip.tip.children.map((c) => c.textContent),
    ['是否恢复模块？', '确认', '取消']);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);

  h.context.minimizePage('qoder');
  h.context.minimizePage('trae');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');
  const qoderMini = h.minis().find((m) => m.dataset.page === 'qoder');
  const traeMini = h.minis().find((m) => m.dataset.page === 'trae');
  assert.ok(qoderMini && traeMini);
  assert.strictEqual(h.dock.children.length, 2);

  // 左键点击底部图标：只弹出气泡，不立刻恢复
  const ev = click(h, qoderMini);
  assert.strictEqual(ev.defaultPrevented, true);
  assert.strictEqual(tip.tip.hidden, false);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), 'qoder');
  assert.strictEqual(tip.no._focused, true, '默认聚焦【取消】');
  assert.strictEqual(stateOf(h, 'MIN_PAGES.qoder'), true);
  assert.strictEqual(h.tab('qoder').hidden, true);
  assert.strictEqual(h.main('qoder').innerHTML, '');
  assert.strictEqual(h.minis().length, 2);

  // 点击【取消】：保持最小化，焦点回到被点击的图标
  click(h, tip.no);
  assert.strictEqual(tip.tip.hidden, true);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);
  assert.strictEqual(stateOf(h, 'MIN_PAGES.qoder'), true);
  assert.strictEqual(qoderMini._focused, true);
  assert.strictEqual(h.minis().length, 2);

  // 右键同样弹出确认气泡，确认前不恢复
  const ev2 = fire(h, qoderMini, 'contextmenu');
  assert.strictEqual(ev2.defaultPrevented, true);
  assert.strictEqual(tip.tip.hidden, false);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), 'qoder');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');

  // 点击气泡外部区域取消
  h.el('themeMenu').hidden = true;
  fire(h, h.document, 'click', { target: h.main('workbuddy') });
  assert.strictEqual(tip.tip.hidden, true);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);
  assert.strictEqual(stateOf(h, 'MIN_PAGES.qoder'), true);

  // Esc 取消并把焦点还给图标
  click(h, qoderMini);
  fire(h, h.document, 'keydown', { key: 'Escape' });
  assert.strictEqual(tip.tip.hidden, true);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);
  assert.strictEqual(qoderMini._focused, true);

  // 点击气泡本身不关闭；点击另一个最小化图标切换待恢复目标
  click(h, qoderMini);
  fire(h, h.document, 'click', { target: tip.title });
  assert.strictEqual(tip.tip.hidden, false);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), 'qoder');
  click(h, traeMini);
  assert.strictEqual(tip.tip.hidden, false);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), 'trae');
  assert.strictEqual(tip.no._focused, true);

  // 待恢复期间左键点击导航卡片：关闭气泡并正常切页，不恢复最小化模块
  click(h, h.tab('workbuddy-ai'));
  assert.strictEqual(tip.tip.hidden, true);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy-ai');
  assert.strictEqual(stateOf(h, 'MIN_PAGES.trae'), true);
  assert.strictEqual(stateOf(h, 'MIN_PAGES.qoder'), true);

  // 右键确认气泡本身不触发浏览器菜单
  const tipEv = fire(h, tip.tip, 'contextmenu');
  assert.strictEqual(tipEv.defaultPrevented, true);

  // 点击【确认】：恢复对应模块并切回该页面
  click(h, traeMini);
  assert.strictEqual(tip.tip.hidden, false);
  click(h, tip.yes);
  assert.strictEqual(tip.tip.hidden, true);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);
  assert.strictEqual(stateOf(h, 'MIN_PAGES.trae'), undefined);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'trae');
  assert.strictEqual(h.tab('trae').hidden, false);
  assert.strictEqual(h.tab('trae').classList.contains('active'), true);
  assert.strictEqual(h.main('trae').hidden, false);
  assert.ok(h.main('trae').innerHTML.includes('btnTraeRefresh'));
  assert.strictEqual(h.minis().some((m) => m.dataset.page === 'trae'), false);
  assert.strictEqual(h.minis().length, 1);

  // 未处于待确认状态时 confirmRestorePage 不生效
  assert.strictEqual(h.context.confirmRestorePage('qoder'), false);
  assert.strictEqual(stateOf(h, 'MIN_PAGES.qoder'), true);
}

async function testMinimizeCurrentSwitchesAndWorkbuddyRestores() {
  const h = boot();
  const calls = { wbai: 0, wbaiSvc: 0, service: 0 };
  h.api.workbuddy_ai_monitor = () => {
    calls.wbai += 1;
    return new Promise(() => {});
  };
  h.api.workbuddy_ai_service_status = () => {
    calls.wbaiSvc += 1;
    return new Promise(() => {});
  };
  h.api.service_status = () => {
    calls.service += 1;
    return new Promise(() => {});
  };

  // 最小化当前页：右键只显示确认条，确认后才切到下一个可见页并加载该页数据
  fire(h, h.tab('workbuddy'), 'contextmenu');
  assert.strictEqual(h.confirm('workbuddy').panel.hidden, false);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy',
    '未确认前不应切换页面');
  assert.strictEqual(calls.wbai, 0);
  click(h, h.confirm('workbuddy').yes);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy-ai');
  assert.strictEqual(calls.wbai, 1);
  assert.strictEqual(calls.wbaiSvc, 1);
  assert.strictEqual(h.tab('workbuddy-ai').classList.contains('active'), true);
  assert.strictEqual(h.main('workbuddy-ai').hidden, false);
  assert.strictEqual(h.main('workbuddy').hidden, true);
  assert.strictEqual(h.el('actionHint'), null, 'WorkBuddy 页面内元素应被清理');
  assert.strictEqual(stateOf(h, 'BOOT_INFO'), null);

  const mini = h.minis()[0];
  assert.strictEqual(mini.dataset.page, 'workbuddy');
  const tip = h.restoreTip;
  assert.strictEqual(tip.tip.hidden, true);
  // 点击底部最小化图标：只弹出恢复确认气泡，不直接恢复
  click(h, mini);
  assert.strictEqual(tip.tip.hidden, false);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), 'workbuddy');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy-ai',
    '确认前不应恢复或切页');
  assert.strictEqual(stateOf(h, 'MIN_PAGES.workbuddy'), true);
  assert.strictEqual(h.tab('workbuddy').hidden, true);
  assert.strictEqual(h.el('actionHint'), null, '确认前页面仍保持清理状态');
  // 取消后保持最小化
  click(h, tip.no);
  assert.strictEqual(tip.tip.hidden, true);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);
  assert.strictEqual(stateOf(h, 'MIN_PAGES.workbuddy'), true);
  assert.strictEqual(h.tab('workbuddy').hidden, true);
  // 再次点击并确认后才恢复
  click(h, mini);
  assert.strictEqual(tip.tip.hidden, false);
  click(h, tip.yes);
  assert.strictEqual(tip.tip.hidden, true);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');
  assert.strictEqual(h.tab('workbuddy').hidden, false);
  assert.strictEqual(h.main('workbuddy').hidden, false);
  assert.strictEqual(h.main('workbuddy-ai').hidden, true);
  assert.ok(h.main('workbuddy').innerHTML.includes('btnStatusRefresh'));
  assert.ok(h.el('btnStatusRefresh'));
  assert.ok(h.el('actionHint'));
  assert.strictEqual(h.tab('workbuddy').classList.contains('active'), true);
  assert.strictEqual(h.intervals.size >= 1, true, '恢复后应重启补查轮询');

  // 恢复时重建的 service 区块可见 → lazyKick 重新拉取服务状态并恢复轮询
  h.el('servicePane').getBoundingClientRect = () => ({
    width: 100, height: 100, top: 0, bottom: 100, left: 0, right: 100,
  });
  runTimers(h, (entry) => entry.delay === 0);
  await flush();
  assert.ok(calls.service >= 1, '恢复后 WorkBuddy 页面应重新拉取数据');
  const wbSvcTimer = stateOf(h, 'SVC_TIMER');
  assert.ok(wbSvcTimer != null, '恢复后应重新启动服务状态轮询');
  assert.ok(h.timers.has(wbSvcTimer));
  assert.strictEqual(h.timers.get(wbSvcTimer).delay, 180000);

  // 再次最小化：清理补查 interval 与轮询定时器
  confirmMinimize(h, 'workbuddy');
  assert.strictEqual(h.intervals.size, 0, '最小化后应清理 WorkBuddy 补查 interval');
  assert.strictEqual(stateOf(h, 'SVC_TIMER'), null, '最小化后应清理服务状态轮询');
  assert.strictEqual(h.timers.has(wbSvcTimer), false);
}

async function testQoderCleanupRestoreAndStaleCallbacks() {
  const h = boot();
  const calls = { qoder: 0, svc: 0 };
  let resolveQoder;
  let resolveSvc;
  h.api.qoder_monitor = () => {
    calls.qoder += 1;
    return new Promise((resolve) => {
      if (calls.qoder === 1) resolveQoder = resolve;
    });
  };
  h.api.qoder_service_status = () => {
    calls.svc += 1;
    return new Promise((resolve) => {
      if (calls.svc === 1) resolveSvc = resolve;
    });
  };

  click(h, h.tab('qoder'));
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'qoder');
  assert.strictEqual(calls.qoder, 1);
  assert.strictEqual(calls.svc, 1);
  const firstRefresh = h.el('btnQoderRefresh');
  const firstClear = h.el('btnQoderLogClear');
  assert.ok(firstRefresh && firstClear);
  const firstPoll = stateOf(h, 'QODER_SVC_TIMER');
  assert.ok(firstPoll != null, '进入 Qoder 页应启动服务状态轮询');
  assert.strictEqual(h.timers.get(firstPoll).delay, 180000);
  const epochBefore = stateOf(h, 'PAGE_EPOCH.qoder');

  // 最小化当前 Qoder 页：右键待确认期间页面与轮询保持原样，确认后才切到 Trae
  fire(h, h.tab('qoder'), 'contextmenu');
  assert.strictEqual(h.confirm('qoder').panel.hidden, false);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'qoder');
  assert.strictEqual(stateOf(h, 'QODER_SVC_TIMER'), firstPoll);
  assert.ok(h.el('btnQoderRefresh'));
  click(h, h.confirm('qoder').yes);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'trae');
  assert.strictEqual(stateOf(h, 'PAGE_EPOCH.qoder'), epochBefore + 1);
  assert.strictEqual(stateOf(h, 'QODER_SVC_TIMER'), null);
  assert.strictEqual(h.timers.has(firstPoll), false,
    '最小化后应清理 Qoder 服务状态轮询');
  assert.strictEqual(stateOf(h, 'QODER_LOADED'), false);
  assert.strictEqual(stateOf(h, 'QODER_LOADING'), false);
  assert.strictEqual(stateOf(h, 'QODER_DATA'), null);
  assert.strictEqual(stateOf(h, 'QODER_SERVICE'), null);
  assert.strictEqual(stateOf(h, 'QODER_BUSY'), false);
  assert.strictEqual(stateOf(h, 'QODER_PENDING'), null);
  assert.strictEqual(h.main('qoder').innerHTML, '');
  assert.strictEqual(h.el('btnQoderRefresh'), null);

  // 在途请求（monitor + service）最小化后才返回，必须被 epoch 守卫丢弃
  resolveQoder({
    ok: true, status: {}, doctor: {}, healthy: true,
    accounts: [], log: { lines: ['STALE-QODER-LOG'], at: '' },
    desktop: { installed: true, running: true },
  });
  resolveSvc({ supported: true, ok: true, installed: false, enabled: false, tasks: [] });
  await flush(10);
  assert.strictEqual(stateOf(h, 'QODER_DATA'), null);
  assert.strictEqual(stateOf(h, 'QODER_SERVICE'), null);
  assert.strictEqual(stateOf(h, 'QODER_LOADING'), false);
  assert.strictEqual(stateOf(h, 'QODER_SVC_REFRESHING'), false);
  assert.strictEqual(h.main('qoder').children.length, 0);

  // 右键底部图标同样弹出确认气泡；点击【确认】后才恢复并重建页面
  const mini = h.minis().find((m) => m.dataset.page === 'qoder');
  assert.ok(mini);
  const ev = fire(h, mini, 'contextmenu');
  assert.strictEqual(ev.defaultPrevented, true);
  assert.strictEqual(h.restoreTip.tip.hidden, false);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), 'qoder');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'trae');
  assert.strictEqual(h.tab('qoder').hidden, true);
  click(h, h.restoreTip.yes);
  assert.strictEqual(h.restoreTip.tip.hidden, true);
  assert.strictEqual(stateOf(h, 'PENDING_RESTORE_PAGE'), null);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'qoder');
  assert.strictEqual(h.tab('qoder').hidden, false);
  assert.ok(h.main('qoder').innerHTML.includes('btnQoderRefresh'));
  assert.strictEqual(h.minis().some((m) => m.dataset.page === 'qoder'), false);
  const secondRefresh = h.el('btnQoderRefresh');
  const secondClear = h.el('btnQoderLogClear');
  assert.ok(secondRefresh && secondClear);
  assert.notStrictEqual(secondRefresh, firstRefresh, '恢复后应是新 DOM 元素');
  assert.notStrictEqual(secondClear, firstClear, '恢复后应是新 DOM 元素');
  assert.strictEqual(calls.qoder, 2, '恢复页面应重新拉取 monitor 数据');
  assert.strictEqual(calls.svc, 2, '恢复页面应重新拉取服务状态');
  const secondPoll = stateOf(h, 'QODER_SVC_TIMER');
  assert.ok(secondPoll != null, '恢复后应重新启动 Qoder 轮询');
  assert.notStrictEqual(secondPoll, firstPoll);
  assert.strictEqual(h.timers.get(secondPoll).delay, 180000);

  // 新元素确实绑定了事件（旧元素已脱离页面）
  const logAt = h.el('qoderLogAt');
  logAt.textContent = '旧日志';
  const logBox = h.el('qoderLog');
  logBox.textContent = '旧内容';
  click(h, secondClear);
  assert.strictEqual(logBox.innerHTML, '');
  assert.notStrictEqual(logAt.textContent, '旧日志');
  assert.ok((secondRefresh._handlers.click || []).length >= 1);
}

function testAllMinimizedAndSetPageRouting() {
  const h = boot();

  // 非法页名仍回退到 workbuddy
  h.context.setPage('not-a-page');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');

  PAGES.filter((p) => p !== 'workbuddy').forEach((page) => {
    h.context.minimizePage(page);
  });
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');

  // 切到已最小化页面会跳到下一个可见页面
  h.context.setPage('qoder');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');

  h.context.minimizePage('workbuddy');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), '');
  // 全部最小化时 setPage 不得回退 workbuddy，只隐藏所有页面
  h.context.setPage('qoder');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), '');
  PAGES.forEach((page) => {
    assert.strictEqual(h.main(page).hidden, true);
    assert.strictEqual(h.main(page).innerHTML, '');
    assert.strictEqual(h.tab(page).hidden, true);
    assert.strictEqual(h.tab(page).classList.contains('active'), false);
  });

  // 恢复其中一个：只显示该页
  assert.strictEqual(h.context.restorePage('trae'), true);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'trae');
  assert.strictEqual(h.main('trae').hidden, false);
  assert.strictEqual(h.tab('trae').hidden, false);
  assert.strictEqual(h.tab('trae').classList.contains('active'), true);
  assert.ok(h.main('trae').innerHTML.includes('btnTraeRefresh'));
  PAGES.filter((p) => p !== 'trae').forEach((page) => {
    assert.strictEqual(h.main(page).hidden, true);
  });

  // 恢复其余页面；对已恢复且当前页调用返回 false，非法页名返回 false
  assert.strictEqual(h.context.restorePage('qoder'), true);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'qoder');
  assert.strictEqual(h.context.restorePage('qoder'), false);
  assert.strictEqual(h.context.restorePage('bad'), false);
}

async function testMinimizedPagesIgnoreBackgroundEvents() {
  const h = boot();
  PAGES.forEach((page) => h.context.minimizePage(page));
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), '');

  // 最小化完成后再设基线，验证后续后台事件不再改这些状态点
  const dotIds = [
    ['wbDot', 'wbSideHint'], ['qoderDot', 'qoderSideHint'],
    ['traeDot', 'traeSideHint'], ['wbaiDot', 'wbaiSideHint'],
    ['minimaxDot', 'minimaxSideHint'], ['doubaoDot', 'doubaoSideHint'],
  ];
  const dots = {};
  dotIds.forEach(([dotId, hintId]) => {
    const dot = h.el(dotId);
    dot.className = 'side-dot ok';
    h.el(hintId).textContent = '今天已签到，成功领取积分！';
    dots[dotId] = [dot, h.el(hintId)];
  });

  // 页面级 render/append 直接调用也不得写状态、日志或状态点
  h.context.appendLog('SECRET-WB', 'err');
  h.context.appendQoderLog('SECRET-QODER', 'err');
  h.context.appendTraeLog('SECRET-TRAE', 'err');
  h.context.appendWbaiLog('SECRET-WBAI', 'err');
  h.context.appendMinimaxLog('SECRET-MINIMAX', 'err');
  h.context.appendDoubaoLog('SECRET-DOUBAO', 'err');
  h.context.renderQoder({ ok: false, error: 'STALE', log: { lines: ['STALEQ'] } });
  h.context.renderTrae({ ok: false, error: 'STALE', log: { lines: ['STALET'] } });
  h.context.renderWbai({ ok: false, error: 'STALE', log: { lines: ['STALEA'] } });
  h.context.renderMinimax({ ok: false, error: 'STALE', log: { lines: ['STALEM'] } });
  h.context.renderDoubao({ ok: false, error: 'STALE', log: { lines: ['STALED'] } });
  h.context.renderService({ supported: true, ok: true, installed: false, tasks: [] });
  h.context.renderQoderService({ supported: true, ok: true, installed: false, tasks: [] });
  h.context.renderTraeService({ supported: true, ok: true, installed: false, tasks: [] });
  h.context.renderWbaiService({ supported: true, ok: true, installed: false, tasks: [] });
  h.context.renderMinimaxService({ supported: true, ok: true, installed: false, tasks: [] });
  h.context.renderDoubaoService({ supported: true, ok: true, installed: false, tasks: [] });
  assert.strictEqual(stateOf(h, 'QODER_DATA'), null);
  assert.strictEqual(stateOf(h, 'TRAE_DATA'), null);
  assert.strictEqual(stateOf(h, 'WBAI_DATA'), null);
  assert.strictEqual(stateOf(h, 'MINIMAX_DATA'), null);
  assert.strictEqual(stateOf(h, 'DOUBAO_DATA'), null);
  assert.strictEqual(stateOf(h, 'SERVICE'), null);
  assert.strictEqual(stateOf(h, 'QODER_SERVICE'), null);
  assert.strictEqual(stateOf(h, 'TRAE_SERVICE'), null);
  assert.strictEqual(stateOf(h, 'WBAI_SERVICE'), null);
  assert.strictEqual(stateOf(h, 'MINIMAX_SERVICE'), null);
  assert.strictEqual(stateOf(h, 'DOUBAO_SERVICE'), null);

  // 后台推送事件同样隔离
  h.window.__onBackend('log', 'SECRET-BACKEND-LOG');
  h.window.__onBackend('qoder_log', 'SECRET-BACKEND-Q');
  h.window.__onBackend('trae_log', 'SECRET-BACKEND-T');
  h.window.__onBackend('wbai_log', 'SECRET-BACKEND-A');
  h.window.__onBackend('minimax_log', 'SECRET-BACKEND-M');
  h.window.__onBackend('doubao_log', 'SECRET-BACKEND-D');
  h.window.__onBackend('done', {
    action: 'status', exit: 0,
    payload: { result: 'OK', report: 'SECRET-DONE' },
  });
  h.window.__onBackend('wbai_done', {
    action: 'auto', exit: 0,
    payload: { result: 'OK', report: 'SECRET-WBAI-DONE' },
  });
  await flush(6);
  assert.strictEqual(stateOf(h, 'WB_STATUS'), null);
  assert.strictEqual(stateOf(h, 'WBAI_DATA'), null);
  assert.strictEqual(stateOf(h, 'WBAI_LAST_EVENT'), null);
  Object.keys(dots).forEach((dotId) => {
    assert.strictEqual(dots[dotId][0].className, 'side-dot ok', dotId);
    assert.strictEqual(dots[dotId][1].textContent,
      '今天已签到，成功领取积分！');
  });

  // 恢复后日志中不应出现最小化期间被丢弃的内容
  h.context.restorePage('qoder');
  assert.ok(!nodeText(h.el('qoderLog')).includes('SECRET'));
  h.context.restorePage('trae');
  assert.ok(!nodeText(h.el('traeLog')).includes('SECRET'));
  h.context.restorePage('workbuddy-ai');
  assert.ok(!nodeText(h.el('wbaiLog')).includes('SECRET'));
  h.context.restorePage('minimax');
  assert.ok(!nodeText(h.el('minimaxLog')).includes('SECRET'));
  h.context.restorePage('doubao');
  assert.ok(!nodeText(h.el('doubaoLog')).includes('SECRET'));
  h.context.restorePage('workbuddy');
  assert.ok(!nodeText(h.el('log')).includes('SECRET'));
}

async function testTaskAlertsRetainedAndPaintedOnRestore() {
  const h = boot();
  const item = {
    kind: 'qoder',
    task: 'QoderAutoSignin',
    report: '后台签到失败 Reason-X',
    at: '2026-12-26 00:10:00',
    stage: 'failed',
  };
  h.context.minimizePage('qoder');
  const dotBefore = h.el('qoderDot').className;

  await h.context.loadServiceAlerts([item]);
  assert.ok(stateOf(h, 'TASK_ALERTS').qoder, '全局保留计划任务告警数据');
  assert.strictEqual(stateOf(h, 'ANNOUNCED_ALERTS.size'), 0,
    '最小化页不消耗公告标记');
  assert.strictEqual(h.el('qoderDot').className, dotBefore,
    '最小化页不更新状态点');
  assert.strictEqual(h.el('qsvcAlert'), null);

  // service_alert 推送不向最小化页写日志，但继续刷新全局告警
  h.api.service_alerts = () => Promise.resolve({ items: [item] });
  h.window.__onBackend('service_alert', {
    kind: 'qoder', stage: 'done', report: '恢复失败 SECRET-PUSH',
  });
  await flush(4);
  assert.strictEqual(h.el('qsvcAlert'), null);
  assert.strictEqual(stateOf(h, 'ANNOUNCED_ALERTS.size'), 0);

  // 恢复后立即重绘保留的告警；下一轮轮询再补播日志
  h.context.restorePage('qoder');
  const alertEl = h.el('qsvcAlert');
  assert.ok(alertEl);
  assert.strictEqual(alertEl.hidden, false);
  assert.ok(nodeText(alertEl).includes('后台签到失败 Reason-X'));
  assert.strictEqual(stateOf(h, 'ANNOUNCED_ALERTS.size'), 0);

  await h.context.loadServiceAlerts([item]);
  assert.strictEqual(stateOf(h, 'ANNOUNCED_ALERTS.size'), 1);
  assert.ok(nodeText(h.el('qoderLog')).includes('后台签到失败 Reason-X'));
  assert.ok(!nodeText(h.el('qoderLog')).includes('SECRET-PUSH'));
}

async function testPollingAndPrefetchSkipMinimizedPages() {
  const h = boot();
  const calls = { service: 0 };
  h.api.service_status = () => {
    calls.service += 1;
    return new Promise(() => {});
  };

  h.context.startWbRecheckWatch();
  assert.strictEqual(h.intervals.size, 1, '正常状态应启动补查 interval');
  h.context.minimizePage('workbuddy');
  assert.strictEqual(h.intervals.size, 0, '最小化后应停止补查 interval');

  // 最小化页不再调度轮询、不再发起刷新
  h.context.scheduleServicePoll();
  assert.strictEqual(stateOf(h, 'SVC_TIMER'), null);
  await h.context.refreshService(false);
  assert.strictEqual(calls.service, 0);

  h.context.minimizePage('qoder');
  const qoderCalls = [];
  h.api.qoder_monitor = () => {
    qoderCalls.push('monitor');
    return new Promise(() => {});
  };
  h.api.qoder_service_status = () => {
    qoderCalls.push('service');
    return new Promise(() => {});
  };
  await h.context.refreshQoder(false);
  await h.context.refreshQoderService(false);
  await h.context.ensureQoder();
  assert.deepStrictEqual(qoderCalls, []);

  // 启动预取跳过已最小化页面
  const prefetched = [];
  h.context.ensureQoder = () => prefetched.push('qoder');
  h.context.ensureTrae = () => prefetched.push('trae');
  h.context.ensureWbai = () => prefetched.push('wbai');
  h.window.requestIdleCallback = (fn) => { fn(); return 1; };
  const originalTimeout = h.context.setTimeout;
  h.context.setTimeout = (fn) => { fn(); return 999; };
  h.context.scheduleIntegrationPrefetch({
    qoder_exists: true, trae_exists: true, signin_exists: true,
  });
  h.context.setTimeout = originalTimeout;
  assert.deepStrictEqual(prefetched, ['trae', 'wbai'],
    '预取任务应跳过已最小化页面且保持顺序');
}

function testStaticAssetsForIconsAndDock() {
  const css = fs.readFileSync(CSS, 'utf8');
  const miniRule = /\.side-mini\s*\{([^}]*)\}/.exec(css);
  assert.ok(miniRule, 'CSS 应定义 .side-mini');
  assert.ok(/width:\s*12\.5px/.test(miniRule[1]), '.side-mini 宽 12.5px');
  assert.ok(/height:\s*12\.5px/.test(miniRule[1]), '.side-mini 高 12.5px');
  const miniImgRule = /\.side-mini img\s*\{([^}]*)\}/.exec(css);
  assert.ok(miniImgRule, 'CSS 应定义 .side-mini img');
  assert.ok(/width:\s*12\.5px/.test(miniImgRule[1]));
  assert.ok(/height:\s*12\.5px/.test(miniImgRule[1]));
  const dockWrapRule = /\.side-dock-wrap\s*\{([^}]*)\}/.exec(css);
  assert.ok(dockWrapRule, 'CSS 应定义 .side-dock-wrap');
  assert.ok(/margin-top:\s*auto/.test(dockWrapRule[1]),
    '.side-dock-wrap 应贴靠侧边栏底部');
  assert.ok(/position:\s*relative/.test(dockWrapRule[1]));
  const dockRule = /\.side-dock\s*\{([^}]*)\}/.exec(css);
  assert.ok(dockRule, 'CSS 应定义 .side-dock');
  assert.ok(/\.side-dock:empty\s*\{\s*display:\s*none/.test(css));
  // 底部最小化图标的恢复确认气泡
  const restoreTipRule = /\.side-restore-tip\s*\{([^}]*)\}/.exec(css);
  assert.ok(restoreTipRule, 'CSS 应定义 .side-restore-tip');
  assert.ok(/position:\s*absolute/.test(restoreTipRule[1]));
  assert.ok(/bottom:\s*calc\(100% \+ 8px\)/.test(restoreTipRule[1]),
    '恢复气泡应浮在底部图标上方');
  assert.ok(/display:\s*flex/.test(restoreTipRule[1]));
  assert.ok(/\.side-restore-tip\[hidden\]\s*\{\s*display:\s*none/.test(css));
  assert.ok(/\.side-restore-title\s*\{/.test(css));
  assert.ok(/\.side-restore-yes\s*\{/.test(css));
  assert.ok(/\.side-tab\[hidden\]\s*\{\s*display:\s*none/.test(css));
  const badgeIconRule = /\.side-badge img\s*\{([^}]*)\}/.exec(css);
  assert.ok(badgeIconRule, '侧边栏徽章应支持图标');
  assert.ok(/width:\s*28px/.test(badgeIconRule[1]));
  assert.ok(/height:\s*28px/.test(badgeIconRule[1]));

  // 右键二次确认条：覆盖卡片、横向一行排列、默认隐藏
  const itemRule = /\.side-item\s*\{([^}]*)\}/.exec(css);
  assert.ok(itemRule, 'CSS 应定义 .side-item');
  assert.ok(/position:\s*relative/.test(itemRule[1]));
  assert.ok(/\.side-item\[hidden\]\s*\{\s*display:\s*none/.test(css));
  assert.ok(/\.side-item\.confirming\s+\.side-tab\s*\{\s*visibility:\s*hidden/.test(css));
  const confirmRule = /\.side-confirm\s*\{([^}]*)\}/.exec(css);
  assert.ok(confirmRule, 'CSS 应定义 .side-confirm');
  assert.ok(/position:\s*absolute/.test(confirmRule[1]));
  assert.ok(/display:\s*flex/.test(confirmRule[1]));
  assert.ok(!/flex-direction:\s*column/.test(confirmRule[1]),
    '确认条应默认从左到右一行排列');
  assert.ok(/white-space:\s*nowrap/.test(confirmRule[1]));
  assert.ok(/\.side-confirm\[hidden\]\s*\{\s*display:\s*none/.test(css));
  assert.ok(/\.side-confirm-title\s*\{/.test(css));
  assert.ok(/\.side-confirm-btn\s*\{/.test(css));
  assert.ok(/\.side-confirm-yes\s*\{/.test(css));

  const html = fs.readFileSync(INDEX, 'utf8');
  assert.strictEqual((html.match(/右键最小化到侧边栏底部/g) || []).length, 6,
    '六个导航项都应提示右键最小化');
  assert.strictEqual((html.match(/class="side-item"/g) || []).length, 6,
    '六个导航卡片都应有外层容器');
  assert.strictEqual((html.match(/class="side-confirm"/g) || []).length, 6,
    '六个导航卡片都应有独立二次确认条');
  assert.strictEqual((html.match(/>是否最小化？</g) || []).length, 6);
  assert.strictEqual((html.match(/side-confirm-yes" type="button">确认</g) || []).length, 6);
  assert.strictEqual((html.match(/side-confirm-no" type="button">取消</g) || []).length, 6);
  // 每个确认条里标题、确认、取消按从左到右 DOM 顺序排列且默认 hidden
  const panels = html.match(/<div class="side-confirm"[\s\S]*?<\/div>/g) || [];
  assert.strictEqual(panels.length, 6, '应能解析出六个确认条');
  panels.forEach((panel) => {
    assert.ok(/\bhidden>/.test(panel), '确认条默认应隐藏');
    const titlePos = panel.indexOf('是否最小化？');
    const yesPos = panel.indexOf('>确认<');
    const noPos = panel.indexOf('>取消<');
    assert.ok(titlePos >= 0 && yesPos > titlePos && noPos > yesPos,
      '确认条内应为 标题 → 确认 → 取消 从左到右排列');
  });
  assert.ok(html.includes('id="sideDock"'));
  assert.ok(html.indexOf('side-legend') < 0, '导航下方状态标注示例应已清理');
  const asideStart = html.indexOf('<aside');
  const asideEnd = html.indexOf('</aside>');
  const dockPos = html.indexOf('id="sideDock"');
  assert.ok(dockPos > asideStart && dockPos < asideEnd,
    '底部图标容器应在侧边栏 aside 内');
  assert.strictEqual((html.match(/id="sideRestoreTip"/g) || []).length, 1);
  assert.strictEqual((html.match(/>是否恢复模块？</g) || []).length, 1);
  const tipPos = html.indexOf('id="sideRestoreTip"');
  assert.ok(tipPos > asideStart && tipPos < dockPos,
    '恢复确认气泡应位于侧边栏底部图标上方');
  const restorePanel = (/<div class="side-restore-tip"[\s\S]*?<\/div>/.exec(html) || [''])[0];
  assert.ok(/\bhidden>/.test(restorePanel), '恢复气泡默认应隐藏');
  const rTitle = restorePanel.indexOf('是否恢复模块？');
  const rYes = restorePanel.indexOf('>确认<');
  const rNo = restorePanel.indexOf('>取消<');
  assert.ok(rTitle >= 0 && rYes > rTitle && rNo > rYes,
    '恢复气泡内应为 标题 → 确认 → 取消');
  PAGES.forEach((page) => {
    assert.ok(html.includes('id="page-' + page + '"'));
    assert.ok(html.includes('data-page="' + page + '"'));
  });
}

function bootstrapInfo() {
  return {
    python: '3.13', executable: 'python', platform: 'win32',
    dark: false, accent: [0, 120, 212],
    signin: 'signin.py', signin_exists: false, signin_searched: [],
    qoder: 'qoder_signin.py', qoder_exists: false, qoder_searched: [],
    trae: 'trae_signin.py', trae_exists: false, trae_searched: [],
    minimax: 'minimax_signin.py', minimax_exists: false, minimax_searched: [],
    doubao: 'doubao_signin.py', doubao_exists: false, doubao_searched: [],
    desktop: {}, desktop_icons: {}, cached: {}, actions: [], alerts: [],
  };
}

function testMinimizePersistsAcrossRestart() {
  const h1 = boot();
  confirmMinimize(h1, 'trae');
  confirmMinimize(h1, 'qoder');
  assert.strictEqual(h1.storage.wbMinPages, JSON.stringify(['qoder', 'trae']),
    '最小化后应按导航顺序写入 localStorage');
  assert.deepStrictEqual(h1.minis().map((m) => m.dataset.page), ['qoder', 'trae']);

  const h2 = boot({ storage: h1.storage });
  assert.strictEqual(stateOf(h2, 'MIN_PAGES.qoder'), true);
  assert.strictEqual(stateOf(h2, 'MIN_PAGES.trae'), true);
  assert.deepStrictEqual(h2.minis().map((m) => m.dataset.page), ['qoder', 'trae']);
  ['qoder', 'trae'].forEach((page) => {
    assert.strictEqual(h2.tab(page).hidden, true);
    assert.strictEqual(h2.main(page).hidden, true);
    assert.strictEqual(h2.main(page).innerHTML, '');
  });
  assert.strictEqual(h2.tab('workbuddy').hidden, false);
  assert.ok(h2.main('workbuddy').innerHTML.includes('btnStatusRefresh'));

  // 重启后从底部图标恢复：页面骨架重建，持久化列表同步更新
  const qoderMini = h2.minis().find((m) => m.dataset.page === 'qoder');
  click(h2, qoderMini);
  assert.strictEqual(h2.restoreTip.tip.hidden, false);
  click(h2, h2.restoreTip.yes);
  assert.strictEqual(h2.tab('qoder').hidden, false);
  assert.strictEqual(h2.main('qoder').hidden, false);
  assert.ok(h2.main('qoder').innerHTML.includes('btnQoderRefresh'));
  assert.strictEqual(h2.storage.wbMinPages, JSON.stringify(['trae']));

  const traeMini = h2.minis().find((m) => m.dataset.page === 'trae');
  click(h2, traeMini);
  click(h2, h2.restoreTip.yes);
  assert.strictEqual(Object.prototype.hasOwnProperty.call(h2.storage, 'wbMinPages'), false,
    '全部恢复后应删除 localStorage 键');
  assert.strictEqual(h2.minis().length, 0);
}

async function testSavedMinimizedPageRoutesOnBoot() {
  const h = boot({ storage: {
    wbMinPages: JSON.stringify(['workbuddy']),
    wbPage: 'workbuddy',
  }});
  assert.strictEqual(stateOf(h, 'MIN_PAGES.workbuddy'), true);
  assert.strictEqual(h.tab('workbuddy').hidden, true);
  assert.strictEqual(h.main('workbuddy').innerHTML, '');
  h.api.bootstrap = () => Promise.resolve(bootstrapInfo());
  await h.context.boot(h.api);
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy-ai');
  assert.strictEqual(h.tab('workbuddy').hidden, true);
  assert.strictEqual(h.tab('workbuddy-ai').hidden, false);
  assert.strictEqual(h.tab('workbuddy-ai').classList.contains('active'), true);
  assert.strictEqual(h.main('workbuddy').hidden, true);
  assert.strictEqual(h.main('workbuddy').innerHTML, '');
  assert.strictEqual(h.main('workbuddy-ai').hidden, false);
  assert.strictEqual(h.storage.wbPage, 'workbuddy-ai');
  assert.strictEqual(h.storage.wbMinPages, JSON.stringify(['workbuddy']));

  // 保存的页面未最小化时应直接恢复该页
  const h2 = boot({ storage: {
    wbMinPages: JSON.stringify(['qoder']),
    wbPage: 'doubao',
  }});
  h2.api.bootstrap = () => Promise.resolve(bootstrapInfo());
  await h2.context.boot(h2.api);
  assert.strictEqual(stateOf(h2, 'CURRENT_PAGE'), 'doubao');
  assert.strictEqual(h2.tab('doubao').classList.contains('active'), true);
  assert.strictEqual(h2.main('doubao').hidden, false);
  assert.strictEqual(h2.tab('qoder').hidden, true);
  assert.strictEqual(h2.main('qoder').innerHTML, '');
}

async function testAllMinimizedPersistsAcrossRestart() {
  const h1 = boot();
  PAGES.forEach((page) => h1.context.minimizePage(page));
  assert.strictEqual(stateOf(h1, 'CURRENT_PAGE'), '');
  assert.strictEqual(h1.storage.wbMinPages, JSON.stringify(PAGES));

  const h2 = boot({ storage: { wbMinPages: h1.storage.wbMinPages } });
  assert.deepStrictEqual(h2.minis().map((m) => m.dataset.page), PAGES);
  PAGES.forEach((page) => {
    assert.strictEqual(stateOf(h2, '!!MIN_PAGES[' + JSON.stringify(page) + ']'), true);
    assert.strictEqual(h2.tab(page).hidden, true);
    assert.strictEqual(h2.main(page).hidden, true);
    assert.strictEqual(h2.main(page).innerHTML, '');
  });
  h2.api.bootstrap = () => Promise.resolve(bootstrapInfo());
  await h2.context.boot(h2.api);
  assert.strictEqual(stateOf(h2, 'CURRENT_PAGE'), '');
  assert.strictEqual(Object.prototype.hasOwnProperty.call(h2.storage, 'wbPage'), false,
    '全部最小化启动时不应把工作台页写回 wbPage');
  PAGES.forEach((page) => {
    assert.strictEqual(h2.main(page).hidden, true);
  });

  const mini = h2.minis().find((m) => m.dataset.page === 'trae');
  click(h2, mini);
  click(h2, h2.restoreTip.yes);
  assert.strictEqual(stateOf(h2, 'CURRENT_PAGE'), 'trae');
  assert.strictEqual(h2.storage.wbPage, 'trae');
  assert.strictEqual(h2.tab('trae').hidden, false);
  assert.ok(h2.main('trae').innerHTML.includes('btnTraeRefresh'));
  assert.strictEqual(h2.storage.wbMinPages,
    JSON.stringify(PAGES.filter((p) => p !== 'trae')));
}

function testCorruptMinimizedStorageIgnored() {
  const cases = [
    ['{bad', []],
    ['{"qoder":true}', []],
    ['null', []],
    ['[3, "bogus", null, {}, ["qoder"], "trae", "qoder"]', ['qoder', 'trae']],
  ];
  cases.forEach(([raw, expected]) => {
    const h = boot({ storage: { wbMinPages: raw } });
    assert.deepStrictEqual(h.minis().map((m) => m.dataset.page), expected, raw);
    PAGES.forEach((page) => {
      const minimized = expected.indexOf(page) >= 0;
      assert.strictEqual(h.tab(page).hidden, minimized, page + ' @ ' + raw);
      assert.strictEqual(
        stateOf(h, '!!MIN_PAGES[' + JSON.stringify(page) + ']'), minimized);
    });
    if (!expected.length) {
      confirmMinimize(h, 'doubao');
      assert.strictEqual(h.storage.wbMinPages, JSON.stringify(['doubao']));
    }
  });

  const empty = boot({ storage: { wbMinPages: JSON.stringify(['qoder']) } });
  click(empty, empty.minis()[0]);
  click(empty, empty.restoreTip.yes);
  assert.strictEqual(Object.prototype.hasOwnProperty.call(empty.storage, 'wbMinPages'), false);
}

async function testBootAppliesDesktopIcons() {
  const h = boot();
  const icons = {
    workbuddy: 'data:image/png;base64,V0I=',
    'workbuddy-ai': null,
    qoder: 'data:image/png;base64,UQ==',
    trae: null,
  };
  const info = {
    python: '3.13', executable: 'python', platform: 'win32',
    dark: false, accent: [0, 120, 212],
    signin: 'signin.py', signin_exists: true, signin_searched: [],
    qoder: 'qoder_signin.py', qoder_exists: true, qoder_searched: [],
    trae: 'trae_signin.py', trae_exists: true, trae_searched: [],
    desktop: {
      workbuddy: { installed: true, running: false, path: 'x', source: '目录' },
      'workbuddy-ai': { installed: true, running: false, path: 'y', source: '目录' },
      qoder: { installed: true, running: false, path: 'z', source: '目录' },
      trae: { installed: true, running: false, path: 'w', source: '目录' },
    },
    desktop_icons: icons,
    cached: {}, actions: [], alerts: [],
  };
  h.api.bootstrap = () => Promise.resolve(info);
  await h.context.boot(h.api);

  assert.ok(stateOf(h, 'BOOT_INFO'));
  assert.strictEqual(stateOf(h, 'BOOT_INFO').desktop_icons.qoder, icons.qoder);
  assert.strictEqual(h.tab('workbuddy').children[0].children[0].src, icons.workbuddy);
  assert.strictEqual(h.tab('qoder').children[0].children[0].src, icons.qoder);
  assert.strictEqual(h.tab('workbuddy-ai').children[0].textContent, 'AI');
  assert.strictEqual(h.tab('trae').children[0].textContent, 'T');
  assert.strictEqual(stateOf(h, 'CURRENT_PAGE'), 'workbuddy');
  assert.strictEqual(stateOf(h, 'LAZY_SECTIONS.length'), 3);
  assert.ok(h.intervals.size >= 1, 'boot 后应启动补查与告警轮询');
}

async function main() {
  const tests = [
    ['启动 bootstrap 下发图标并初始化页面', testBootAppliesDesktopIcons],
    ['平台图标注入与字母降级', testIconInjectionAndFallback],
    ['右键二次确认后最小化清理页面并按序停靠', testRightClickMinimizeConfirmAndDockOrder],
    ['最小化确认取消、Esc、外部点击与切页', testMinimizeConfirmCancelEscapeAndSwitch],
    ['最小化入口恢复确认气泡交互', testRestoreConfirmBubbleInteractions],
    ['最小化当前页切换与 WorkBuddy 恢复', testMinimizeCurrentSwitchesAndWorkbuddyRestores],
    ['Qoder 清理、在途回调丢弃与恢复重绑定', testQoderCleanupRestoreAndStaleCallbacks],
    ['全部最小化与 setPage 路由', testAllMinimizedAndSetPageRouting],
    ['最小化页忽略后台事件与日志', testMinimizedPagesIgnoreBackgroundEvents],
    ['计划任务告警保留并在恢复后重绘', testTaskAlertsRetainedAndPaintedOnRestore],
    ['轮询停止与预取跳过最小化页', testPollingAndPrefetchSkipMinimizedPages],
    ['最小化状态跨重启持久化与恢复', testMinimizePersistsAcrossRestart],
    ['启动时恢复最小化页面并路由当前页', testSavedMinimizedPageRoutesOnBoot],
    ['全部最小化跨重启持久化与启动不写 wbPage', testAllMinimizedPersistsAcrossRestart],
    ['损坏的最小化存储数据被忽略', testCorruptMinimizedStorageIgnored],
    ['图标/底部 dock 静态样式与骨架', testStaticAssetsForIconsAndDock],
  ];
  for (const [name, fn] of tests) {
    await fn();
    console.log('  ✓ ' + name);
  }
  console.log('\n[OK] 侧边栏图标与页面最小化回归通过');
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
