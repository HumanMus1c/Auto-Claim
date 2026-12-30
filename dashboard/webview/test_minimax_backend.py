"""MiniMax Code 控制台后端桥接的离线回归测试。

不联网、不读取真实 MiniMax 登录态、不操作本机计划任务：
  - _invoke_minimax() 捕获 quiet 结果、脱敏、还原 emit、转发参数
  - 日志读写与脱敏、摘要格式化
  - _reimport_local() 对 doctor 结果的判定
  - monitor / claim / service / worker 的接口形状与忙碌保护
  - 计划任务子入口的参数与 kind 映射
"""

import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DASHBOARD = os.path.dirname(HERE)
REPO = os.path.dirname(DASHBOARD)
for _path in (HERE, DASHBOARD, REPO):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import app  # noqa: E402
import minimax_signin as m  # noqa: E402

_ENV_KEYS = (
    "MINIMAX_DATA_DIR", "MINIMAX_CODE_DATA_DIR", "MINIMAX_AUTH_FILE",
    "MINIMAX_TOKEN", "MINIMAX_REGION", "MINIMAX_BUILD_ENV",
    "MINIMAX_UID", "MINIMAX_LEGACY_CONFIG", "MINIMAX_LEGACY_LEVELDB",
    "MINIMAX_LS_LEVELDB", "MINIMAX_LEGACY_ORIGIN", "MINIMAX_SEND_YY",
    "MINIMAX_SIGNIN_LOG", "MINIMAX_SIGNIN_LOG_EMPTY", "MINIMAX_READONLY",
    "WORKBUDDY_MINIMAX_SIGNIN", "MINIMAX_SIGNIN",
    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME",
    "WORKBUDDY_DEBUG",
)


class FakeMinimax(object):

    def __init__(self, payload=None, failure=None, exit_code=0):
        self.payload = payload or {"result": "ALREADY",
                                   "report": "SECRET report"}
        self.failure = failure
        self.exit_code = exit_code
        self.calls = []
        self._started_at = 0.0

    def _redact(self, text):
        return text.replace("SECRET", "[REDACTED]")

    def emit(self, out, action, quiet=False):
        self.calls.append(("emit", action, quiet))

    def run(self, action, dry_run=False, once=False, allow_refresh=True):
        self.calls.append(("run", action, dry_run, once, allow_refresh))
        if self.failure is not None:
            raise self.failure
        self.emit(self.payload, action, quiet=True)
        return self.exit_code


class MinimaxBase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mm_backend_")
        self.root = self._tmp.name
        self.home = self._mkdir("home")
        self.appdata = self._mkdir("appdata")
        self.local = self._mkdir("local")
        self.log_path = os.path.join(self.root, "minimax_signin.log")
        self._saved_env = {key: os.environ.get(key) for key in _ENV_KEYS}
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update({
            "USERPROFILE": self.home,
            "HOME": self.home,
            "APPDATA": self.appdata,
            "LOCALAPPDATA": self.local,
            "MINIMAX_DATA_DIR": os.path.join(self.home, ".minimax"),
            "MINIMAX_SIGNIN_LOG": self.log_path,
        })
        self._saved_module = app._MINIMAX_MODULE
        app._MINIMAX_MODULE = m
        self._saved_sensitive = set(m._sensitive_values)
        self._saved_started = m._started_at
        m._sensitive_values.clear()
        m._started_at = time.monotonic()
        self._saved_desktop = dict(app._DESKTOP_CACHE)
        app._DESKTOP_CACHE.clear()
        self.api = app.Api(initial_theme={"dark": True,
                                          "accent": [1, 2, 3]})
        self.addCleanup(self._teardown)

    def _teardown(self):
        app._MINIMAX_MODULE = self._saved_module
        m._sensitive_values.clear()
        m._sensitive_values.update(self._saved_sensitive)
        m._started_at = self._saved_started
        app._DESKTOP_CACHE.clear()
        app._DESKTOP_CACHE.update(self._saved_desktop)
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _mkdir(self, name):
        path = os.path.join(self.root, name)
        os.makedirs(path, exist_ok=True)
        return path

    def _write_script(self):
        path = os.path.join(self.root, "minimax_signin.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# fake\n")
        return path

    def _fake_win_service(self):
        mod = types.ModuleType("win_service")
        calls = []
        mod.calls = calls
        mod.minimax_status = lambda log_path: {
            "ok": True, "tasks": [], "log": log_path}
        mod.minimax_action = lambda action: (
            calls.append(("action", action)),
            {"ok": True, "message": "已执行 " + action})[1]

        def install(script, runner=None, runner_args=None):
            calls.append(("install", script, runner, runner_args))
            return {"ok": True, "message": "已安装"}

        mod.install_minimax = install
        mod.describe_error = lambda exc: {
            "ok": False, "error": str(exc), "code": "x", "hint": "h"}
        return mod


class InvokeMinimaxTest(MinimaxBase):

    def test_quiet_payload_is_captured_redacted_and_emit_restored(self):
        fake = FakeMinimax(exit_code=0)
        saved_emit = fake.emit.__func__
        with mock.patch.object(app, "_load_minimax", return_value=fake):
            code, out = app._invoke_minimax(
                "auto", dry_run=True, once=True, allow_refresh=False)
            again_code, again = app._invoke_minimax("auto")

        self.assertEqual(code, 0)
        self.assertEqual(again_code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["result"], "ALREADY")
        self.assertEqual(payload["report"], "[REDACTED] report")
        self.assertNotIn("SECRET", out)
        self.assertEqual(len(again.splitlines()), 1)
        self.assertIn(("run", "auto", True, True, False), fake.calls)
        self.assertGreater(fake._started_at, 0)
        self.assertIs(fake.emit.__func__, saved_emit)

    def test_exception_and_system_exit_are_reported(self):
        fake = FakeMinimax(failure=RuntimeError("boom"))
        saved_emit = fake.emit.__func__
        with mock.patch.object(app, "_load_minimax", return_value=fake):
            code, out = app._invoke_minimax("auto")
        self.assertEqual(code, 1)
        self.assertIn("RuntimeError: boom", out)
        self.assertIs(fake.emit.__func__, saved_emit)

        fake2 = FakeMinimax(failure=SystemExit(2))
        with mock.patch.object(app, "_load_minimax", return_value=fake2):
            code, out = app._invoke_minimax("auto")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")


class SummarizeAndLogTest(MinimaxBase):

    def test_summarize_minimax(self):
        payload = {
            "result": "CLAIMED",
            "report": "签到成功",
            "description": "今日 +20",
            "points": 20,
            "day_no": 3,
            "consecutive_days": 4,
            "ledger_verified": True,
            "credit_entries": 2,
            "http": 200,
            "token_expires_at": "2027-01-01 00:00:00",
        }
        lines = app.Api._summarize_minimax(payload)
        text = "\n".join(lines)
        self.assertIn("结果", text)
        self.assertIn("CLAIMED", text)
        self.assertIn("签到成功", text)
        self.assertIn("积分", text)
        self.assertIn("20", text)
        self.assertIn("是", text)
        self.assertIn("账本复核", text)
        self.assertEqual(app.Api._summarize_minimax(None), [])
        self.assertEqual(app.Api._summarize_minimax("bad"), [])

        false_lines = app.Api._summarize_minimax(
            {"result": "OK", "ledger_verified": False})
        self.assertIn("否", "\n".join(false_lines))

    def test_append_and_snapshot_round_trip_with_redaction(self):
        snapshot = app._minimax_log_snapshot()
        self.assertEqual(snapshot["path"], self.log_path)
        self.assertIsNone(snapshot["at"])
        self.assertEqual(snapshot["lines"], [])

        m._sensitive_values.add("SECRET123456")
        app._append_minimax_log({
            "result": "OK", "report": "token SECRET123456"})
        app._append_minimax_log(None)
        app._append_minimax_log("not a dict")

        snapshot = app._minimax_log_snapshot()
        self.assertTrue(snapshot["at"])
        self.assertEqual(len(snapshot["lines"]), 1)
        line = snapshot["lines"][0]
        self.assertIn("[REDACTED]", line)
        self.assertNotIn("SECRET123456", line)
        self.assertIn('"result": "OK"', line)

        self.assertEqual(app._minimax_log_path(), self.log_path)
        custom = os.path.join(self.root, "other.log")
        with mock.patch.dict(os.environ, {"MINIMAX_SIGNIN_LOG": custom}):
            self.assertEqual(app._minimax_log_path(), custom)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MINIMAX_SIGNIN_LOG", None)
            self.assertTrue(app._minimax_log_path().endswith(
                "minimax_signin.log"))

    def test_service_failure_and_recovery_log_use_minimax_log(self):
        self.assertEqual(app._service_log_path("minimax"), self.log_path)
        app._append_minimax_log({
            "result": "AUTH_REJECTED", "report": "登录态已过期"})
        tail = app._last_log_payload("minimax")
        self.assertEqual(tail["result"], "AUTH_REJECTED")

        failure = app._service_failure("minimax", 2, "")
        self.assertIsNotNone(failure)
        self.assertEqual(failure["result"], "AUTH_REJECTED")
        self.assertIn("登录态已过期", failure["report"])

        failure2 = app._service_failure(
            "minimax", 2,
            json.dumps({"result": "FAILED", "report": "签到失败"},
                       ensure_ascii=False))
        self.assertEqual(failure2["result"], "FAILED")
        self.assertEqual(failure2["report"], "签到失败")

    def test_log_recovery_writes_three_lines(self):
        app._log_recovery("minimax", {
            "report": "失败原因",
            "reimport_report": "重导结果",
            "retry_report": "重试结果",
        })
        lines = app._minimax_log_snapshot()["lines"]
        self.assertEqual(len(lines), 3)
        text = "\n".join(lines)
        self.assertIn("【自动恢复】计划任务失败：失败原因", text)
        self.assertIn("【自动恢复】重新导入本机登录态：重导结果", text)
        self.assertIn("【自动恢复】重试一次：重试结果", text)


class ReimportTest(MinimaxBase):

    def test_reimport_doctor_ok(self):
        fake = mock.Mock()
        fake.run_doctor.return_value = {
            "result": "OK", "report": "登录态可读"}
        with mock.patch.object(app, "_load_minimax", return_value=fake):
            ok, report = app._reimport_local("minimax")
        self.assertTrue(ok)
        self.assertEqual(report, "登录态可读")

    def test_reimport_refreshable_credential_still_ok(self):
        fake = mock.Mock()
        fake.run_doctor.return_value = {
            "result": "AUTH_REJECTED",
            "credential_path": "auth.json",
            "has_refresh_token": True,
            "report": "已过期",
        }
        with mock.patch.object(app, "_load_minimax", return_value=fake):
            ok, report = app._reimport_local("minimax")
        self.assertTrue(ok)
        self.assertEqual(report, "已过期")

    def test_reimport_failure_and_defaults(self):
        fake = mock.Mock()
        fake.run_doctor.return_value = {
            "result": "NO_AUTH", "report": "没找到登录态"}
        with mock.patch.object(app, "_load_minimax", return_value=fake):
            ok, report = app._reimport_local("minimax")
        self.assertFalse(ok)
        self.assertIn("没找到登录态", report)

        fake.run_doctor.return_value = {
            "result": "NO_AUTH", "credential_path": "", "has_refresh_token": False}
        with mock.patch.object(app, "_load_minimax", return_value=fake):
            ok, report = app._reimport_local("minimax")
        self.assertFalse(ok)
        self.assertEqual(report, "本机 MiniMax Code 登录态不可用")

        fake.run_doctor.side_effect = RuntimeError("boom")
        with mock.patch.object(app, "_load_minimax", return_value=fake):
            ok, report = app._reimport_local("minimax")
        self.assertFalse(ok)
        self.assertIn("RuntimeError: boom", report)


class RegistryFolderTest(MinimaxBase):

    def test_registry_folder_handles_icon_and_exe_paths(self):
        folder = os.path.join(self.root, "Apps", "MiniMax Code")
        os.makedirs(folder, exist_ok=True)
        icon = os.path.join(folder, "uninstallerIcon.ico")
        exe = os.path.join(folder, "MiniMax Code.exe")
        with open(icon, "wb") as fh:
            fh.write(b"ico")
        with open(exe, "wb") as fh:
            fh.write(b"MZ")

        self.assertEqual(app._registry_folder(folder), folder)
        self.assertEqual(
            os.path.normcase(app._registry_folder(folder + os.sep).rstrip("\\/")),
            os.path.normcase(folder))
        self.assertEqual(app._registry_folder(icon), folder)
        self.assertEqual(app._registry_folder(exe), folder)
        self.assertEqual(app._registry_folder('"' + icon + '"'), folder)
        self.assertEqual(app._registry_folder('"' + icon + '",0'), folder)
        self.assertEqual(app._registry_folder(icon + ",0"), folder)
        self.assertEqual(app._registry_folder('  "' + exe + '", -101  '), folder)
        self.assertEqual(
            app._registry_folder(r"D:\Programs\MiniMax Code\uninstallerIcon.ico"),
            r"D:\Programs\MiniMax Code")
        self.assertEqual(app._registry_folder(""), "")
        self.assertEqual(app._registry_folder(None), "")

    def test_registry_folder_preserves_dotted_and_comma_directories(self):
        dotted = os.path.join(self.root, "Apps", "MiniMax Code.v2")
        comma = os.path.join(self.root, "Apps", "MiniMax, 2")
        os.makedirs(dotted, exist_ok=True)
        os.makedirs(comma, exist_ok=True)
        self.assertEqual(app._registry_folder(dotted), dotted)
        self.assertEqual(app._registry_folder(comma), comma)
        self.assertEqual(app._registry_folder('"' + comma + '"'), comma)
        missing = os.path.join(self.root, "Missing, 2")
        self.assertEqual(app._registry_folder(missing), missing)
        self.assertEqual(app._registry_folder('"' + missing + '"'), missing)


class DesktopDetectionTest(MinimaxBase):

    def test_registry_icon_detects_minimax_install_and_running(self):
        folder = os.path.join(self.root, "Programs", "MiniMax Code")
        os.makedirs(folder, exist_ok=True)
        exe = os.path.join(folder, "MiniMax Code.exe")
        icon = os.path.join(folder, "uninstallerIcon.ico")
        for path, data in ((exe, b"MZ"), (icon, b"ico")):
            with open(path, "wb") as fh:
                fh.write(data)

        rows = [("MiniMax Code", "", icon)]
        with mock.patch.object(app, "_registry_installs", return_value=rows), \
             mock.patch.object(app, "_process_images",
                               return_value={"minimax code.exe"}), \
             mock.patch.dict(app._DESKTOP_HINTS["minimax"], {"dirs": ()}):
            state = app._desktop_state("minimax")
        self.assertEqual(state["installed"], True)
        self.assertEqual(state["running"], True)
        self.assertEqual(state["source"], "注册表")
        self.assertEqual(os.path.normcase(state["path"]), os.path.normcase(exe))

    def test_install_location_and_quoted_icon_resolve_minimax_exe(self):
        folder = os.path.join(self.root, "Programs", "MiniMax")
        os.makedirs(folder, exist_ok=True)
        exe = os.path.join(folder, "MiniMax.exe")
        icon = os.path.join(folder, "icon.ico")
        for path, data in ((exe, b"MZ"), (icon, b"ico")):
            with open(path, "wb") as fh:
                fh.write(data)

        cases = [
            [("MiniMax Code", folder, "")],
            [("MiniMax Code", "", '"%s",0' % icon)],
        ]
        for rows in cases:
            with mock.patch.object(app, "_registry_installs",
                                   return_value=rows), \
                 mock.patch.object(app, "_process_images", return_value=set()), \
                 mock.patch.dict(app._DESKTOP_HINTS["minimax"], {"dirs": ()}):
                found, source = app._find_install("minimax")
            self.assertEqual(source, "注册表")
            self.assertEqual(os.path.normcase(found), os.path.normcase(exe))


class MonitorTest(MinimaxBase):

    def test_monitor_missing_script(self):
        with mock.patch.object(app, "MINIMAX",
                               os.path.join(self.root, "missing.py")):
            result = self.api.minimax_monitor()
        self.assertFalse(result["ok"])
        self.assertIn("minimax_signin.py", result["error"])
        self.assertIn("searched", result)
        self.assertEqual(result["path"], os.path.join(self.root, "missing.py"))
        self.assertIn("desktop", result)
        self.assertIn("log", result)

    def test_monitor_reads_status_and_doctor(self):
        script = self._write_script()
        calls = []

        def fake_invoke(action, dry_run=False, once=False,
                        allow_refresh=True):
            calls.append((action, dry_run, once, allow_refresh))
            if action == "status":
                return 0, json.dumps({
                    "result": "OK", "report": "今日可签到", "points": 0,
                }, ensure_ascii=False)
            if action == "doctor":
                return 0, json.dumps({
                    "result": "OK", "report": "登录态可读",
                }, ensure_ascii=False)
            raise AssertionError(action)

        desktop = {"installed": True, "running": False,
                   "path": script, "source": "test"}
        with mock.patch.object(app, "MINIMAX", script), \
             mock.patch.object(app, "_invoke_minimax",
                               side_effect=fake_invoke), \
             mock.patch.object(app, "_desktop_state", return_value=desktop):
            result = self.api.minimax_monitor()

        self.assertTrue(result["ok"])
        self.assertTrue(result["healthy"])
        self.assertEqual(result["status"]["report"], "今日可签到")
        self.assertEqual(result["doctor"]["result"], "OK")
        self.assertIsNone(result["errors"])
        self.assertTrue(result["at"])
        self.assertEqual(result["desktop"], desktop)
        self.assertEqual(result["path"], script)
        self.assertEqual(calls, [("status", False, False, True),
                                 ("doctor", False, False, True)])
        self.assertEqual(self.api._minimax_last["status"]["result"], "OK")

    def test_monitor_busy_returns_cached_data(self):
        desktop = {"installed": False, "running": False}
        self.api._minimax_busy = True
        self.api._minimax_last = {
            "ok": True, "healthy": True,
            "status": {"result": "OK", "report": "上次结果"},
        }
        with mock.patch.object(app, "_invoke_minimax") as invoke, \
             mock.patch.object(app, "_desktop_state", return_value=desktop):
            result = self.api.minimax_monitor()
        invoke.assert_not_called()
        self.assertTrue(result["busy"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"]["report"], "上次结果")
        self.assertEqual(result["desktop"], desktop)
        self.assertIn("log", result)

        self.api._minimax_last = None
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            empty = self.api.minimax_monitor()
        self.assertTrue(empty["busy"])
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["error"], "MiniMax 任务正在执行，请稍后再刷新")

    def test_monitor_reports_partial_errors(self):
        script = self._write_script()

        def fake_invoke(action, dry_run=False, once=False,
                        allow_refresh=True):
            if action == "status":
                return 1, "not json"
            if action == "doctor":
                raise RuntimeError("boom")
            raise AssertionError(action)

        with mock.patch.object(app, "MINIMAX", script), \
             mock.patch.object(app, "_invoke_minimax",
                               side_effect=fake_invoke), \
             mock.patch.object(app, "_desktop_state",
                               return_value={"installed": False}):
            result = self.api.minimax_monitor()
        self.assertFalse(result["ok"])
        self.assertFalse(result["healthy"])
        self.assertIsNone(result["status"])
        self.assertIsNone(result["doctor"])
        self.assertIn("status 未返回 JSON", "\n".join(result["errors"]))
        self.assertIn("doctor: RuntimeError: boom",
                      "\n".join(result["errors"]))

        def fake_only_doctor(action, dry_run=False, once=False,
                             allow_refresh=True):
            if action == "status":
                return 0, "not json"
            return 0, json.dumps({"result": "OK"})

        with mock.patch.object(app, "MINIMAX", script), \
             mock.patch.object(app, "_invoke_minimax",
                               side_effect=fake_only_doctor), \
             mock.patch.object(app, "_desktop_state",
                               return_value={"installed": False}):
            partial = self.api.minimax_monitor()
        self.assertTrue(partial["ok"])
        self.assertFalse(partial["healthy"])
        self.assertEqual(partial["doctor"]["result"], "OK")
        self.assertTrue(partial["errors"])


class ClaimTest(MinimaxBase):

    def test_claim_dispatch_and_guards(self):
        with mock.patch.object(app, "MINIMAX",
                               os.path.join(self.root, "missing.py")):
            missing = self.api.minimax_claim()
        self.assertFalse(missing["ok"])
        self.assertIn("minimax_signin.py", missing["error"])

        script = self._write_script()
        self.api._minimax_busy = True
        with mock.patch.object(app, "MINIMAX", script):
            busy = self.api.minimax_claim()
        self.assertFalse(busy["ok"])
        self.assertIn("已经在执行", busy["error"])

        self.api._minimax_busy = False
        created = []

        class DummyThread(object):
            def __init__(self, target=None, args=(), daemon=None, **kwargs):
                created.append([target, args, daemon])

            def start(self):
                created[-1].append("started")

        with mock.patch.object(app, "MINIMAX", script), \
             mock.patch.object(app.threading, "Thread", DummyThread):
            result = self.api.minimax_claim(dry_run=True)
        self.assertEqual(result, {"ok": True, "dry_run": True})
        self.assertTrue(self.api._minimax_busy)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0][0], self.api._minimax_claim_worker)
        self.assertEqual(created[0][1], (True,))
        self.assertTrue(created[0][2])
        self.assertEqual(created[0][3], "started")
        self.api._minimax_busy = False

    def test_claim_worker_success_pushes_events_and_logs(self):
        self.api._minimax_busy = True
        events = []
        self.api._push = lambda kind, payload: events.append((kind, payload))
        payload = {
            "result": "CLAIMED", "report": "签到成功",
            "points": 20, "day_no": 3, "consecutive_days": 4,
            "ledger_verified": True, "credit_entries": 1,
        }
        with mock.patch.object(app, "_invoke_minimax",
                               return_value=(0, json.dumps(
                                   payload, ensure_ascii=False))):
            self.api._minimax_claim_worker(dry_run=True)

        self.assertFalse(self.api._minimax_busy)
        kinds = [kind for kind, _ in events]
        self.assertIn("minimax_log", kinds)
        self.assertEqual(kinds[-1], "minimax_done")
        done = events[-1][1]
        self.assertEqual(done["exit"], 0)
        self.assertTrue(done["dry_run"])
        self.assertEqual(done["payload"]["result"], "CLAIMED")
        self.assertTrue(done["at"])
        self.assertEqual(len(done["log"]["lines"]), 1)
        self.assertIn("CLAIMED", done["log"]["lines"][0])
        pushed_text = "\n".join(str(p) for k, p in events
                               if k == "minimax_log")
        self.assertIn("签到成功", pushed_text)
        self.assertIn("20", pushed_text)

    def test_claim_worker_exception_marks_error(self):
        self.api._minimax_busy = True
        events = []
        self.api._push = lambda kind, payload: events.append((kind, payload))
        with mock.patch.object(app, "_invoke_minimax",
                               side_effect=RuntimeError("boom")):
            self.api._minimax_claim_worker()

        self.assertFalse(self.api._minimax_busy)
        self.assertEqual(events[-1][0], "minimax_done")
        event = events[-1][1]
        self.assertEqual(event["exit"], 2)
        self.assertIn("RuntimeError: boom", event["error"])
        self.assertIn("MiniMax 签到异常",
                      "\n".join(str(p) for k, p in events
                                if k == "minimax_log"))
        lines = app._minimax_log_snapshot()["lines"]
        self.assertIn("ERROR", lines[-1])
        self.assertIn("boom", lines[-1])


class ServiceTest(MinimaxBase):

    def test_service_status_success_and_failure(self):
        fake = self._fake_win_service()
        with mock.patch.dict(sys.modules, {"win_service": fake}):
            status = self.api.minimax_service_status()
        self.assertTrue(status["ok"])
        self.assertEqual(status["log"], self.log_path)
        self.assertEqual(status["tasks"], [])

        fake.minimax_status = mock.Mock(
            side_effect=RuntimeError("nope"))
        with mock.patch.dict(sys.modules, {"win_service": fake}):
            failed = self.api.minimax_service_status()
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["supported"], os.name == "nt")
        self.assertIn("tasks", failed)
        self.assertIn("code", failed)
        self.assertIn("hint", failed)
        self.assertIn("nope", failed["error"])

    def test_service_action_invalid_and_install_missing(self):
        invalid = self.api.minimax_service_action("refresh")
        self.assertFalse(invalid["ok"])
        self.assertIn("未知服务操作", invalid["error"])

        fake = self._fake_win_service()
        with mock.patch.dict(sys.modules, {"win_service": fake}), \
             mock.patch.object(app, "MINIMAX",
                               os.path.join(self.root, "missing.py")):
            missing = self.api.minimax_service_action("install")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["code"], "file-missing")
        self.assertIn("minimax_signin.py", missing["hint"])
        self.assertTrue(missing["status"]["ok"])

    def test_service_action_install_and_enable(self):
        script = self._write_script()
        fake = self._fake_win_service()
        with mock.patch.dict(sys.modules, {"win_service": fake}), \
             mock.patch.object(app, "MINIMAX", script):
            installed = self.api.minimax_service_action("install")
        self.assertTrue(installed["ok"])
        install_calls = [c for c in fake.calls if c[0] == "install"]
        self.assertEqual(len(install_calls), 1)
        self.assertEqual(install_calls[0][1], script)
        self.assertEqual(install_calls[0][3][-1], "--minimax-service")
        self.assertEqual(installed["status"]["log"], self.log_path)

        with mock.patch.dict(sys.modules, {"win_service": fake}):
            enabled = self.api.minimax_service_action("enable")
        self.assertTrue(enabled["ok"])
        self.assertIn("已执行 enable", enabled["message"])
        self.assertTrue(enabled["status"]["ok"])


class SideEntryTest(MinimaxBase):

    def test_run_side_once_resets_budget_and_restores(self):
        class FakeSide(object):
            def __init__(self):
                self.BUDGET_SECONDS = 300.0
                self._started_at = 0.0
                self.calls = []

            def main(self, argv):
                self.calls.append((argv, self.BUDGET_SECONDS))
                return 0

        fake = FakeSide()
        code = app._run_side_once("minimax", "silent",
                                  loader=lambda: fake, budget=120)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [(["silent"], 120.0)])
        self.assertEqual(fake.BUDGET_SECONDS, 300.0)
        self.assertGreater(fake._started_at, 0)

        class FakeNone(FakeSide):
            def main(self, argv):
                return None

        fake_none = FakeNone()
        self.assertEqual(app._run_side_once("minimax", "silent",
                                            loader=lambda: fake_none), 1)
        self.assertEqual(fake_none.BUDGET_SECONDS, 300.0)

    def test_side_service_main_dispatches_minimax(self):
        loader = lambda: m  # noqa: E731
        self.assertEqual(
            app._side_service_main("minimax-service", loader, ["bogus"]), 2)
        original = app._run_side_once
        try:
            app._run_side_once = mock.Mock(return_value=0)
            with mock.patch.object(app, "_idle_skipped", return_value=False), \
                 mock.patch.object(app, "_handle_service_failure",
                                   return_value=0) as handle, \
                 mock.patch.object(app, "_record_idle") as record_idle, \
                 mock.patch.object(app, "_reshuffle_schedule") as reshuffle:
                code = app._side_service_main("minimax-service", loader,
                                              ["silent"])
            self.assertEqual(code, 0)
            app._run_side_once.assert_called_once_with(
                "minimax", "silent", loader=loader)
            self.assertEqual(handle.call_args.args[:3],
                             ("minimax", "silent", 0))
            record_idle.assert_called_once_with("minimax", True)
            reshuffle.assert_called_once_with("minimax")
        finally:
            app._run_side_once = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
