<div align="center">

# Auto-Claim

**WorkBuddy 自动签到 · 成长中心 · Qoder CN 每日 100 Credits · Trae 多账号签到 · MiniMax Code · 豆包**

自带 Windows 本地图形控制台 —— 看状态、跑命令、装计划任务，不用再开终端。

[项目官网 · 安装指南](https://88lin.github.io/workbuddy-auto-signin/)

[![License: MIT](https://img.shields.io/badge/License-MIT-8B5CF6?style=flat&logo=opensourceinitiative&logoColor=white)](LICENSE)
[![GUI: Windows](https://img.shields.io/badge/GUI-Windows-0078D4?style=flat&logo=windows&logoColor=white)]()
[![CLI: Win / macOS / Linux](https://img.shields.io/badge/CLI-Win%20%7C%20macOS%20%7C%20Linux-F43F5E?style=flat&logo=linux&logoColor=white)]()
[![Python 3](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white)](https://www.python.org/)
[![Based on upstream](https://img.shields.io/badge/upstream-88lin%2Fworkbuddy--auto--signin-10B981?style=flat&logo=github&logoColor=white)](https://github.com/88lin/workbuddy-auto-signin)

</div>

<p align="center">
  <a href="assets/dashboard.png"><img src="assets/dashboard.png" alt="Auto-Claim 控制台（窗口最大化）" width="100%"></a>
</p>

<p align="center">
  <sub>控制台主界面（窗口最大化）：签到指标卡、计划任务、成长中心、Qoder CN 入口与主题切换。点击图片查看原图；截图不含令牌或账号路径。</sub>
</p>

> 本项目是 [88lin/workbuddy-auto-signin](https://github.com/88lin/workbuddy-auto-signin) 的衍生项目。
>
> 上游提供了 `signin.py`、`qoder_signin.py`、凭据解密、签到 / 成长中心逻辑和系统级定时安装脚本；本项目在其之上新增了 **Windows 桌面控制台 `dashboard/`**，把常用操作、成长中心数据、计划任务和 Qoder CN / Trae / MiniMax Code / 豆包监控收进一个本地窗口。
>
> Trae 后端移植自 [star620/TraeTools](https://github.com/star620/TraeTools)（MIT），并改写为只依赖 Python 标准库的 `trae_signin.py`；本机登录态导入、签到、用量、历史与通知口径与该工具保持一致。
>
> MiniMax Code 参照 [AICivilization/dsh-checkin-all](https://github.com/AICivilization/dsh-checkin-all)（MIT）的协议口径，豆包参照 [AICivilization/dsh-checkin-all](https://github.com/AICivilization/dsh-checkin-all) 与 [tututashu/doubao-auto-checkin](https://github.com/tututashu/doubao-auto-checkin)（MIT）的协议与 Cookie 解密方案，分别写成只依赖 Python 标准库的 `minimax_signin.py` / `doubao_signin.py`。
>
> 签到核心逻辑保持上游实现；控制台复用其认证与请求函数，不另写签到 / 领取逻辑，也不修改接口协议。

---

## 🎯 项目定位

| 能力 | 上游脚本 | Auto-Claim |
|---|---|---|
| WorkBuddy 每日签到 | ✅ | ✅ 复用上游逻辑 |
| 成长中心全套操作 | ✅ | ✅ 复用，并提供可视化面板 |
| Qoder CN 每日 100 Credits | ✅ | ✅ 复用，并提供独立监控页 |
| Trae 多账号签到 / 用量 | TraeTools | ✅ 移植后端，并提供独立监控页 |
| MiniMax Code 每日签到积分 | dsh-checkin-all | ✅ 独立脚本 + 账本复核 + 监控页 |
| 豆包「天天领额度」多账号签到 | dsh-checkin-all / doubao-auto-checkin | ✅ 独立脚本 + 本机 Cookie 导入 + 多账号库 + 监控页 |
| Windows 图形控制台 | — | ✅ 单文件 exe，无终端窗口 |
| 计划任务图形管理 | 安装脚本 | ✅ 安装 / 启停 / 立即运行 / 停止 / 卸载 |
| 成长中心数据浏览 | JSON / 日志 | ✅ 概览卡 + 任务分页 + 进度 |
| 系统主题 / 托盘 / 单实例 | — | ✅ |
| UI 卡死看门狗 | — | ✅ 线程栈 + minidump |
| 打包后自校验 | — | ✅ 源码 / 资源双重核对 |

控制台不新增对服务端的私有接口：

- **写操作**只通过脚本已有的命令入口执行：WorkBuddy 的 `status` / `auto` / `growth` / `claim` / `all`，Qoder CN 的 `doctor` / `status` / `auto`，Trae 的 `status` / `auto` / `usage` / `import-local`，MiniMax Code 的 `doctor` / `status` / `auto` / `login`，豆包的 `doctor` / `status` / `auto` / `import-local`。
- **成长中心面板**复用 `signin.py` 的认证链路，直接读取上游同一组 GET 接口用于展示；不另写 crypto，也不改接口协议。
- **Trae / MiniMax Code / 豆包面板**复用各自脚本的账号存储与接口封装；控制台只负责展示、触发和计划任务桥接，不重复实现签到协议。

`silent*` 系列只写日志文件、stdout 为空，对界面没有意义，因此不出现在按钮里；`doctor` 不设独立按钮，启动时自动执行一次，用来填充「凭据格式」卡片和 WorkBuddy 账号卡片，卡片内可单独刷新或签到。

---

## ✨ 本项目新增实现的功能

### 🖥️ 单文件桌面控制台

- 产物为仓库根目录的 `Auto-Claim-dashboard.exe`，PyInstaller 单文件打包，约 16 MB，双击即用，不弹终端窗口。
- 基于 **pywebview + 系统 WebView2**，界面用本地 HTML/CSS/JS 渲染，不需要前端构建步骤，也不需要 Node 运行时。
- 打包后不依赖系统 Python：WorkBuddy 的查询与领取在控制台进程内直接调用 `signin.py`，不会出现「跑 status 又启动一份 exe」的递归问题。
- 源码运行同样支持：`pythonw.exe dashboard/webview/app.py`。

### 📊 签到状态一目了然

- 顶部 4 张指标卡：今日积分、连签天数、累计积分、凭据格式。
- 操作区保留上游全部非静默命令，并对写操作做**二次确认**：第一次点击变为「再次点击确认」，避免误触真实领取。
- 签到状态与当月日历并排展示；日历标出本月已签到日期，并显示本月签到天数与本周进度。
- 运行日志按级别着色，支持一键复制；命令执行结果同时持久化到 `run.log`。
- 失败不会静默：命令异常、前端 JS 异常都会写入 `crash.log`，并尽量在界面日志区显示。

### 🐱 成长中心可视化

- Buddy 旅行、补登卡、连登兑换、抽奖、Buddy 盲盒五张概览卡。
- 云端任务按「未完成 / 已完成」分页，显示 `当前 / 目标` 进度、奖励和状态。
- 任务列表始终完整展开，不设列表内滚动；窗口放不下时整页滚动。
- 每次拉取会与上次快照比较，任务增减、进度变化、Buddy 旅行状态、补登卡、兑换档位、抽奖机会、能量和盲盒可开次数变化都会逐条写进日志。
- 单次拉取部分接口失败时不会覆盖快照，也不会误报数据消失。

### ⚙️ 计划任务（Windows 任务计划程序）

在控制台里直接管理后台签到，不需要再手敲 `schtasks`：

| 任务 | 触发 | 内容 |
|---|---|---|
| `WorkBuddyAutoSignin` | 每天 7 次（基准 00:05 / 03:00 / 07:00 / 11:00 / 15:00 / 19:00 / 23:00，各随机延后最多 15 分钟）+ 空闲补跑 + 登录/解锁兜底 | 签到 + 成长中心 |
| `WorkBuddyGrowthPoll` | 每天 6 次（基准 01 / 05 / 09 / 13 / 17 / 21 点，各前后浮动 15 分钟）+ 空闲补跑 | 补签（未签才签）+ 成长中心全套 |
| `QoderDailyCredits` | 每天 8 次（按 UTC+8 10:00 刷新换算，间隔 1~2 小时，只向后浮动）+ 空闲补跑 + 登录/解锁兜底 | 查询并领取 Qoder CN 每日 100 Credits |
| `TraeDailyCheckin` | 每天 8 次（默认 08:05 起，间隔 1~2 小时，只向后浮动）+ 空闲补跑 + 登录/解锁兜底 | Trae 多账号签到 + 剩余积分 |
| `MinimaxDailyCheckin` | 每天 8 次（默认 08:05 起，间隔 1~2 小时，只向后浮动）+ 空闲补跑 + 登录/解锁兜底 | MiniMax Code 签到 + 积分账本复核 |
| `DoubaoDailyCheckin` | 每天 8 次（默认 08:10 起，间隔 1~2 小时，只向后浮动）+ 空闲补跑 + 登录/解锁兜底 | 豆包多账号签到（已签 / 无任务自动跳过） |

- **每个模块一天多个点，不是一次**：电脑睡眠/关机错过某一次时，不能把当天唯一的机会睡没。WorkBuddy 是 7 次签到 + 6 次轮询（13 次，两个任务交替后每 2 小时一次，覆盖 00:05~23:00），Qoder / Trae / MiniMax / 豆包各 8 次（间隔 1~2 小时）。这些点都是独立的 Daily 触发器，错过一个不影响后面的，也不会像「Daily + 每 N 小时重复」那样一错过就永久跳过。
- **空闲补跑兜底（睡眠前 3 次）**：每个任务还挂着一条空闲触发器（`MSFT_TaskIdleTrigger`）——系统判定空闲就跑一次，随后读取当前电源方案的**睡眠/休眠倒计时**，在「现在」到「截止前 10 分钟」之间随机再排 2 个一次性触发器：当次 + 2 次 = 3 次，全部落在倒计时区间内，最后一个点严格不靠近、更不越过睡眠截止。窗口太窄（比如电源方案设成 20 分钟内就睡）时自动减为 2 次或 1 次，绝不硬塞；用户中途回来则剩余的点直接跳过，下一次空闲重新排。Windows 8 以后的空闲判定是「连续 4 分钟没有键鼠输入，且 CPU / 磁盘在检测区间内至少 80% 的时间空闲」，内存占用与电源功率都不参与；全屏播放视频或演示（`ES_DISPLAY_REQUIRED`）会强制系统不算空闲。任务 XML 里的 `IdleDuration` 字段已弃用（UI 还留着但不再生效）。普通空闲触发仍受 30 分钟冷却约束（失败不进冷却），计划点则按排好的窗口执行；面板悬停可看到尚未执行的随机点。
- **登录 / 解锁兜底**：主签到任务（`WorkBuddyAutoSignin` / `QoderDailyCredits` / `TraeDailyCheckin` / `MinimaxDailyCheckin` / `DoubaoDailyCheckin`）还各挂一条登录触发（延迟 2 分钟）和一条解锁触发（`MSFT_TaskSessionStateChangeTrigger`，`StateChange=8`）。息屏 / 锁屏时 Windows 不会产生空闲事件，只有这两条能补上「带着电脑离开、回来解锁」的场景；`WorkBuddyGrowthPoll` 不挂，避免两个 WorkBuddy 任务同时跑。每日时刻、登录、解锁共用 30 分钟冷却：短时间内多次解锁不会重复签到，失败仍不进入冷却。
- **旧任务会自动升级**：重排时读出任务里没有空闲 / 登录 / 解锁触发器，即使时刻没变也会重写一次补上，装过旧版的机器不需要重新点「安装 / 修复」。
- **触发时刻是随机的**：固定整点最容易被判定成脚本行为，每个基准点都会被打散到一个 15 分钟窗口里。随机数来自三层系统熵源——系统时钟的纳秒位、开机至今的分钟数（分钟级事件，与整分钟边界天然错位）、以及 epoch / uptime 各自的 10 分钟边界序号（时间服务、任务计划心跳的粒度），叠加后过 BLAKE2b 打散。面板第一行露的是任务里**实际注册**的时刻（前两个，悬停可看完整列表），不是常量。
- **每跑一次就换一组**：任务结束时会重排——只重抽「今天已经过去」的点，未到的点不动（凌晨跑完就把白天的点一起换掉会让当天少跑 5 次）。每个点在它自己跑完的当天被换掉、第二天生效，所以到第二天零点整组时刻已经全是新的。去重只在同一个进程内做（控制台 exe 的 `--trae-service` 会把脚本钩子和入口各调一遍），跨进程不做时间冷却——否则「手动运行一次」就会把第二天的时刻锁住。
- 每次抽的都是「基准 + 一次新偏移」，锚点始终是配置里的基准点，不是上一次的结果——在上一次结果上再抽会滚雪球（00:20 → 00:25 → 00:40 → 00:57），一个月就漂到白天。旧版状态文件缺少基准点时会从当前配置重新推导并写回，不再拿已经漂过的任务时刻当锚点。
- 有下界的任务只向后浮动：Qoder 必须晚于刷新时刻才能领，签到第一个点往前漂会跨过午夜被算进前一天。

- 面板显示每个任务的状态（未安装 / 就绪 / 运行中 / 已停用）、上次运行时间、上次结果、下次运行时间，以及日志最后一行；任务带有空闲触发器时，排期后面会标「空闲补跑」。
- 支持**安装 / 修复、启用、停用、立即运行、停止、卸载**；安装和卸载需要二次确认。
- 「立即运行」只启动第一个可运行的任务（优先签到任务），避免两个任务同时进入签到 / 成长中心。
- 状态在空闲时每 3 分钟刷新一次，任务运行中每 20 秒刷新一次；停在 Qoder / Trae / MiniMax / 豆包页或窗口不可见时跳过轮询。
- 打包运行时任务动作是 `Auto-Claim-dashboard.exe --service silent` / `--service silent-poll`，Qoder / Trae / MiniMax / 豆包分别是 `--qoder-service silent` / `--trae-service silent` / `--minimax-service silent` / `--doubao-service silent`；这些分支都在进程内复用对应脚本逻辑，不需要系统 Python。安装时仍优先使用能找到的系统 `pythonw.exe`，找不到才退回控制台 exe 的自服务入口。
- **失败会自愈，且不打断你**：任务失败时把原文写进失败记录，自动重新读取本机登录态（MiniMax 用 `doctor` 重读凭据，豆包 / Trae 重新 `import-local` 导入本机登录态，WorkBuddy / Qoder 重读凭据文件）后重试一次，结果回写记录。若显式设置 `WORKBUDDY_SURFACE_CONSOLE=1`，失败后控制台只以 `--tray` 托盘态启动：没有窗口、没有终端命令行、不抢前台焦点；控制台已经存在（窗口态或托盘态）时不再拉起第二份，点托盘图标即可打开。Trae 的「没有会话 Cookie 可续期，请重新导入本机登录态」就走这条链路。
- 若安装时报 `0x80070005`（拒绝访问），用登录 WorkBuddy 的同一 Windows 账号、以管理员身份启动控制台后再安装。提权只用于注册任务，任务本身仍以普通权限运行。

### 🎁 Qoder CN 独立监控页

- **Qoder CN** 数据在启动后由浏览器空闲时段自动异步预取：不需要先切到该页，侧边栏状态与页面内容会自行同步；切回页面时若数据超过 1 分钟会静默补拉。会记住上次停留的页面。
- 4 张指标卡：可领取 Credits、本周期状态、登录态、计划任务。
- **账号卡片**：展示 Qoder CN 头像、昵称、UID、掩码手机 / 邮箱、国内区域徽标、令牌到期、设备与可领取 Credits；卡片内可「签到」（`qoder_claim` → `auto`，二次确认）和「刷新」（`status` + `doctor`）。Qoder 凭据与设备标识来自本机 CN 客户端，没有应用侧账号库，因此 Trae 的编辑 / 换设备 / 停用 / 删除不适用。
- 活动按 UTC+8 每天 10:00 刷新，每个窗口可领 100 Credits，领取后 30 天有效；**没有补领**，错过当天窗口就没了。
- 展示活动 key、Credits、领取状态、领取窗口，以及账号目录、令牌来源 / 到期时间、设备标识与设备组件。
- 自动读取 Qoder 登录态目前仅支持 **Windows**；macOS / Linux 可设置 `QODER_TOKEN`，但令牌会过期，不推荐长期保存。
- 「领取今日 Credits」会真实调用领取接口，执行前二次确认；结果同时写入 Qoder 页日志和 `qoder_signin.log`。
- Qoder 的「计划任务」卡片独立于 WorkBuddy 的两个任务，安装、启停、卸载互不影响。
- Qoder 与 WorkBuddy 使用不同的锁和日志，互不等待。

### ✈️ Trae 多账号签到页

- **Trae** 账号、签到历史、用量与日志同样在启动后空闲时自动异步读取，不需要先切到该页；切回页面时若数据超过 1 分钟会自动静默刷新。「刷新监控」本身不联网。
- 4 张指标卡：今日获得、剩余积分、签到账号、计划任务；剩余积分显示整数，悬停可查看完整小数。
- **导入账号**：位于账号卡片标题栏，只读扫描 Trae 桌面客户端的 `storage.json` 与 leveldb，使用 Windows CNG 解密 `iCubeAuthInfo://icube.cloudide` 中的 AES-128-CBC 登录态，再识别 Cloud-IDE-JWT / `X-Cloudide-Session`；也可以手动粘贴 Token 或会话 Cookie。悬停按钮会提示「重新导入账号并刷新凭据」。
- **多账号管理**：每个账号显示头像、来源、**国内 / 国际区域徽标**、签到状态、剩余积分与掩码设备号；可单独签到、刷新状态、设为主号、编辑、换设备、启停和删除。区域优先取 `iCubeAuthInfo` 的 `userRegion` / `host`，旧账号按客户端来源兜底，手动添加默认国内。
- **账号卡片**：Trae / Qoder CN / WorkBuddy / MiniMax Code / 豆包共用同一套账号卡片布局，便于并排辨认与操作；Trae / 豆包保留多账号完整操作。
- **计划任务**：Trae 的「计划任务」卡片直接位于账号卡片下方，只操作 `TraeDailyCheckin`，独立于 WorkBuddy / Qoder；修改自动签到时间后，需要重新「安装 / 修复」才会写入 Windows 任务。
- **一键签到**：按设置的账号间隔逐个查询状态，未签到才领取，领取后重新查询以确认实际到账；非会员只计基础积分，会员额外计入连签奖励。
- **主号视图**：签到状态、当月日历、签到历史和用量统计都以主号为准，账号列表仍展示全部账号。
- **用量统计**：按所选天数拉取主号的会话用量，展示积分、Token、缓存命中、按模型汇总和逐会话明细，并列出即将过期的积分。
- **签到历史**：每次成功签到写入本地 SQLite，页面按日期列出积分与会员标记。
- **飞书推送**：在设置中填入机器人 Webhook 后，签到结果会推送到飞书；Webhook 保存在本地，界面不回显，可单独清除。
- 账号中的 Token / Session 在 Windows 上用当前用户的 DPAPI 加密后落盘；页面与公开数据只显示掩码，不返回原文。
- 与 Qoder 一样，Trae 使用独立的 `_TRAE_LOCK` 和日志，互不等待。

### 🟣 MiniMax Code 每日积分页

- **MiniMax Code** 在启动后空闲时自动异步预取签到面板、登录态与积分账本，不需要先切到该页；切回页面时若数据超过 1 分钟会静默刷新。
- 4 张指标卡：今日状态、今日积分、可用积分、计划任务；可用积分优先取积分账本余额，读不到账本时退回签到面板的本周期积分。
- **领取今日积分**：真实调用签到接口，执行前二次确认；接口幂等，已签到不会重复发放。2026-12-17 起网关会按 User-Agent 返回「合成成功」，所以领取后会继续用 `credit/details` 账本复核北京时间今天是否真的入账：账本读不到不判失败，明确读到没有入账则判失败，交给下一次计划任务补领。
- **登录态**：优先读取 MiniMax Code 桌面端 OAuth 凭据 `~/.minimax/auth/<buildEnv>/<region>/mcode-public/auth.json`（同时检查 `~/.mavis`、`~/.minimax-*` 多开配置档），也兼容旧版 `%APPDATA%\MiniMax\minimax-agent-cn-config.json` 与本地存储中的 JWT。`access token` 快过期时自动用一次性 refresh token 续期，并在与客户端共用的 `auth.lock` 保护下原子写回 `auth.json` 与 `auth-state.json`，不会把桌面端登录态顶掉。
- 没有本机登录态时可用 `python minimax_signin.py login` 走设备码 OAuth + PKCE 登录并把凭据写回客户端；也支持环境变量 `MINIMAX_TOKEN`（只读，不写回）。
- 账号卡片展示区域 / 环境、凭据格式（OAuth / 旧版 JWT）、令牌到期、凭据路径与是否可自动续期；没有应用侧多账号库，因此不提供编辑 / 删除。
- **一周签到面板**展示每天的基础 / 奖励积分与领取状态；下方展示凭据来源、区域 / 环境、令牌到期与最近检测。
- 「计划任务」卡片只操作 `MinimaxDailyCheckin`；使用独立的 `_MINIMAX_LOCK` 和 `minimax_signin.log`，不等待 WorkBuddy / Qoder / Trae / 豆包。

### 🫘 豆包多账号签到页

- **豆包**「天天领额度」每日签到（每天 +200 体验额度）在启动后空闲时自动异步预取；切回页面时若超过 1 分钟会静默刷新。状态查询走本地 Cookie + HTTP；真正领取时通过官方豆包电脑版活动页点击「立即签到」（本机 CDP 调试端口默认 `http://127.0.0.1:9222`，需要时自动拉起客户端），不依赖 Playwright 或外部浏览器自动化。点击后会捕获签到响应并用详情接口复核 `checked_in_today=true`，未确认入账就判失败。
- 4 张指标卡：今日签到、今日获得、连签天数、计划任务；页面下方按账号展示签到详情与状态摘要。
- **刷新监控**只读；**一键签到**真实写操作、执行前二次确认，逐账号查询，已签到或无签到任务的账号自动跳过；部分账号失败时如实报告失败账号。上游返回 `710010702` 按系统错误处理，结果仍是 `ERROR`（退出码 1、`needs_attention=true`、静默模式也写日志），不会被当成无任务或成功。
- **从本机导入**：只读扫描豆包电脑版（`%LOCALAPPDATA%\DoubaoWork\User Data`、`%LOCALAPPDATA%\Doubao\User Data` 等）、Chrome、Edge、Brave 的 Cookie 库，默认读 `Default` 配置档，可用 `DOUBAO_PROFILE` 或 `--profile "Profile 1"` 指定。Windows 上用当前用户 DPAPI 解开 `Local State` 中的密钥，再用系统 CNG（或已安装的 `cryptography`）做 AES-256-GCM 解密 `v10` / `v11` Cookie（跳过 `v20`），并按数据库版本处理 Windows 的 32 字节主机哈希前缀；macOS 从钥匙串读取口令，PBKDF2-HMAC-SHA1 派生 AES-128-CBC 密钥后交给 Node（或 `cryptography`）解密。读取前先复制 SQLite 到临时目录，避免锁库。若本地 Cookie 库读不到或为空，会尝试只读读取正在运行的豆包电脑版登录态（不会为读取而拉起客户端）。
- **添加账号**：粘贴 `doubao.com` 的 Cookie（至少包含 `sessionid`），可选备注名与设备标识；Cookie 与设备标识在 Windows 上经 DPAPI 加密后写入 `%APPDATA%\Auto-Claim\doubao\accounts.json`，界面与公开接口只返回掩码 / 元数据，不回显 Cookie。账号卡片支持改名与二次确认删除。
- 账号来源优先级：`DOUBAO_COOKIE` 环境变量 → 本地多账号库 → 未保存账号时临时读取本机登录态（不落盘）。真正领取前会校验官方客户端当前登录账号与待签账号一致（`sessionid`，或 `sid_tt` + `uid_tt`）；不一致会明确报错，绝不代其它账号点击。没有「每日签到」任务时才显示「无签到任务」并列出当前实际任务类型，不算失败；登录态失效（`710012001`）会标记为「登录态失效」。
- **计划任务**卡片只操作 `DoubaoDailyCheckin`；使用独立的 `_DOUBAO_LOCK` 和 `doubao_signin.log`，不等待其它模块。

### 🎨 外观、启动与桌面集成

- **跟随系统主题与强调色**：读取 Windows DWM 的 `ColorizationColor`，深色 / 浅色主题在创建窗口前就已确定，首帧不闪白。
- **三态主题菜单**：跟随系统 / 浅色 / 深色，手动选择记在 `localStorage`，不会被系统主题覆盖。
- **原生图标自动反色**：窗口、任务栏和托盘图标根据 `AppsUseLightTheme` 在深浅两套 ICO 间切换，后台每 2 秒轮询一次。
- **托盘后台运行**：关闭窗口只是隐藏到托盘（进程与图标继续存活），点托盘图标即可恢复窗口；右键菜单提供「打开控制台 / 退出」，只有「退出」才真正结束进程，且菜单会跟随系统深/浅色自动切换。资源管理器重启后图标会自动重新注册。设 `WORKBUDDY_TRAY=0` 可关闭托盘（关窗即退出）。
- **先就绪再显示**：窗口先以隐藏状态创建，等页面首帧就绪后再显示，避免看到 WebView2 初始化期间的白屏；兜底为 `loaded` 事件和 5 秒定时器。设 `WORKBUDDY_INSTANT_WINDOW=1` 可恢复「窗口立刻显示」。
- **单实例**：第二个实例不会创建 WebView2，而是直接退出；窗口态或托盘态都算「已存在」，不会重复拉起。要打开面板请点托盘图标。
- **按区块懒加载**：指标卡 / 成长中心 / 计划任务分别进入视口时才查询；Qoder / Trae / MiniMax Code / 豆包在首屏空闲后自动异步预取，不占用启动关键路径；启动阶段先用 `last_result.json`、`growth.json` 缓存填充，避免开场一片「—」。

### 🛡️ 稳定性设计

- **UI 看门狗**：同时检查 `IsHungAppWindow()`、`WM_NULL` 响应和前端每 5 秒一次的心跳；连续判定卡死时写入所有 Python 线程栈、抓取原生 minidump，然后立即退出，避免拖住 DWM / 任务栏。
- **异常不丢**：后台线程统一包一层 `_safe_worker()`，即使没有控制台，异常也会进入日志并复位忙碌状态。
- **运行期文件不落程序目录**：日志、缓存、崩溃记录和 dump 全部写到 `%LOCALAPPDATA%\Auto-Claim\dashboard\`，打包后不会被临时解包目录带走。
- **面板刷新不抢锁**：`tasks()` / `growth()` 非阻塞加锁，长命令执行期间界面仍可操作，拿不到数据就快速提示「有命令正在执行」。

### 🧪 构建与验证流水线

一条命令完成检查、打包和产物校验：

```powershell
python dashboard/webview/build_exe.py
```

打包前会跑：

- `app.py` / `win_guard.py` / `trae_signin.py` / `minimax_signin.py` / `doubao_signin.py` 语法检查
- `app.js` 语法检查与前端事件回归测试
- AST 重复代码检查、CSS 关键选择器检查
- 冻结路径、单实例、原生图标、计划任务模块与 Trae / MiniMax / 豆包后端的单元测试

打包后会：

- 解出 exe 内的字节码，确认确实是本版代码，而不是旧缓存
- 把 exe 内的前端资源与磁盘文件逐个做 SHA-256 比对

细节见 [打包与校验流水线](docs/gui-dashboard-packaging.md)。

---

## 📦 上游已有能力（本项目继续提供）

| | 能力 |
|:---:|---|
| ✅ | **幂等签到** —— 先查状态，未签才领；重复运行不会多领 |
| 🐱 | **成长中心** —— 领旅行礼物、派 Buddy、接任务、领任务奖、断登补登、连登奖励兑换、开盲盒、能量开 Buddy 盲盒 |
| 🔁 | **轮询补签** —— 定时任务先查签到，未签才补；成长中心礼物及时领回 |
| 🔐 | **加密凭据支持** —— 兼容明文与受支持的 `sym-v1 / suite 1` 信封；解密在隐藏子进程中完成，只通过内存管道返回 token |
| 🌍 | **跨平台脚本** —— Windows / macOS / Linux 自动探测凭据；Linux 支持 CodeBuddy CLI |
| ⏰ | **系统级静默** —— Windows 任务计划程序 / macOS launchd，零 Token、无窗口 |
| 🎁 | **Qoder CN** —— 独立脚本领取每日 100 Credits，不影响 WorkBuddy |
| 💪 | **健壮性** —— 区分格式错误、认证拒绝、权限限制、非签到季与网络错误；只读查询按预算退避重试，写操作不重试 |
| 📣 | **机器可读输出** —— 一行 JSON，`report` 字段是人话汇报，便于自动化 |
| 🔑 | **零内置密钥** —— 只读取运行者本机的登录态，不包含、不传输第三方密钥 |

完整命令与参数说明见下方，或阅读上游仓库文档。

---

## 🚀 快速开始

### 前置条件

- **WorkBuddy 桌面端**已安装并登录过（脚本靠本机凭据鉴权）。
- **Windows 10 / 11**（图形控制台）。CLI 脚本另外支持 macOS / Linux。
- **WebView2 Runtime**：Windows 11 通常自带；Windows 10 若缺失，安装 Microsoft Edge WebView2 Evergreen Runtime。
- **Python 3.10+**：源码运行或构建时需要；只运行打包好的 exe 时不需要（对应计划任务优先使用系统 `pythonw.exe`，找不到时退回 exe 自服务入口，见下）。
- 可选：**Qoder CN 桌面端**已登录，想顺便领每日 100 Credits。
- 可选：**Trae 桌面端**已登录，想管理多账号签到与用量。
- 可选：**MiniMax Code 桌面端**已登录，想领取每日签到积分（也可用 `MINIMAX_TOKEN` 或 `minimax_signin.py login`）。
- 可选：**豆包电脑版**或浏览器已登录豆包，想多账号签到与领取每日体验额度。
- 可选：**Node.js**，仅构建流水线的前端检查需要（CI 使用 22）；豆包的 macOS Cookie 解密也会尝试用 Node（或 `cryptography`）。

### 方式 A：从源码运行控制台

```powershell
git clone https://github.com/HumanMus1c/Auto-Claim.git
cd Auto-Claim
python -m pip install pywebview
pythonw dashboard/webview/app.py
```

`pythonw.exe` 不弹终端窗口。想在看得到报错的控制台里调试，就用：

```powershell
python dashboard/webview/app.py
```

`pywebview` 在 Windows 上会使用系统 WebView2；如果启动后没有窗口，先确认 WebView2 Runtime 已安装。

### 方式 B：打包单文件 exe

```powershell
python -m pip install pywebview pyinstaller
python dashboard/webview/build_exe.py
```

产物：

```text
Auto-Claim-dashboard.exe
```

构建脚本会先跑单元测试和前端检查，任何一步失败都会中止。没有 Node.js 时，`node --check` / 前端回归测试会失败，请先安装 Node 或把 `node` 加入 `PATH`。

> 仓库不收录构建产物。把生成的 exe 与 `signin.py`、`qoder_signin.py`、`trae_signin.py`、`minimax_signin.py`、`doubao_signin.py`、`client_launcher.py` 放在同一目录即可分发；其它脚本只在用对应页面 / 计划任务时需要。

### 首次使用

1. 确认 WorkBuddy 桌面端已登录；要用 Qoder / Trae / MiniMax Code 页的话，确认对应桌面端也已登录；豆包需已登录电脑版或浏览器。
2. 双击 `Auto-Claim-dashboard.exe`（或按方式 A 启动）。
3. 等顶部状态变成「就绪」，指标卡、成长中心和计划任务会按区块自动加载。
4. 在「计划任务」点 **安装 / 修复**，注册两个 WorkBuddy 计划任务；需要时点 **立即运行** 做一次验证。
5. 切到 **Qoder CN** 页，点 **安装 / 修复** 可单独注册 `QoderDailyCredits`；不装也不影响 WorkBuddy。
6. 切到 **Trae** 页，在账号卡片标题栏点 **导入账号**（或手动添加账号），需要自动签到时再安装 `TraeDailyCheckin`。
7. 切到 **MiniMax Code** 页，确认账号卡片显示「已登录」，需要自动签到时在计划任务卡片安装 `MinimaxDailyCheckin`；没有登录态可先运行 `python minimax_signin.py login`。
8. 切到 **豆包** 页，点 **从本机导入**（或 **添加账号** 粘贴 Cookie），刷新确认账号状态后再安装 `DoubaoDailyCheckin`。
9. 关闭控制台不会影响计划任务，后台签到仍由 Windows 任务计划程序托管。

> 如果只想用命令行，不装控制台也完全可以：直接使用下方的 `signin.py` / `qoder_signin.py` / `trae_signin.py` / `minimax_signin.py` / `doubao_signin.py` 和安装脚本。

---

## 🖥️ 控制台页面说明

### WorkBuddy 页

- **指标卡**：今日积分、连签天数、累计积分、凭据格式。
- **账号卡片**：展示 WorkBuddy 本机账号的 UIN / UID 掩码、域名、国内区域徽标、登录状态、凭据格式和签到指标；卡片操作有「签到」（`claim` + `status`，二次确认）、「刷新」（`doctor` + `status`）和「查询签到」（仅 `status`）。WorkBuddy 账号来自本机客户端登录态，没有应用侧账号库，因此 Trae 的编辑 / 换设备 / 停用 / 删除不适用。
- **操作按钮**（从左到右）：
  - `刷新监控 status` —— 只读查询签到状态与本月记录；
  - `签到 claim` —— 领取今日签到积分，接口幂等；完成后自动补一次 `status`，立即刷新卡片与本月日历；
  - `成长中心 growth` —— 不碰签到，只领礼物 / 派 Buddy / 任务 / 补登 / 兑换 / 抽奖。
- **计划任务**：两个 WorkBuddy 计划任务的状态与操作。
- **成长中心**：五张概览卡 + 云端任务列表 + 进度。
- **签到状态 / 本月签到**：并排展示详细字段和日历。
- **运行日志**：带级别颜色、图标与复制按钮。

写操作按钮第一次点击只会进入「待确认」，再点一次才执行。

### Qoder CN 页

- **指标卡**：可领取 Credits、本周期状态、登录态、计划任务。
- **账号卡片**：展示 Qoder CN 头像、昵称、UID、掩码手机 / 邮箱、国内区域徽标、令牌到期、设备与可领取 Credits；卡片内可「签到」（`qoder_claim` → `auto`，二次确认）和「刷新」（`status` + `doctor`）。Qoder 凭据与设备标识来自本机 CN 客户端，没有应用侧账号库，因此 Trae 的编辑 / 换设备 / 停用 / 删除不适用。
- **刷新监控**：只读查询活动与登录态。
- **领取今日 Credits**：真实写操作，执行前二次确认。
- **计划任务**：只操作 `QoderDailyCredits`，不碰 WorkBuddy 的两个任务。
- **活动与领取状态 / 登录态与设备**：活动窗口、令牌到期、账号目录、设备组件。
- **Qoder 日志**：读取 `qoder_signin.log` 末尾内容；手动领取结果也会补写。

### Trae 页

- **指标卡**：今日获得、剩余积分、签到账号、计划任务；剩余积分显示整数，悬停可查看完整小数。
- **刷新监控**：只读重新读取本地账号、历史、用量和日志，不访问 Trae 接口。
- **一键签到**：真实写操作，执行前二次确认；已签到账号自动跳过。
- **导入账号 / 添加账号**：位于账号卡片标题栏；导入账号只读扫描 Trae 客户端并刷新凭据，添加账号手动粘贴 Token / 会话 Cookie。
- **设置**：设置备注名、会员标记、自动签到时间、账号间隔、用量天数和飞书 Webhook。
- **账号列表**：每个账号显示头像、来源、**国内 / 国际区域徽标**、签到状态、剩余积分与掩码设备号；可单独签到、刷新状态、设为主号、编辑、换设备、启停和删除。区域优先取 `iCubeAuthInfo` 的 `userRegion` / `host`，旧账号按客户端来源兜底，手动添加默认国内。
- **统一账号卡片**：Trae / Qoder CN / WorkBuddy / MiniMax Code / 豆包复用同一套账号卡片布局；WorkBuddy / Qoder / MiniMax 为单账号，只移植了适用的签到与刷新。
- **签到状态 / 本月签到**：以主号为准，显示今日签到、连签、本月天数、剩余积分和日历。
- **用量统计 / 签到历史**：按天汇总模型、Token、缓存与积分，并列出最近签到记录。
- **计划任务**：Trae 的「计划任务」卡片位于账号卡片下方，只操作 `TraeDailyCheckin`，不碰 WorkBuddy / Qoder 任务。
- **Trae 日志**：读取 `trae_signin.log` 末尾内容；手动操作结果也会补写。

### MiniMax Code 页

- **指标卡**：今日状态、今日积分、可用积分、计划任务。
- **刷新监控**：只读查询签到面板、登录态与积分账本；**领取今日积分**：真实写操作，执行前二次确认，领取后用账本复核是否入账。
- **账号与登录态**：本机 MiniMax Code 桌面端 OAuth 凭据（或旧版 JWT / `MINIMAX_TOKEN`），显示区域 / 环境、凭据格式、到期时间、凭据路径与是否可续期。
- **一周签到面板**：每天的积分（基础 + 奖励）与领取状态。
- **计划任务**：只操作 `MinimaxDailyCheckin`；**MiniMax 日志**读取 `minimax_signin.log` 末尾内容。

### 豆包页

- **指标卡**：今日签到、今日获得、连签天数、计划任务。
- **刷新监控**：只读读取账号库、签到状态与本机登录态；**一键签到**：真实写操作，二次确认后逐账号签到，已签 / 无任务自动跳过。
- **从本机导入 / 添加账号**：导入扫描豆包电脑版与 Chrome / Edge / Brave 的 Cookie 库；添加账号需粘贴含 `sessionid` 的 Cookie，可选备注名与设备标识。账号卡片显示来源、会话状态、连签、今日奖励、累计额度，可改名或二次确认删除本地账号。
- **签到详情 / 状态摘要**：逐账号显示签到状态、说明与现有任务类型，并汇总账号数、本机登录态等。
- **计划任务**：只操作 `DoubaoDailyCheckin`；**豆包日志**读取 `doubao_signin.log` 末尾内容。

### 计划任务的实际命令

| 场景 | WorkBuddy 任务动作 | Qoder 任务动作 | Trae 任务动作 | MiniMax 任务动作 | 豆包任务动作 |
|---|---|---|---|---|---|
| 打包运行 | `Auto-Claim-dashboard.exe --service silent` / `--service silent-poll` | `Auto-Claim-dashboard.exe --qoder-service silent` | `Auto-Claim-dashboard.exe --trae-service silent` | `Auto-Claim-dashboard.exe --minimax-service silent` | `Auto-Claim-dashboard.exe --doubao-service silent` |
| 源码运行 | `pythonw.exe dashboard/webview/app.py --service silent` / `--service silent-poll` | `pythonw.exe dashboard/webview/app.py --qoder-service silent` | `pythonw.exe dashboard/webview/app.py --trae-service silent` | `pythonw.exe dashboard/webview/app.py --minimax-service silent` | `pythonw.exe dashboard/webview/app.py --doubao-service silent` |

`--service` / `--qoder-service` / `--trae-service` / `--minimax-service` / `--doubao-service` 分支不创建 WebView2，也不触发单实例锁，直接调用控制台后端的 `_invoke()` / `main()`，最终仍然走对应签到脚本的逻辑。因此计划任务和手工执行使用同一套签到逻辑；失败时才由控制台的失败处理链决定是否以 `--tray` 托盘态唤回面板。

计划任务**不会为了探测「今日是否已签到」而拉起目标客户端**：状态查询和领取接口只用本地凭据 + HTTP，桌面端在不在都一样，凭据解密失败如实报错。确实需要托盘图标时，显式设置 `AUTO_CLAIM_LAUNCH_CLIENT=1` 才会在确认未签、即将领取时按需拉起（每轮最多一次）；按 `WORKBUDDY_EXE` / `QODER_EXE` / `TRAE_EXE`、注册表和常见安装目录定位可执行文件，以隐藏窗口方式启动并把顶层窗口隐藏到托盘。手工命令（`auto` / `status` / `doctor` 等）永远不拉起。

#### 计划任务降权继承的修复

Windows 任务计划程序的默认 `<Priority>7</Priority>` 会让宿主进程以 `BELOW_NORMAL_PRIORITY_CLASS` 启动，客户端被拉起时会继承这个降权以及 `IoPriority` / `MemoryPriority` 的后台值，任务结束后依然反应迟钝。现已从两处根治：

1. 安装脚本把签到任务的优先级改为 `Priority=5`（交互任务使用的 `NORMAL_PRIORITY_CLASS`）；
2. `client_launcher.py` 拉起客户端时显式传入 `NORMAL_PRIORITY_CLASS`，并用 `SetProcessInformation` / `NtSetInformationProcess` 把 `MemoryPriority` 改回 5、`IoPriority` 改回 2。

**旧机器需要修复已注册的任务**（新安装的任务自动使用 `Priority=5`）。可以重新运行一次 `install-windows.ps1` / `install-qoder-windows.ps1`（或在控制台里重装），`-Force` 会覆盖已有任务；也可以只改优先级、不动触发时刻：

```powershell
Get-ScheduledTask -TaskName WorkBuddyAutoSignin,WorkBuddyGrowthPoll,QoderDailyCredits -ErrorAction SilentlyContinue |
    ForEach-Object { $s = $_.Settings; $s.Priority = 5; Set-ScheduledTask -TaskName $_.TaskName -TaskPath $_.TaskPath -Settings $s }
```

不改的话，已注册的任务仍保留 `Priority=7`。

如果所在环境禁用了上述信息类调用，可设置 `AUTO_CLAIM_LAUNCH_VIA_SHELL=1`，改为委托 `explorer.exe` 启动客户端，从源头断开优先级与 Job 继承链。自动拉起桌面端默认关闭；需要时设置 `AUTO_CLAIM_LAUNCH_CLIENT=1` 即可。

其它机器同步代码后如何检查、重建 exe、更新已注册的任务，见 **[同步代码后如何更新计划任务](docs/scheduled-task-update.md)**。

---

## ⏰ 命令行与定时任务

### 常用命令

```bash
python signin.py auto           # 签到 + 成长中心
python signin.py status         # 只查签到状态
python signin.py growth         # 仅成长中心（会真实领取 / 兑换 / 抽奖）
python signin.py claim          # 仅领取今日签到
python signin.py all            # 查询 + 领取（调试）
python signin.py doctor         # 离线检查凭据格式与运行时能力
python signin.py silent         # 静默签到，写 signin.log
python signin.py silent-poll    # 轮询：补签 + 成长中心，空跑不写日志
```

macOS / Linux 上若提示 `command not found`，把 `python` 换成 `python3`。

Qoder：

```bash
python qoder_signin.py doctor          # 离线检查登录态与设备组件
python qoder_signin.py status          # 只查活动列表
python qoder_signin.py auto --dry-run  # 只报告会领到什么
python qoder_signin.py auto            # 真实领取（幂等）
```

Trae：

```bash
python trae_signin.py import-local          # 只读导入本机 Trae 登录态
python trae_signin.py status                # 查询所有启用账号的签到状态与积分
python trae_signin.py auto                  # 多账号签到（已签到自动跳过）
python trae_signin.py usage --days 7        # 同步主号最近 7 天用量
python trae_signin.py doctor                # 离线检查数据目录、账号与平台能力
python trae_signin.py silent                # 计划任务用，写 trae_signin.log
```

MiniMax Code：

```bash
python minimax_signin.py doctor             # 离线检查登录态与凭据格式（不联网、不刷新）
python minimax_signin.py status             # 只查签到面板与积分账本
python minimax_signin.py auto --dry-run     # 只看状态，不领取
python minimax_signin.py auto               # 签到（幂等）+ 积分账本复核
python minimax_signin.py auto --once        # 网络失败不重试
python minimax_signin.py auto --no-refresh  # 不刷新 token
python minimax_signin.py login              # 设备码 OAuth + PKCE 登录并写回桌面端凭据
python minimax_signin.py silent             # 计划任务用，写 minimax_signin.log
```

豆包：

```bash
python doubao_signin.py doctor              # 离线检查账号与本机登录态，不联网
python doubao_signin.py import-local        # 只读扫描豆包电脑版 / 浏览器并导入账号库
python doubao_signin.py import-local --profile "Profile 1"
python doubao_signin.py status              # 查询所有账号的签到状态
python doubao_signin.py auto                # 多账号签到（已签 / 无任务自动跳过；需要时拉起豆包电脑版）
python doubao_signin.py auto --dry-run      # 只报告会领到什么
python doubao_signin.py silent              # 计划任务用，写 doubao_signin.log
```

### 两种定时方式

| 方式 | 平台 | 特点 |
|---|---|---|
| 系统级静默（推荐） | Windows / macOS | 任务计划程序 / launchd 直接运行脚本，零 Token、无窗口、可错过后补跑 |
| WorkBuddy AI 自动化 | Windows / macOS / Linux | 由 WorkBuddy 自动化触发，AI 跑脚本并按 `report` 汇报；每次消耗一次模型调用 |

AI 自动化的提示词示例（计划设为每天 00:05）：

```text
运行 <python> <signin.py 的绝对路径> auto，
把命令输出 JSON 里的 report 字段直接一句话汇报给我。
若 needs_attention 为 true 或退出码非 0，额外提醒我处理。
```

想要成长中心轮询，再建一条「每 4 小时」的自动化即可，提示词仍用 `auto`。它会先查签到状态、未签才补，再跑成长中心；已签时只是查询，不会重复领取。

### 一键安装系统任务

Windows WorkBuddy：

```powershell
powershell -ExecutionPolicy Bypass -File .\install-windows.ps1
```

Windows Qoder：

```powershell
powershell -ExecutionPolicy Bypass -File .\install-qoder-windows.ps1
```

macOS Qoder（launchd）：

```bash
bash install-qoder-macos.sh
```

只创建一个 launchd 任务（`qoder-daily-credits`），不碰 WorkBuddy 的两个任务：

| 任务 | 触发 | 干什么 |
|---|---|---|
| `qoder-daily-credits` | 每天 10:05，另加 11:05 / 15:05 / 19:05 / 23:05 | 查询并领取，每轮一行 JSON 写入 `~/Library/Logs/QoderDailyCredits/out.log` |

安装脚本会先跑一次 `doctor` 自检（不联网、不领取），通过后才注册；注册失败会用备份自动回滚，不会把已有任务弄丢。自检会忽略终端里的临时 `QODER_TOKEN`，确认桌面登录态可用；自定义的 `QODER_EXE` / `QODER_AUTH_DIR` 会按安装时的当前目录展开为绝对路径，用于自检并保存到后台任务。

卸载：Windows 用 `Unregister-ScheduledTask -TaskName "QoderDailyCredits" -Confirm:$false`，macOS 用 `bash uninstall-qoder-macos.sh`。

> [!NOTE]
> macOS 上首次读取登录态时，系统可能弹出钥匙串授权框（`Qoder CN App Safe Storage`）。选「始终允许」，否则后台任务会卡在等待授权。
>
> Python 解释器优先取 `/opt/homebrew/bin/python3` 或 `/usr/local/bin/python3`（Intel 机），找不到才用 `PATH` 里的；`/usr/bin/python3` 在没有 Xcode Command Line Tools 时只是占位壳，装了 launchd 任务会静默失败。要强制指定可用 `QODER_PYTHON=/path/to/python3 bash install-qoder-macos.sh`。

Trae、MiniMax Code、豆包目前没有独立安装脚本：在控制台对应页面点 **安装 / 修复** 即可分别注册 `TraeDailyCheckin` / `MinimaxDailyCheckin` / `DoubaoDailyCheckin`。它们固定执行 `pythonw.exe <对应签到脚本的绝对路径> silent`，再按 +1 / +3 / +5 / +7 / +9 / +11 / +13 小时补排七次（一天 8 个点，间隔 1~2 小时，只向后浮动）：Trae 主时间取自设置、默认 08:05；MiniMax Code 默认 08:05；豆包默认 08:10。这些任务同样带空闲补跑与登录 / 解锁兜底，并支持失败后自愈重试。

macOS 使用仓库中的 `auto-claim.plist.example`，改好绝对路径后用 `launchctl bootstrap` 加载。模板内含三种触发：每天 00:05、每 4 小时、登录时。

> 控制台的「安装 / 修复」与上面的安装脚本创建同名任务、套用同一套随机化规则（基准点相同，具体时刻各自抽样），两种方式可以互换；重复安装会更新同名任务。

### 时间预算

| 命令 | 默认预算 | 上限 |
|---|---:|---:|
| 签到类（`auto` / `silent` 等） | 420 秒 | 540 秒 |
| 轮询类（`silent-poll` / `silent-growth`） | 180 秒 | 240 秒 |

Windows 上预算必须小于对应计划任务的 `ExecutionTimeLimit`（签到任务 PT10M，轮询任务 PT5M），各留 60 秒给解释器启动和收尾。预算耗尽时脚本主动收尾，已领到的部分照常记录，剩余项留到下次。

---

## 🔧 配置

<details>
<summary><b>WorkBuddy 脚本环境变量</b></summary>

| 变量 | 作用 |
|---|---|
| `WORKBUDDY_AUTH_FILE` | 自动探测失败时，手动指定凭据文件路径 |
| `WORKBUDDY_EXE` | 指定与加密凭据对应的客户端可执行文件；路径错误时直接报告，不静默回退 |
| `WORKBUDDY_SIGNIN_LOG` | `silent` 模式日志路径（默认 `signin.log`） |
| `WORKBUDDY_BUDGET_SECONDS` | 单次运行网络请求时间预算；非法值会夹到安全范围并附 `config_warning` |
| `WORKBUDDY_GROWTH_LOG_EMPTY` | 设为 `1` 时，轮询空跑也写日志 |
| `AUTO_CLAIM_LAUNCH_CLIENT` | 全局开关；默认不拉起，设为 `1` 时计划在领取前按需拉起桌面端 |
| `AUTO_CLAIM_LAUNCH_VIA_SHELL` | 设为 `1` 时改由 `explorer.exe` 委托启动客户端，彻底断开计划任务的优先级与 Job 继承 |

</details>

<details>
<summary><b>Qoder CN 环境变量</b></summary>

| 变量 | 作用 |
|---|---|
| `QODER_AUTH_DIR` | 指定 Qoder CN 数据目录；Windows 默认扫描 `%APPDATA%\com.qodercn.app*`，macOS 默认扫描 `~/Library/Application Support/com.qodercn.app*` |
| `QODER_EXE` | Windows：指定计划任务自动拉起的客户端 exe，路径无效时不回退；macOS：指定 Qoder CN.app 路径（默认 `/Applications/Qoder CN.app`） |
| `QODER_TOKEN` | 手动提供 access token（Linux/macOS 或调试用，优先于本地登录态） |
| `QODER_BASE_URL` | 覆盖 API 端点，默认 `https://openapi.qoder.com.cn` |
| `QODER_UMID_EXE` | 指定客户端自带的 `runtime-info.exe`（Windows；自动探测失败时） |
| `QODER_SIGNIN_LOG` | Qoder 日志路径（默认 `qoder_signin.log`） |
| `QODER_SIGNIN_LOG_EMPTY` | 设为 `1` 时空跑也写日志 |

</details>

<details>
<summary><b>Trae 环境变量</b></summary>

| 变量 | 作用 |
|---|---|
| `TRAE_DATA_DIR` | 账号与历史目录；默认 `%APPDATA%\Auto-Claim\trae` |
| `TRAE_EXE` | 指定 Trae CN 客户端可执行文件；用于计划任务自动拉起，路径无效时不回退 |
| `TRAE_SIGNIN_LOG` | 日志路径（默认 `trae_signin.log`，落在脚本同目录） |
| `TRAE_SIGNIN_LOG_EMPTY` | 设为 `1` 时静默空跑也写日志 |
| `TRAE_BASE_URL` | 覆盖 API 端点，默认 `https://api.trae.cn` |

</details>

<details>
<summary><b>MiniMax Code 环境变量</b></summary>

| 变量 | 作用 |
|---|---|
| `MINIMAX_DATA_DIR` / `MINIMAX_CODE_DATA_DIR` | 指定 MiniMax Code 数据目录（默认按 `~/.minimax` → `~/.mavis` → `~/.minimax-*` 探测） |
| `MINIMAX_AUTH_FILE` | 直接指定 `auth.json` 路径，优先级最高；命名空间由 `auth` 路径反推 |
| `MINIMAX_TOKEN` | 手动提供 access token（只读模式，不写回、不刷新；无法离线校验有效性） |
| `MINIMAX_REGION` | 区域提示：`cn` 或 `en` |
| `MINIMAX_BUILD_ENV` | 环境提示，默认按凭据目录探测（如 `prod`） |
| `MINIMAX_UID` | 旧版登录态的用户 ID 提示 |
| `MINIMAX_SIGNIN_LOG` | 日志路径（默认脚本同目录 `minimax_signin.log`） |
| `MINIMAX_SIGNIN_LOG_EMPTY` | 设为 `1` 时 `silent` 空跑（如今日已签）也写日志 |

</details>

<details>
<summary><b>豆包环境变量</b></summary>

| 变量 | 作用 |
|---|---|
| `DOUBAO_DATA_DIR` | 账号目录，默认 `%APPDATA%\Auto-Claim\doubao` |
| `DOUBAO_COOKIE` | 直接提供 Cookie 串（必须含 `sessionid`），优先级最高，不读账号库 / 浏览器 |
| `DOUBAO_SEED` | 与 `DOUBAO_COOKIE` 搭配的设备标识种子；留空按 Cookie 自动派生 |
| `DOUBAO_PROFILE` | 指定浏览器 / 客户端配置档，如 `Default`、`Profile 1`（`import-local` 也可用 `--profile`） |
| `DOUBAO_CDP_URL` | 官方豆包电脑版 CDP 调试地址，默认 `http://127.0.0.1:9222`；领取签到时连接，必要时按需拉起 |
| `DOUBAO_EXE` | 指定 `Doubao.exe` 路径；留空时自动查找安装目录 / Windows 注册表 |
| `DOUBAO_COOKIE_DB` | 直接指定 Cookies SQLite 文件（便携 / 测试用）；可直接指向文件，或配合 Local State |
| `DOUBAO_LOCAL_STATE` | 指定 `Local State` 文件路径（Windows Cookie 密钥来源） |
| `DOUBAO_NODE` | macOS AES-128-CBC 解密时使用的 Node 可执行文件 |
| `DOUBAO_SIGNIN_LOG` | 日志路径（默认脚本同目录 `doubao_signin.log`） |
| `DOUBAO_SIGNIN_LOG_EMPTY` | 设为 `1` 时 `silent` 空跑也写日志 |

</details>

<details>
<summary><b>控制台环境变量</b></summary>

| 变量 | 作用 |
|---|---|
| `WORKBUDDY_DEMO_SIGNIN` | 直接指定 `signin.py` 路径，跳过自动搜索 |
| `WORKBUDDY_QODER_SIGNIN` / `QODER_SIGNIN` | 直接指定 `qoder_signin.py` 路径 |
| `WORKBUDDY_TRAE_SIGNIN` / `TRAE_SIGNIN` | 直接指定 `trae_signin.py` 路径 |
| `WORKBUDDY_MINIMAX_SIGNIN` / `MINIMAX_SIGNIN` | 直接指定 `minimax_signin.py` 路径 |
| `WORKBUDDY_DOUBAO_SIGNIN` / `DOUBAO_SIGNIN` | 直接指定 `doubao_signin.py` 路径 |
| `QODER_SIGNIN_LOG` | Qoder 日志路径，同时也是监控页读取的日志 |
| `QODER_AUTH_DIR` / `QODER_TOKEN` / `QODER_BASE_URL` | 透传给 `qoder_signin.py` |
| `QODER_EXE` / `TRAE_EXE` | 透传给计划任务脚本，指定要拉起的客户端可执行文件 |
| `TRAE_DATA_DIR` / `TRAE_SIGNIN_LOG` / `TRAE_BASE_URL` | 透传给 `trae_signin.py`：账号目录、日志路径、API 端点 |
| `MINIMAX_DATA_DIR` / `MINIMAX_AUTH_FILE` / `MINIMAX_TOKEN` / `MINIMAX_REGION` / `MINIMAX_BUILD_ENV` / `MINIMAX_SIGNIN_LOG` | 透传给 `minimax_signin.py` |
| `DOUBAO_DATA_DIR` / `DOUBAO_COOKIE` / `DOUBAO_PROFILE` / `DOUBAO_COOKIE_DB` / `DOUBAO_LOCAL_STATE` / `DOUBAO_SEED` / `DOUBAO_NODE` / `DOUBAO_SIGNIN_LOG` | 透传给 `doubao_signin.py` |
| `WORKBUDDY_DEBUG` | `1` 时启用追踪与启动探针，写入 `trace.log` |
| `WORKBUDDY_WATCHDOG` | `0` 时关闭 UI 看门狗（仅调试） |
| `WORKBUDDY_HANG_DUMP` | `0` 时卡死不抓 minidump（只写线程栈） |
| `WORKBUDDY_DISABLE_GPU` | `1` 时给 WebView2 加 `--disable-gpu`，排查 DirectComposition 卡死 |
| `WORKBUDDY_INSTANT_WINDOW` | `1` 时恢复「窗口立刻显示」，不等首帧 |
| `WORKBUDDY_TRAY` | `0` 时不创建托盘图标（调试 / 截图用） |
| `WORKBUDDY_SURFACE_CONSOLE` | `1` 时失败后以托盘态拉起控制台（无窗口/无焦点/去重）；默认不设置，签到完全由计划任务托管 |
| `WORKBUDDY_NO_SURFACE` | `1` 时强制关闭拉起窗口，优先于 `WORKBUDDY_SURFACE_CONSOLE`（兼容旧配置） |

</details>

### 运行时文件

```text
%LOCALAPPDATA%\Auto-Claim\dashboard\
├── last_result.json   上次查询结果（下次启动先渲染，再刷新）
├── growth.json        上次成长中心快照（缓存 + 数据变化比较基线）
├── run.log            历史日志（界面日志区的持久化副本）
├── crash.log          Python 与前端 JS 的异常
├── watchdog.log       UI 看门狗日志；探测记录、卡死线程栈
├── dumps\             卡死时抓的原生 minidump（最多保留 3 份）
├── webview2\          WebView2 持久化用户数据（固定一份，保存页面 / 主题 / 最小化布局）
└── trace.log          仅 WORKBUDDY_DEBUG=1 时产生
```

旧版目录 `%LOCALAPPDATA%\WorkBuddyDashboard\` 会在升级后首次启动时自动迁移；若迁移失败（例如旧进程仍占用日志），本次继续使用旧目录，下次启动再重试。

控制台关闭了 pywebview 的隐私模式（`private_mode=False`），固定使用上表的 `webview2\` 保存 WebView2 用户数据；否则 `localStorage` 会随退出被清理，上次页面、主题与侧边栏最小化状态无法跨重启保留。旧版 pywebview 还会在 `%TEMP%\tmpXXXX\EBWebView` 下按次留下 WebView2 缓存，退出时不会自动回收；升级后如需清理旧缓存，请先确认没有其他 pywebview 程序正在运行。

Qoder 日志默认落在 `qoder_signin.py` 同目录；可用 `QODER_SIGNIN_LOG` 改到别处。

Trae 的账号与历史不在控制台缓存目录，而在：

```text
%APPDATA%\Auto-Claim\trae\
├── accounts.json      多账号（Token / Session 经 DPAPI 加密）
└── checkin.db         签到历史与每日积分快照（SQLite）
```

Trae 日志默认是 `trae_signin.py` 同目录的 `trae_signin.log`，可用 `TRAE_SIGNIN_LOG` 覆盖；`TRAE_DATA_DIR` 可整体搬走数据目录。打包后同样要求 `trae_signin.py` 与 exe 并排。

MiniMax Code 直接使用客户端 OAuth 凭据，不在应用侧另建账号库：

```text
~/.minimax/auth/<buildEnv>/<region>/mcode-public/
├── auth.json          access token / refresh token / 过期时间（续期时原子写回）
├── auth-state.json    generation / expiresAtMs（与 auth.json 同步写回）
└── auth.lock          与桌面端共用的写锁
```

旧版 `%APPDATA%\MiniMax\minimax-agent-cn-config.json` 与 Local Storage JWT 仅作为兜底只读来源。MiniMax 默认日志是 `minimax_signin.py` 同目录的 `minimax_signin.log`，可用 `MINIMAX_SIGNIN_LOG` 覆盖；`MINIMAX_DATA_DIR` / `MINIMAX_CODE_DATA_DIR` 可整体改数据目录。打包后要求 `minimax_signin.py` 与 exe 并排。

豆包账号库不在控制台缓存目录，而在：

```text
%APPDATA%\Auto-Claim\doubao\
└── accounts.json      多账号（Cookie / 设备标识在 Windows 上经 DPAPI 加密）
```

默认日志是 `doubao_signin.py` 同目录的 `doubao_signin.log`，可用 `DOUBAO_SIGNIN_LOG` 覆盖；`DOUBAO_DATA_DIR` 可整体搬走账号库。打包后要求 `doubao_signin.py` 与 exe 并排。

---

## 🔐 安全与隐私

- 只读取**你自己本机**的 WorkBuddy / Qoder CN / Trae / MiniMax Code / 豆包登录态；仓库不含、不内嵌、不传输任何第三方密钥。
- 永远不会打印 `accessToken`、MiniMax refresh token 或豆包 Cookie 原文；`Authorization` 头与 Cookie 不会出现在输出 JSON / 日志里，所有日志统一脱敏。
- 加密路径的密钥只在短生命周期的客户端子进程内使用；不写临时密钥文件、不缓存明文 token、不改写原凭据。
- 凭据助手有独立超时及管道大小限制；原始助手输出不进入日志。
- Qoder 使用 Windows DPAPI / CNG 解密本机登录态；令牌过期后需要重新打开一次 Qoder CN 桌面端。
- Trae 的 Token / Session 在 Windows 上用当前用户的 DPAPI 加密后写入 `accounts.json`；页面只接收掩码字段。导入账号只读扫描客户端文件，不上传凭据。
- MiniMax Code 的 refresh token 续期后会同步写回客户端凭据（一次性 refresh token 若不回写会顶掉桌面端登录态），写回过程与客户端共用 `auth.lock` 并原子替换文件；页面只显示来源、区域、到期时间与路径。
- 豆包的 Cookie 在 Windows 上经当前用户 DPAPI 加密后写入 `accounts.json`；页面与接口只返回账号 ID、备注、来源、是否含会话等元数据，不返回 Cookie。读取浏览器 Cookie 库前先复制到临时目录，只读查询，不改动原库也不上传凭据。
- 控制台自己的缓存和日志写在 `%LOCALAPPDATA%\Auto-Claim\dashboard\`，不写入程序目录。
- 可以安全 fork、分享、在自己机器上运行 —— 它只作用于**你自己的**登录态。

---

## 🗂️ 项目结构

```text
Auto-Claim/
├── signin.py                       # 上游签到 / 成长中心核心
├── qoder_signin.py                 # 上游 Qoder CN 领取脚本
├── trae_signin.py                  # 移植自 TraeTools 的多账号签到 / 用量后端
├── minimax_signin.py               # MiniMax Code 每日签到 + 凭据续期 + 积分账本复核
├── doubao_signin.py                # 豆包多账号每日签到 + Cookie 读取 / 加密账号库
├── client_launcher.py              # 计划任务前静默拉起并隐藏目标客户端
├── automation/windows/             # 本地自动更新 + 计划任务注册模板（默认不启动控制台）
├── install-windows.ps1             # 上游 WorkBuddy 计划任务安装
├── install-qoder-windows.ps1       # 上游 Qoder 计划任务安装
├── auto-claim.plist.example
├── dashboard/                      # 本项目新增：Windows 控制台
│   ├── win_service.py              # 计划任务管理
│   ├── schedule_jitter.py          # 触发时刻随机化 / 跑后重排
│   ├── idle_trigger.py             # 空闲补跑：空闲探测 + 刚跑过就跳过的冷却闸门
│   ├── win_guard.py                # 单实例 + UI 看门狗
│   ├── win_icon.py                 # 窗口 / 任务栏 / 托盘图标
│   ├── win_theme.py                # 系统主题与强调色
│   ├── win_title.py                # Unicode 标题
│   └── webview/
│       ├── app.py                  # pywebview 后端 API
│       ├── assets/                 # index.html / app.js / style.css / 图标
│       ├── test_trae_backend.py    # Trae 后端离线回归测试
│       ├── test_minimax_backend.py # MiniMax 后端 / 静默捕获 / 计划任务回归测试
│       ├── test_doubao_backend.py  # 豆包后端 / 账号库 / 导入 / 计划任务回归测试
│       ├── Auto-Claim-dashboard.spec
│       └── build_exe.py            # 检查 + 打包 + 产物校验
├── docs/                           # 控制台设计、打包、排障、卡死分析
├── tests/                          # 上游测试 + 各平台后端测试（含 MiniMax / 豆包）
└── assets/
    └── dashboard.png               # README 控制台截图
```

`dashboard/` 是控制台主体；`signin.py` / `qoder_signin.py` 与 WorkBuddy / Qoder 安装脚本保持上游实现，便于继续合并上游更新。`trae_signin.py` / `minimax_signin.py` / `doubao_signin.py` 是本项目基于对应参考实现整理的 Python 标准库移植。

---

## 🧪 开发与验证

运行全部单元测试：

```powershell
python -X utf8 -m unittest discover -s tests -v
python -X utf8 -m unittest discover -s dashboard/webview -p "test_*.py" -v
```

构建并校验 exe：

```powershell
python dashboard/webview/build_exe.py
```

更多文档：

- [控制台功能与数据流](docs/gui-dashboard.md)
- [打包与校验流水线](docs/gui-dashboard-packaging.md)
- [排障记录：十个真实问题](docs/gui-dashboard-troubleshooting.md)
- [两次 AppHangB1 卡死事件分析](docs/gui-dashboard-hang-analysis.md)
- [WorkBuddy / Qoder 多账号与手动添加账号可行性](docs/plans/workbuddy-qoder-multi-account.md)

---

## 🩺 常见问题

| 现象 | 处理 |
|---|---|
| `NO_AUTH / 未找到登录凭据` | 先登录一次 WorkBuddy 桌面端（Linux 则是 CodeBuddy CLI）；或设置 `WORKBUDDY_AUTH_FILE` |
| `AUTH_ERROR / UNSUPPORTED_ENVELOPE` | 加密格式尚不支持；更新脚本，反复重新登录不会解决格式不兼容 |
| `AUTH_ERROR / RUNTIME_NOT_FOUND` | 检查客户端安装位置，设置正确的 `WORKBUDDY_EXE` |
| `AUTH_REJECTED / HTTP 401` | 服务端拒绝认证；检查客户端登录状态、凭据对应服务地址及脚本版本 |
| `NETWORK / 网络不可达` | 断网或服务端不可用，**不是**登录问题；等下一次运行或检查网络 |
| 安装计划任务报 `0x80070005` | 用登录 WorkBuddy 的同一账号、以管理员身份启动控制台后再安装 |
| 控制台没有窗口 / 白屏 | 确认 WebView2 Runtime 已安装；先试 `WORKBUDDY_INSTANT_WINDOW=1`；仍异常时开 `WORKBUDDY_DEBUG=1` 看 `trace.log` |
| 控制台突然退出 | 看 `%LOCALAPPDATA%\Auto-Claim\dashboard\watchdog.log` 与 `dumps\`；看门狗判定卡死时会主动退出以保护桌面 |
| Qoder 任务安装失败 | 机器上没有可用的 `pythonw.exe`；安装 Python 3 或把 Python 加入 `PATH` |
| Trae 导入不到账号 | 先登录 Trae 桌面端，再点账号卡片标题栏的「导入账号」；也可以手动粘贴 Cloud-IDE-JWT 或 `X-Cloudide-Session` |
| Trae 提示 `9074` | 设备号不合法；点账号的「换设备」重新生成 16 位数字设备号，每账号独立 |
| Trae 任务安装失败 | 与 Qoder 相同，需要可用的 `pythonw.exe`；修改自动签到时间后要重新「安装 / 修复」 |
| MiniMax `NO_AUTH / 没找到登录态` | 先登录 MiniMax Code 桌面端，或运行 `python minimax_signin.py login` 走设备码登录；也可设 `MINIMAX_TOKEN` |
| MiniMax 签到接口报成功但积分没到账 | 正常防护：脚本会用 `credit/details` 账本复核今天是否入账，确认没入账会判失败并等下一次计划任务补领；账本暂时读不到不会误报失败 |
| MiniMax 凭据提示过期 / `AUTH_READONLY_EXPIRED` | `access token` 已过期且无法续期；重新登录桌面端或 `minimax_signin.py login` |
| 豆包导入不到账号 | 先登录豆包电脑版或 Chrome / Edge / Brave，再点 **从本机导入**；也可 **添加账号** 粘贴含 `sessionid` 的 Cookie，或设置 `DOUBAO_COOKIE` |
| 豆包读取 Cookie 失败 / `v20` | Chrome 等浏览器使用 `v20` 加密 Cookie 时暂不支持自动解密（脚本会跳过并提示）；改用豆包电脑版登录后导入，或在控制台 / `DOUBAO_COOKIE` 手动粘贴 Cookie |
| 豆包签到失败 `710010702` | 上游系统错误，**不是**「无签到任务」；会按失败返回 `ERROR`（退出码 1、`needs_attention=true`），静默模式也写日志且不触发空闲冷却，等待下次补领。真正没有每日签到任务会显示「无签到任务」并列出实际任务类型 |
| 豆包提示未开启调试端口 / 找不到电脑版 | 领取签到需要官方豆包电脑版；脚本会自动查找并拉起 `Doubao.exe --remote-debugging-port=9222`（可用 `DOUBAO_CDP_URL` / `DOUBAO_EXE` 覆盖）。若豆包已在运行，请完全退出（含托盘）后重试，或手动加参数启动 |
| 豆包提示账号不一致 | 官方客户端当前登录账号必须与待签到账号一致（按 `sessionid` 或 `sid_tt` + `uid_tt` 校验）；多账号需在客户端切换到对应账号后再签，脚本不会代其它账号操作 |
| macOS 豆包解密失败 | 需要 Node.js（或安装 `cryptography`）完成 AES-128-CBC，并允许钥匙串访问；可设 `DOUBAO_NODE` 指定 Node |
| MiniMax / 豆包任务安装失败 | 与控制台其它模块一致：在对应页面点 **安装 / 修复** 即可，无独立安装脚本；找不到 `pythonw.exe` 时可退回控制台 exe 自服务入口 |
| 轮询日志里查不到空跑 | 正常——轮询空跑默认不落盘；设 `WORKBUDDY_GROWTH_LOG_EMPTY=1` 可逐轮记录 |
| 连登兑换「进阶」未解锁 | 正常——三档分别要连登满 7 / 14 / 28 天 |
| 调试原始返回 | `python signin.py status` 或 `python signin.py all` |

更多排错细节见 [gui-dashboard-troubleshooting.md](docs/gui-dashboard-troubleshooting.md)。

---

## 🔄 上游 v1.8.6 同步进来的能力

以下能力随上游 [`88lin/workbuddy-auto-signin`](https://github.com/88lin/workbuddy-auto-signin) v1.8.6 一并合入，脚本侧已可直接使用；控制台界面尚未为它们做专门入口。

| | 能力 | 用法 |
|:---:|---|---|
| 👥 | **WorkBuddy 多账号** | `signin.py bind <名字>` 绑定当前登录账号，`accounts` 查看，`use` 切换，`unbind` 解绑；绑定多个后 `auto` / `silent` 会按账号依次轮转，单个账号失败不影响其余 |
| 🪟 | **Windows WorkBuddy AI 版** | 自动识别 AI 版客户端，与国内版凭据互不回退 |
| 🌍 | **Qoder 国际版** | `install-qoder-windows.ps1 -International`，每日 100 Credits；凭据与 CN 版分开读取 |
| 🧹 | **一键卸载脚本** | `uninstall-windows.ps1`、`uninstall-qoder-windows.ps1` |
| 📮 | **Server 酱通知** | 可选，开启后每天把签到结果推到微信 |
| 🚀 | **5.12.1 启动器适配** | 自动定位 `versions/<ver>/WorkBuddy-app.exe`，不再指向拉起壳 |
| 🌐 | **项目官网** | <https://88lin.github.io/workbuddy-auto-signin/> |

---

## 🙏 致谢

- **上游作者 [88lin](https://github.com/88lin)**：本项目的基础来自 [88lin/workbuddy-auto-signin](https://github.com/88lin/workbuddy-auto-signin)。签到 / 成长中心接口、加密凭据处理、Qoder CN 领取、安装脚本和大量文档都由上游完成；没有这个项目，就没有本控制台。
- **[star620/TraeTools](https://github.com/star620/TraeTools)**：Trae 的接口口径、登录态导入、用量统计、历史与飞书通知逻辑来自该项目（MIT）；本项目将其改写为只依赖 Python 标准库的 `trae_signin.py`。
- **[AICivilization/dsh-checkin-all](https://github.com/AICivilization/dsh-checkin-all)**：MiniMax Code 签到 / 积分账本接口与豆包签到协议口径来自该项目（MIT）。
- **[tututashu/doubao-auto-checkin](https://github.com/tututashu/doubao-auto-checkin)**：豆包 Cookie 读取与解密方案参考了该项目（MIT）。
- 上游 `signin.py`、`qoder_signin.py` 和安装脚本在本项目中保持原实现，便于继续合并上游更新。
- 感谢 **pywebview**、**Microsoft WebView2**、**PyInstaller**、**Pillow**（图标生成）和 **Node.js**（构建检查）提供运行 / 构建基础。
- 本项目新增的控制台代码、文档与截图由 [HumanMus1c](https://github.com/HumanMus1c) 维护。

如果这个项目对你有帮助，欢迎给[上游仓库](https://github.com/88lin/workbuddy-auto-signin)和[本项目](https://github.com/HumanMus1c/Auto-Claim)各点一个 ⭐。

---

## 📄 开源协议

本项目沿用上游的 **MIT License**。

- 上游 `signin.py`、`qoder_signin.py`、安装脚本及相关文档：Copyright (c) 2026 [88lin](https://github.com/88lin)
- Trae 后端参考 [star620/TraeTools](https://github.com/star620/TraeTools)：Copyright (c) 2026 star620，MIT License
- MiniMax Code / 豆包协议与解密方案参考 [AICivilization/dsh-checkin-all](https://github.com/AICivilization/dsh-checkin-all)、[tututashu/doubao-auto-checkin](https://github.com/tututashu/doubao-auto-checkin)：Copyright (c) AICivilization、tututashu，MIT License
- 本项目新增的 `dashboard/`、`trae_signin.py`、`minimax_signin.py`、`doubao_signin.py`、控制台文档与截图：Copyright (c) 2026 [HumanMus1c](https://github.com/HumanMus1c)

完整许可文本见 [LICENSE](LICENSE)。你可以自由使用、修改、分发，包括商业用途，但需保留版权声明和许可声明。

---

## ⚠️ 免责声明

> 本项目为**非官方**工具，与腾讯、WorkBuddy、Qoder CN、Trae、MiniMax、字节跳动 / 豆包均无任何隶属关系。签到 / 领取接口系从桌面端行为逆向或推导得到，可能随时变动且不另行通知。使用风险自负；请遵守相关服务条款，仅用于个人自动化。
