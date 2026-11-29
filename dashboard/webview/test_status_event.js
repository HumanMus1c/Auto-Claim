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

function makeElement(id) {
  const el = {
    id,
    textContent: '',
    className: '',
    innerHTML: '',
    checked: false,
    childElementCount: 0,
    children: [],
    style: { setProperty() {} },
    classList: {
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
    },
    appendChild(child) {
      el.childElementCount += 1;
      el.children.push(child);
      return child;
    },
    _handlers: {},
    addEventListener(name, fn) {
      (el._handlers[name] = el._handlers[name] || []).push(fn);
    },
    append() {},
    removeChild() { el.childElementCount -= 1; },
    setAttribute(name, value) { el[name] = value; },
    focus() {},
    querySelector() { return makeElement('query'); },
    querySelectorAll(selector) {
      if (id === 'kv' && selector === 'dd') return el.dds || [];
      return [];
    },
  };
  return el;
}

function boot(savedTheme) {
  const elements = {};
  const el = (id) => {
    if (!elements[id]) elements[id] = makeElement(id);
    return elements[id];
  };
  const dds = Array.from({ length: 6 }, (_, i) => makeElement('dd' + i));
  el('kv').dds = dds;
  const documentElement = { dataset: {}, style: { setProperty() {} } };

  const document = {
    getElementById: el,
    querySelectorAll() { return []; },
    createElement(tag) { return makeElement(tag); },
    addEventListener() {},
    documentElement,
    body: { appendChild() {}, removeChild() {} },
  };
  const localStorage = {
    getItem(key) { return key === 'wbTheme' ? (savedTheme || null) : null; },
    setItem() {},
  };
  const window = {
    __errs: [],
    addEventListener() {},
    // 永不完成：测试只需要 done 事件，不需要真的发起成长中心刷新
    pywebview: { api: { growth: () => new Promise(() => {}) } },
    localStorage,
  };
  const context = {
    window,
    document,
    localStorage,
    navigator: {},
    console,
    setTimeout,
    clearTimeout,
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
  return { el, dds, window, documentElement, context };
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
    if (child.id === 'button' && child.textContent) out.push(child);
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
  assert.strictEqual(headings.filter((x) => x === '计划任务').length, 3);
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
  ['三个计划任务标题一致且 Trae 卡片位于账号下方', testPlanTaskHeadingAndTraeOrder],
  ['Trae 导入/添加账号位于账号标题栏', testTraeAccountHeaderActions],
  ['WorkBuddy/Qoder 导入账号位于账号标题栏', testWbAndQoderAccountHeaderImports],
];

for (const [name, fn] of tests) {
  fn();
  console.log('  ✓ ' + name);
}
console.log('\n[OK] 前端事件回归测试通过');
