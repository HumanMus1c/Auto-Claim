<div align="center">

# Auto-Claim

**WorkBuddy 自动签到 · 成长中心 · Qoder CN 每日 100 Credits · Trae 多账号签到**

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
> 上游提供了 `signin.py`、`qoder_signin.py`、凭据解密、签到 / 成长中心逻辑和系统级定时安装脚本；本项目在其之上新增了 **Windows 桌面控制台 `dashboard/`**，把常用操作、成长中心数据、计划任务和 Qoder CN / Trae 监控收进一个本地窗口。
>
> Trae 后端移植自 [star620/TraeTools](https://github.com/star620/TraeTools)（MIT），并改写为只依赖 Python 标准库的 `trae_signin.py`；本机登录态导入、签到、用量、历史与通知口径与该工具保持一致。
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
| Windows 图形控制台 | — | ✅ 单文件 exe，无终端窗口 |
| 计划任务图形管理 | 安装脚本 | ✅ 安装 / 启停 / 立即运行 / 停止 / 卸载 |
| 成长中心数据浏览 | JSON / 日志 | ✅ 概览卡 + 任务分页 + 进度 |
| 系统主题 / 托盘 / 单实例 | — | ✅ |
| UI 卡死看门狗 | — | ✅ 线程栈 + minidump |
| 打包后自校验 | — | ✅ 源码 / 资源双重核对 |

控制台不新增对服务端的私有接口：

- **写操作**只通过脚本已有的命令入口执行：WorkBuddy 的 `status` / `auto` / `growth` / `claim` / `all`，Qoder CN 的 `doctor` / `status` / `auto`，Trae 的 `status` / `auto` / `usage` / `import-local`。
- **成长中心面板**复用 `signin.py` 的认证链路，直接读取上游同一组 GET 接口用于展示；不另写 crypto，也不改接口协议。
- **Trae 面板**复用 `trae_signin.py` 的账号存储与接口封装；控制台只负责展示、触发和计划任务桥接，不重复实现签到协议。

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

- **每个模块一天多个点，不是一次**：电脑睡眠/关机错过某一次时，不能把当天唯一的机会睡没。WorkBuddy 是 7 次签到 + 6 次轮询（13 次，两个任务交替后每 2 小时一次，覆盖 00:05~23:00），Qoder / Trae 各 8 次（间隔 1~2 小时）。这些点都是独立的 Daily 触发器，错过一个不影响后面的，也不会像「Daily + 每 N 小时重复」那样一错过就永久跳过。
- **空闲补跑兜底（睡眠前 3 次）**：每个任务还挂着一条空闲触发器（`MSFT_TaskIdleTrigger`）——系统判定空闲就跑一次，随后读取当前电源方案的**睡眠/休眠倒计时**，在「现在」到「截止前 10 分钟」之间随机再排 2 个一次性触发器：当次 + 2 次 = 3 次，全部落在倒计时区间内，最后一个点严格不靠近、更不越过睡眠截止。窗口太窄（比如电源方案设成 20 分钟内就睡）时自动减为 2 次或 1 次，绝不硬塞；用户中途回来则剩余的点直接跳过，下一次空闲重新排。Windows 8 以后的空闲判定是「连续 4 分钟没有键鼠输入，且 CPU / 磁盘在检测区间内至少 80% 的时间空闲」，内存占用与电源功率都不参与；全屏播放视频或演示（`ES_DISPLAY_REQUIRED`）会强制系统不算空闲。任务 XML 里的 `IdleDuration` 字段已弃用（UI 还留着但不再生效）。普通空闲触发仍受 30 分钟冷却约束（失败不进冷却），计划点则按排好的窗口执行；面板悬停可看到尚未执行的随机点。
- **登录 / 解锁兜底**：主签到任务（`WorkBuddyAutoSignin` / `QoderDailyCredits` / `TraeDailyCheckin`）还各挂一条登录触发（延迟 2 分钟）和一条解锁触发（`MSFT_TaskSessionStateChangeTrigger`，`StateChange=8`）。息屏 / 锁屏时 Windows 不会产生空闲事件，只有这两条能补上「带着电脑离开、回来解锁」的场景；`WorkBuddyGrowthPoll` 不挂，避免两个 WorkBuddy 任务同时跑。每日时刻、登录、解锁共用 30 分钟冷却：短时间内多次解锁不会重复签到，失败仍不进入冷却。
- **旧任务会自动升级**：重排时读出任务里没有空闲 / 登录 / 解锁触发器，即使时刻没变也会重写一次补上，装过旧版的机器不需要重新点「安装 / 修复」。
- **触发时刻是随机的**：固定整点最容易被判定成脚本行为，每个基准点都会被打散到一个 15 分钟窗口里。随机数来自三层系统熵源——系统时钟的纳秒位、开机至今的分钟数（分钟级事件，与整分钟边界天然错位）、以及 epoch / uptime 各自的 10 分钟边界序号（时间服务、任务计划心跳的粒度），叠加后过 BLAKE2b 打散。面板第一行露的是任务里**实际注册**的时刻（前两个，悬停可看完整列表），不是常量。
- **每跑一次就换一组**：任务结束时会重排——只重抽「今天已经过去」的点，未到的点不动（凌晨跑完就把白天的点一起换掉会让当天少跑 5 次）。每个点在它自己跑完的当天被换掉、第二天生效，所以到第二天零点整组时刻已经全是新的。去重只在同一个进程内做（控制台 exe 的 `--trae-service` 会把脚本钩子和入口各调一遍），跨进程不做时间冷却——否则「手动运行一次」就会把第二天的时刻锁住。
- 每次抽的都是「基准 + 一次新偏移」，锚点始终是配置里的基准点，不是上一次的结果——在上一次结果上再抽会滚雪球（00:20 → 00:25 → 00:40 → 00:57），一个月就漂到白天。旧版状态文件缺少基准点时会从当前配置重新推导并写回，不再拿已经漂过的任务时刻当锚点。
- 有下界的任务只向后浮动：Qoder 必须晚于刷新时刻才能领，签到第一个点往前漂会跨过午夜被算进前一天。

- 面板显示每个任务的状态（未安装 / 就绪 / 运行中 / 已停用）、上次运行时间、上次结果、下次运行时间，以及日志最后一行；任务带有空闲触发器时，排期后面会标「空闲补跑」。
- 支持**安装 / 修复、启用、停用、立即运行、停止、卸载**；安装和卸载需要二次确认。
- 「立即运行」只启动第一个可运行的任务（优先签到任务），避免两个任务同时进入签到 / 成长中心。
- 状态在空闲时每 3 分钟刷新一次，任务运行中每 20 秒刷新一次；停在 Qoder / Trae 页或窗口不可见时跳过轮询。
- 打包运行时任务动作是 `Auto-Claim-dashboard.exe --service silent` / `--service silent-poll`，因此三个计划任务都不需要系统 Python；Qoder / Trae 在能找到系统 `pythonw.exe` 时优先用它，找不到才退回 `--qoder-service` / `--trae-service`。
- **失败会自愈，且不打断你**：任务失败时把原文写进失败记录，自动重新导入本机登录态后重试一次，结果回写记录。若显式设置 `WORKBUDDY_SURFACE_CONSOLE=1`，失败后控制台只以 `--tray` 托盘态启动：没有窗口、没有终端命令行、不抢前台焦点；控制台已经存在（窗口态或托盘态）时不再拉起第二份，点托盘图标即可打开。Trae 的「没有会话 Cookie 可续期，请重新导入本机登录态」就走这条链路。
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
- **账号卡片**：Trae / Qoder CN / WorkBuddy 三页共用同一套账号卡片布局，便于并排辨认与操作；Trae 保留多账号完整操作。
- **计划任务**：Trae 的「计划任务」卡片直接位于账号卡片下方，只操作 `TraeDailyCheckin`，独立于 WorkBuddy / Qoder；修改自动签到时间后，需要重新「安装 / 修复」才会写入 Windows 任务。
- **一键签到**：按设置的账号间隔逐个查询状态，未签到才领取，领取后重新查询以确认实际到账；非会员只计基础积分，会员额外计入连签奖励。
- **主号视图**：签到状态、当月日历、签到历史和用量统计都以主号为准，账号列表仍展示全部账号。
- **用量统计**：按所选天数拉取主号的会话用量，展示积分、Token、缓存命中、按模型汇总和逐会话明细，并列出即将过期的积分。
- **签到历史**：每次成功签到写入本地 SQLite，页面按日期列出积分与会员标记。
- **飞书推送**：在设置中填入机器人 Webhook 后，签到结果会推送到飞书；Webhook 保存在本地，界面不回显，可单独清除。
- 账号中的 Token / Session 在 Windows 上用当前用户的 DPAPI 加密后落盘；页面与公开数据只显示掩码，不返回原文。
- 与 Qoder 一样，Trae 使用独立的 `_TRAE_LOCK` 和日志，互不等待。

### 🎨 外观、启动与桌面集成

- **跟随系统主题与强调色**：读取 Windows DWM 的 `ColorizationColor`，深色 / 浅色主题在创建窗口前就已确定，首帧不闪白。
- **三态主题菜单**：跟随系统 / 浅色 / 深色，手动选择记在 `localStorage`，不会被系统主题覆盖。
- **原生图标自动反色**：窗口、任务栏和托盘图标根据 `AppsUseLightTheme` 在深浅两套 ICO 间切换，后台每 2 秒轮询一次。
- **托盘后台运行**：关闭窗口只是隐藏到托盘（进程与图标继续存活），点托盘图标即可恢复窗口；右键菜单提供「打开控制台 / 退出」，只有「退出」才真正结束进程，且菜单会跟随系统深/浅色自动切换。资源管理器重启后图标会自动重新注册。设 `WORKBUDDY_TRAY=0` 可关闭托盘（关窗即退出）。
- **先就绪再显示**：窗口先以隐藏状态创建，等页面首帧就绪后再显示，避免看到 WebView2 初始化期间的白屏；兜底为 `loaded` 事件和 5 秒定时器。设 `WORKBUDDY_INSTANT_WINDOW=1` 可恢复「窗口立刻显示」。
- **单实例**：第二个实例不会创建 WebView2，而是直接退出；窗口态或托盘态都算「已存在」，不会重复拉起。要打开面板请点托盘图标。
- **按区块懒加载**：指标卡 / 成长中心 / 计划任务分别进入视口时才查询；Qoder / Trae 在首屏空闲后自动异步预取，不占用启动关键路径；启动阶段先用 `last_result.json`、`growth.json` 缓存填充，避免开场一片「—」。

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

- `app.py` / `win_guard.py` / `trae_signin.py` 语法检查
- `app.js` 语法检查与前端事件回归测试
- AST 重复代码检查、CSS 关键选择器检查
- 冻结路径、单实例、原生图标、计划任务模块与 Trae 后端的单元测试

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
- **Python 3.10+**：源码运行或构建时需要；只运行打包好的 exe 时不需要（Qoder / Trae 任务除外，见下）。
- 可选：**Qoder CN 桌面端**已登录，想顺便领每日 100 Credits。
- 可选：**Trae 桌面端**已登录，想管理多账号签到与用量。
- 可选：**Node.js**，仅构建流水线的前端检查需要（CI 使用 22）。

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

> 仓库不收录构建产物。把生成的 exe 与 `signin.py`、`qoder_signin.py`、`trae_signin.py` 放在同一目录即可分发；后两个脚本只在用对应页面时需要。

### 首次使用

1. 确认 WorkBuddy 桌面端已登录；要用 Qoder / Trae 页的话，确认对应桌面端也已登录。
2. 双击 `Auto-Claim-dashboard.exe`（或按方式 A 启动）。
3. 等顶部状态变成「就绪」，指标卡、成长中心和计划任务会按区块自动加载。
4. 在「计划任务」点 **安装 / 修复**，注册两个 WorkBuddy 计划任务；需要时点 **立即运行** 做一次验证。
5. 切到 **Qoder CN** 页，点 **安装 / 修复** 可单独注册 `QoderDailyCredits`；不装也不影响 WorkBuddy。
6. 切到 **Trae** 页，在账号卡片标题栏点 **导入账号**（或手动添加账号），需要自动签到时再安装 `TraeDailyCheckin`。
7. 关闭控制台不会影响计划任务，后台签到仍由 Windows 任务计划程序托管。

> 如果只想用命令行，不装控制台也完全可以：直接使用下方的 `signin.py` / `qoder_signin.py` / `trae_signin.py` 和安装脚本。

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
- **统一账号卡片**：Trae / Qoder CN / WorkBuddy 三页复用同一套账号卡片布局；WorkBuddy / Qoder 为单账号，只移植了适用的签到与刷新。
- **签到状态 / 本月签到**：以主号为准，显示今日签到、连签、本月天数、剩余积分和日历。
- **用量统计 / 签到历史**：按天汇总模型、Token、缓存与积分，并列出最近签到记录。
- **计划任务**：Trae 的「计划任务」卡片位于账号卡片下方，只操作 `TraeDailyCheckin`，不碰 WorkBuddy / Qoder 任务。
- **Trae 日志**：读取 `trae_signin.log` 末尾内容；手动操作结果也会补写。

### 计划任务的实际命令

| 场景 | WorkBuddy 任务动作 | Qoder 任务动作 | Trae 任务动作 |
|---|---|---|---|
| 打包运行 | `Auto-Claim-dashboard.exe --service silent` / `--service silent-poll` | `Auto-Claim-dashboard.exe --qoder-service silent` | `Auto-Claim-dashboard.exe --trae-service silent` |
| 源码运行 | `pythonw.exe dashboard/webview/app.py --service silent` / `--service silent-poll` | `pythonw.exe dashboard/webview/app.py --qoder-service silent` | `pythonw.exe dashboard/webview/app.py --trae-service silent` |

`--service` / `--qoder-service` / `--trae-service` 分支不创建 WebView2，也不触发单实例锁，直接调用控制台后端的 `_invoke()` / `main()`，最终仍然走对应签到脚本的逻辑。因此计划任务和手工执行使用同一套签到逻辑；失败时才由控制台的失败处理链决定是否以 `--tray` 托盘态唤回面板。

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

Trae 目前没有独立安装脚本：在控制台 **Trae** 页点 **安装 / 修复** 即可注册 `TraeDailyCheckin`。它固定执行 `pythonw.exe <trae_signin.py 的绝对路径> silent`，主签到时间取自 Trae 设置，默认 08:05，再按 +1 / +3 / +5 / +7 / +9 / +11 / +13 小时补排七次（一天 8 个点，间隔 1~2 小时）。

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
<summary><b>控制台环境变量</b></summary>

| 变量 | 作用 |
|---|---|
| `WORKBUDDY_DEMO_SIGNIN` | 直接指定 `signin.py` 路径，跳过自动搜索 |
| `WORKBUDDY_QODER_SIGNIN` / `QODER_SIGNIN` | 直接指定 `qoder_signin.py` 路径 |
| `WORKBUDDY_TRAE_SIGNIN` / `TRAE_SIGNIN` | 直接指定 `trae_signin.py` 路径 |
| `QODER_SIGNIN_LOG` | Qoder 日志路径，同时也是监控页读取的日志 |
| `QODER_AUTH_DIR` / `QODER_TOKEN` / `QODER_BASE_URL` | 透传给 `qoder_signin.py` |
| `QODER_EXE` / `TRAE_EXE` | 透传给计划任务脚本，指定要拉起的客户端可执行文件 |
| `TRAE_DATA_DIR` / `TRAE_SIGNIN_LOG` / `TRAE_BASE_URL` | 透传给 `trae_signin.py`：账号目录、日志路径、API 端点 |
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
├── webview2\          WebView2 用户数据（固定一份，不再每次启动写 %TEMP%）
└── trace.log          仅 WORKBUDDY_DEBUG=1 时产生
```

旧版目录 `%LOCALAPPDATA%\WorkBuddyDashboard\` 会在升级后首次启动时自动迁移；若迁移失败（例如旧进程仍占用日志），本次继续使用旧目录，下次启动再重试。

旧版 pywebview 还会在 `%TEMP%\tmpXXXX\EBWebView` 下按次留下 WebView2 缓存，退出时不会自动回收；新版固定使用上表的 `webview2\`，不再按次生成。升级后如需清理旧缓存，请先确认没有其他 pywebview 程序正在运行。

Qoder 日志默认落在 `qoder_signin.py` 同目录；可用 `QODER_SIGNIN_LOG` 改到别处。

Trae 的账号与历史不在控制台缓存目录，而在：

```text
%APPDATA%\Auto-Claim\trae\
├── accounts.json      多账号（Token / Session 经 DPAPI 加密）
└── checkin.db         签到历史与每日积分快照（SQLite）
```

Trae 日志默认是 `trae_signin.py` 同目录的 `trae_signin.log`，可用 `TRAE_SIGNIN_LOG` 覆盖；`TRAE_DATA_DIR` 可整体搬走数据目录。打包后同样要求 `trae_signin.py` 与 exe 并排。

---

## 🔐 安全与隐私

- 只读取**你自己本机**的 WorkBuddy / Qoder CN / Trae 登录态；仓库不含、不内嵌、不传输任何第三方密钥。
- 永远不会打印 `accessToken`；`Authorization` 头不会出现在日志里。
- 加密路径的密钥只在短生命周期的客户端子进程内使用；不写临时密钥文件、不缓存明文 token、不改写原凭据。
- 凭据助手有独立超时及管道大小限制；原始助手输出不进入日志。
- Qoder 使用 Windows DPAPI / CNG 解密本机登录态；令牌过期后需要重新打开一次 Qoder CN 桌面端。
- Trae 的 Token / Session 在 Windows 上用当前用户的 DPAPI 加密后写入 `accounts.json`；页面只接收掩码字段。导入账号只读扫描客户端文件，不上传凭据。
- 控制台自己的缓存和日志写在 `%LOCALAPPDATA%\Auto-Claim\dashboard\`，不写入程序目录。
- 可以安全 fork、分享、在自己机器上运行 —— 它只作用于**你自己的**登录态。

---

## 🗂️ 项目结构

```text
Auto-Claim/
├── signin.py                       # 上游签到 / 成长中心核心
├── qoder_signin.py                 # 上游 Qoder CN 领取脚本
├── trae_signin.py                  # 移植自 TraeTools 的多账号签到 / 用量后端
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
│       ├── Auto-Claim-dashboard.spec
│       └── build_exe.py            # 检查 + 打包 + 产物校验
├── docs/                           # 控制台设计、打包、排障、卡死分析
├── tests/                          # 上游测试 + 成长中心快照差分测试
└── assets/
    └── dashboard.png               # README 控制台截图
```

`dashboard/` 是控制台主体；`signin.py` / `qoder_signin.py` 与 WorkBuddy / Qoder 安装脚本保持上游实现，便于继续合并上游更新。`trae_signin.py` 是本项目对 TraeTools 后端的 Python 标准库移植。

---

## 🧪 开发与验证

运行全部单元测试：

```powershell
python -m unittest discover -s tests -v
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
- 上游 `signin.py`、`qoder_signin.py` 和安装脚本在本项目中保持原实现，便于继续合并上游更新。
- 感谢 **pywebview**、**Microsoft WebView2**、**PyInstaller**、**Pillow**（图标生成）和 **Node.js**（构建检查）提供运行 / 构建基础。
- 本项目新增的控制台代码、文档与截图由 [HumanMus1c](https://github.com/HumanMus1c) 维护。

如果这个项目对你有帮助，欢迎给[上游仓库](https://github.com/88lin/workbuddy-auto-signin)和[本项目](https://github.com/HumanMus1c/Auto-Claim)各点一个 ⭐。

---

## 📄 开源协议

本项目沿用上游的 **MIT License**。

- 上游 `signin.py`、`qoder_signin.py`、安装脚本及相关文档：Copyright (c) 2026 [88lin](https://github.com/88lin)
- Trae 后端参考 [star620/TraeTools](https://github.com/star620/TraeTools)：Copyright (c) 2026 star620，MIT License
- 本项目新增的 `dashboard/`、`trae_signin.py`、控制台文档与截图：Copyright (c) 2026 [HumanMus1c](https://github.com/HumanMus1c)

完整许可文本见 [LICENSE](LICENSE)。你可以自由使用、修改、分发，包括商业用途，但需保留版权声明和许可声明。

---

## ⚠️ 免责声明

> 本项目为**非官方**工具，与腾讯、WorkBuddy、Qoder CN、Trae 均无任何隶属关系。签到 / 领取接口系从桌面端行为逆向或推导得到，可能随时变动且不另行通知。使用风险自负；请遵守相关服务条款，仅用于个人自动化。
