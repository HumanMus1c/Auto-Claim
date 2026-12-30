/* 侧边栏状态点回归测试。
 *
 * 背景：Qoder 卸载/没登录时，侧边栏仍可能显示绿点——因为绿点原来只看
 * 「登录态能不能读」。卸载后本地残留的凭据照样能通过 doctor，于是
 * 一个已经不存在的桌面端被画成「已连接」。
 *
 * 现在状态图形必须同时看后端下发的 desktop.installed：
 *   绿圈对勾 签到成功 / 灰圈横线 未登录 / 灰空圈 未安装 /
 *   红圈叉号 签到失败 / 蓝圈感叹号 异常
 * 唯一例外是显式配置了 QODER_TOKEN（没有桌面端也算能连）。
 *
 * 用 Node 自带 vm 加载 app.js，不引入 jsdom，也不启动 WebView2。
 */

'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const APP = path.join(__dirname, 'assets', 'app.js');

function makeElement(id) {
  const el = {
    id,
    textContent: '',
    className: '',
    title: '',
    innerHTML: '',
    hidden: false,
    childElementCount: 0,
    style: { setProperty() {} },
    classList: {
      add() {}, remove() {}, toggle() {}, contains() { return false; },
    },
    appendChild(child) { el.childElementCount += 1; return child; },
    append() {},
    removeChild() { el.childElementCount -= 1; },
    setAttribute(name, value) { el[name] = value; },
    focus() {},
    querySelector() { return makeElement('query'); },
    querySelectorAll() { return []; },
  };
  return el;
}

function boot() {
  const elements = {};
  const el = (id) => {
    if (!elements[id]) elements[id] = makeElement(id);
    return elements[id];
  };

  const document = {
    getElementById: el,
    querySelectorAll() { return []; },
    createElement(tag) { return makeElement(tag); },
    addEventListener() {},
    documentElement: { dataset: {}, style: { setProperty() {} } },
    body: { appendChild() {}, removeChild() {} },
  };
  const localStorage = {
    getItem() { return null; }, setItem() {}, removeItem() {},
  };
  // 启动期的任何后台调用都返回永不完成的 Promise：本测试只关心状态点
  const api = new Proxy({}, {
    get: () => () => new Promise(() => {}),
  });
  const window = {
    __errs: [],
    addEventListener() {},
    pywebview: { api },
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
  return { el, context };
}

/* 未安装：即使 doctor 还能读到残留凭据，也必须显示灰点而不是绿点 */
function testNotInstalledIsNotGreen() {
  const h = boot();
  const dot = h.context.qoderDotState(
    { result: 'OK' },
    { result: 'OK', report: '登录态可读' },
    true,
    { installed: false, running: false },
  );
  assert.strictEqual(dot.kind, 'off', '未安装不能是绿点');
  assert.strictEqual(dot.missing, true);
  assert.ok(dot.title.indexOf('未检测到 Qoder CN') >= 0,
    '提示要说明本机没装桌面端');
}

/* 已安装、登录态可读、但桌面端没运行：绿点 + 说明用的是缓存登录态 */
function testInstalledNotRunningKeepsGreen() {
  const h = boot();
  const dot = h.context.qoderDotState(
    null,
    { result: 'OK', report: '登录态可读' },
    true,
    { installed: true, running: false },
  );
  assert.strictEqual(dot.kind, 'ok');
  assert.ok(dot.title.indexOf('桌面端未运行') >= 0,
    '未运行时要说明凭据来自缓存，避免误解成进程已连上');
}

/* 已安装未登录：黄点 */
function testInstalledNotLoggedInIsWarn() {
  const h = boot();
  const dot = h.context.qoderDotState(
    null,
    { result: 'NO_AUTH', report: '尚未登录' },
    false,
    { installed: true, running: false },
  );
  assert.strictEqual(dot.kind, 'warn');
  assert.ok(dot.title.indexOf('未登录') >= 0);
}

/* 显式 QODER_TOKEN：没有桌面端也算能连 */
function testEnvTokenWithoutDesktopIsGreen() {
  const h = boot();
  const dot = h.context.qoderDotState(
    null,
    { result: 'OK', token_source: 'env', report: '使用环境变量 QODER_TOKEN' },
    false,
    { installed: false, running: false },
  );
  assert.strictEqual(dot.kind, 'ok');
  assert.ok(dot.title.indexOf('QODER_TOKEN') >= 0,
    '要说明绿色来自环境变量，而不是桌面端');
}

/* 侧边栏落地：文字变「未安装」，圆点 class / title / aria-label 同步 */
function testQoderSidebarShowsUninstalled() {
  const h = boot();
  h.context.applyDesktopInfo({ qoder: { installed: false, running: false } });
  h.context.qoderSideState({ result: 'NO_AUTH' }, { result: 'NO_AUTH' }, false);

  const hint = h.el('qoderSideHint');
  assert.strictEqual(hint.textContent, '未安装');

  const dot = h.el('qoderDot');
  assert.ok(dot.className.indexOf('side-dot') === 0);
  assert.ok(dot.className.indexOf('off') > 0, '未安装要用 off 样式');
  assert.ok(dot.title.length > 0, '圆点自身要有 title');
  assert.ok(dot['aria-label'].indexOf(dot.title) >= 0,
    '圆点 aria-label 要包含具体原因');
  assert.strictEqual(dot['data-state'], 'off');
  assert.ok(dot.innerHTML.indexOf('<svg') === 0, '状态图形必须用 SVG 绘制');
}

/* 已安装但没登录：文字直接说「未登录」，不写含糊的「未领取」 */
function testQoderNotLoggedInShowsReason() {
  const h = boot();
  h.context.applyDesktopInfo({ qoder: { installed: true, running: false } });
  h.context.qoderSideState(null, { result: 'NO_AUTH' }, false);
  assert.strictEqual(h.el('qoderSideHint').textContent, '未登录');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot warn');
}

/* Trae：卸载后不能因为本地账号缓存继续显示绿点 */
function testTraeUninstalledIsOff() {
  const h = boot();
  const data = {
    ok: true,
    accounts: [{ enabled: true, token_expired: false, has_session: true }],
  };
  const installed = h.context.traeDotState(data, { installed: true, running: true });
  assert.strictEqual(installed.kind, 'ok');

  const gone = h.context.traeDotState(data, { installed: false, running: false });
  assert.strictEqual(gone.kind, 'off');
  assert.strictEqual(gone.missing, true);
}

/* WorkBuddy 同理：没装桌面端时不能是绿点 */
function testWorkbuddyUninstalledIsOff() {
  const h = boot();
  const ok = h.context.wbDotState({ result: 'AUTH_READY' }, null,
    { installed: true, running: true });
  assert.strictEqual(ok.kind, 'ok');

  const gone = h.context.wbDotState({ result: 'AUTH_READY' }, null,
    { installed: false, running: false });
  assert.strictEqual(gone.kind, 'off');
}

/* 探测不可用（null / 非 Windows）时不能误判成未安装 */
function testUnknownDesktopFallsBackToAuth() {
  const h = boot();
  const dot = h.context.qoderDotState(
    null,
    { result: 'OK', report: '登录态可读' },
    false,
    null,
  );
  assert.strictEqual(dot.kind, 'ok');
  assert.strictEqual(dot.missing, false);
}

/* 五种正式状态：颜色由 CSS 决定，圆圈内的对勾/横线/叉号/感叹号由 SVG 绘制。
 * 未安装是空圈，不能和未登录的横线混淆。 */
function testFiveStatusGlyphs() {
  const h = boot();

  h.context.qoderSideState({ result: 'OK', campaigns: [
    { active: true, action: 'CLAIM_BENEFIT', status: 'CLAIMED', credits: 100 },
  ] }, { result: 'OK' }, true);
  assert.strictEqual(h.el('qoderSideHint').textContent,
    '今天已签到，成功领取100积分！');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot ok');
  assert.ok(h.el('qoderDot').innerHTML.indexOf('M4.8 8.2') >= 0,
    '签到成功内部必须是同色对勾');

  h.context.qoderSideState(null, { result: 'NO_AUTH' }, false);
  assert.strictEqual(h.el('qoderSideHint').textContent, '未登录');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot warn');
  assert.ok(h.el('qoderDot').innerHTML.indexOf('M4.8 8h6.4') >= 0,
    '未登录内部必须是同色破折号');

  h.context.applyDesktopInfo({ qoder: { installed: false, running: false } });
  h.context.qoderSideState(null, { result: 'NO_AUTH' }, false);
  assert.strictEqual(h.el('qoderSideHint').textContent, '未安装');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot off');
  assert.ok(h.el('qoderDot').innerHTML.indexOf('<circle') >= 0
    && h.el('qoderDot').innerHTML.indexOf('<path') < 0,
  '未安装必须只有空圈，不能有内部符号');

  h.context.applyDesktopInfo({ qoder: { installed: true, running: false } });
  h.context.qoderSideState({ result: 'ERROR', report: '网络失败' },
    { result: 'OK' }, false);
  assert.strictEqual(h.el('qoderSideHint').textContent,
    '签到失败，查看日志原因。');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot err');
  assert.ok(h.el('qoderDot').innerHTML.indexOf('l5 5') >= 0,
    '签到失败内部必须是同色叉号');

  h.context.qoderSideState({ result: 'MYSTERY', report: '未知状态' },
    { result: 'OK' }, false);
  assert.strictEqual(h.el('qoderSideHint').textContent,
    '异常！请查看日志！');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot exception');
  assert.ok(h.el('qoderDot').innerHTML.indexOf('v4.3') >= 0,
    '异常内部必须是同色感叹号');
}

/* 图文不一致时强制回退成蓝色异常，不能出现「绿圈 + 未安装」这种组合。 */
function testMismatchedStatusFallsBackToException() {
  const h = boot();
  h.context.qoderSetDot('ok', '故意配错', '未安装');
  assert.strictEqual(h.el('qoderSideHint').textContent,
    '异常！请查看日志！');
  assert.strictEqual(h.el('qoderDot').className, 'side-dot exception');
  assert.ok(h.el('qoderDot').innerHTML.indexOf('v4.3') >= 0);
}

/* VIEW_DETAILS 类型的活动显示 CLAIMED 也不能算「今日已签到」：
 *  Qoder 的领积分活动结束后服务端仍会返回一个查看详情活动。 */
function testViewDetailsIsNotSignedIn() {
  const h = boot();
  const status = {
    result: 'OK',
    report: '当前没有可领取的 Credits 活动（活动可能已结束）',
    campaigns: [{
      campaign: 'act-20261020-008', action: 'VIEW_DETAILS',
      status: 'CLAIMED', credits: null, active: true,
    }],
  };
  assert.strictEqual(h.context.qoderClaimed(status), false,
    '非发币活动的 CLAIMED 不能被当成签到');
  h.context.qoderSideState(status, { result: 'OK' }, true);
  assert.ok(h.el('qoderSideHint').textContent.indexOf('没有可领取') >= 0,
    '活动结束时应说明没有可领取活动，而不是报签到成功');
}

/* WorkBuddy AI 版侧边栏：未安装 / 未检测 / 异常 / 忙碌 / 未登录 / 已签 / 未签 / 失败 */
function testWbaiSidebarBaseStates() {
  let h = boot();
  h.context.wbaiSideState();
  assert.strictEqual(h.el('wbaiSideHint').textContent, '正在检测…');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot busy');
  assert.strictEqual(h.el('wbaiDot')['data-state'], 'busy');

  h.context.applyDesktopInfo({ 'workbuddy-ai': { installed: false, running: false } });
  h.context.wbaiSideState();
  assert.strictEqual(h.el('wbaiSideHint').textContent, '未安装');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot off');
  assert.strictEqual(h.el('wbaiDot')['data-state'], 'off');
  assert.ok(h.el('wbaiDot')['aria-label'].includes('未检测到 WorkBuddy AI 版'));

  h = boot();
  h.context.applyDesktopInfo({ 'workbuddy-ai': { installed: true, running: false } });
  vm.runInContext("WBAI_DATA = { ok: false, error: 'AI 版监控异常' }; wbaiSideState()", h.context);
  assert.strictEqual(h.el('wbaiSideHint').textContent, '异常！请查看日志！');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot exception');
  assert.strictEqual(h.el('wbaiDot').title, 'AI 版监控异常');

  vm.runInContext("WBAI_DATA = { ok: true, accounts: [], local: { found: true },"
    + " today: '2026-12-22', history: {} }; WBAI_BUSY = true;"
    + " WBAI_BUSY_LABEL = '正在签到'; wbaiSideState()", h.context);
  assert.strictEqual(h.el('wbaiSideHint').textContent, '正在签到…');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot busy');

  vm.runInContext("WBAI_DATA = { ok: true, accounts: [], local: { found: false },"
    + " today: '2026-12-22', history: {} }; WBAI_BUSY = false;"
    + " WBAI_LAST_EVENT = null; wbaiSideState()", h.context);
  assert.strictEqual(h.el('wbaiSideHint').textContent, '未登录');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot warn');

  vm.runInContext("WBAI_DATA.local.found = true; wbaiSideState()", h.context);
  assert.strictEqual(h.el('wbaiSideHint').textContent, '今日尚未签到，点击一键签到。');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot warn');

  vm.runInContext("WBAI_DATA.history = { events: [{ date: '2026-12-22', credit: 100 }] };"
    + " wbaiSideState()", h.context);
  assert.strictEqual(h.el('wbaiSideHint').textContent, '今天已签到，成功领取100积分！');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot ok');

  vm.runInContext("WBAI_DATA.history = { events: [] };"
    + " WBAI_LAST_EVENT = { kind: 'err', title: '网络超时', at: Date.now() };"
    + " wbaiSideState()", h.context);
  assert.strictEqual(h.el('wbaiSideHint').textContent, '签到失败，查看日志原因。');
  assert.strictEqual(h.el('wbaiDot').className, 'side-dot err');
}

/* WorkBuddy AI 版多账号：全部已签 / 部分已签 / 全未签 / 全部凭据异常 / 部分凭据异常 */
function testWbaiMultiAccountSidebarStates() {
  const h = boot();
  h.context.applyDesktopInfo({ 'workbuddy-ai': { installed: true, running: false } });
  const render = (data) => {
    vm.runInContext('WBAI_DATA = ' + JSON.stringify(data)
      + '; WBAI_BUSY = false; WBAI_BUSY_LABEL = ""; WBAI_LAST_EVENT = null;'
      + ' wbaiSideState()', h.context);
    return {
      hint: h.el('wbaiSideHint').textContent,
      cls: h.el('wbaiDot').className,
      title: h.el('wbaiDot').title,
    };
  };

  let got = render({
    ok: true, today: '2026-12-22', local: { found: false },
    accounts: [
      { name: 'main', days: [{ date: '2026-12-22' }], last_result: 'OK' },
      { name: 'alt', days: [{ date: '2026-12-22' }], last_result: 'OK' },
    ],
    history: { events: [{ date: '2026-12-22', credit: 100 },
      { date: '2026-12-22', credit: 50 }] },
  });
  assert.strictEqual(got.hint, '今天已签到，成功领取150积分！');
  assert.strictEqual(got.cls, 'side-dot ok');
  assert.strictEqual(got.title, '今日已签 2/2');

  got = render({
    ok: true, today: '2026-12-22', local: { found: false },
    accounts: [
      { name: 'main', days: [{ date: '2026-12-22' }], last_result: 'OK' },
      { name: 'alt', days: [], last_result: 'OK' },
    ],
    history: { events: [] },
  });
  assert.strictEqual(got.hint, '部分账号尚未签到。');
  assert.strictEqual(got.cls, 'side-dot warn');
  assert.strictEqual(got.title, '今日已签 1/2');

  got = render({
    ok: true, today: '2026-12-22', local: { found: false },
    accounts: [
      { name: 'main', days: [], last_result: 'OK' },
      { name: 'alt', days: [], last_result: 'OK' },
    ],
    history: { events: [] },
  });
  assert.strictEqual(got.hint, '今日尚未签到，点击一键签到。');
  assert.strictEqual(got.cls, 'side-dot warn');
  assert.strictEqual(got.title, '今日已签 0/2');

  got = render({
    ok: true, today: '2026-12-22', local: { found: false },
    accounts: [
      { name: 'main', days: [], credential_exists: false, last_result: 'ERROR' },
      { name: 'alt', days: [], last_result: 'EXPIRED' },
    ],
    history: { events: [] },
  });
  assert.strictEqual(got.hint, '签到失败，查看日志原因。');
  assert.strictEqual(got.cls, 'side-dot err');
  assert.strictEqual(got.title, '全部 AI 版账号凭据不可用');

  got = render({
    ok: true, today: '2026-12-22', local: { found: false },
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

/* 桌面端进程在运行但安装探测失败时，不能把正在使用的模块判成未安装 */
function testDesktopRunningOverridesMissing() {
  const h = boot();
  h.context.applyDesktopInfo({
    workbuddy: { installed: false, running: true },
    qoder: { installed: false, running: true },
    trae: { installed: false, running: true },
    minimax: { installed: false, running: true },
    doubao: { installed: false, running: true },
  });
  ['workbuddy', 'qoder', 'trae', 'minimax', 'doubao'].forEach((kind) => {
    assert.strictEqual(
      vm.runInContext("desktopMissing('" + kind + "')", h.context),
      false, kind + ' 运行中不能算未安装');
  });
  assert.notStrictEqual(h.el('minimaxSideHint').textContent, '未安装');
  assert.notStrictEqual(h.el('doubaoSideHint').textContent, '未安装');

  const wb = h.context.wbDotState({ result: 'AUTH_READY' }, null,
    { installed: false, running: true });
  assert.strictEqual(wb.kind, 'ok');
  const qoder = h.context.qoderDotState(null, { result: 'OK' }, true,
    { installed: false, running: true });
  assert.strictEqual(qoder.kind, 'ok');
  const trae = h.context.traeDotState({
    ok: true,
    accounts: [{ enabled: true, token_expired: false, has_session: true }],
  }, { installed: false, running: true });
  assert.strictEqual(trae.kind, 'ok');
}

/* MiniMax：status / doctor 已读到客户端凭据时，即使桌面端探测失败也不能显示「未安装」 */
function testMinimaxAuthEvidenceOverridesAbsent() {
  let h = boot();
  h.context.applyDesktopInfo({ minimax: { installed: false, running: false } });
  let ev = h.context.minimaxSideEvent({});
  assert.strictEqual(ev.kind, 'off');
  assert.strictEqual(ev.text, '未安装');

  // 已安装但未登录：显示「未登录」而不是「未安装」
  h = boot();
  h.context.applyDesktopInfo({ minimax: { installed: true, running: false } });
  ev = h.context.minimaxSideEvent({
    ok: true,
    status: { result: 'NO_AUTH', report: '没找到登录态' },
    doctor: { result: 'NO_AUTH', report: '没找到登录态' },
  });
  assert.strictEqual(ev.kind, 'warn');
  assert.strictEqual(ev.text, '未登录');

  // 客户端凭据可读 + 可领取面板：显示真实状态
  h = boot();
  h.context.applyDesktopInfo({ minimax: { installed: false, running: false } });
  ev = h.context.minimaxSideEvent({
    ok: true,
    status: {
      result: 'OK', source: 'client', report: '今日可领取',
      panel: {
        claimable: true,
        today: { isToday: true, status: 2, points: 10, bonusPoints: 0 },
      },
    },
    doctor: { result: 'OK', token_source: 'client', report: '登录态可读' },
  });
  assert.notStrictEqual(ev.kind, 'off');
  assert.notStrictEqual(ev.text, '未安装');
  assert.ok(ev.text.indexOf('尚未领取') >= 0);

  // 环境变量 token 继续按可用登录态处理
  ev = h.context.minimaxSideEvent({
    ok: true,
    status: null,
    doctor: {
      result: 'OK', token_source: 'env',
      report: '使用环境变量 MINIMAX_TOKEN',
    },
  });
  assert.strictEqual(ev.kind, 'warn');
  assert.ok(ev.text.indexOf('已登录') >= 0);

  // doctor 读到过期客户端凭据：报登录失效，而不是落回未安装
  ev = h.context.minimaxSideEvent({
    ok: true,
    status: null,
    doctor: {
      result: 'AUTH_REJECTED', token_source: 'client', report: '登录态已过期',
    },
  });
  assert.strictEqual(ev.kind, 'err');

  // status 自己带 token_source 时同样算有登录态证据
  ev = h.context.minimaxSideEvent({
    ok: true,
    status: { result: 'OK', token_source: 'client', report: '今日可领取' },
    doctor: null,
  });
  assert.notStrictEqual(ev.kind, 'off');

  // 今日已领取成功但桌面端探测仍失败：保持成功状态，不能退回未安装
  h = boot();
  h.context.applyDesktopInfo({ minimax: { installed: false, running: false } });
  h.context.recordMinimaxOutcome({
    result: 'CLAIMED', points: 10, report: '领取成功',
  }, 0);
  ev = h.context.minimaxSideEvent({ ok: true, status: null, doctor: null });
  assert.strictEqual(ev.kind, 'ok');
  assert.ok(ev.text.indexOf('成功领取10积分') >= 0);
}

/* MiniMax 页面渲染：先画出的「未安装」必须被真实监控数据覆盖 */
function testMinimaxRenderOverwritesAbsent() {
  const h = boot();
  h.context.applyDesktopInfo({ minimax: { installed: false, running: false } });
  assert.strictEqual(h.el('minimaxSideHint').textContent, '未安装');
  assert.strictEqual(h.el('minimaxDot').className, 'side-dot off');

  const data = {
    ok: true,
    at: '2026-12-30 10:00:00',
    desktop: { installed: false, running: false },
    status: {
      result: 'OK', report: '今日可领取', source: 'client',
      panel: {
        claimable: true,
        today: { dayNo: 1, points: 10, bonusPoints: 0, status: 2, isToday: true },
        days: [],
      },
    },
    doctor: {
      result: 'OK', report: '登录态可读', token_source: 'client',
      credential_path: 'C:/Users/demo/.minimax/auth/CN/prod/mcode-public/auth.json',
      credential_format: 'oauth',
    },
    log: { lines: [], at: '' },
  };
  vm.runInContext('renderMinimax(' + JSON.stringify(data) + ')', h.context);
  assert.strictEqual(h.el('minimaxSideHint').textContent,
    '今日尚未领取，点击签到领取积分。');
  assert.strictEqual(h.el('minimaxDot').className, 'side-dot warn');
  assert.strictEqual(h.el('minimaxDot')['data-state'], 'warn');
}

/* 豆包：桌面端探测失败 / 启动早期画出的「未安装」必须被真实账号状态覆盖 */
function testDoubaoRenderOverwritesAbsent() {
  const h = boot();
  h.context.applyDesktopInfo({ doubao: { installed: false, running: false } });
  assert.strictEqual(h.el('doubaoSideHint').textContent, '未安装');
  assert.strictEqual(h.el('doubaoDot').className, 'side-dot off');

  const data = {
    ok: true,
    at: '2026-12-30 10:00:00',
    desktop: { installed: false, running: false },
    accounts: [],
    status: {
      result: 'OK', report: '豆包今日已签到', logged_in: true,
      checked_in: true, accounts: 1,
      per_account: [{
        id: 'db-1', name: '主号', ok: true, checked_in: true,
        state: 'checked_in', reward_amount: 10, continuous_days: 3,
        has_session: true, source: 'manual',
      }],
    },
    doctor: {
      result: 'OK', report: '豆包登录态可读', accounts: 1, stored: true,
      account_list: [{
        id: 'db-1', name: '主号', source: 'manual', has_session: true,
      }],
    },
    log: { lines: [], at: '' },
  };
  vm.runInContext('renderDoubao(' + JSON.stringify(data) + ')', h.context);
  assert.strictEqual(h.el('doubaoSideHint').textContent,
    '今天已签到，成功领取10额度！');
  assert.strictEqual(h.el('doubaoDot').className, 'side-dot ok');
  assert.strictEqual(h.el('doubaoDot')['data-state'], 'ok');
}

/* 状态样式与真实图形颜色保持一致；图例已清理，状态文案预留两行并带渐隐渐显过渡。 */
function testLegendMatchesDotColors() {
  const css = fs.readFileSync(path.join(__dirname, 'assets', 'style.css'), 'utf8');
  const html = fs.readFileSync(path.join(__dirname, 'assets', 'index.html'), 'utf8');
  const app = fs.readFileSync(APP, 'utf8');

  assert.ok(/--status-blue:\s*#[0-9a-f]{6}/i.test(css),
    '异常状态必须有自己的蓝色变量');
  assert.ok(/\.side-dot\.ok\s*\{[^}]*var\(--ok\)/.test(css),
    '签到成功必须使用绿色变量');
  assert.ok(/\.side-dot\.err\s*\{[^}]*var\(--err\)/.test(css),
    '签到失败必须使用红色变量');
  assert.ok(/\.side-dot\.off\s*\{[^}]*var\(--text-dim\)/.test(css),
    '未安装必须使用灰色变量');
  assert.ok(/\.side-dot\s*\{[^}]*width:\s*16px/.test(css),
    '状态圆圈必须是原 8px 指示器的 2 倍（16px）');
  assert.ok(/\.side-event\s*\{[^}]*display:\s*flex/.test(css),
    '状态图形与事件文字必须在同一行');
  [['ok', '--ok'], ['warn', '--text-dim'], ['err', '--err'],
   ['off', '--text-dim'], ['exception', '--status-blue']].forEach(([kind, color]) => {
    assert.ok(new RegExp('\\.side-event-text\\.' + kind + '\\s*\\{[^}]*var\\(' + color + '\\)').test(css),
      '事件文字颜色必须与 ' + kind + ' 图形一致');
  });
  assert.ok(/\.side-dot svg\s*\{/.test(css),
    '状态图形需要用 SVG 填入圆圈');
  assert.ok(app.indexOf('STATUS_SVG') >= 0
    && app.indexOf('M5.5 5.5l5 5') >= 0,
  '五种状态内部符号必须由 SVG 路径绘制');

  assert.ok(html.indexOf('side-legend') < 0, '导航下方的状态标注示例应已清理');
  assert.ok(html.indexOf('WorkBuddy AI（国际）') >= 0,
    '模块导航应显示 WorkBuddy AI（国际）');
  assert.ok(/\.side-event-text\s*\{[^}]*min-height:\s*2\.7em/.test(css),
    '状态文案必须统一预留两行高度');
  assert.ok(/\.side-event-text\s*\{[^}]*transition:\s*opacity/.test(css),
    '状态文案变化需要透明度过渡');
  assert.ok(app.indexOf('side-event-ghost') >= 0
    && app.indexOf('animateSideHintSwap') >= 0,
  '状态文案切换必须实现渐隐渐显');
}

function main() {
  const tests = [
    testNotInstalledIsNotGreen,
    testInstalledNotRunningKeepsGreen,
    testInstalledNotLoggedInIsWarn,
    testEnvTokenWithoutDesktopIsGreen,
    testQoderSidebarShowsUninstalled,
    testQoderNotLoggedInShowsReason,
    testTraeUninstalledIsOff,
    testWorkbuddyUninstalledIsOff,
    testUnknownDesktopFallsBackToAuth,
    testFiveStatusGlyphs,
    testViewDetailsIsNotSignedIn,
    testMismatchedStatusFallsBackToException,
    testWbaiSidebarBaseStates,
    testWbaiMultiAccountSidebarStates,
    testDesktopRunningOverridesMissing,
    testMinimaxAuthEvidenceOverridesAbsent,
    testMinimaxRenderOverwritesAbsent,
    testDoubaoRenderOverwritesAbsent,
    testLegendMatchesDotColors,
  ];
  tests.forEach((fn) => {
    fn();
    console.log('  ok  ' + fn.name);
  });
  console.log('状态点回归测试通过（' + tests.length + ' 项）');
}

main();
