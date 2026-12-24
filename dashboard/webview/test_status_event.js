/* 前端事件回归测试：命令完成后不能把无关区域的已有数据清空。
 *
 * 重点场景：仅执行「成长中心 growth」时，后端 payload 是成长中心汇报
 * （report / energy / streak_days…），不是签到状态。旧逻辑把它交给
 * renderFromStatus，导致顶部积分卡和签到详情全部变成「—」。
 *
 * 用 Node 自带的 vm 加载 app.js，并用最小 DOM 桩驱动 __onBackend。
 * 不引入 jsdom，也不启动 WebView2。
 */

'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const APP = path.join(__dirname, 'assets', 'app.js');
const INDEX = path.join(__dirname, 'assets', 'index.html');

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
  el.querySelectorAll = (selector) => {
    if (selector === 'dd' && el.dds) return el.dds.slice();
    return queryAll(el, selector);
  };
  el.querySelector = (selector) => {
    const all = el.querySelectorAll(selector);
    return all[0] || null;
  };
  el.focus = () => { el._focused = true; };
  el.showModal = () => { el.open = true; };
  el.close = () => { el.open = false; };
  el.getBoundingClientRect = () => ({
    width: 0, height: 0, top: 0, bottom: 0, left: 0, right: 0,
  });
  return el;
}

function boot(savedTheme, options) {
  options = options || {};
  const elements = {};
  const el = (id) => {
    if (!elements[id]) elements[id] = makeElement('div', id);
    return elements[id];
  };
  const dds = Array.from({ length: 6 }, (_, i) => makeElement('td', 'dd' + i));
  el('kv').dds = dds;
  const wbaiDds = Array.from({ length: 6 }, (_, i) => makeElement('em', 'wbaiDd' + i));
  el('wbaiKv').dds = wbaiDds;

  const tabs = ['workbuddy', 'workbuddy-ai', 'qoder', 'trae'].map((page, i) => {
    const ids = ['sideWorkbuddy', 'sideWorkbuddyAi', 'sideQoder', 'sideTrae'];
    const tab = makeElement('button', ids[i]);
    tab.className = 'side-tab' + (page === 'workbuddy' ? ' active' : '');
    tab.dataset.page = page;
    tab['data-page'] = page;
    elements[tab.id] = tab;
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
  const paneStubs = {
    '.pane-tasks': makeElement('section'),
    '.pane-service': makeElement('section'),
  };

  const storage = Object.assign({}, options.storage || {});
  if (savedTheme) storage.wbTheme = savedTheme;
  const localStorage = {
    getItem(key) {
      return Object.prototype.hasOwnProperty.call(storage, key)
        ? storage[key] : null;
    },
    setItem(key, value) { storage[key] = String(value); },
    removeItem(key) { delete storage[key]; },
  };
  const timers = new Map();
  const intervals = new Map();
  let timerSeq = 1;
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
    getElementById: el,
    createElement(tag) { return makeElement(tag); },
    addEventListener(name, fn) {
      (document._handlers[name] = document._handlers[name] || []).push(fn);
    },
    querySelector(selector) {
      if (paneStubs[selector]) return paneStubs[selector];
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
    workbuddy_ai_monitor: never,
    workbuddy_ai_run: never,
    workbuddy_ai_account_action: never,
    workbuddy_ai_import: never,
    workbuddy_ai_service_status: never,
    workbuddy_ai_service_action: never,
    service_alerts: () => Promise.resolve({ items: [] }),
    growth: never,
    workbuddy: never,
    qoder: never,
    trae: never,
    system_theme: () => Promise.resolve({ dark: false }),
    native_title: () => Promise.resolve(''),
    heartbeat: never,
    log_error: () => Promise.resolve(),
  }, options.api || {});

  const window = {
    __errs: [],
    _handlers: {},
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

  // 触发 DOMContentLoaded 绑定真实事件处理器；此时先隐藏 pywebview，
  // 避免 ready() 立刻启动真实 boot 和心跳。
  const ready = { type: 'DOMContentLoaded', target: document, preventDefault() {} };
  (document._handlers.DOMContentLoaded || []).slice().forEach((fn) => fn(ready));
  window.pywebview = { api };

  return {
    el, dds, wbaiDds, tabs, legendDots, document, window, context,
    api, storage, timers, intervals, documentElement: document.documentElement,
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

async function flush(times) {
  const rounds = times || 8;
  for (let i = 0; i < rounds; i++) {
    await new Promise((resolve) => setImmediate(resolve));
  }
}

function runTimer(h, predicate) {
  for (const [id, entry] of Array.from(h.timers.entries())) {
    if (!predicate || predicate(entry)) {
      h.timers.delete(id);
      entry.fn.apply(null, entry.args || []);
      return entry;
    }
  }
  return null;
}

function nodeText(node) {
  if (node == null) return '';
  if (typeof node !== 'object') return String(node);
  let text = node._text || '';
  (node.children || []).forEach((child) => { text += nodeText(child); });
  return text;
}

function findAll(root, predicate) {
  return descendants(root).filter(predicate);
}

function seedStatus(h) {
  h.el('vCredit').textContent = '100';
  h.el('hCredit').textContent = '今日已签到';
  h.el('vTotal').textContent = '1234';
  h.dds[0].textContent = '是';
  h.dds[1].textContent = '9';
  h.dds[2].textContent = '1234';
}

function assertStatusKept(h) {
  assert.strictEqual(h.el('vCredit').textContent, '100');
  assert.strictEqual(h.el('hCredit').textContent, '今日已签到');
  assert.strictEqual(h.el('vTotal').textContent, '1234');
  assert.strictEqual(h.dds[0].textContent, '是');
  assert.strictEqual(h.dds[1].textContent, '9');
  assert.strictEqual(h.dds[2].textContent, '1234');
}

function testGrowthDoneKeepsCheckinData() {
  const h = boot();
  seedStatus(h);

  h.window.__onBackend('done', {
    action: 'growth',
    exit: 0,
    payload: {
      result: 'GROWTH',
      report: '成长中心无可领取项（能量 10，连签 9 天）',
      energy: 10,
      streak_days: 9,
    },
  });

  assertStatusKept(h);
}

function testFailedCommandKeepsCheckinData() {
  const h = boot();
  seedStatus(h);

  h.window.__onBackend('done', {
    action: 'auto',
    exit: 1,
    payload: { result: 'NETWORK', report: '网络不可达，签到跳过' },
  });

  assertStatusKept(h);
}

function testStatusDoneStillUpdates() {
  const h = boot();
  seedStatus(h);

  h.window.__onBackend('done', {
    action: 'status',
    exit: 0,
    payload: {
      step: 'status',
      http: 200,
      body: {
        code: 0,
        data: {
          today_checked_in: true,
          today_credit: 120,
          streak_days: 10,
          total_credits: 2000,
          is_streak_day: false,
          week_checkin_days: 3,
          activity_name: '每日签到',
        },
      },
    },
  });

  assert.strictEqual(h.el('vCredit').textContent, '120');
  assert.strictEqual(h.el('vTotal').textContent, '2000');
  assert.strictEqual(h.dds[0].textContent, '是');
  assert.strictEqual(h.dds[1].textContent, '10');
  assert.strictEqual(h.dds[2].textContent, '2000');
  assert.strictEqual(h.dds[4].textContent, '3 / 7 天');
  assert.strictEqual(h.dds[5].textContent, '每日签到');
  assert.strictEqual(h.el('wbAccounts').childElementCount, 1);
  assert.ok(h.el('wbAccountAt').textContent.startsWith('最近读取'));
}

function testThemeFollowsSystemWhenNotOverridden() {
  const h = boot();
  h.window.__onBackend('theme', { dark: true });
  assert.strictEqual(h.documentElement.dataset.theme, 'dark');
  h.window.__onBackend('theme', { dark: false });
  assert.strictEqual(h.documentElement.dataset.theme, 'light');
}

function testThemeFollowsSystemInExplicitSystemMode() {
  const h = boot('system');
  h.documentElement.dataset.theme = 'light';      // 模拟首屏内联脚本的结果
  h.window.__onBackend('theme', { dark: true });
  assert.strictEqual(h.documentElement.dataset.theme, 'dark');
}

function testThemeKeepsManualChoice() {
  const h = boot('light');
  h.documentElement.dataset.theme = 'light';      // 模拟首屏内联脚本的结果
  h.window.__onBackend('theme', { dark: true });
  assert.strictEqual(h.documentElement.dataset.theme, 'light');
}

function testAccountRegionDefaults() {
  const h = boot();
  const missing = vm.runInContext('accountRegionInfo({})', h.context);
  assert.strictEqual(missing.kind, 'cn');
  assert.strictEqual(missing.label, '国内');

  const intl = vm.runInContext("accountRegionInfo({ region: 'SG' })", h.context);
  assert.strictEqual(intl.kind, 'intl');
  assert.strictEqual(intl.label, '国际');
}

function testSideStatusUsesLatestEventWording() {
  const h = boot();
  const event = (kind) => h.el(kind + 'SideHint').textContent;

  vm.runInContext("qoderSideState({ result: 'OK', campaigns: "
    + "[{ campaign: 'daily', active: true, action: 'CLAIM_BENEFIT', status: 'CLAIMABLE', credits: 100 }] }, "
    + "{ result: 'OK' }, true)", h.context);
  assert.strictEqual(event('qoder'), '今日尚未领取，点击签到领取 Credits。');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot warn');
  assert.strictEqual(h.el('qoderSideHint').className, 'side-event-text warn');

  vm.runInContext("qoderSideState({ result: 'OK', campaigns: "
    + "[{ campaign: 'daily', active: true, action: 'CLAIM_BENEFIT', status: 'CLAIMED', credits: 100 }] }, "
    + "{ result: 'OK' }, true)", h.context);
  assert.strictEqual(event('qoder'), '今天已签到，成功领取100积分！');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot ok');
  assert.strictEqual(h.el('qoderSideHint').className, 'side-event-text ok');

  vm.runInContext("renderFromStatus({ result: 'OK', today_checked_in: false, "
    + "today_credit: 0, streak_days: 2, total_credits: 10, "
    + "checkin_dates: ['2026-10-22'] })", h.context);
  assert.strictEqual(event('wb'), '尚未签到，点击签到领取积分。');
  assert.strictEqual(h.el('wbDot').className, 'side-dot warn');

  vm.runInContext("renderFromStatus({ result: 'ALREADY', today_checked_in: true, "
    + "today_credit: 100, streak_days: 3, total_credits: 110, "
    + "checkin_dates: ['2026-10-22'] })", h.context);
  assert.strictEqual(event('wb'), '今天已签到，成功领取100积分！');
  assert.strictEqual(h.el('wbDot').className, 'side-dot ok');

  vm.runInContext("TRAE_DATA = { ok: true, active_id: 'a', "
    + "history: { today: '2026-10-22', today_credits: 100 }, accounts: "
    + "[{ id: 'a', enabled: true, last_checkin: '2026-10-22' }] }; "
    + "TRAE_BUSY = false;", h.context);
  vm.runInContext('traeSideState()', h.context);
  assert.strictEqual(event('trae'), '今天已签到，成功领取100积分！');
  assert.strictEqual(h.el('traeDot').className, 'side-dot ok');

  vm.runInContext("TRAE_DATA = { ok: true, active_id: 'a', "
    + "history: { today: '2026-10-22' }, accounts: "
    + "[{ id: 'a', enabled: true, last_checkin: '' }] };", h.context);
  vm.runInContext('traeSideState()', h.context);
  assert.strictEqual(event('trae'), '今日尚未签到，点击一键签到。');
  assert.strictEqual(h.el('traeDot').className, 'side-dot warn');
}

function testFailuresAndFallbacksUseBlueException() {
  const h = boot();
  vm.runInContext("qoderSideState({ result: 'ERROR', report: '网络失败' }, "
    + "{ result: 'OK' }, false)", h.context);
  assert.strictEqual(h.el('qoderSideHint').textContent,
    '签到失败，查看日志原因。');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot err');

  vm.runInContext("qoderSideState({ result: 'SOMETHING_NEW' }, "
    + "{ result: 'OK' }, false)", h.context);
  assert.strictEqual(h.el('qoderSideHint').textContent,
    '异常！请查看日志！');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot exception');
  assert.strictEqual(h.el('qoderDot')['data-state'], 'exception');
}

function testClaimButtonBecomesChecked() {
  const h = boot();
  vm.runInContext("renderFromStatus({ result: 'ALREADY', today_checked_in: true, "
    + "today_credit: 100, streak_days: 3, total_credits: 110, "
    + "checkin_dates: ['2026-10-22'] })", h.context);
  const wbButtons = [];
  collectButtons(h.el('wbAccounts'), wbButtons);
  assert.ok(wbButtons.some((b) => b.textContent === '已签到' && b.disabled),
    'WorkBuddy 账号卡片签到成功后按钮应为「已签到」');

  vm.runInContext("QODER_DATA = { status: { result: 'OK', campaigns: "
    + "[{ active: true, action: 'CLAIM_BENEFIT', status: 'CLAIMED', credits: 100 }] }, at: '' };"
    + "renderQoderAccount(QODER_DATA.status, { result: 'OK' })", h.context);
  const qButtons = [];
  collectButtons(h.el('qoderAccounts'), qButtons);
  assert.ok(qButtons.some((b) => b.textContent === '已签到' && b.disabled),
    'Qoder 账号卡片领取成功后按钮应为「已签到」');
}

function testQoderClaimStaysCheckedAfterStatusRefresh() {
  const h = boot();
  vm.runInContext("recordQoderOutcome({ result: 'CLAIMED', credits: 100 }, 0);"
    + "QODER_DATA = { status: { result: 'OK', campaigns: "
    + "[{ active: true, action: 'CLAIM_BENEFIT', status: 'CLAIMABLE', credits: 100 }] }, at: '' };"
    + "renderQoderAccount(QODER_DATA.status, { result: 'OK' })", h.context);
  const buttons = [];
  collectButtons(h.el('qoderAccounts'), buttons);
  assert.ok(buttons.some((b) => b.textContent === '已签到' && b.disabled),
    'Qoder 当天领取成功后，后续仍显示可领取的状态查询不应把按钮改回「签到」');
}

function testWorkbuddyActionBarDropsDuplicateButtons() {
  const html = fs.readFileSync(INDEX, 'utf8');
  assert.ok(html.indexOf('id="btnGrowth"') < 0,
    'WorkBuddy 操作栏不应再有「刷新成长中心」按钮');
  assert.ok(html.indexOf('id="btnClear"') < 0,
    'WorkBuddy 操作栏不应再有「清空日志」按钮');
  assert.ok(html.indexOf('id="btnGrowthRefresh"') >= 0,
    '成长中心标题栏的「刷新」按钮应保留');
}

function testWorkbuddyActionBarHasThreeOrderedButtons() {
  const h = boot();
  const actions = [
    { key: 'status', label: '刷新监控', write: false, desc: '只读查询' },
    { key: 'claim', label: '签到', write: true, desc: '领取今日签到积分' },
    { key: 'growth', label: '成长中心', write: true, desc: '仅成长中心' },
  ];
  vm.runInContext('buildActions(' + JSON.stringify(actions) + ')', h.context);

  const buttons = h.el('actGroup').children
    .filter((child) => /\bbtn\b/.test(child.className));
  assert.deepStrictEqual(buttons.map((b) => b.textContent),
    ['刷新监控', '签到', '成长中心'],
    'WorkBuddy 操作栏应只显示三个按钮，且按「刷新监控 / 签到 / 成长中心」排列');
  assert.deepStrictEqual(buttons.map((b) => b.id),
    ['act-status', 'act-claim', 'act-growth'],
    '三个按钮应分别绑定 status / claim / growth');
  buttons.forEach((b) => assert.ok(!/<code>/.test(b.innerHTML),
    '操作按钮文案不应再附带命令名'));

  const chain = vm.runInContext('Array.from(ACTION_CHAINS.claim)', h.context);
  assert.deepStrictEqual(chain, ['claim', 'status'],
    '操作栏签到应先 claim，再补一次 status 刷新卡片与日历');
}

function testCalendarUsesCurrentMonthOnly() {
  const h = boot();
  const now = new Date();
  const y = now.getFullYear();
  const m = now.getMonth() + 1;
  const pad = (n) => String(n).padStart(2, '0');
  const prev = new Date(y, now.getMonth() - 1, 1);
  const prevDates = [1, 2, 3, 4].map((d) => prev.getFullYear() + '-'
    + pad(prev.getMonth() + 1) + '-' + pad(d));
  const currentDate = y + '-' + pad(m) + '-10';
  vm.runInContext('renderCalendar(' + JSON.stringify({
    checkin_dates: prevDates.concat([currentDate]),
    week_progress: [false, false, false, false, false, false, false],
  }) + ')', h.context);

  const cal = h.el('cal');
  const grid = cal.children.find((c) => c.className === 'cal-grid');
  assert.ok(grid, '应渲染当前月日历网格');
  const cells = grid.children.filter((c) => c.className.split(/\s+/)
    .indexOf('cal-day') >= 0);
  assert.strictEqual(cells.length, new Date(y, m, 0).getDate(),
    '日历应显示当前月的全部日期');

  const on = cells.filter((c) => c.classList.contains('on'));
  assert.deepStrictEqual(on.map((c) => Number(c.textContent)), [10],
    '往月同日不应点亮本月日期，本月只应点亮实际签到的那一天');

  const foot = cal.children.find((c) => c.className === 'cal-foot');
  assert.strictEqual(foot.children[1].textContent, '本月 1 天',
    '本月签到天数应按当前月过滤');
  assert.ok(cells[now.getDate() - 1].classList.contains('today'),
    '今天应有描边高亮');
}

function testTraeRemainingSummaryShowsWholeCredits() {
  const h = boot();
  const render = (remaining) => vm.runInContext(
    'renderTraeCards(' + JSON.stringify({
      active_id: 'a1',
      accounts: [{
        id: 'a1',
        enabled: true,
        display: '手机用户4540',
        remaining,
        last_checkin: '2026-11-04',
      }],
      history: { today: '2026-11-04', today_credits: 100 },
    }) + ')', h.context);

  render(3509.6852);
  const value = h.el('tRemaining');
  assert.strictEqual(value.textContent, '3,509',
    '顶部剩余积分应显示完整整数，不能用省略号缩略');
  assert.strictEqual(value.title, '完整值 3,509.6852',
    '悬停提示应保留完整小数');
  assert.ok(value.textContent.indexOf('...') < 0, '顶部卡片不应出现省略号');

  render(12345.67);
  assert.strictEqual(value.textContent, '12,345',
    '5 位剩余积分也应完整显示');
}

function collectButtons(node, out) {
  if (!node || !node.children) return;
  node.children.forEach((child) => {
    if (child.tagName === 'BUTTON' && child.textContent) out.push(child);
    collectButtons(child, out);
  });
}

function testStartupPrefetchQueuesBothPages() {
  const h = boot();
  const calls = [];
  h.context.ensureQoder = () => calls.push('qoder');
  h.context.ensureTrae = () => calls.push('trae');
  h.window.requestIdleCallback = (fn) => fn();
  h.context.setTimeout = (fn) => fn();       // 第二个页面按错开延时入队

  vm.runInContext(
    'scheduleIntegrationPrefetch({ qoder_exists: true, trae_exists: true })',
    h.context);
  assert.deepStrictEqual(calls, ['qoder', 'trae']);
}

function testEnsureRefreshesStalePageData() {
  const h = boot();
  const calls = [];
  h.context.refreshQoder = () => { calls.push('monitor'); return Promise.resolve(); };
  h.context.refreshQoderService = () => { calls.push('service'); return Promise.resolve(); };
  h.context.scheduleQoderServicePoll = () => {};
  // QODER_* 是 let 绑定，必须通过 vm 赋值，不能挂到 sandbox 对象上
  vm.runInContext(
    'QODER_LOADED = true; QODER_LOADING = false; QODER_AT = Date.now();',
    h.context);

  vm.runInContext('ensureQoder()', h.context);
  assert.deepStrictEqual(calls, [], '新数据不应在切页时重复查询');

  vm.runInContext('QODER_AT = Date.now() - 61 * 1000;', h.context);
  vm.runInContext('ensureQoder()', h.context);
  assert.deepStrictEqual(calls, ['monitor', 'service'], '过期数据应静默补拉');
}

function testPlanTaskHeadingAndTraeOrder() {
  const html = fs.readFileSync(INDEX, 'utf8');
  const headings = Array.from(html.matchAll(/<h2>([^<]+)<\/h2>/g), (m) => m[1]);
  assert.strictEqual(headings.filter((x) => x === '计划任务').length, 4);
  assert.ok(!headings.includes('脚本服务'));
  assert.ok(!headings.includes('Qoder 计划任务'));
  assert.ok(!headings.includes('Trae 计划任务'));

  const start = html.indexOf('id="page-trae"');
  const end = html.indexOf('</main>', start);
  const page = html.slice(start, end);
  const accounts = page.indexOf('id="traeAccounts"');
  const service = page.indexOf('id="tsvcState"');
  const status = page.indexOf('id="traeKv"');
  assert.ok(accounts >= 0 && service > accounts && status > service,
    'Trae 计划任务应位于账号卡片下方、签到状态上方');
}

function testTraeAccountHeaderActions() {
  const html = fs.readFileSync(INDEX, 'utf8');
  const pageStart = html.indexOf('id="page-trae"');
  const pageEnd = html.indexOf('</main>', pageStart);
  const page = html.slice(pageStart, pageEnd);

  const paneStart = page.indexOf('pane-trae-accounts');
  const accounts = page.indexOf('id="traeAccounts"', paneStart);
  assert.ok(paneStart >= 0 && accounts > paneStart, '应能找到 Trae 账号卡片区域');
  const accountHead = page.slice(paneStart, accounts);
  assert.ok(accountHead.includes('id="btnTraeImport"'), '导入账号应位于账号卡片标题栏');
  assert.ok(accountHead.includes('id="btnTraeAdd"'), '添加账号应位于账号卡片标题栏');
  assert.ok(accountHead.includes('>导入账号</button>'), '导入按钮文案应为「导入账号」');
  assert.ok(accountHead.includes('title="重新导入账号并刷新凭据"'),
    '导入按钮悬停提示应为「重新导入账号并刷新凭据」');

  const actionsStart = page.indexOf('<section class="actions">');
  const actionsEnd = page.indexOf('</section>', actionsStart);
  const actions = page.slice(actionsStart, actionsEnd);
  assert.ok(!actions.includes('id="btnTraeImport"'), '导入账号不应留在操作栏');
  assert.ok(!actions.includes('id="btnTraeAdd"'), '添加账号不应留在操作栏');
}

function testWbAndQoderAccountHeaderImports() {
  const html = fs.readFileSync(INDEX, 'utf8');

  const wbStart = html.indexOf('id="page-workbuddy"');
  const wbEnd = html.indexOf('id="wbAccounts"', wbStart);
  assert.ok(wbStart >= 0 && wbEnd > wbStart, '应能找到 WorkBuddy 账号卡片区域');
  const wbHead = html.slice(wbStart, wbEnd);
  assert.ok(wbHead.includes('id="btnWbImport"'),
    'WorkBuddy 导入账号应位于账号卡片标题栏');
  assert.ok(wbHead.includes('>导入账号</button>'),
    'WorkBuddy 按钮文案应为「导入账号」');
  assert.ok(wbHead.includes('title="重新导入账号并刷新凭据"'),
    'WorkBuddy 悬停提示应为「重新导入账号并刷新凭据」');

  const qStart = html.indexOf('id="page-qoder"');
  const qEnd = html.indexOf('id="qoderAccounts"', qStart);
  assert.ok(qStart >= 0 && qEnd > qStart, '应能找到 Qoder 账号卡片区域');
  const qHead = html.slice(qStart, qEnd);
  assert.ok(qHead.includes('id="btnQoderImport"'),
    'Qoder 导入账号应位于账号卡片标题栏');
  assert.ok(qHead.includes('>导入账号</button>'),
    'Qoder 按钮文案应为「导入账号」');
  assert.ok(qHead.includes('title="重新导入账号并刷新凭据"'),
    'Qoder 悬停提示应为「重新导入账号并刷新凭据」');
}

function localDateParts() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  const month = now.getFullYear() + '-' + pad(now.getMonth() + 1);
  const today = month + '-' + pad(now.getDate());
  return { today, month };
}

function sampleWbaiData() {
  const { today, month } = localDateParts();
  return {
    ok: true,
    today,
    active: 'main',
    accounts: [
      { name: 'main', active: true, days: [], credential_exists: true },
      { name: 'alt', active: false, days: [], credential_exists: true },
    ],
    history: { month, accounts: [], events: [] },
    local: { found: false },
    log: { lines: [], at: '' },
    desktop: { installed: true, running: false },
  };
}

function testWbaiStaticMarkup() {
  const html = fs.readFileSync(INDEX, 'utf8');
  assert.ok(html.includes('id="sideWorkbuddyAi"'));
  assert.ok(html.includes('data-page="workbuddy-ai"'));
  assert.ok(html.includes('id="wbaiDot"'));
  assert.ok(html.includes('id="wbaiSideHint"'));
  assert.ok(html.includes('<main class="page" id="page-workbuddy-ai" hidden>'));
  assert.ok(html.includes('WorkBuddy AI 版'));

  ['wbaToday', 'wbaMonth', 'wbaAccounts', 'wbaTask',
    'btnWbaiRefresh', 'btnWbaiClaim', 'btnWbaiGrowth', 'btnWbaiImport',
    'btnWbaiAccountsRefresh', 'wbaiAccounts',
    'wbaiSvcState', 'wbaiSvcSummary', 'wbaiSvcAlert', 'wbaiSvcTasks',
    'btnWbaiSvcInstall', 'btnWbaiSvcEnable', 'btnWbaiSvcDisable',
    'btnWbaiSvcRun', 'btnWbaiSvcStop', 'btnWbaiSvcUninstall',
    'btnWbaiSvcRefresh', 'wbaiSvcLog', 'wbaiKv', 'wbaiCalAccount',
    'wbaiCal', 'wbaiHistory', 'wbaiLog',
  ].forEach((id) => {
    assert.ok(html.includes('id="' + id + '"'), '缺少 AI 版界面元素 ' + id);
  });
  ['btnWbaiBind', 'wbaiBindDialog', 'wbaiBindForm', 'wbaiBindName',
    'wbaiBindError', 'btnWbaiBindSave', 'btnWbaiBindCancel',
    'btnWbaiBindClose'].forEach((id) => {
    assert.ok(!html.includes('id="' + id + '"'), 'AI 版不应再提供绑定入口 ' + id);
  });

  const aiStart = html.indexOf('id="page-workbuddy-ai"');
  const aiEnd = html.indexOf('</main>', aiStart);
  const aiPage = html.slice(aiStart, aiEnd);
  assert.ok(!aiPage.includes('绑定'), 'AI 版页面不再出现绑定操作/文案');
  assert.ok(!aiPage.includes('备注名'), 'AI 版页面不再要求或展示备注名');

  const kvStart = html.indexOf('id="wbaiKv"');
  const kvEnd = html.indexOf('</dl>', kvStart);
  const kv = html.slice(kvStart, kvEnd);
  assert.strictEqual((kv.match(/<dt>/g) || []).length, 6, 'AI 版状态详情应有 6 组 dt/dd');
  assert.strictEqual((kv.match(/<dd>/g) || []).length, 6);
  assert.ok(kv.includes('今日签到') && kv.includes('已识别账号') && kv.includes('本机登录态'));

  const js = fs.readFileSync(APP, 'utf8');
  ['btnWbaiBind', 'wbaiBindDialog', 'openWbaiBindDialog', 'submitWbaiBind']
    .forEach((name) => {
      assert.ok(!js.includes(name), 'AI 版脚本不应保留绑定逻辑 ' + name);
    });
  assert.ok(!aiPage.includes('解绑'), 'AI 版页面不应再出现解绑操作');
  assert.ok(!js.includes("wbaiAccountButton('unbind'"),
    'AI 版脚本不应再渲染解绑按钮');
  assert.ok(!js.includes('确认解绑'), 'AI 版脚本不应再保留解绑确认逻辑');
}

function testWbaiPageRouting() {
  const h = boot();
  const ensured = [];
  h.context.ensureWbai = () => { ensured.push('wbai'); };
  h.context.setPage('workbuddy-ai');
  assert.strictEqual(vm.runInContext('CURRENT_PAGE', h.context), 'workbuddy-ai');
  assert.strictEqual(h.storage.wbPage, 'workbuddy-ai');
  assert.strictEqual(h.el('page-workbuddy-ai').hidden, false);
  assert.strictEqual(h.el('page-workbuddy').hidden, true);
  assert.strictEqual(h.el('page-qoder').hidden, true);
  assert.strictEqual(h.el('page-trae').hidden, true);
  h.tabs.forEach((tab) => {
    const active = tab.dataset.page === 'workbuddy-ai';
    assert.strictEqual(tab.classList.contains('active'), active);
    assert.strictEqual(tab.getAttribute('aria-current'), active ? 'page' : 'false');
  });
  assert.deepStrictEqual(ensured, ['wbai'], '切到 AI 版页应触发 ensureWbai');

  h.context.setPage('not-a-page');
  assert.strictEqual(vm.runInContext('CURRENT_PAGE', h.context), 'workbuddy');
  assert.strictEqual(h.el('page-workbuddy').hidden, false);
  assert.strictEqual(h.el('page-workbuddy-ai').hidden, true);
  assert.strictEqual(h.storage.wbPage, 'workbuddy');

  h.storage.wbPage = 'trae';
  assert.strictEqual(h.context.savedPage(), 'trae');
  h.storage.wbPage = 'bogus';
  assert.strictEqual(h.context.savedPage(), 'workbuddy');

  // 点击侧边栏 AI 版标签也应切页
  const h2 = boot();
  h2.context.ensureWbai = () => {};
  click(h2, h2.tabs[1]);
  assert.strictEqual(vm.runInContext('CURRENT_PAGE', h2.context), 'workbuddy-ai');
  assert.strictEqual(h2.el('page-workbuddy-ai').hidden, false);
}

function testWbaiPrefetchOrderAndFallback() {
  let h = boot();
  const calls = [];
  h.context.ensureQoder = () => calls.push('qoder');
  h.context.ensureTrae = () => calls.push('trae');
  h.context.ensureWbai = () => calls.push('wbai');
  h.window.requestIdleCallback = (fn) => fn();
  h.context.setTimeout = (fn) => fn();
  vm.runInContext(
    'scheduleIntegrationPrefetch({ qoder_exists: true, trae_exists: true, signin_exists: true })',
    h.context);
  assert.deepStrictEqual(calls, ['qoder', 'trae', 'wbai'],
    '启动预取顺序应为 Qoder → Trae → WorkBuddy AI 版');

  h = boot();
  const only = [];
  h.context.ensureQoder = () => only.push('qoder');
  h.context.ensureTrae = () => only.push('trae');
  h.context.ensureWbai = () => only.push('wbai');
  h.window.requestIdleCallback = (fn) => fn();
  h.context.setTimeout = (fn) => fn();
  vm.runInContext('scheduleIntegrationPrefetch({ signin_exists: true })', h.context);
  assert.deepStrictEqual(only, ['wbai'], '只有 signin_exists 时也应预取 AI 版');

  // 没有 requestIdleCallback 时回退到 1200ms 定时器，任务间隔 1000ms
  h = boot();
  const fallback = [];
  h.context.ensureQoder = () => fallback.push('qoder');
  h.context.ensureTrae = () => fallback.push('trae');
  h.context.ensureWbai = () => fallback.push('wbai');
  vm.runInContext(
    'scheduleIntegrationPrefetch({ qoder_exists: true, trae_exists: true, signin_exists: true })',
    h.context);
  assert.deepStrictEqual(fallback, []);
  assert.ok(Array.from(h.timers.values()).some((t) => t.delay === 1200),
    '缺少 requestIdleCallback 时应登记 1200ms 回退定时器');
  assert.ok(runTimer(h, (t) => t.delay === 1200));
  assert.deepStrictEqual(fallback, ['qoder']);
  assert.ok(runTimer(h, (t) => t.delay === 1000));
  assert.deepStrictEqual(fallback, ['qoder', 'trae']);
  assert.ok(runTimer(h, (t) => t.delay === 1000));
  assert.deepStrictEqual(fallback, ['qoder', 'trae', 'wbai']);
}

function testWbaiSideEventStates() {
  const { today } = localDateParts();

  let h = boot();
  h.context.wbaiSideState();
  assert.strictEqual(h.el('wbaiSideHint').textContent, '正在检测…');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot busy');

  h.context.applyDesktopInfo({ 'workbuddy-ai': { installed: false, running: false } });
  h.context.wbaiSideState();
  assert.strictEqual(h.el('wbaiSideHint').textContent, '未安装');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot off');
  assert.strictEqual(h.el('wbaiDot')['data-state'], 'off');

  h = boot();
  h.context.applyDesktopInfo({ 'workbuddy-ai': { installed: true, running: false } });
  const probe = () => {
    h.context.wbaiSideState();
    return {
      hint: h.el('wbaiSideHint').textContent,
      cls: h.el('wbaiDot').className,
      title: h.el('wbaiDot').title,
    };
  };
  const setState = (data, opts) => {
    const o = opts || {};
    vm.runInContext(
      'WBAI_DATA = ' + JSON.stringify(data)
      + '; WBAI_BUSY = ' + (o.busy ? 'true' : 'false')
      + '; WBAI_BUSY_LABEL = ' + JSON.stringify(o.label || '')
      + '; WBAI_LAST_EVENT = ' + (o.last === undefined ? 'null' : JSON.stringify(o.last))
      + ';', h.context);
    return probe();
  };

  let got = setState({ ok: false, error: '监控脚本异常' });
  assert.strictEqual(got.hint, '异常！请查看日志！');
  assert.strictEqual(got.cls, 'side-dot exception');
  assert.strictEqual(got.title, '监控脚本异常');

  got = setState({ ok: true, accounts: [], local: { found: true }, today, history: {} },
    { busy: true, label: '正在签到' });
  assert.strictEqual(got.hint, '正在签到…');
  assert.strictEqual(got.cls, 'side-dot busy');
  assert.strictEqual(got.title, '正在签到');

  got = setState({ ok: true, accounts: [], local: { found: false }, today, history: {} });
  assert.strictEqual(got.hint, '未登录');
  assert.strictEqual(got.cls, 'side-dot warn');

  got = setState({ ok: true, accounts: [], local: { found: true }, today,
    history: { events: [] } });
  assert.strictEqual(got.hint, '今日尚未签到，点击一键签到。');
  assert.strictEqual(got.cls, 'side-dot warn');

  got = setState({ ok: true, accounts: [], local: { found: true }, today,
    history: { events: [{ date: today, credit: 50 }, { date: today, credit: 25 }] } });
  assert.strictEqual(got.hint, '今天已签到，成功领取75积分！');
  assert.strictEqual(got.cls, 'side-dot ok');
  assert.strictEqual(got.title, 'AI 版本机账号今日已签到');

  vm.runInContext("WBAI_LAST_EVENT = { kind: 'err', text: '签到失败，查看日志原因。',"
    + " title: '网络超时', at: Date.now() };", h.context);
  got = setState({ ok: true, accounts: [], local: { found: true }, today,
    history: { events: [] } }, { last: { kind: 'err', title: '网络超时', at: Date.now() } });
  assert.strictEqual(got.hint, '签到失败，查看日志原因。');
  assert.strictEqual(got.cls, 'side-dot err');
}

function testWbaiSideEventAccountStates() {
  const { today } = localDateParts();
  const h = boot();
  h.context.applyDesktopInfo({ 'workbuddy-ai': { installed: true, running: false } });
  const setState = (data) => {
    vm.runInContext('WBAI_DATA = ' + JSON.stringify(data)
      + '; WBAI_BUSY = false; WBAI_BUSY_LABEL = ""; WBAI_LAST_EVENT = null;', h.context);
    h.context.wbaiSideState();
    return {
      hint: h.el('wbaiSideHint').textContent,
      cls: h.el('wbaiDot').className,
      title: h.el('wbaiDot').title,
    };
  };

  let got = setState({
    ok: true, today, local: { found: false },
    accounts: [
      { name: 'main', days: [{ date: today }], last_result: 'OK' },
      { name: 'alt', days: [{ date: today }], last_result: 'OK' },
    ],
    history: { events: [{ date: today, credit: 100 }, { date: today, credit: 50 }] },
  });
  assert.strictEqual(got.hint, '今天已签到，成功领取150积分！');
  assert.strictEqual(got.cls, 'side-dot ok');
  assert.strictEqual(got.title, '今日已签 2/2');

  got = setState({
    ok: true, today, local: { found: false },
    accounts: [
      { name: 'main', days: [{ date: today }], last_result: 'OK' },
      { name: 'alt', days: [], last_result: 'OK' },
    ],
    history: { events: [] },
  });
  assert.strictEqual(got.hint, '部分账号尚未签到。');
  assert.strictEqual(got.cls, 'side-dot warn');
  assert.strictEqual(got.title, '今日已签 1/2');

  got = setState({
    ok: true, today, local: { found: false },
    accounts: [
      { name: 'main', days: [], last_result: 'OK' },
      { name: 'alt', days: [], last_result: 'OK' },
    ],
    history: { events: [] },
  });
  assert.strictEqual(got.hint, '今日尚未签到，点击一键签到。');
  assert.strictEqual(got.cls, 'side-dot warn');
  assert.strictEqual(got.title, '今日已签 0/2');

  got = setState({
    ok: true, today, local: { found: false },
    accounts: [
      { name: 'main', days: [], credential_exists: false, last_result: 'ERROR' },
      { name: 'alt', days: [], last_result: 'EXPIRED' },
    ],
    history: { events: [] },
  });
  assert.strictEqual(got.hint, '签到失败，查看日志原因。');
  assert.strictEqual(got.cls, 'side-dot err');
  assert.strictEqual(got.title, '全部 AI 版账号凭据不可用');

  got = setState({
    ok: true, today, local: { found: false },
    accounts: [
      { name: 'main', days: [], credential_exists: false, last_result: 'ERROR' },
      { name: 'alt', days: [], last_result: 'OK' },
    ],
    history: { events: [] },
  });
  assert.strictEqual(got.hint, '签到失败，查看日志原因。');
  assert.strictEqual(got.cls, 'side-dot err');
  assert.strictEqual(got.title, '1 个 AI 版账号凭据不可用');
}

function testWbaiOutcomeMapping() {
  const h = boot();
  const outcome = (action, payload, exit, error) => {
    h.context.recordWbaiOutcome(action, payload, exit, error);
    return vm.runInContext(
      'WBAI_LAST_EVENT == null ? null : JSON.parse(JSON.stringify(WBAI_LAST_EVENT))',
      h.context);
  };

  let got = outcome('growth', { result: 'GROWTH', report: '成长中心完成' }, 0, null);
  assert.strictEqual(got.kind, 'ok');
  assert.strictEqual(got.text, '成长中心已完成。');
  assert.strictEqual(got.title, '成长中心完成');

  got = outcome('growth', { result: 'ERROR', report: '成长接口失败' }, 1, null);
  assert.strictEqual(got.kind, 'err');
  assert.strictEqual(got.text, '成长中心失败，查看日志原因。');
  got = outcome('growth', { result: 'PARTIAL', report: '部分完成' }, 0, null);
  assert.strictEqual(got.kind, 'err');
  assert.strictEqual(got.text, '成长中心失败，查看日志原因。');
  got = outcome('growth', { result: 'WEIRD', report: '未知结果' }, 0, null);
  assert.strictEqual(got.kind, 'exception');
  assert.strictEqual(got.title, '未知结果');
  got = outcome('growth', { result: '', report: '' }, 0, null);
  assert.strictEqual(got, null);

  ['NO_ACCOUNT', 'NO_ACCOUNTS', 'NO_AUTH', 'NO_CLIENT'].forEach((result) => {
    got = outcome('auto', { result, report: '未登录原因' }, 1, null);
    assert.strictEqual(got.kind, 'warn');
    assert.strictEqual(got.text, '未登录');
  });

  got = outcome('auto', { result: 'OK', report: '签到完成', credit: 50 }, 0, null);
  assert.strictEqual(got.kind, 'ok');
  assert.strictEqual(got.text, '今天已签到，成功领取50积分！');
  assert.strictEqual(got.title, '签到完成');

  got = outcome('claim', { result: 'CLAIMED', report: '领取成功', credits_gained: 80 }, 0, null);
  assert.strictEqual(got.kind, 'ok');
  assert.strictEqual(got.text, '今天已签到，成功领取80积分！');

  got = outcome('auto', { result: 'ALL', report: '全部完成', credits_gained: 30 }, 0, null);
  assert.strictEqual(got.kind, 'ok');
  assert.strictEqual(got.text, '今天已签到，成功领取30积分！');

  ['PARTIAL', 'ERROR', 'ALL'].forEach((result, i) => {
    got = outcome('auto', { result, report: '失败原因' }, result === 'ALL' ? 1 : i, null);
    assert.strictEqual(got.kind, 'err');
    assert.strictEqual(got.text, '签到失败，查看日志原因。');
  });

  got = outcome('auto', { result: 'NEW_RESULT', report: '未知返回' }, 0, null);
  assert.strictEqual(got.kind, 'exception');
  assert.strictEqual(got.title, '未知返回');
  got = outcome('auto', { result: 'NEW_RESULT', report: '未知返回2' }, 0, null);
  got = outcome('auto', { result: '', report: '' }, 0, null);
  assert.strictEqual(got, null);
  got = outcome('auto', { result: '', report: '' }, 1, '空');
  assert.strictEqual(got.kind, 'err');
  assert.strictEqual(got.text, '签到失败，查看日志原因。');

  got = outcome('auto', { result: 'OK', report: '完成' }, 0, null);
  got = outcome('status', { result: 'ERROR', report: '不应记录' }, 1, null);
  assert.strictEqual(got.kind, 'ok', '非 claim/auto/growth 动作不应改写最近结论');
}

function testWbaiConfirmButtons() {
  let h = boot();
  const actions = [];
  h.api.workbuddy_ai_run = (action) => {
    actions.push(action);
    return new Promise(() => {});
  };
  const claim = h.el('btnWbaiClaim');
  click(h, claim);
  assert.strictEqual(actions.length, 0, '首次点击只进入确认态，不调用后端');
  assert.strictEqual(claim.textContent, '确认签到？点此执行');
  assert.ok(claim.classList.contains('confirm'));
  assert.ok(Array.from(h.timers.values()).some((t) => t.delay === 8000));
  assert.ok(nodeText(h.el('wbaiLog')).includes('待确认：再次点击会真实调用'));
  click(h, claim);
  assert.deepStrictEqual(actions, ['auto'], '签到按钮确认后应执行 auto');
  assert.strictEqual(claim.textContent, '一键签到');
  assert.ok(!claim.classList.contains('confirm'));
  assert.ok(nodeText(h.el('wbaiLog')).includes('正在签到…'));

  // 8 秒未确认自动复位
  h = boot();
  const claim2 = h.el('btnWbaiClaim');
  click(h, claim2);
  assert.ok(claim2.classList.contains('confirm'));
  assert.ok(runTimer(h, (t) => t.delay === 8000));
  assert.strictEqual(claim2.textContent, '一键签到');
  assert.ok(!claim2.classList.contains('confirm'));

  // 忙碌或监控不可用时忽略点击
  h = boot();
  vm.runInContext('WBAI_DATA = { ok: false };', h.context);
  click(h, h.el('btnWbaiClaim'));
  assert.strictEqual(h.el('btnWbaiClaim').textContent, '');
  assert.ok(!h.el('btnWbaiClaim').classList.contains('confirm'));
  h = boot();
  vm.runInContext('WBAI_DATA = { ok: true }; WBAI_BUSY = true;', h.context);
  click(h, h.el('btnWbaiGrowth'));
  assert.ok(!h.el('btnWbaiGrowth').classList.contains('confirm'));

  // 成长中心按钮确认后必须传 growth，而不是再次执行整套 auto
  h = boot();
  const growthCalls = [];
  h.api.workbuddy_ai_run = (action) => {
    growthCalls.push(action);
    return new Promise(() => {});
  };
  const growth = h.el('btnWbaiGrowth');
  click(h, growth);
  assert.strictEqual(growth.textContent, '确认领取？点此执行');
  assert.ok(growth.classList.contains('confirm'));
  assert.strictEqual(growthCalls.length, 0);
  click(h, growth);
  assert.deepStrictEqual(growthCalls, ['growth']);
  assert.strictEqual(growth.textContent, '成长中心');
  assert.ok(nodeText(h.el('wbaiLog')).includes('正在领取成长中心…'));
}

async function testWbaiAccountActions() {
  let h = boot();
  const { today } = localDateParts();
  const data = sampleWbaiData();
  data.accounts[0].days = [{ date: today, result: 'CLAIMED', credit: 30 }];
  h.context.renderWbai(data);
  const actionsOf = (name) => findAll(h.el('wbaiAccounts'), (n) =>
    n.dataset && n.dataset.wbaiAction && n.dataset.wbaiName === name);
  const mainBtns = actionsOf('main');
  assert.deepStrictEqual(mainBtns.map((b) => b.dataset.wbaiAction),
    ['claim', 'refresh', 'status'], '主号卡片操作应与国内版对齐');
  assert.deepStrictEqual(mainBtns.map((b) => b.textContent),
    ['已签到', '刷新', '查询签到']);
  assert.strictEqual(mainBtns[0].disabled, true, '已签到按钮应禁用');
  const altBtns = actionsOf('alt');
  assert.deepStrictEqual(altBtns.map((b) => b.dataset.wbaiAction),
    ['claim', 'refresh', 'status', 'use']);
  assert.strictEqual(altBtns[0].textContent, '签到');
  assert.strictEqual(altBtns[0].disabled, false);
  assert.ok(!nodeText(h.el('wbaiAccounts')).includes('解绑'));
  assert.ok(!findAll(h.el('wbaiAccounts'), (n) =>
    n.dataset && n.dataset.wbaiAction === 'unbind').length);

  // 签到沿用国内版二次确认，并指定被点击的账号
  h = boot();
  h.context.renderWbai(sampleWbaiData());
  const runCalls = [];
  const logBox = h.el('wbaiLog');
  h.api.workbuddy_ai_monitor = () => new Promise(() => {});
  h.api.workbuddy_ai_run = (...args) => {
    runCalls.push(args);
    return Promise.resolve({ ok: true });
  };
  const findAction = (name, action) => findAll(h.el('wbaiAccounts'), (n) =>
    n.dataset && n.dataset.wbaiAction === action
    && n.dataset.wbaiName === name)[0];
  let claim = findAction('alt', 'claim');
  click(h, claim);
  await flush(2);
  assert.strictEqual(runCalls.length, 0, '签到首次点击只进入确认态');
  assert.ok(Array.from(h.timers.values()).some((t) => t.delay === 8000));
  assert.ok(nodeText(logBox).includes('待确认：再次点击「确认签到」'));
  claim = findAction('alt', 'claim');
  assert.strictEqual(claim.textContent, '确认签到？');
  assert.ok(claim.classList.contains('confirm'));
  click(h, claim);
  assert.deepStrictEqual(runCalls, [['claim', 'alt']]);
  await flush();
  assert.ok(nodeText(logBox).includes('正在签到…'));

  // 卡片刷新 / 查询签到分别执行 doctor+status 与 status
  h = boot();
  h.context.renderWbai(sampleWbaiData());
  const refreshCalls = [];
  h.api.workbuddy_ai_monitor = () => new Promise(() => {});
  h.api.workbuddy_ai_run = (...args) => {
    refreshCalls.push(args);
    return new Promise(() => {});
  };
  click(h, findAction('main', 'refresh'));
  assert.deepStrictEqual(refreshCalls, [['refresh', 'main']]);

  h = boot();
  h.context.renderWbai(sampleWbaiData());
  const statusCalls = [];
  h.api.workbuddy_ai_monitor = () => new Promise(() => {});
  h.api.workbuddy_ai_run = (...args) => {
    statusCalls.push(args);
    return new Promise(() => {});
  };
  click(h, findAction('main', 'status'));
  assert.deepStrictEqual(statusCalls, [['status', 'main']]);

  // 本机兜底账号没有清单名，显式按客户端当前登录态执行
  h = boot();
  const localKey = 'uid:12***';
  h.context.renderWbai({
    ok: true, today, active: localKey,
    accounts: [{
      name: localKey, uid: '12***', active: true, local: true,
      credential_exists: true, days: [],
    }],
    history: { month: today.slice(0, 7), accounts: [], events: [] },
    local: { found: true, region_label: 'AI 版', uid_masked: '12***' },
    log: { lines: [], at: '' },
    desktop: { installed: true, running: false },
  });
  const localCalls = [];
  h.api.workbuddy_ai_monitor = () => new Promise(() => {});
  h.api.workbuddy_ai_run = (...args) => {
    localCalls.push(args);
    return new Promise(() => {});
  };
  click(h, findAction(localKey, 'status'));
  assert.deepStrictEqual(localCalls, [['status']],
    '本机卡片不应把内部兜底名传给后台');

  h = boot();
  h.context.renderWbai(sampleWbaiData());
  const useCalls = [];
  h.api.workbuddy_ai_monitor = () => new Promise(() => {});
  h.api.workbuddy_ai_account_action = (action, name) => {
    useCalls.push([action, name]);
    return Promise.resolve({ ok: true, report: '已设为主号' });
  };
  const useBtn = findAction('alt', 'use');
  assert.ok(useBtn, '非主号应渲染设为主号按钮');
  click(h, useBtn);
  assert.deepStrictEqual(useCalls, [['use', 'alt']], '设为主号无需二次确认');
  await flush();
  assert.ok(nodeText(h.el('wbaiLog')).includes('切换主号「alt」：已设为主号'));

  // 无效操作 / 未知账号 / 空名不应调用后台
  h = boot();
  h.context.renderWbai(sampleWbaiData());
  const invalidCalls = [];
  h.api.workbuddy_ai_run = (...args) => {
    invalidCalls.push(['run', ...args]);
    return Promise.resolve({ ok: true });
  };
  h.api.workbuddy_ai_account_action = (...args) => {
    invalidCalls.push(['account', ...args]);
    return Promise.resolve({ ok: true });
  };
  h.context.wbaiAccountAction('bogus', 'main');
  h.context.wbaiAccountAction('bind', 'main');
  h.context.wbaiAccountAction('unbind', 'main');
  h.context.wbaiAccountAction('use', 'ghost');
  h.context.wbaiAccountAction('use', '');
  assert.deepStrictEqual(invalidCalls, []);
}

async function testWbaiBackendEvents() {
  let h = boot();
  h.context.renderWbai(sampleWbaiData());
  const calls = { monitor: 0, service: 0 };
  h.api.workbuddy_ai_monitor = () => { calls.monitor += 1; return new Promise(() => {}); };
  h.api.workbuddy_ai_service_status = () => { calls.service += 1; return new Promise(() => {}); };

  h.context.setWbaiBusy(true, '正在签到');
  vm.runInContext("WBAI_PENDING = 'claim';", h.context);
  h.window.__onBackend('wbai_done', {
    action: 'auto',
    exit: 1,
    error: '网络超时',
    payload: {
      result: 'ERROR',
      report: '签到接口失败',
      accounts: [
        { code: 0, account: 'main', result: 'OK', report: '已签到' },
        { code: 1, account: 'alt', result: 'ERROR', report: '拒绝访问' },
      ],
    },
  });
  assert.strictEqual(vm.runInContext('WBAI_BUSY', h.context), false);
  assert.strictEqual(vm.runInContext('WBAI_PENDING', h.context), null);
  assert.strictEqual(h.el('btnWbaiClaim').textContent, '一键签到');
  const last = vm.runInContext('JSON.stringify(WBAI_LAST_EVENT)', h.context);
  const lastObj = JSON.parse(last);
  assert.strictEqual(lastObj.kind, 'err');
  assert.strictEqual(lastObj.text, '签到失败，查看日志原因。');
  assert.strictEqual(calls.monitor, 1);
  assert.strictEqual(calls.service, 1);
  const logText = nodeText(h.el('wbaiLog'));
  assert.ok(logText.includes('失败：签到接口失败'));
  assert.ok(logText.includes('✔ main 成功 已签到'));
  assert.ok(logText.includes('✖ alt 失败 拒绝访问'));
  assert.strictEqual(h.el('wbaiSideHint').textContent, '签到失败，查看日志原因。');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot err');

  // 成功结果 + 后端日志快照 + 实时日志事件
  h = boot();
  h.context.renderWbai(sampleWbaiData());
  h.api.workbuddy_ai_monitor = () => new Promise(() => {});
  h.api.workbuddy_ai_service_status = () => new Promise(() => {});
  h.window.__onBackend('wbai_done', {
    action: 'growth',
    exit: 0,
    payload: { result: 'GROWTH', report: '领取 30 积分' },
    log: {
      lines: ['[10:00:00] 开始领取', '[10:00:01] 成长中心完成'],
      at: '2026-12-22 10:00:01',
    },
  });
  const growthLast = JSON.parse(vm.runInContext('JSON.stringify(WBAI_LAST_EVENT)', h.context));
  assert.strictEqual(growthLast.kind, 'ok');
  assert.strictEqual(growthLast.text, '成长中心已完成。');
  assert.strictEqual(h.el('wbaiLog').children.length, 2);
  assert.ok(nodeText(h.el('wbaiLog')).includes('成长中心完成'));
  assert.ok(h.el('wbaiLogAt').textContent.includes('最近写入 2026-12-22 10:00:01'));
  h.window.__onBackend('wbai_log', '实时追加一行');
  assert.ok(nodeText(h.el('wbaiLog')).includes('实时追加一行'));

  // service_alert 事件应触发计划任务提醒刷新
  h = boot();
  let alertLoads = 0;
  h.api.service_alerts = () => {
    alertLoads += 1;
    return Promise.resolve({ items: [] });
  };
  h.window.__onBackend('service_alert', {
    kind: 'workbuddy-ai', stage: 'done', report: '重新导入后重试成功',
  });
  await flush(4);
  assert.strictEqual(alertLoads, 1);
  assert.ok(nodeText(h.el('wbaiLog')).includes('【计划任务】恢复结果：重新导入后重试成功'));

  // 没有 log 快照时，成长中心结果也写入面板日志
  h = boot();
  h.context.renderWbai(sampleWbaiData());
  h.api.workbuddy_ai_monitor = () => new Promise(() => {});
  h.api.workbuddy_ai_service_status = () => new Promise(() => {});
  h.window.__onBackend('wbai_done', {
    action: 'growth', exit: 0,
    payload: { result: 'GROWTH', report: '领取 30 积分' },
  });
  assert.ok(nodeText(h.el('wbaiLog')).includes('成长中心：领取 30 积分'));
}

function testWbaiCalendarAndHistoryFilter() {
  const h = boot();
  const { today, month } = localDateParts();
  const day1 = month + '-05';
  const day2 = month + '-06';
  const data = {
    ok: true,
    today,
    active: 'main',
    accounts: [
      { name: 'main', active: true, days: [] },
      { name: 'alt', active: false, days: [] },
    ],
    history: {
      month,
      accounts: [
        { key: 'main', name: 'main', days: [{ date: day1 }] },
        { key: 'alt', name: 'alt', days: [{ date: day1 }, { date: day2 }] },
      ],
      events: [
        { date: day1, account: 'main', result: 'CLAIMED', credit: 100,
          at: day1 + ' 09:00:00' },
        { date: day2, account: 'alt', result: 'ALREADY', credit: 0,
          at: day2 + ' 10:00:00' },
      ],
    },
    local: { found: false },
    log: { lines: [], at: '' },
    desktop: { installed: true, running: false },
  };
  h.context.renderWbai(data);

  const select = h.el('wbaiCalAccount');
  assert.strictEqual(select.children.length, 3, '筛选下拉应有全部 + 2 个账号');
  assert.strictEqual(select.value, '__all__');

  const signedDays = () => findAll(h.el('wbaiCal'), (n) =>
    n.classList.contains('cal-day') && n.classList.contains('on'))
    .map((n) => Number(n.textContent));
  assert.deepStrictEqual(signedDays(), [5, 6], '全部账号应合并日历签到日期');
  assert.ok(nodeText(h.el('wbaiCal')).includes('本月 2 天 · 全部账号'));
  let histText = nodeText(h.el('wbaiHistory'));
  assert.ok(histText.includes('main') && histText.includes('alt'));
  assert.ok(histText.includes('签到成功') && histText.includes('今日已签到'));

  select.value = 'main';
  fire(h, select, 'change');
  assert.strictEqual(vm.runInContext('WBAI_FILTER', h.context), 'main');
  assert.deepStrictEqual(signedDays(), [5], '单账号筛选只显示该账号签到日期');
  assert.ok(nodeText(h.el('wbaiCal')).includes('本月 1 天 · main'));
  histText = nodeText(h.el('wbaiHistory'));
  assert.ok(histText.includes('main') && !histText.includes('alt'),
    '历史表格应只显示当前筛选账号事件');

  // 过滤账号不存在时自动回退全部账号
  vm.runInContext("WBAI_FILTER = 'ghost';", h.context);
  h.context.renderWbaiCalendar(data);
  assert.strictEqual(vm.runInContext('WBAI_FILTER', h.context), '__all__');
  assert.strictEqual(select.value, '__all__');
  assert.strictEqual(select.children.length, 3);
  assert.deepStrictEqual(signedDays(), [5, 6]);
}

async function testWbaiDashboardKvAndImport() {
  const h = boot();
  const { today, month } = localDateParts();
  const data = {
    ok: true,
    today,
    at: '2026-12-22 12:00:00',
    active: 'main',
    accounts: [
      { name: 'main', active: true, days: [{ date: today }], uid: '1001' },
      { name: 'alt', active: false, days: [{ date: today }], uid: '1002' },
    ],
    history: {
      month,
      accounts: [
        { key: 'main', name: 'main', days: [{ date: today }] },
        { key: 'alt', name: 'alt', days: [{ date: today }] },
      ],
      events: [
        { date: today, account: 'main', result: 'CLAIMED', credit: 60 },
        { date: today, account: 'alt', result: 'ALREADY', credit: 40 },
      ],
    },
    local: { found: false },
    log: { lines: [], at: '' },
    desktop: { installed: true, running: false },
  };
  h.context.renderWbai(data);
  assert.deepStrictEqual(h.wbaiDds.map((dd) => dd.textContent),
    ['是', '100', '1 天', '2 个', 'UID 1001', '未找到']);
  assert.strictEqual(h.el('wbaToday').textContent, '2 / 2');
  assert.strictEqual(h.el('wbaTodayHint').textContent, '全部账号今日已签到');
  assert.strictEqual(h.el('wbaMonth').textContent, '1 天');
  assert.strictEqual(h.el('wbaMonthHint').textContent, month + ' · 2 个账号');
  assert.strictEqual(h.el('wbaAccounts').textContent, '2');
  assert.strictEqual(h.el('wbaAccountsHint').textContent, '当前主号：UID 1001');
  const accountsText = nodeText(h.el('wbaiAccounts'));
  assert.ok(accountsText.includes('UID 1001') && accountsText.includes('UID 1002'));
  assert.ok(!accountsText.includes('main') && !accountsText.includes('alt'),
    '账号卡片不应把内部备注名当作账号显示名');
  const filterLabels = h.el('wbaiCalAccount').children.map((o) => o.textContent);
  assert.deepStrictEqual(filterLabels, ['全部账号', 'UID 1001', 'UID 1002']);
  assert.ok(nodeText(h.el('wbaiHistory')).includes('UID 1001'));

  const imports = [];
  h.api.workbuddy_ai_import = () => {
    imports.push(1);
    return Promise.resolve({ ok: true, report: '更新 1 个账号' });
  };
  h.api.workbuddy_ai_monitor = () => new Promise(() => {});
  click(h, h.el('btnWbaiImport'));
  assert.strictEqual(imports.length, 1);
  await flush();
  assert.ok(nodeText(h.el('wbaiLog')).includes('导入账号：更新 1 个账号'));
}

function testWbaiUnboundLocalAccountCard() {
  const h = boot();
  const { today, month } = localDateParts();
  const key = 'uid:12***';
  const data = {
    ok: true,
    today,
    at: '2026-12-23 15:10:00',
    active: key,
    accounts: [{
      name: key, uid: '12***', endpoint: 'https://www.workbuddy.ai',
      active: true, local: true, credential_exists: true,
      month_days: 1, days: [{ date: today, result: 'CLAIMED', credit: 75 }],
    }],
    history: {
      month,
      accounts: [{ key, name: key, uid: '12***', count: 1,
        days: [{ date: today, result: 'CLAIMED', credit: 75 }] }],
      events: [{ date: today, account: key, result: 'CLAIMED', credit: 75,
        at: today + ' 15:10:00' }],
    },
    local: { found: true, region_label: 'AI 版', uid_masked: '12***' },
    log: { lines: [], at: '' },
    desktop: { installed: true, running: false },
  };
  h.context.renderWbai(data);

  const cards = findAll(h.el('wbaiAccounts'), (n) =>
    n.classList && n.classList.contains('wbai-account'));
  assert.strictEqual(cards.length, 1, '本机登录态兜底也应展示账号卡片');
  const text = nodeText(h.el('wbaiAccounts'));
  assert.ok(text.includes('客户端当前登录'));
  assert.ok(text.includes('本机登录'));
  assert.ok(!text.includes('未绑定'));
  assert.ok(!text.includes('尚未绑定账号'));
  const localActionBtns = findAll(h.el('wbaiAccounts'), (n) =>
    n.dataset && n.dataset.wbaiAction);
  assert.deepStrictEqual(localActionBtns.map((b) => b.dataset.wbaiAction),
    ['claim', 'refresh', 'status'],
    '本机卡片也应按国内版提供签到/刷新/查询签到，不再出现解绑/设为主号');
  assert.deepStrictEqual(localActionBtns.map((b) => b.textContent),
    ['已签到', '刷新', '查询签到']);
  assert.ok(!localActionBtns.some((b) =>
    b.dataset.wbaiAction === 'unbind' || b.dataset.wbaiAction === 'use'));
  assert.strictEqual(h.el('wbaAccounts').textContent, '1');
  assert.strictEqual(h.el('wbaAccountsHint').textContent, '本机登录态');
  assert.strictEqual(h.wbaiDds[4].textContent, '客户端当前登录');

  const select = h.el('wbaiCalAccount');
  assert.strictEqual(select.children.length, 2, '筛选下拉只有全部 + 本地登录');
  assert.strictEqual(select.children[1].textContent, '客户端当前登录');
  assert.ok(nodeText(h.el('wbaiCal')).includes('本月 1 天'));
  assert.ok(nodeText(h.el('wbaiHistory')).includes('客户端当前登录'));
  assert.strictEqual(h.el('wbaiSideHint').textContent, '今天已签到，成功领取75积分！');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot ok');

  // 自动识别失败时展示原因，不假装已绑定
  const failed = boot();
  failed.context.renderWbai({
    ok: true, today, active: null, accounts: [],
    history: { month, accounts: [], events: [] },
    local: { found: true, region_label: 'AI 版', uid_masked: '12***' },
    local_sync: { ok: false, report: '当前本机凭据不是 WorkBuddy AI 版登录态，未导入' },
    log: { lines: [], at: '' },
    desktop: { installed: true, running: false },
  });
  assert.strictEqual(failed.el('wbaAccountsHint').textContent, '本机登录态自动添加失败');
  assert.ok(nodeText(failed.el('wbaiAccounts')).includes('自动识别失败'));
  assert.ok(nodeText(failed.el('wbaiAccounts')).includes('不是 WorkBuddy AI 版'));
}

function testWbaiServiceRendering() {
  let h = boot();
  h.context.renderWbaiService({ supported: false, ok: true });
  assert.strictEqual(h.el('wbaiSvcState').textContent, '仅 Windows');
  assert.strictEqual(h.el('wbaiSvcState').className, 'svc-pill warn');
  assert.ok(h.el('wbaiSvcSummary').textContent.includes('当前平台不支持'));
  assert.strictEqual(h.el('wbaTask').textContent, '仅 Windows');
  assert.strictEqual(h.el('btnWbaiSvcInstall').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcRefresh').disabled, false);

  h = boot();
  h.context.renderWbaiService({
    supported: true, ok: false, error: 'PowerShell 执行失败', tasks: [],
  });
  assert.strictEqual(h.el('wbaiSvcState').textContent, '读取失败');
  assert.strictEqual(h.el('wbaiSvcState').className, 'svc-pill err');
  assert.ok(h.el('wbaiSvcSummary').textContent.includes('状态读取失败：PowerShell 执行失败'));
  assert.strictEqual(h.el('wbaTask').textContent, '读取失败');
  assert.strictEqual(h.el('wbaiSvcAlert').hidden, false);
  assert.ok(nodeText(h.el('wbaiSvcAlert')).includes('PowerShell 执行失败'));
  assert.strictEqual(h.el('btnWbaiSvcInstall').disabled, true);

  h = boot();
  h.context.renderWbaiService({
    supported: true, ok: true, installed: false, enabled: false,
    installed_count: 0, tasks: [],
  });
  assert.strictEqual(h.el('wbaiSvcState').textContent, '未安装');
  assert.ok(h.el('wbaiSvcSummary').textContent.includes('WorkBuddyAIAutoSignin'));
  assert.strictEqual(h.el('wbaTask').textContent, '未安装');
  assert.strictEqual(h.el('btnWbaiSvcInstall').disabled, false);
  assert.strictEqual(h.el('btnWbaiSvcEnable').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcDisable').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcRun').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcStop').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcUninstall').disabled, true);

  h = boot();
  const task = {
    name: 'WorkBuddyAIAutoSignin', installed: true, enabled: true,
    state: 'Ready', when: '每天 7 次', what: 'AI 版签到 + 成长中心',
    last_run: '2026-12-22 08:00:00', last_result: 0,
    next_run: '2026-12-23 08:00:00',
  };
  h.context.renderWbaiService({
    supported: true, ok: true, installed: true, enabled: true,
    installed_count: 2, running: false, next_run: '2026-12-23 08:00:00',
    tasks: [task, Object.assign({}, task, { name: 'WorkBuddyAIGrowthPoll' })],
    log: { at: '08:00:00', line: '最近一行', path: 'signin-ai.log' },
  });
  assert.strictEqual(h.el('wbaiSvcState').textContent, '已启用');
  assert.strictEqual(h.el('wbaiSvcState').className, 'svc-pill ok');
  assert.ok(h.el('wbaiSvcSummary').textContent.includes('下次运行 2026-12-23 08:00:00'));
  assert.strictEqual(h.el('wbaTask').textContent, '已启用');
  assert.ok(h.el('wbaTaskHint').textContent.includes('下次 2026-12-23 08:00:00'));
  assert.strictEqual(h.el('wbaiSvcTasks').children.length, 2);
  assert.ok(h.el('wbaiSvcLog').textContent.includes('最近一行'));
  assert.strictEqual(h.el('btnWbaiSvcInstall').disabled, false);
  assert.strictEqual(h.el('btnWbaiSvcEnable').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcDisable').disabled, false);
  assert.strictEqual(h.el('btnWbaiSvcRun').disabled, false);
  assert.strictEqual(h.el('btnWbaiSvcStop').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcUninstall').disabled, false);

  h = boot();
  h.context.renderWbaiService({
    supported: true, ok: true, installed: true, enabled: true,
    installed_count: 2, running: true, tasks: [task],
  });
  assert.strictEqual(h.el('wbaiSvcState').textContent, '运行中');
  assert.strictEqual(h.el('wbaiSvcState').className, 'svc-pill busy');
  assert.strictEqual(h.el('wbaTask').textContent, '运行中');
  assert.strictEqual(h.el('btnWbaiSvcStop').disabled, false);
  assert.strictEqual(h.el('btnWbaiSvcDisable').disabled, false);

  h = boot();
  h.context.renderWbaiService({
    supported: true, ok: true, installed: true, enabled: false,
    installed_count: 2, running: false,
    tasks: [Object.assign({}, task, { enabled: false })],
  });
  assert.strictEqual(h.el('wbaiSvcState').textContent, '已停用');
  assert.strictEqual(h.el('wbaiSvcState').className, 'svc-pill warn');
  assert.ok(h.el('wbaiSvcSummary').textContent.includes('已安装但未全部启用'));
  assert.strictEqual(h.el('wbaTask').textContent, '已停用');
  assert.strictEqual(h.el('btnWbaiSvcEnable').disabled, false);
  assert.strictEqual(h.el('btnWbaiSvcDisable').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcRun').disabled, true);
  assert.strictEqual(h.el('btnWbaiSvcUninstall').disabled, false);
}

async function testWbaiServiceActions() {
  const statusInstalled = {
    supported: true, ok: true, installed: true, enabled: true,
    installed_count: 2, running: false, tasks: [],
  };

  // 安装：二次确认 + 成功清除提示并刷新
  let h = boot();
  const calls = [];
  const installBtn = h.el('btnWbaiSvcInstall');
  installBtn.textContent = '安装 / 修复';
  h.context.renderWbaiService({
    supported: true, ok: true, installed: false, enabled: false,
    installed_count: 0, tasks: [],
  });
  h.api.workbuddy_ai_service_action = (action) => {
    calls.push(action);
    return Promise.resolve({ ok: true, message: '已安装 AI 计划任务', status: statusInstalled });
  };
  h.api.workbuddy_ai_service_status = () => Promise.resolve(statusInstalled);
  click(h, installBtn);
  assert.strictEqual(calls.length, 0);
  assert.strictEqual(installBtn.textContent, '确认安装 / 修复？');
  assert.ok(installBtn.classList.contains('confirm'));
  assert.strictEqual(installBtn.dataset.label, '安装 / 修复');
  assert.ok(Array.from(h.timers.values()).some((t) => t.delay === 8000));
  assert.ok(nodeText(h.el('wbaiLog')).includes('待确认：安装 / 修复 WorkBuddy AI 版计划任务'));
  click(h, installBtn);
  assert.deepStrictEqual(calls, ['install']);
  await flush(12);
  assert.strictEqual(h.el('wbaiSvcAlert').hidden, true);
  assert.ok(nodeText(h.el('wbaiLog')).includes('WorkBuddy AI 版计划任务：已安装 AI 计划任务'));
  assert.strictEqual(h.el('wbaiSvcState').textContent, '已启用');

  // 安装失败：显示可读错误并保留提示（刷新成功消息不能抹掉失败记录）
  h = boot();
  const failBtn = h.el('btnWbaiSvcInstall');
  failBtn.textContent = '安装 / 修复';
  const fail = {
    ok: false, code: 'access-denied', error: 'Windows 拒绝写入计划任务',
    status: { supported: true, ok: true, installed: false, enabled: false,
      installed_count: 0, tasks: [] },
  };
  h.context.renderWbaiService(fail.status);
  h.api.workbuddy_ai_service_action = () => Promise.resolve(fail);
  h.api.workbuddy_ai_service_status = () => Promise.resolve(fail.status);
  click(h, failBtn);
  assert.strictEqual(failBtn.textContent, '确认安装 / 修复？');
  click(h, failBtn);
  await flush(12);
  assert.strictEqual(h.el('wbaiSvcAlert').hidden, false);
  assert.ok(nodeText(h.el('wbaiSvcAlert')).includes('Windows 拒绝写入计划任务'));
  assert.ok(nodeText(h.el('wbaiLog')).includes('WorkBuddy AI 版计划任务：Windows 拒绝写入计划任务'));
  assert.strictEqual(h.el('wbaiSvcState').textContent, '未安装');

  // 卸载同样需要二次确认
  h = boot();
  const unCalls = [];
  const unBtn = h.el('btnWbaiSvcUninstall');
  unBtn.textContent = '卸载';
  h.context.renderWbaiService(statusInstalled);
  h.api.workbuddy_ai_service_action = (action) => {
    unCalls.push(action);
    return Promise.resolve({ ok: true, message: '已卸载 AI 计划任务',
      status: { supported: true, ok: true, installed: false, enabled: false,
        installed_count: 0, tasks: [] } });
  };
  h.api.workbuddy_ai_service_status = () => Promise.resolve({
    supported: true, ok: true, installed: false, enabled: false,
    installed_count: 0, tasks: [],
  });
  click(h, unBtn);
  assert.strictEqual(unCalls.length, 0);
  assert.strictEqual(unBtn.textContent, '确认卸载？');
  assert.ok(unBtn.classList.contains('confirm'));
  click(h, unBtn);
  assert.deepStrictEqual(unCalls, ['uninstall']);
  await flush(12);

  // 启用无需确认
  h = boot();
  const enableCalls = [];
  h.context.renderWbaiService({
    supported: true, ok: true, installed: true, enabled: false,
    installed_count: 2, running: false, tasks: [],
  });
  h.api.workbuddy_ai_service_action = (action) => {
    enableCalls.push(action);
    return Promise.resolve({ ok: true, message: 'AI 计划任务已启用', status: statusInstalled });
  };
  h.api.workbuddy_ai_service_status = () => Promise.resolve(statusInstalled);
  click(h, h.el('btnWbaiSvcEnable'));
  assert.deepStrictEqual(enableCalls, ['enable']);
  await flush(12);
  assert.ok(nodeText(h.el('wbaiLog')).includes('AI 计划任务已启用'));
  assert.strictEqual(h.el('wbaiSvcState').textContent, '已启用');
}

function testWbaiBindRemoved() {
  const h = boot();
  h.context.renderWbai(sampleWbaiData());
  const calls = [];
  h.api.workbuddy_ai_account_action = (...args) => {
    calls.push(args);
    return Promise.resolve({ ok: true });
  };
  h.context.wbaiAccountAction('bind', 'main');
  assert.deepStrictEqual(calls, [], '控制台不应再提供绑定账号操作');
  assert.strictEqual(vm.runInContext(
    "typeof openWbaiBindDialog === 'undefined' && typeof submitWbaiBind === 'undefined'",
    h.context), true, '绑定弹窗逻辑应已移除');
}

const tests = [
  ['growth 完成不覆盖签到数据', testGrowthDoneKeepsCheckinData],
  ['失败结果不覆盖签到数据', testFailedCommandKeepsCheckinData],
  ['status 完成仍正常更新', testStatusDoneStillUpdates],
  ['系统主题变化时跟随', testThemeFollowsSystemWhenNotOverridden],
  ['显式跟随系统时响应变化', testThemeFollowsSystemInExplicitSystemMode],
  ['手动主题不被系统覆盖', testThemeKeepsManualChoice],
  ['账号区域缺省为国内、SG 为国际', testAccountRegionDefaults],
  ['侧边栏展示最新事件文案', testSideStatusUsesLatestEventWording],
  ['失败与未知状态回退蓝色异常', testFailuresAndFallbacksUseBlueException],
  ['签到成功后账号卡片按钮变已签到', testClaimButtonBecomesChecked],
  ['Qoder 领取成功后状态回查不回退按钮', testQoderClaimStaysCheckedAfterStatusRefresh],
  ['WorkBuddy 操作栏去除重复按钮', testWorkbuddyActionBarDropsDuplicateButtons],
  ['WorkBuddy 操作栏只保留三个按钮', testWorkbuddyActionBarHasThreeOrderedButtons],
  ['本月签到只统计当前月份', testCalendarUsesCurrentMonthOnly],
  ['Trae 顶部剩余积分完整显示', testTraeRemainingSummaryShowsWholeCredits],
  ['启动后自动预取 Qoder 与 Trae', testStartupPrefetchQueuesBothPages],
  ['页面数据过期后切页静默补拉', testEnsureRefreshesStalePageData],
  ['四个计划任务标题一致且 Trae 卡片位于账号下方', testPlanTaskHeadingAndTraeOrder],
  ['Trae 导入/添加账号位于账号标题栏', testTraeAccountHeaderActions],
  ['WorkBuddy/Qoder 导入账号位于账号标题栏', testWbAndQoderAccountHeaderImports],
  ['AI 版侧边栏和独立页面结构齐全', testWbaiStaticMarkup],
  ['AI 版页面路由与保存恢复', testWbaiPageRouting],
  ['启动预取包含 AI 版并保持顺序', testWbaiPrefetchOrderAndFallback],
  ['AI 版侧边栏基础状态与异常', testWbaiSideEventStates],
  ['AI 版侧边栏多账号状态', testWbaiSideEventAccountStates],
  ['AI 版结果文案映射', testWbaiOutcomeMapping],
  ['AI 版签到与成长中心两步确认', testWbaiConfirmButtons],
  ['AI 版账号卡片操作对齐国内版', testWbaiAccountActions],
  ['AI 版已去除绑定与解绑操作', testWbaiBindRemoved],
  ['AI 版后端完成事件与日志刷新', testWbaiBackendEvents],
  ['AI 版本月日历与历史按账号筛选', testWbaiCalendarAndHistoryFilter],
  ['AI 版指标详情与导入账号', testWbaiDashboardKvAndImport],
  ['AI 版本机登录态兜底展示账号卡片', testWbaiUnboundLocalAccountCard],
  ['AI 版计划任务状态卡片', testWbaiServiceRendering],
  ['AI 版计划任务操作确认与刷新', testWbaiServiceActions],
];

(async () => {
  for (const [name, fn] of tests) {
    await fn();
    console.log('  ✓ ' + name);
  }
  console.log('\n[OK] 前端事件回归测试通过');
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
