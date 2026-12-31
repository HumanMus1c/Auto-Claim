# Auto-Claim 图形控制台

> 给 `signin.py`、`qoder_signin.py`、`trae_signin.py`、`minimax_signin.py` 和 `doubao_signin.py` 配一个本地图形界面：单文件 exe、无终端窗口、与脚本同级分发。
>
> 代码位于 `dashboard/webview/`，产物 `Auto-Claim-dashboard.exe` 落在仓库根目录（与五个签到脚本并排）。

## 目标与边界

控制台只是**外壳**，不复制签到逻辑：

- WorkBuddy 的所有网络请求、凭据解密、请求头构造都复用 `signin.py` 自己的函数；只在其 `run_doctor()` 中增加脱敏账号摘要，供账号卡片展示，不改变登录、签到和领取路径。
- Qoder CN 通过路径加载 `qoder_signin.py`；只在其 `run_doctor()` 中增加脱敏账号摘要，它只读取 Qoder 桌面端登录态，不接触 WorkBuddy 凭据。
- Trae 通过路径加载 `trae_signin.py`；后端移植自 TraeTools，只使用 Python 标准库，账号和签到历史独立存放。
- MiniMax Code 通过路径加载 `minimax_signin.py`；复用桌面端 OAuth 凭据续期、签到面板与 `credit/details` 账本复核，不另写签到协议。
- 豆包通过路径加载 `doubao_signin.py`；复用其本机 Cookie 读取 / 解密、DPAPI 加密多账号库与签到接口封装，控制台只做展示、导入与账号管理桥接。
- 只调用脚本已经存在的命令入口，不新增接口。
- WorkBuddy 操作栏只暴露三个动作（`status` / `claim` / `growth`）；`auto` / `all` 保留命令行能力，但不在栏里出现。`silent*` 系列只写日志文件、stdout 为空，对界面无意义，因此也不出现。
- `doctor` 保留后端能力但不设独立按钮：启动时自动跑一次，用于填充「凭据格式」卡片和 WorkBuddy 账号卡片；账号卡片内提供「刷新账号」重新执行。
- Qoder 的 `status` / `doctor` / `auto` 都在控制台内调用；`status` 与 `doctor` 是只读查询，`auto` 才真实领取。
- Trae 的账号读取、签到历史与用量展示复用 `trae_signin.py`；`monitor()` 只读本地数据，`run_auto()` / `run_usage()` 才联网。
- MiniMax 页的 `minimax_monitor()` 只读本地凭据并查询签到面板 / 积分账本（必要时续期 token）；`minimax_claim()` 才真实领取并用账本复核。
- 豆包页的 `doubao_monitor()` 只读本地账号库与本机登录态；`doubao_claim()` 才真实签到；`doubao_import()` / `doubao_account_action()` 只改本地账号库。

## 技术选型

| 方案 | 结论 |
|---|---|
| PyGui / pyfltk / DPG / Kivy | **放弃**。中文渲染存在字形缺失与 GBK 标题乱码，反复尝试未彻底解决 |
| Tauri | 放弃。本机没有 Rust 工具链 |
| **pywebview + 系统 WebView2** | **采用**。渲染交给 WebView2，中文字体问题从根上消失，且不需要前端构建步骤 |

两个必须注意的点：

1. **`webview.start(gui="edgechromium")` 不能省。** pywebview 6.2.1 在本机自动探测后端会失败（`webview.guilib` 始终为 `None`），表现为静默挂起：不建窗口、不报错。
2. **`create_window()` 没有 `icon` 参数**，图标属于 `webview.start(icon=...)`。

## 界面结构

左侧是固定侧边栏，顶部仍为全局顶栏：

1. **侧边栏** —— 在「WorkBuddy」「WorkBuddy AI（国际）」「Qoder CN」「Trae」「MiniMax Code」「豆包」六个监控页之间切换，记住上次选择（`localStorage` 的 `wbPage`）；支持右键确认最小化到侧边栏底部，其它行为与既有页面一致。每个模块名下方用同一行展示 16px 状态图形与该模块的最新重要事件（如「今天已签到，成功领取100积分！」「签到失败，查看日志原因。」「未安装」「未登录」「异常」），文字颜色与图形颜色一致。状态文案统一预留两行高度，避免切换时侧边栏高度跳动；任意状态信息变化都先渐隐旧文案、再渐显新文案。五种状态：绿圈对勾「签到成功」、灰圈横线「未登录」、灰空圈「未安装」、红圈叉号「签到失败」、蓝圈感叹号「异常」；未知状态或图形与文案不匹配时强制回退为蓝圈感叹号 +「异常！请查看日志！」。「未安装」由后端探测本机桌面端（目录 / 启动器 / 卸载表 + 进程）判定，卸载后残留的凭据不会被画成绿色。Qoder 若显式配置了 `QODER_TOKEN`，没有桌面端也算可用；MiniMax / 豆包也支持环境变量凭据，不依赖桌面端目录。
2. 顶栏 —— 环境信息（Python 版本、平台、`signin.py` 定位结果）+ 主题切换

WorkBuddy 页自上而下：

1. 4 张指标卡 —— 今日积分 / 连签天数 / 总积分 / 凭据格式
2. 操作按钮 —— 依次为「刷新监控」（只读）、「签到」和「成长中心」（真实写操作，二次确认）；签到完成后自动补一次只读 `status` 刷新指标与本月日历。主按钮 hover 加深而非变白
3. 账号 —— 与 Trae / Qoder / MiniMax / 豆包共用的账号卡片网格；展示 WorkBuddy 本机账号的 UIN / UID 掩码、域名、状态、凭据格式和签到指标；标题栏提供「导入账号」（重新读取本机凭据，悬停提示「重新导入账号并刷新凭据」）与「刷新账号」，卡片操作有「签到」（`claim` + `status`，二次确认，今日已签到时变为「已签到」并禁用）、「刷新」（`doctor` + `status`）和「查询签到」（仅 `status`）。WorkBuddy 账号来自本机客户端登录态，没有应用侧账号库，因此 Trae 的编辑 / 换设备 / 停用 / 删除不适用
4. 计划任务 —— 两个 Windows 计划任务的安装 / 启用 / 运行状态，以及安装、启停、立即运行、卸载操作
5. 成长中心 —— 独立整行，上方是 Buddy 旅行 / 补登 / 连登兑换 / 抽奖 / Buddy 盲盒概览卡，下方是云端任务，按「未完成 / 已完成」分页签，带 `当前/目标` 进度；**始终完整展开，不设列表内滚动**（窗口放不下时整页滚动）
6. 签到状态 + 当月日历 —— 同一行
7. 日志 —— 整行收尾，按级别着色带图标，支持一键复制

Qoder CN 页自上而下：

1. 4 张指标卡 —— 可领取 Credits / 本周期状态 / 登录态 / 计划任务
2. 操作按钮 —— 「刷新监控」（只读）和「领取今日 Credits」（真实写操作，二次确认）
3. 账号 —— 与 Trae / WorkBuddy / MiniMax / 豆包共用的账号卡片；展示 Qoder CN 头像、昵称、UID、掩码手机 / 邮箱、国内区域标记、令牌到期、设备与可领取 Credits；标题栏提供「导入账号」（重新读取本机凭据，悬停提示「重新导入账号并刷新凭据」）与「刷新账号」，卡片操作有「签到」（`qoder_claim` → `auto`，二次确认，本周期已领取后变为「已签到」并禁用）和「刷新」（`status` + `doctor`）。Qoder 凭据与设备标识来自本机 CN 客户端，没有应用侧账号库，因此编辑 / 换设备 / 停用 / 删除不适用
4. 计划任务 —— `QoderDailyCredits` 的安装 / 启用 / 运行状态与操作，独立于 WorkBuddy 两个任务
5. 活动与领取状态 + 登录态与设备 —— 同一行；左侧列出活动 key、Credits、领取状态和领取窗口，右侧显示账号目录、令牌来源 / 到期、设备标识与设备组件
6. Qoder 日志 —— 读取 `qoder_signin.log` 末尾内容；手动领取结果也会补写进去

Trae 页自上而下：

1. 4 张指标卡 —— 今日获得 / 剩余积分 / 签到账号 / 计划任务；剩余积分显示整数，悬停显示完整值
2. 操作按钮 —— 「刷新监控」（只读）、「一键签到」（真实写操作，二次确认）、「设置」
3. 账号列表 —— 与 Qoder / WorkBuddy / MiniMax / 豆包共用同一套账号卡片；标题栏提供「导入账号」「添加账号」「刷新状态」，其中导入账号悬停提示「重新导入账号并刷新凭据」；每个账号显示头像、备注、来源、**国内 / 国际区域徽标**、签到状态、剩余积分与掩码后的设备号；可单独签到、刷新、设为主号、编辑、换设备、启停、删除
4. 计划任务 —— `TraeDailyCheckin` 的安装 / 启用 / 运行状态与操作，独立于 WorkBuddy 和 Qoder；直接放在账号卡片下方
5. 签到状态 + 本月日历 —— 同一行，均以主号为准
6. 用量统计 —— 选择 1 / 7 / 30 / 90 天，展示积分、Token、缓存命中、按模型汇总、逐会话明细与即将过期积分
7. 签到历史 —— 读取 SQLite，显示日期、账号、积分与会员标记
8. Trae 日志 —— 读取 `trae_signin.log` 末尾内容

MiniMax Code 页自上而下：

1. 4 张指标卡 —— 今日状态 / 今日积分 / 可用积分 / 计划任务
2. 操作按钮 —— 「刷新监控」（只读）和「领取今日积分」（真实写操作，二次确认；领取后用积分账本复核是否入账）
3. 账号与登录态 —— 与其它页面共用的单账号卡片；展示来源、区域 / 环境、凭据格式（OAuth / 旧版 JWT）、令牌到期、凭据路径、是否可自动续期与签到指标；没有应用侧多账号库，不提供编辑 / 删除
4. 计划任务 —— `MinimaxDailyCheckin` 的安装 / 启用 / 运行状态与操作，独立于其它任务
5. 一周签到面板 + 登录态与凭据 —— 同一行；左侧按天列基础 / 奖励积分与领取状态，右侧显示凭据来源、区域 / 环境、格式、到期、路径与最近检测
6. MiniMax 日志 —— 读取 `minimax_signin.log` 末尾内容；手动操作结果也会补写

豆包页自上而下：

1. 4 张指标卡 —— 今日签到 / 今日获得 / 连签天数 / 计划任务
2. 操作按钮 —— 「刷新监控」（只读）、「一键签到」（真实写操作，二次确认；已签 / 无任务自动跳过）、「从本机导入」与「添加账号」
3. 账号 —— 多账号卡片网格；展示来源、会话是否有效、签到状态、连签天数、今日奖励、累计额度与账号 ID；已保存账号可改名或二次确认删除
4. 计划任务 —— `DoubaoDailyCheckin` 的安装 / 启用 / 运行状态与操作，独立于其它任务
5. 签到详情 + 状态摘要 —— 同一行；左侧逐账号显示签到状态、说明和现有任务类型，右侧汇总今日签到、今日获得、连续签到、账号数、本机登录态与最近查询
6. 豆包日志 —— 读取 `doubao_signin.log` 末尾内容；手动操作结果也会补写

添加 / 编辑账号使用模态框：Trae 凭据支持 Cloud-IDE-JWT Token 或 `X-Cloudide-Session` 会话 Cookie，两者同时提供时优先 Token；备注名、会员标记和启用自动签到都是本地字段。豆包添加账号需粘贴含 `sessionid` 的 Cookie，可选备注名与设备标识，Cookie / 设备标识不会回显；重命名只改备注名。Trae 设置模态框保存自动签到时间、账号间隔、默认用量天数和飞书 Webhook；Webhook 不回显，可单独清除。

除运行日志外，各面板标题栏右上角都提供「刷新」按钮。Qoder / Trae / MiniMax Code / 豆包 的账号、活动与本地历史在启动后由浏览器空闲时段自动异步预取，不需要先切页；切回页面时若数据超过 1 分钟会静默补拉，之后由手动刷新和计划任务状态轮询更新。WorkBuddy 页按区块懒加载——指标卡 / 成长中心 / 计划任务分别在自己的区块进入视口（含 240px 预取边距）时才发起查询，启动阶段只渲染 `bootstrap()` 带回的缓存。

外观细节：

- **跟随系统主题与强调色**：`dashboard/win_theme.py` 读注册表 `HKCU\Software\Microsoft\Windows\DWM\ColorizationColor`；强调色按比例调整明度，避免嵌套元素上使用 CSS `filter` 产生副作用。系统主题在**创建窗口之前**探测，原生窗口背景色与首帧图标直接匹配；页面内联脚本在样式表之前按本地选择或 `prefers-color-scheme` 上色，不等待 pywebview bridge，深色桌面启动不再先闪白约 1 秒。
- **先就绪再显示**：窗口以 `hidden=True` 创建，等 pywebview 的 `_pywebviewready`（兜底 `loaded`，再兜底 5 秒定时器）触发后才 `show()`。实测 `webview.start()` 到页面 loaded 固定要 1.9~2.1 秒，与页面资源多少无关（只有骨架的空页面也一样），所以启动时那段空白是 WebView2 初始化，不是界面内容太重；懒加载数据也缩短不了它。隐藏窗口只是把「先出现空白窗口、再刷出内容」换成「页面画好后再出现」，首次可见时已经有完整的骨架和缓存数据。
- **主题切换**：顶栏按钮点开三选项菜单——「跟随系统 / 浅色 / 深色」。默认跟随系统；手动选择会记在 `localStorage` 的 `wbTheme` 里，系统主题变化时不再覆盖手动选择。`prefers-color-scheme` 变化与 `win_icon` 的原生主题推送共同负责运行期同步。
- **图标自动反色**：界面内的纯线条 SVG 取 `currentColor`，只需设置容器的 `color`；窗口、任务栏和托盘图标由 `dashboard/win_icon.py` 根据 `AppsUseLightTheme` 在 `icon_light.ico`（深色线条）与 `icon_dark.ico`（浅色线条）之间切换，后台每 2 秒轮询一次，系统主题一变就同步。exe 静态图标 `icon.ico` 用深底白线，因为资源管理器不会替文件图标自动反色。几何与三套 ICO 由 `assets/make_icon.py`（Pillow）生成。
- **托盘后台运行**：关闭窗口只是隐藏到托盘（进程与图标继续存活），左键点图标恢复窗口，右键菜单「打开控制台 / 退出」；只有「退出」才真正结束进程。右键菜单跟随系统深/浅色自动切换（通过 `uxtheme` 的 `SetPreferredAppMode` / `FlushMenuThemes`，按 `win_theme` 探测结果强制深色或浅色）。`win_icon.TrayIcon` 通过 `Shell_NotifyIcon` 创建，资源管理器重启后会在 `TaskbarCreated` 消息中自动重新注册。设 `WORKBUDDY_TRAY=0` 可临时关闭托盘（关窗即退出）。
- **标题栏**：`dashboard/win_title.py` 用 Win32 API 设置 Unicode 标题，绕开早期编码问题。

## 数据流

```text
前端  window.pywebview.api.<method>()   ──►  Api 方法
后端  _push(kind, payload)              ──►  window.__onBackend(kind, data)
```

启动顺序：

1. 窗口以隐藏状态创建；`bootstrap()` 返回环境信息与上次缓存结果（含 `growth.json` 快照），界面先用缓存填充卡片，避免开场一片「—」
2. 页面首帧就绪后显示窗口（见上文「先就绪再显示」）
3. 各区块按可见性懒加载：指标卡区块进入视口时自动执行 `status`，随后 `doctor`；成长中心区块进入视口时静默拉取成长中心；计划任务区块进入视口时才查询计划任务。`status` / `doctor` 与 `growth` 共用后端 `signin` 锁，因此成长中心会等签到查询跑完再发起
4. `auto` / `growth` 执行完成后仍会自动重拉一次成长中心
5. Qoder 数据在启动后由 `requestIdleCallback`（旧版 WebView2 兜底为定时器）异步预取，调用 `qoder_monitor()` 读取活动与登录态；切回页面时若缓存超过 1 分钟会静默补拉，点击「刷新监控」或领取完成后也会刷新
6. Trae 数据同样在启动后异步预取，调用 `trae_monitor()` 读取本地账号、历史、用量与日志；只有「一键签到」「刷新状态」「同步用量」「导入账号」才会进入后台任务
7. MiniMax Code 数据在启动后异步预取，调用 `minimax_monitor()` 读取签到面板、积分账本与登录态；「领取今日积分」才进入后台写任务，完成后通过 `minimax_log` / `minimax_done` 推送结果
8. 豆包数据在启动后异步预取，调用 `doubao_monitor()` 读取本地账号库、签到状态与登录态检测；「一键签到」与账号增删改在后台执行，完成后通过 `doubao_log` / `doubao_done` 等事件推送结果
9. 停在 Qoder / Trae / MiniMax / 豆包页或窗口最小化 / 隐藏时跳过无意义的计划任务状态轮询；切回 WorkBuddy 页会重新判定未加载区块的可见性

懒加载按数据源分区而不是一张卡一个请求：顶部四张卡共用同一次 `status` / `doctor` 查询，成长中心的概览卡与任务列表共用 `growth`，拆开只会增加往返和后端锁竞争。Qoder / Trae / MiniMax / 豆包 的启动预取按页错开 1 秒，避免多个网络 / PowerShell 查询同时起跑。它只是把非首屏的查询推迟，并不会缩短 WebView2 的初始化时间；如果窗口高度足够、区块本来就在视口内，行为与启动即查询一致。

只有 `status` / `auto` / `claim` / `all` 完成后会更新顶部指标卡与签到详情；`growth` 的结果是另一套字段，只刷新成长中心，不会覆盖已有签到数据。失败或异常命令如果没有返回签到字段，也会保留上一次的显示值。

Qoder 的 `qoder_monitor()` 依次执行 `status`（查询活动）与 `doctor`（离线检查登录态），返回 `status` / `doctor` / 日志快照；手动领取由 `qoder_claim()` 启动后台线程，执行完成后通过 `qoder_log` 和 `qoder_done` 事件推送结果。两条链路都不读写 WorkBuddy 的缓存或锁。

Trae 的 `trae_monitor()` 不联网：它读取 `accounts.json`、`checkin.db`、最近用量快照与日志，并返回 `accounts` / `active_id` / `settings` / `history` / `usage` / `clients` / `doctor` / `log`。签到、刷新、用量和导入由 `_start_trae()` 启动后台线程；忙碌时监控接口返回缓存并带 `busy: true`，结果通过 `trae_log` 和 `trae_done` 事件推送。账号公开数据只含 Token / Session 掩码，不返回原文。签到完成后会重新查询状态再写历史，避免把「接口返回成功」误当成实际到账。导入账号时，后端用 Windows CNG 解密 `storage.json` 里的 `iCubeAuthInfo://icube.cloudide`（AES-128-CBC/PKCS#7，明文带 SHA-512 校验），再按 `account_uid` 合并多客户端结果，优先保留 `Trae CN` 的活动账号。

MiniMax 的 `minimax_monitor()` 调用 `minimax_signin.py` 的 `run_doctor()`（离线检查凭据 / 令牌到期）与 `run_status()`（查询签到面板与 `credit/details` 账本），返回 `doctor` / `status` / `desktop` / `log`；状态查询与账本复核都在读取时完成，必要时会先用 refresh token 续期并写回客户端凭据。账号公开数据只含来源、区域 / 环境、格式、到期与路径，不返回 token。`minimax_claim()` 由后台线程执行 `run('auto')`，成功后重新查询状态，结果通过 `minimax_log` / `minimax_done` 推送。`claim` 的最终结论以积分账本是否出现北京时间今日入账为准：账本读不到时保留接口结论，不判失败；明确读到今日无入账则判失败，交给后续计划任务补领。

豆包的 `doubao_monitor()` 读取本地账号库（`accounts.json`）与本机登录态检测结果，并调用 `run_status()` 查询每个账号的签到状态，返回 `status` / `doctor` / `accounts` / `log` / `desktop` 等；没有保存账号时会临时读取本机 Cookie 库（不落盘）。账号列表只含 ID、备注、来源、是否含会话等元数据，不返回 Cookie / seed 原文。`doubao_claim()` 由后台线程执行 `run('auto')`，结果通过 `doubao_log` / `doubao_done` 推送；`doubao_import()` 调用 `import_local()` 把本机浏览器 / 客户端登录态写入多账号库；`doubao_account_action()` 处理 `add` / `rename` / `remove`，错误以 `{label, error, code}` 结构呈现，Cookie 密文与设备标识不会出现在公开返回值里。

成长中心走 `GET /v2/activity/growth/{tasks,buddy/travel/status,streak,heatmap,redeem/summary,lottery/chances,energy,buddy/quota}`，认证链路直接复用 `signin.py` 的 `find_auth_file` / `resolve_session` / `build_headers` / `get`，不另写一份 crypto。所有请求都是 GET；只有 `run('auto' / 'growth')` 会触发写操作。

每次拉取会与 `%LOCALAPPDATA%\Auto-Claim\dashboard\growth.json` 里的上次快照比较：

- 任务新增/移除、状态或进度变化
- Buddy 旅行状态、地点、今日名额
- 连签天数、补登卡余额、可补断签日期
- 连登兑换各档位状态
- 抽奖机会、能量、Buddy 盲盒是否可开、能量单价

有变化时逐条写进 `run.log`，同时推送到界面运行日志；`auto` / `growth` 执行完成后也会自动比较并记录，方便确认脚本到底改变了哪些数据。单次拉取部分接口失败时不会覆盖快照、也不会误报数据消失。

### 并发约束

`signin.py` 用模块级全局变量记录本轮时间预算（`_started_at` / `_budget_seconds`），并发进入会互相干扰。因此：

- 所有进入 `signin` 的路径共用一把模块级 `_SIGNIN_LOCK`。
- `tasks()` / `growth()` 用**非阻塞**加锁：`auto` 可能跑几分钟，拿数据时干等会让界面像卡死，拿不到就快速返回「有命令正在执行」。

Qoder 使用独立的 `_QODER_LOCK`，与 WorkBuddy 的 `_SIGNIN_LOCK` 互不等待。`qoder_signin.py` 也靠模块级 `_started_at` 记时间预算，所以每次调用前都会重置；它只用 `emit()` 输出，控制台在调用期间临时替换 `emit()` 来捕获 JSON，**不重定向 `sys.stdout`**——否则两个后台线程会互相截走输出。`ALREADY` / `INACTIVE` 原本会走 quiet 分支不打印，现在也一并捕获，页面能显示真实领取结果。

Trae 同样使用独立的 `_TRAE_LOCK` 和 `_trae_busy` 状态。`trae_signin.py` 的 `_started_at` 在每次进入控制台任务前重置；后台线程不会与 WorkBuddy / Qoder 争锁。计划任务状态轮询由 `trae_service_status()` 单独负责，使用 `TraeDailyCheckin` 一个任务清单。

MiniMax 使用独立的 `_MINIMAX_LOCK`，豆包使用独立的 `_DOUBAO_LOCK`，各自有独立的忙碌标记与日志，互不等待，也不与 WorkBuddy / Qoder / Trae 争锁。两者在控制台内调用前都会重置模块的 `_started_at` 时间预算，并在调用期间临时替换模块的 `emit()` 捕获单行 JSON（不重定向 `sys.stdout`，避免并发线程互相截走输出），调用结束立即恢复；`run_doctor` / `run_status` / `run` / `main` 等入口与命令行完全一致。计划任务状态轮询分别由 `minimax_service_status()` / `doubao_service_status()` 负责，只操作各自的一个任务。

## 计划任务（Windows 任务计划程序）

控制台把后台签到注册成两个 Windows 计划任务，与 `install-windows.ps1` 创建的任务同名、套用同一套随机化规则：

| 任务 | 频率 | 内容 |
|---|---|---|
| `WorkBuddyAutoSignin` | 每天 7 次（基准 00:05 / 03:00 / 07:00 / 11:00 / 15:00 / 19:00 / 23:00，各随机延后最多 15 分钟）+ 空闲补跑 | 签到 + 成长中心 |
| `WorkBuddyGrowthPoll` | 每天 6 次（基准 01/05/09/13/17/21 点，各前后浮动 15 分钟）+ 空闲补跑 | 补签（未签才签）+ 成长中心全套 |

触发时刻由 `dashboard/schedule_jitter.py` 生成：系统时钟纳秒位、开机至今的分钟数、epoch 与 uptime 各自的 10 分钟边界序号三层叠加后过 BLAKE2b，落到 ±15 分钟窗口内。任务每次跑完由 `win_service.reshuffle()` 重排——只重抽「今天已经过去」的点，未到的点保留；去重只在同一个进程内做，跨进程不冷却（否则手动运行一次就会锁住第二天的时刻）。偏移始终锚定配置里的基准点（存在 `schedule-jitter.json`），不在上一次结果上叠加，否则误差会逐日滚雪球。面板的 `when` 是从任务里回读的真实时刻（前两个，悬停看完整列表），不是常量。

每个任务还并排挂着一条空闲触发器（`MSFT_TaskIdleTrigger`）：系统判定空闲就跑一次，兜住「睡了一整天 / 断电重启后整组随机时刻全被跳过」。Windows 8 以后由系统电源子系统按「4 分钟无键鼠输入 + CPU/磁盘至少 80% 时间空闲」判定，内存与电源功率不参与，`IdleDuration` 字段已弃用。这次运行结束后会读取当前电源方案的睡眠/休眠倒计时，在「现在」到「截止前 10 分钟」之间随机排 2 个一次性触发器（当次 + 2 次 = 3 次），最后一个点严格不靠近睡眠截止；用户中途回来则剩余点跳过，窗口太窄时自动少排。普通空闲触发仍受 30 分钟成功冷却约束，计划点按窗口执行。重排时会检查任务里有没有这条触发器，缺了就顺手补上，旧任务不需要重新安装。

面板显示每个任务的状态（就绪 / 运行中 / 已停用）、上次运行时间、上次结果和下次运行时间，并读取 `signin.log` 的最后一行作为最近活动。状态在空闲时每 3 分钟静默刷新一次，任务运行中每 20 秒刷新一次；执行操作后立即刷新。每次刷新都要起一次 PowerShell，所以前台停在 Qoder / Trae / MiniMax / 豆包页或窗口不可见时会跳过本轮，不做无用查询。

操作按钮：

- **安装 / 修复**：注册或更新两个任务。注册使用当前 Windows 账号、`Interactive`、`Limited` 权限，与手工安装脚本一致；需要二次确认；新版会写入 `Priority=5`（正常），避免任务以 `BELOW_NORMAL_PRIORITY_CLASS` 启动并让拉起的客户端继承降权。
- **同步后更新**：代码更新不会自动改已注册的任务。其它机器 `git pull` 后如何检查优先级、重建 exe 并更新任务，见 [同步代码后如何更新计划任务](scheduled-task-update.md)。
- **启用 / 停用**：保留任务定义，只切换是否按计划自动运行。
- **立即运行**：只启动第一个可运行的任务（优先 `WorkBuddyAutoSignin`），避免两个任务同时进入签到 / 成长中心。
- **停止**：结束正在运行的任务。
- **卸载**：删除两个任务；需要二次确认。

计划任务执行的命令：

- 打包运行时：`Auto-Claim-dashboard.exe --service silent` / `--service silent-poll`。这样任务不依赖系统 Python，也不需要打开控制台窗口。
- 源码运行时：`pythonw.exe dashboard/webview/app.py --service silent`。`_service_runner()` 会优先找 `python.exe` 同目录的 `pythonw.exe`，避免弹出控制台。

`--service` 分支不创建 WebView2，也不触发单实例锁；它直接调用 `Api._invoke()`，最终仍然走 `signin.py` 的 `_run()`。因此计划任务和手工执行使用同一套签到逻辑。

计划任务**不会为了探测「今日是否已签到」而拉起桌面端**：探测只用本地凭据 + HTTP，已签到时全程零拉起。领取接口同样不需要前端，凭据解密失败只报错、不拉起重试。默认全程不拉起桌面端；确实需要托盘图标时显式设置 `AUTO_CLAIM_LAUNCH_CLIENT=1`，才会在确认未签、即将领取时按需拉起（每轮最多一次），按环境变量 / 注册表 / 常见安装目录定位可执行文件并隐藏窗口。手工操作（`auto` / `status` / `doctor` 等）永远不拉起；客户端缺失或启动失败只跳过，不影响签到。

> 若「安装 / 修复」报 `0x80070005`（拒绝访问），用登录 WorkBuddy 的同一账号以管理员身份启动控制台后再安装。提权只用于注册任务，任务本身仍以普通权限运行。

### 失败自愈（各独立任务共用）

计划任务在后台跑，失败时没人看得见——日志里躺着「没有会话 Cookie 可续期，请重新导入本机登录态」，用户不会主动去翻。所以失败后按固定顺序处理：

1. 把失败原文写进 `%LOCALAPPDATA%\Auto-Claim\dashboard\service-alert.json`（原子替换，界面不会读到半截 JSON）；
2. 托盘化唤起控制台：默认关闭，整条自愈链路留在计划任务的 silent 进程里。显式设置 `WORKBUDDY_SURFACE_CONSOLE=1` 后，失败才以 `--tray` 启动控制台（无窗口、无终端、不抢焦点，6 小时冷却）；已有实例（窗口态或托盘态）直接跳过，不重复拉起；
3. 重新导入本机登录态：WorkBuddy / Qoder 重读凭据文件，Trae 执行 `import_local()` 扫描客户端目录，MiniMax 执行 `run_doctor()` 重新探测凭据来源，豆包执行 `import_local()` 扫描本机 Cookie 库；
4. 用任务剩余时间预算重试一次（首轮耗时 + 重试必须落在 `ExecutionTimeLimit` 内），结果回写记录；
5. 重试成功时退出码归零，任务计划程序里显示成功；否则保留原始退出码并留下可读原因。

控制台在对应模块（WorkBuddy / Qoder / Trae / MiniMax / 豆包）的「计划任务」区块原样展示失败原文、重新导入结果和重试结论，并提供「重新导入并重试 / 知道了」两个按钮。提示随 `bootstrap()` 一起下发，之后每 20 秒读一次本地 JSON——读文件比每次起 PowerShell 便宜得多。

提示按当前状态分级，而不是一律红色：重试已成功恢复的显示为 `info`；当天失败、后续计划点仍会自动重试的显示为 `warn`；跨日仍未恢复的才保留红色 `err`。后续任意一轮计划任务成功（含签到成功、仅附加任务降级）都会自动清除该模块的旧失败记录，避免几天前的瞬时失败一直挂在卡片上；空闲冷却挡下的重试也不会再被误记成「已自动恢复」。

签到流程完全交予计划任务：控制台默认不会因为任务失败被主动唤起。显式设置 `WORKBUDDY_SURFACE_CONSOLE=1` 后，失败时只进托盘不弹窗；点托盘图标才开窗。`--tray` 模式不启动 UI 看门狗，窗口事件与图标由托盘线程单独接管。旧配置 `WORKBUDDY_NO_SURFACE=1` 仍然有效。其余步骤照常执行。

### QoderDailyCredits（独立任务）

Qoder 页的「计划任务」卡片只操作 `QoderDailyCredits` 一个任务，不会安装、启停或卸载 WorkBuddy 的两个任务。触发点与 `install-qoder-windows.ps1` 一致：按 UTC+8 每天 10:00 活动刷新，主触发点晚 5 分钟，再按 0/1/3/5/7/9/11/13 小时排八个点（间隔 1~2 小时），换算成本机时间后依次为 10:05、11:05、13:05、15:05、17:05、19:05、21:05、23:05（以 UTC+8 为例）。任务动作固定为：

```text
pythonw.exe <qoder_signin.py 的绝对路径> silent
```

- **安装 / 修复**：由 `win_service.install_qoder()` 直接注册任务，自动查找 `pythonw.exe`（当前解释器同目录、`PATH`、常见 Python 安装目录），注册后回读任务名和下次运行时间；需要二次确认。
- **启用 / 停用 / 立即运行 / 停止 / 卸载**：与 WorkBuddy 任务共用同一套 PowerShell 操作封装，但任务清单只有 `QoderDailyCredits`。
- **状态刷新**：任务运行中每 20 秒、空闲时每 180 秒读取一次状态，并显示 `qoder_signin.log` 最后一行。
- **手动领取**：调用 `qoder_signin.py auto`，不依赖计划任务；结果同时写入 Qoder 页日志和 `qoder_signin.log`，刷新后仍可追溯。

Qoder 任务优先用系统 `pythonw.exe`，找不到时退回控制台 exe 的 `--qoder-service`（exe 内已打包解释器），两者都与手工执行 `python qoder_signin.py silent` 等价。

### TraeDailyCheckin（独立任务）

Trae 页的「计划任务」卡片只操作 `TraeDailyCheckin`。默认以本地时间 08:05 为主触发点，再按 +1 / +3 / +5 / +7 / +9 / +11 / +13 小时补跑七次（一天 8 个点，间隔 1~2 小时），覆盖漏签、睡眠唤醒和短暂断网；主时间可在 Trae 设置里修改，修改后需重新「安装 / 修复」才会写入任务。任务动作固定为：

```text
pythonw.exe <trae_signin.py 的绝对路径> silent
```

- **安装 / 修复**：`win_service.install_trae()` 注册或更新任务，使用 `StartWhenAvailable`，执行时限 10 分钟；注册后回读任务与下次运行时间。需要二次确认。
- **启用 / 停用 / 立即运行 / 停止 / 卸载**：复用同一套 PowerShell 操作封装，但任务清单只有 `TraeDailyCheckin`。
- **状态刷新**：任务运行中每 20 秒、空闲时每 180 秒读取一次状态，并显示 `trae_signin.log` 最后一行。
- **手动签到**：调用 `trae_signin.py auto`，不依赖计划任务，结果同时写入 Trae 页日志和 `trae_signin.log`。

与 Qoder 一样，Trae 优先使用系统 `pythonw.exe`，找不到时退回 `--trae-service`（控制台 exe 自身）。

### MinimaxDailyCheckin（独立任务）

MiniMax Code 页的「计划任务」卡片只操作 `MinimaxDailyCheckin`。默认本地时间 08:05 为主触发点，再按 +1 / +3 / +5 / +7 / +9 / +11 / +13 小时补跑七次（一天 8 个点，间隔 1~2 小时），带 `StartWhenAvailable`、空闲补跑与登录 / 解锁兜底，执行时限 9 分钟。任务动作固定为：

```text
pythonw.exe <minimax_signin.py 的绝对路径> silent
```

- **安装 / 修复**：`win_service.install_minimax()` 注册或更新任务，优先使用系统 `pythonw.exe`，找不到时退回 `--minimax-service`（控制台 exe 自身）。
- **启用 / 停用 / 立即运行 / 停止 / 卸载**：任务清单只有 `MinimaxDailyCheckin`，不影响其它模块。
- **状态刷新**：任务运行中每 20 秒、空闲时每 180 秒读取一次状态，并显示 `minimax_signin.log` 最后一行。
- **手动领取**：调用 `minimax_signin.py auto` 并经积分账本复核，结果同时写入 MiniMax 页日志和 `minimax_signin.log`。

### DoubaoDailyCheckin（独立任务）

豆包页的「计划任务」卡片只操作 `DoubaoDailyCheckin`。默认本地时间 08:10 为主触发点，再按 +1 / +3 / +5 / +7 / +9 / +11 / +13 小时补跑七次（一天 8 个点，间隔 1~2 小时），同样带空闲补跑与登录 / 解锁兜底，执行时限 9 分钟。任务动作固定为：

```text
pythonw.exe <doubao_signin.py 的绝对路径> silent
```

- **安装 / 修复**：`win_service.install_doubao()` 注册或更新任务，优先使用系统 `pythonw.exe`，找不到时退回 `--doubao-service`（控制台 exe 自身）。
- **启用 / 停用 / 立即运行 / 停止 / 卸载**：任务清单只有 `DoubaoDailyCheckin`，不影响其它模块。
- **状态刷新**：任务运行中每 20 秒、空闲时每 180 秒读取一次状态，并显示 `doubao_signin.log` 最后一行。
- **手动签到**：调用 `doubao_signin.py auto`，逐账号签到，已签 / 无任务自动跳过，结果同时写入豆包页日志和 `doubao_signin.log`。

## 单实例与 UI 看门狗

两者都在 `dashboard/win_guard.py`，只依赖 Win32 `ctypes`。

- **单实例**：启动时创建命名互斥量 `Local\WorkBuddyDashboard.SingleInstance`（名称保留旧值，保证升级过渡期新旧进程仍互斥）。第二个实例检测到已有实例（窗口态或托盘态）即安静退出，不创建 WebView2、不抢前台焦点、不弹窗；要打开面板请点托盘图标。`win_guard.instance_running()` 用互斥量 + 进程名判断，托盘态没有窗口也能识别。
- **UI 看门狗**：后台线程每 1 秒检查一次主窗口，同时看三路信号：Windows 自己的 `IsHungAppWindow()`（和任务管理器“未响应”、WER `AppHangB1` 同一套 5 秒判定）、`SendMessageTimeoutW(WM_NULL, 1000ms)`，以及前端每 5 秒一次的 `Api.heartbeat()` 端到端心跳。连续 2 次（约 2–3 秒）判定卡死时，写入所有 Python 线程栈、抓一份原生 minidump，然后 `os._exit(3)`，立即释放 WebView2 子进程和 DirectComposition 表面，避免整个 DWM/任务栏被拖住。

  只看 `WM_NULL` 是不够的：2026-10-20 那次 `AppHangB1` 里 Windows 已判定窗口 idle，旧版看门狗却一次失败都没记录到。现在每次判定正常也会每 2 分钟写一行 `探测正常`，用于区分“真的正常”和“看门狗根本没在跑”。

看门狗刻意不调用 `DestroyWindow`：窗口卡死时销毁操作本身也可能阻塞。自动退出后重新启动即可。调试时可设 `WORKBUDDY_WATCHDOG=0` 关闭。

## 运行时文件

全部落在用户目录，不在程序目录也不在临时解包目录：

```text
%LOCALAPPDATA%\Auto-Claim\dashboard\
├── last_result.json   上次查询结果（下次启动先渲染，再刷新）
├── growth.json        上次成长中心快照（成长中心缓存 + 数据变化比较基线）
├── run.log            历史日志（界面日志区的持久化副本，含成长中心变化）
├── crash.log          Python 与前端 JS 的异常
├── watchdog.log       UI 看门狗日志；探测记录、卡死线程栈
├── dumps\             卡死时抓的原生 minidump（hang-*.dmp，最多保留 3 份）
├── webview2\          WebView2 持久化用户数据（固定一份，保存页面 / 主题 / 最小化布局）
└── trace.log          仅 WORKBUDDY_DEBUG=1 时产生，见下
```

旧版目录 `%LOCALAPPDATA%\WorkBuddyDashboard\` 会在升级后首次启动时自动迁移；迁移失败则继续使用旧目录，下次启动重试。

控制台关闭了 pywebview 的隐私模式（`private_mode=False`），通过 `storage_path` 把 WebView2 用户数据固定到 `webview2\`，让 `localStorage` 中的上次页面、主题与侧边栏最小化状态可以跨重启保留。旧版 pywebview 还会在 `%TEMP%\tmpXXXX\EBWebView` 下按次留下 WebView2 缓存，退出时不会自动回收；升级后如需清理旧缓存，请先确认没有其他 pywebview 程序正在运行。

Qoder 是独立脚本，默认日志 `qoder_signin.log` 落在 `qoder_signin.py` 同目录（源码运行即仓库根目录），不在 `%LOCALAPPDATA%` 下；可用 `QODER_SIGNIN_LOG` 改到别处。打包后同样要求 `qoder_signin.py` 与 exe 并排，和 `signin.py` 的分发方式一致。

Trae 的账号和历史单独放在 `%APPDATA%\Auto-Claim\trae\`：

```text
accounts.json    多账号；Token / Session 在 Windows 上用 DPAPI 加密
checkin.db       签到历史与每日积分快照（SQLite）
```

默认日志 `trae_signin.log` 同样落在脚本同目录，可用 `TRAE_SIGNIN_LOG` 覆盖；`TRAE_DATA_DIR` 可整体迁移数据目录。打包后要求 `trae_signin.py` 与 exe 并排。

MiniMax Code 直接使用客户端 OAuth 凭据，不在应用侧另建账号库：

```text
~/.minimax/auth/<buildEnv>/<region>/mcode-public/
├── auth.json          access token / refresh token / 过期时间（续期时原子写回）
├── auth-state.json    generation / expiresAtMs（与 auth.json 同步写回）
└── auth.lock          与桌面端共用的写锁
```

旧版 `%APPDATA%\MiniMax\minimax-agent-cn-config.json` 与 Local Storage JWT 仅作为兜底只读来源。默认日志 `minimax_signin.log` 落在脚本同目录，可用 `MINIMAX_SIGNIN_LOG` 覆盖；`MINIMAX_DATA_DIR` / `MINIMAX_CODE_DATA_DIR` 可整体迁移数据目录。打包后要求 `minimax_signin.py` 与 exe 并排。

豆包账号库单独放在 `%APPDATA%\Auto-Claim\doubao\`：

```text
accounts.json    多账号；Cookie / 设备标识在 Windows 上用 DPAPI 加密
```

默认日志 `doubao_signin.log` 落在脚本同目录，可用 `DOUBAO_SIGNIN_LOG` 覆盖；`DOUBAO_DATA_DIR` 可整体迁移账号库。打包后要求 `doubao_signin.py` 与 exe 并排。

## 调试开关

```powershell
$env:WORKBUDDY_DEBUG = "1"
.\Auto-Claim-dashboard.exe
```

开启后：

- `_trace()` 在关键节点落盘（`main` 入口、`bootstrap`、`run`、任务条数、模块加载结果）
- `_probe()` 线程在启动数秒后**主动向 DOM 提问**，把页面真实状态写进 `trace.log`：

```json
{"ready":"complete","badge":"就绪","env":"Python 3.13.0 / win32",
 "envSignin":"signin.py 已找到","credit":"100","streak":"17","total":"1700",
 "credType":"sym-v1 加密","todo":"7","done":"9","tasks":7,
 "calSigned":19,"logLines":27,"jsErrors":[]}
```

`readyState` / 标题 / bridge 是否就绪 / 卡片与列表文本，这几项足以区分「页面没加载」「加载了但 JS 报错」「bridge 没通」三种情况——在此之前只能靠盯着窗口猜。

## 环境变量

| 变量 | 作用 |
|---|---|
| `WORKBUDDY_DEMO_SIGNIN` | 直接指定 `signin.py` 路径，优先级最高，跳过所有自动搜索 |
| `WORKBUDDY_QODER_SIGNIN` / `QODER_SIGNIN` | 直接指定 `qoder_signin.py` 路径，跳过自动搜索 |
| `WORKBUDDY_TRAE_SIGNIN` / `TRAE_SIGNIN` | 直接指定 `trae_signin.py` 路径，跳过自动搜索 |
| `QODER_SIGNIN_LOG` | Qoder 日志路径，同时也是监控页读取的日志 |
| `QODER_AUTH_DIR` / `QODER_TOKEN` / `QODER_BASE_URL` | 透传给 `qoder_signin.py`：登录态目录、直接提供令牌、覆盖 API 地址 |
| `TRAE_DATA_DIR` | Trae 账号与签到历史目录，默认 `%APPDATA%\Auto-Claim\trae` |
| `TRAE_SIGNIN_LOG` | Trae 日志路径，同时也是监控页读取的日志 |
| `TRAE_BASE_URL` | 覆盖 Trae API 端点，默认 `https://api.trae.cn` |
| `WORKBUDDY_MINIMAX_SIGNIN` / `MINIMAX_SIGNIN` | 直接指定 `minimax_signin.py` 路径，跳过自动搜索 |
| `WORKBUDDY_DOUBAO_SIGNIN` / `DOUBAO_SIGNIN` | 直接指定 `doubao_signin.py` 路径，跳过自动搜索 |
| `MINIMAX_DATA_DIR` / `MINIMAX_CODE_DATA_DIR` | MiniMax Code 数据目录（默认探测 `~/.minimax`、`~/.mavis`、`~/.minimax-*`） |
| `MINIMAX_AUTH_FILE` | 直接指定 MiniMax `auth.json` 路径 |
| `MINIMAX_TOKEN` / `MINIMAX_REGION` / `MINIMAX_BUILD_ENV` / `MINIMAX_UID` | 透传给 `minimax_signin.py`：直接令牌、区域、环境与旧版用户 ID 提示 |
| `MINIMAX_SIGNIN_LOG` | MiniMax 日志路径，同时也是监控页读取的日志 |
| `DOUBAO_DATA_DIR` | 豆包账号库目录，默认 `%APPDATA%\Auto-Claim\doubao` |
| `DOUBAO_COOKIE` / `DOUBAO_SEED` | 直接提供 Cookie 串（含 `sessionid`）与可选设备标识，优先级高于账号库与本机读取 |
| `DOUBAO_COOKIE_DB` / `DOUBAO_LOCAL_STATE` / `DOUBAO_PROFILE` | 指定 Cookies 库、`Local State` 与配置档（如 `Profile 1`） |
| `DOUBAO_NODE` | macOS Cookie 解密时使用的 Node 可执行文件 |
| `DOUBAO_SIGNIN_LOG` | 豆包日志路径，同时也是监控页读取的日志 |
| `WORKBUDDY_DEBUG` | `1` 时启用上述追踪与探针 |
| `WORKBUDDY_WATCHDOG` | `0` 时关闭 UI 看门狗（仅用于调试） |
| `WORKBUDDY_HANG_DUMP` | `0` 时卡死不抓 minidump（只写线程栈） |
| `WORKBUDDY_DISABLE_GPU` | `1` 时给 WebView2 加 `--disable-gpu`，用于排查 DirectComposition 相关卡死 |
| `WORKBUDDY_INSTANT_WINDOW` | `1` 时恢复「窗口立刻显示」（WebView2 初始化期间会有一段空白底色），默认等首帧就绪后再显示 |
| `WORKBUDDY_TRAY` | `0` 时不创建托盘图标（仅用于调试/截图） |

## 运行方式

```powershell
# 源码运行（无终端窗口）
pythonw.exe dashboard/webview/app.py

# 打包
python dashboard/webview/build_exe.py
```

打包与校验流水线见 [gui-dashboard-packaging.md](gui-dashboard-packaging.md)；
开发过程中踩过的坑与排查方法见 [gui-dashboard-troubleshooting.md](gui-dashboard-troubleshooting.md)；
两次 `AppHangB1` 卡死事件的证据与看门狗改造见
[gui-dashboard-hang-analysis.md](gui-dashboard-hang-analysis.md)。
