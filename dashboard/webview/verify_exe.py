"""验证 exe 里确实是本版代码。

背景：PyInstaller 的 PYZ 归档会缓存 .pyc，曾出现「exe 时间戳是新的、
内容却是旧逻辑」的故障，且不报任何错。所以打包后必须验证内容。

实现上踩过的坑：直接在 exe 原始字节里 grep 函数名并不可靠——代码被
压缩进 PYZ，字符串可能被压缩流切断。这里改为用 PyInstaller 官方
CArchive API 打开 exe，列出 PYZ 内模块，并解出 app 的字节码检查符号。
"""

import marshal
import os
import sys

EXE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "Auto-Claim-dashboard.exe")

# app.py 里后期才加入的函数名/属性，用作"新版标记"
FINGERPRINTS = ["_diag_dir", "_safe_worker", "_service_main",
                "service_status", "service_action",
                "_growth_snapshot", "_growth_changes",
                "acquire_single_instance", "UIWatchdog",
                "IconManager", "_load_trae", "trae_monitor",
                "trae_service_status", "trae_account_action",
                # MiniMax Code / 豆包监控页、导入与账号库
                "_load_minimax", "minimax_monitor", "minimax_claim",
                "_load_doubao", "doubao_monitor", "doubao_claim",
                "doubao_import", "doubao_account_action",
                "MinimaxDailyCheckin", "DoubaoDailyCheckin",
                # 计划任务解耦系统 Python：exe 自服务入口 + 可读失败提示
                "_side_service_main", "--trae-service", "--qoder-service",
                "--minimax-service", "--doubao-service",
                "describe_error", "_missing_script",
                # 失败自愈：写失败记录、重新导入登录态、限时重试、拉起控制台
                "service_alerts", "service_alert_retry",
                "_handle_service_failure", "_surface_console",
                # 窗口位置/尺寸记忆
                "win_geometry", "ensure_visible",
                # 状态点区分「未安装 / 未登录 / 可用」：桌面端安装与运行探测
                "_desktop_state", "_install_candidates",
                # 数据目录改名 + 旧目录迁移，以及固定 WebView2 缓存目录
                "_migrate_legacy_dir", "webview2",
                # 空闲补跑：空闲触发器 + 「刚跑过就跳过」的本地冷却
                "_record_idle", "_idle_skipped", "idle_trigger"]

# spec 以 datas 形式放在包根的运行期模块；app.py 采用 fail-open import，
# 模块缺失时程序仍能启动但对应功能会静默消失，所以这里单独核对。
# schedule_jitter 例外：win_service 是硬依赖它，缺了整个 --service 都起不来。
REQUIRED_ENTRIES = ["win_theme.py", "win_title.py", "win_guard.py",
                    "win_service.py", "schedule_jitter.py", "idle_trigger.py",
                    "win_icon.py", "win_geometry.py"]


def main():
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(EXE)
    names = list(archive.toc)
    print("CArchive 条目数: %d" % len(names))

    missing_entries = [name for name in REQUIRED_ENTRIES
                       if name not in archive.toc]
    for name in REQUIRED_ENTRIES:
        print("  %-18s %s"
              % (name, "缺失" if name in missing_entries else "存在"))
    if missing_entries:
        print("\n[NG] exe 缺少运行期模块 %s" % ", ".join(missing_entries))
        return 1

    # app 是入口脚本，PyInstaller 把它放在 CArchive 顶层（entry 名就是 "app"），
    # 而不是 PYZ 里——所以直接从 CArchive 取它的字节码。
    if "app" not in archive.toc:
        print("CArchive 里没有 app 条目，无法验证内容")
        return 1

    blob = archive.extract("app")
    print("app 条目大小  : %d 字节" % len(blob))
    code = blob if hasattr(blob, "co_names") else marshal.loads(blob)

    # 收集所有代码对象里的名字
    names_in_code = set()

    def walk(c):
        names_in_code.update(c.co_names)
        for const in c.co_consts:
            if isinstance(const, str):
                names_in_code.add(const)
            elif hasattr(const, "co_names"):
                walk(const)

    walk(code)
    print("app 字节码符号数: %d" % len(names_in_code))

    missing = []
    for probe in FINGERPRINTS:
        ok = probe in names_in_code
        print("  %-18s %s" % (probe, "存在" if ok else "缺失"))
        if not ok:
            missing.append(probe)

    if missing:
        print("\n[NG] exe 缺少新版标识 %s —— 打包的是旧代码"
              % ", ".join(missing))
        return 1

    print("\n[OK] exe 确实是本版代码")
    return 0


if __name__ == "__main__":
    sys.exit(main())