"""打包前后的自检 + 打包，一步到位。

单独跑 pyinstaller 很容易打出"能跑、但跑的是旧代码"的包，而且不报错。
这里把几道检查串在一起，任何一道不过就不打包：

  1. app.py / app.js 无重复代码、语法正确
  2. style.css 关键选择器齐全（曾因批量删 CSS 整块丢失）
  3. 冻结路径逻辑的单元测试
  4. 打包完成后，核对 exe 内确实含本版代码的标志字符串
"""

import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DASHBOARD = os.path.dirname(HERE)
REPO = os.path.dirname(DASHBOARD)
SPEC = os.path.join(HERE, "Auto-Claim-dashboard.spec")
DIST = REPO
NAME = "Auto-Claim-dashboard.exe"

PY = sys.executable
# 子进程统一用 UTF-8 输出，否则中文/符号在 GBK 控制台会被替换或抛异常，
# 退出码随之失真，检查脚本就会被误判为"未通过"
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

# 本进程的 stdout 同样要兜底：检查脚本输出里的 ✓ 在 GBK 控制台
# 会让下面的 print 直接抛 UnicodeEncodeError，构建被误判为失败。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def run(label, args, cwd=None):
    print("\n--- %s ---" % label, flush=True)
    p = subprocess.run(args, cwd=cwd or HERE, capture_output=True,
                       text=True, encoding="utf-8", errors="replace",
                       env=ENV)
    out = (p.stdout or "") + (p.stderr or "")
    print(out.strip()[-1500:], flush=True)
    return p.returncode


def optional_js_test(label, filename):
    """运行本地测试脚本；脚本不存在时跳过。

    这类测试文件不纳入版本控制，新克隆里没有，不能因此阻断打包。
    """
    path = os.path.join(HERE, filename)
    if not os.path.isfile(path):
        print("\n--- %s ---\n（本地测试脚本不存在，跳过）" % label, flush=True)
        return 0
    return run(label, ["node", path])


def pre_checks():
    failed = []

    r = run("语法检查", [PY, "-m", "py_compile",
                        os.path.join(HERE, "app.py"),
                        os.path.join(DASHBOARD, "win_guard.py"),
                        os.path.join(REPO, "trae_signin.py"),
                        os.path.join(REPO, "minimax_signin.py"),
                        os.path.join(REPO, "doubao_signin.py"),
                        os.path.join(REPO, "client_launcher.py")])
    if r != 0:
        failed.append("app.py、win_guard.py、trae_signin.py、minimax_signin.py、doubao_signin.py 或 client_launcher.py 语法错误")

    js = os.path.join(HERE, "assets", "app.js")
    if run("JS 语法检查", ["node", "--check", js]) != 0:
        failed.append("app.js 语法错误")

    if optional_js_test("前端事件回归测试", "test_status_event.js") != 0:
        failed.append("前端事件回归测试未通过")

    js_alert = os.path.join(HERE, "test_service_alert.js")
    if run("计划任务失败提示回归测试", ["node", js_alert]) != 0:
        failed.append("计划任务失败提示回归测试未通过")

    if optional_js_test("侧边栏状态点回归测试", "test_side_dots.js") != 0:
        failed.append("侧边栏状态点回归测试未通过")

    if optional_js_test("侧边栏最小化持久化回归测试",
                        "test_nav_minimize.js") != 0:
        failed.append("侧边栏最小化持久化回归测试未通过")

    if run("重复代码检查", [PY, os.path.join(HERE, "check_dup.py")]) != 0:
        failed.append("存在重复代码块")

    if run("CSS 选择器检查", [PY, os.path.join(HERE, "check_css.py")]) != 0:
        failed.append("style.css 缺关键选择器")

    # 本地测试脚本不纳入版本控制（.gitignore 的 test_*.py）：缺哪个就跳过哪个，
    # 和 optional_js_test() 是同一策略。干净克隆里这些文件本来就没有，不能让
    # 「本地测试不存在」把打包整条链路搞挂。
    modules = ["test_locate_signin", "test_win_guard", "test_win_service",
               "test_win_icon", "test_win_geometry", "test_trae_backend",
               "test_minimax_backend", "test_doubao_backend",
               "test_data_dir", "test_service_recovery",
               "test_schedule_jitter", "test_idle_trigger",
               "test_console_policy"]
    missing = [name for name in modules
               if not os.path.isfile(os.path.join(HERE, name + ".py"))]
    present = [name for name in modules if name not in missing]
    if present:
        label = ("单元测试" if not missing
                 else "单元测试（跳过缺失：%s）" % "、".join(missing))
        if run(label, [PY, "-X", "utf8", "-m", "unittest"] + present) != 0:
            failed.append("单元测试未通过")
    else:
        print("\n--- 单元测试 ---\n（本地测试脚本全部不存在，跳过）", flush=True)

    return failed


def build():
    return run("打包", [PY, "-m", "PyInstaller", "--clean", "--noconfirm",
                        "--distpath", DIST, "--workpath",
                        os.path.join(HERE, "build"), SPEC])


def post_check():
    """核对 exe 里确实是本版代码。

    只比时间戳是不够的：踩过一次 PYZ 字节码缓存的坑——exe 时间戳是新的，
    内容却是旧逻辑。这里改为检查 exe 里是否含本版代码特有的标识字符串。
    """
    exe = os.path.join(DIST, NAME)
    if not os.path.isfile(exe):
        return ["exe 未生成"]

    exe_mtime = os.path.getmtime(exe)

    # 1) 时间戳粗筛。运行期模块是 datas 直接拷进包的，也要算进来；
    #    否则只改 win_guard.py 时，exe 时间戳看起来仍可能比 app.py 新。
    stale = []
    paths = [
        (os.path.join(HERE, "app.py"), "app.py"),
        (os.path.join(HERE, "assets", "app.js"), "assets/app.js"),
        (os.path.join(HERE, "assets", "index.html"), "assets/index.html"),
        (os.path.join(HERE, "assets", "style.css"), "assets/style.css"),
        (SPEC, SPEC),
    ]
    for name in ("win_theme.py", "win_title.py", "win_guard.py",
                 "win_service.py", "schedule_jitter.py", "idle_trigger.py",
                 "win_icon.py"):
        paths.append((os.path.join(DASHBOARD, name), "dashboard/" + name))
    paths.append((os.path.join(REPO, "client_launcher.py"), "client_launcher.py"))
    for path, label in paths:
        if os.path.isfile(path) and os.path.getmtime(path) > exe_mtime + 1:
            stale.append(label)
    if stale:
        return ["exe 比这些源文件旧，打包的是旧代码：%s" % ", ".join(stale)]

    # 2) 内容校验：解包 exe 里的 app 字节码，确认含新版函数符号。
    #    曾用「在 exe 原始字节里 grep 函数名」，不可靠——代码被压缩进 PYZ，
    #    字符串可能被压缩流切断，把正确的包误判为旧的（真踩过）。
    for checker in ("verify_exe.py", "verify_assets.py"):
        r = subprocess.run([PY, os.path.join(HERE, checker), exe],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=ENV)
        print((r.stdout or "") + (r.stderr or ""), flush=True)
        if r.returncode != 0:
            return ["%s 校验未通过（见上方输出）" % checker]

    size = os.path.getsize(exe) / 1024 / 1024
    print("\n--- 产物 ---\n%s  %.1f MB  %s"
          % (NAME, size, time.strftime("%Y-%m-%d %H:%M:%S",
                                      time.localtime(exe_mtime))))
    return []


def main():
    print("=" * 56)
    print("Auto-Claim-dashboard 打包")
    print("=" * 56)

    failed = pre_checks()
    if failed:
        print("\n✗ 打包前检查未通过，已中止：")
        for f in failed:
            print("   · %s" % f)
        return 1

    if build() != 0:
        print("\n✗ 打包失败")
        return 1

    problems = post_check()
    if problems:
        print("\n✗ 打包后检查未通过：")
        for p in problems:
            print("   · %s" % p)
        return 1

    print("\n✓ 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())