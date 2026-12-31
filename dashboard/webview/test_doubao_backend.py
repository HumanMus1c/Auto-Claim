"""豆包控制台后端桥接的离线回归测试。

不联网、不读取真实豆包登录态、不操作本机计划任务：
  - _invoke_doubao() 捕获 quiet 结果、脱敏、还原 emit、转发 profile
  - 日志读写与脱敏、摘要格式化
  - _reimport_local() 与豆包 import_local 的桥接
  - monitor / claim / import / account_action / service 的接口形状与保护
  - 计划任务子入口的参数与 kind 映射
"""

import json
import os
import sqlite3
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
import doubao_signin as d  # noqa: E402

_ENV_KEYS = (
    "DOUBAO_DATA_DIR", "DOUBAO_COOKIE", "DOUBAO_COOKIE_DB",
    "DOUBAO_LOCAL_STATE", "DOUBAO_PROFILE", "DOUBAO_SEED",
    "DOUBAO_SIGNIN_LOG", "DOUBAO_SIGNIN_LOG_EMPTY", "DOUBAO_NODE",
    "DOUBAO_CDP_URL", "DOUBAO_EXE",
    "WORKBUDDY_DOUBAO_SIGNIN", "DOUBAO_SIGNIN",
    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME",
    "WORKBUDDY_DEBUG",
)


class FakeDoubao(object):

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

    def run(self, action, dry_run=False, once=False, profile=None):
        self.calls.append(("run", action, dry_run, once, profile))
        if self.failure is not None:
            raise self.failure
        self.emit(self.payload, action, quiet=True)
        return self.exit_code


class DoubaoBase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="db_backend_")
        self.root = self._tmp.name
        self.home = self._mkdir("home")
        self.appdata = self._mkdir("appdata")
        self.local = self._mkdir("local")
        self.data_dir = os.path.join(self.root, "doubao-data")
        self.log_path = os.path.join(self.root, "doubao_signin.log")
        self._saved_env = {key: os.environ.get(key) for key in _ENV_KEYS}
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update({
            "USERPROFILE": self.home,
            "HOME": self.home,
            "APPDATA": self.appdata,
            "LOCALAPPDATA": self.local,
            "DOUBAO_DATA_DIR": self.data_dir,
            "DOUBAO_SIGNIN_LOG": self.log_path,
            "DOUBAO_CDP_URL": "http://127.0.0.1:1",
            "DOUBAO_EXE": os.path.join(self.root, "missing-Doubao.exe"),
        })
        self._saved_module = app._DOUBAO_MODULE
        app._DOUBAO_MODULE = d
        self._saved_sensitive = set(d._sensitive_values)
        self._saved_key_cache = dict(d._KEY_CACHE)
        self._saved_pw_cache = dict(d._PASSWORD_CACHE)
        self._saved_started = d._started_at
        d._sensitive_values.clear()
        d._KEY_CACHE.clear()
        d._PASSWORD_CACHE.clear()
        d._started_at = time.monotonic()
        self._saved_desktop = dict(app._DESKTOP_CACHE)
        app._DESKTOP_CACHE.clear()
        self.api = app.Api(initial_theme={"dark": False,
                                          "accent": [4, 5, 6]})
        self.addCleanup(self._teardown)

    def _teardown(self):
        app._DOUBAO_MODULE = self._saved_module
        d._sensitive_values.clear()
        d._sensitive_values.update(self._saved_sensitive)
        d._KEY_CACHE.clear()
        d._KEY_CACHE.update(self._saved_key_cache)
        d._PASSWORD_CACHE.clear()
        d._PASSWORD_CACHE.update(self._saved_pw_cache)
        d._started_at = self._saved_started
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
        path = os.path.join(self.root, "doubao_signin.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# fake\n")
        return path

    def _make_cookie_db(self):
        db = os.path.join(self.root, "customstore", "Cookies")
        os.makedirs(os.path.dirname(db), exist_ok=True)
        con = sqlite3.connect(db)
        try:
            con.execute(
                "CREATE TABLE cookies (host_key TEXT, name TEXT, value TEXT, "
                "encrypted_value BLOB, expires_utc INTEGER, path TEXT, "
                "is_secure INTEGER, is_httponly INTEGER)")
            con.execute("CREATE TABLE meta (key TEXT, value TEXT)")
            con.execute(
                "INSERT INTO meta (key, value) VALUES ('version', '24')")
            expires = int((time.time() + 3600) * 1000)
            chromium = (expires + 11644473600000) * 1000
            con.execute(
                "INSERT INTO cookies (host_key, name, value, encrypted_value, "
                "expires_utc, path, is_secure, is_httponly) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (".doubao.com", "sessionid", "local-sess-7391", b"",
                 chromium, "/", 1, 1))
            con.commit()
        finally:
            con.close()
        return db

    def _fake_win_service(self):
        mod = types.ModuleType("win_service")
        calls = []
        mod.calls = calls
        mod.doubao_status = lambda log_path: {
            "ok": True, "tasks": [], "log": log_path}
        mod.doubao_action = lambda action: (
            calls.append(("action", action)),
            {"ok": True, "message": "已执行 " + action})[1]

        def install(script, runner=None, runner_args=None):
            calls.append(("install", script, runner, runner_args))
            return {"ok": True, "message": "已安装"}

        mod.install_doubao = install
        mod.describe_error = lambda exc: {
            "ok": False, "error": str(exc), "code": "x", "hint": "h"}
        return mod


class InvokeDoubaoTest(DoubaoBase):

    def test_quiet_payload_is_captured_redacted_and_emit_restored(self):
        fake = FakeDoubao(exit_code=0)
        saved_emit = fake.emit.__func__
        with mock.patch.object(app, "_load_doubao", return_value=fake):
            code, out = app._invoke_doubao(
                "auto", dry_run=True, once=True, profile="Profile 1")
            again_code, again = app._invoke_doubao("auto")

        self.assertEqual(code, 0)
        self.assertEqual(again_code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["result"], "ALREADY")
        self.assertEqual(payload["report"], "[REDACTED] report")
        self.assertNotIn("SECRET", out)
        self.assertEqual(len(again.splitlines()), 1)
        self.assertIn(("run", "auto", True, True, "Profile 1"), fake.calls)
        self.assertGreater(fake._started_at, 0)
        self.assertIs(fake.emit.__func__, saved_emit)

    def test_exception_and_system_exit_are_reported(self):
        fake = FakeDoubao(failure=RuntimeError("boom"))
        saved_emit = fake.emit.__func__
        with mock.patch.object(app, "_load_doubao", return_value=fake):
            code, out = app._invoke_doubao("auto")
        self.assertEqual(code, 1)
        self.assertIn("RuntimeError: boom", out)
        self.assertIs(fake.emit.__func__, saved_emit)

        fake2 = FakeDoubao(failure=SystemExit(2))
        with mock.patch.object(app, "_load_doubao", return_value=fake2):
            code, out = app._invoke_doubao("auto")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")


class SummarizeAndLogTest(DoubaoBase):

    def test_summarize_doubao(self):
        payload = {
            "result": "CLAIMED",
            "report": "签到完成",
            "points": 12,
            "signed": 1,
            "already": 0,
            "no_task": 0,
            "failed": 0,
            "accounts": 1,
            "per_account": [
                {"ok": True, "name": "账号甲", "points": 12,
                 "message": "+12"},
                {"ok": False, "name": "账号乙", "outcome": "no_task",
                 "message": "无任务"},
                "not a dict",
            ],
        }
        text = "\n".join(app.Api._summarize_doubao(payload))
        self.assertIn("签到完成", text)
        self.assertIn("本次获得", text)
        self.assertIn("成功", text)
        self.assertIn("✔ 账号甲 +12", text)
        self.assertIn("✖ 账号乙 无任务", text)
        self.assertEqual(app.Api._summarize_doubao(None), [])
        self.assertEqual(app.Api._summarize_doubao("bad"), [])

    def test_append_and_snapshot_round_trip_with_redaction(self):
        snapshot = app._doubao_log_snapshot()
        self.assertEqual(snapshot["path"], self.log_path)
        self.assertIsNone(snapshot["at"])
        self.assertEqual(snapshot["lines"], [])

        d._sensitive_values.add("COOKIE_SECRET_123")
        app._append_doubao_log({
            "result": "OK", "report": "cookie COOKIE_SECRET_123"})
        app._append_doubao_log(None)
        app._append_doubao_log("not a dict")

        snapshot = app._doubao_log_snapshot()
        self.assertTrue(snapshot["at"])
        self.assertEqual(len(snapshot["lines"]), 1)
        line = snapshot["lines"][0]
        self.assertIn("[REDACTED]", line)
        self.assertNotIn("COOKIE_SECRET_123", line)
        self.assertIn('"result": "OK"', line)

        self.assertEqual(app._doubao_log_path(), self.log_path)
        custom = os.path.join(self.root, "other.log")
        with mock.patch.dict(os.environ, {"DOUBAO_SIGNIN_LOG": custom}):
            self.assertEqual(app._doubao_log_path(), custom)
        os.environ.pop("DOUBAO_SIGNIN_LOG", None)
        self.assertTrue(app._doubao_log_path().endswith("doubao_signin.log"))
        os.environ["DOUBAO_SIGNIN_LOG"] = self.log_path

    def test_service_failure_and_recovery_log_use_doubao_log(self):
        self.assertEqual(app._service_log_path("doubao"), self.log_path)
        app._append_doubao_log({
            "result": "AUTH_ERROR", "report": "豆包登录态失效"})
        tail = app._last_log_payload("doubao")
        self.assertEqual(tail["result"], "AUTH_ERROR")

        failure = app._service_failure("doubao", 2, "")
        self.assertIsNotNone(failure)
        self.assertEqual(failure["result"], "AUTH_ERROR")
        self.assertIn("豆包登录态失效", failure["report"])

        failure2 = app._service_failure(
            "doubao", 0,
            json.dumps({"result": "AUTH_ERROR", "report": "鉴权失败"},
                       ensure_ascii=False))
        self.assertIsNotNone(failure2)
        self.assertEqual(failure2["result"], "AUTH_ERROR")

    def test_log_recovery_writes_three_lines(self):
        app._log_recovery("doubao", {
            "report": "失败原因",
            "reimport_report": "重导结果",
            "retry_report": "重试结果",
        })
        lines = app._doubao_log_snapshot()["lines"]
        self.assertEqual(len(lines), 3)
        text = "\n".join(lines)
        self.assertIn("【自动恢复】计划任务失败：失败原因", text)
        self.assertIn("【自动恢复】重新导入本机登录态：重导结果", text)
        self.assertIn("【自动恢复】重试一次：重试结果", text)


class ReimportTest(DoubaoBase):

    def test_reimport_imported_or_updated_is_ok(self):
        fake = mock.Mock()
        fake.import_local.return_value = {
            "imported": [{"id": "db-1"}], "updated": [],
            "message": "导入 1 个豆包账号"}
        with mock.patch.object(app, "_load_doubao", return_value=fake):
            ok, report = app._reimport_local("doubao")
        self.assertTrue(ok)
        self.assertEqual(report, "导入 1 个豆包账号")

        fake.import_local.return_value = {
            "imported": [], "updated": [{"id": "db-1"}],
            "message": "更新 1 个豆包账号"}
        with mock.patch.object(app, "_load_doubao", return_value=fake):
            ok, report = app._reimport_local("doubao")
        self.assertTrue(ok)
        self.assertIn("更新 1 个", report)

    def test_reimport_failure_defaults_and_exception(self):
        fake = mock.Mock()
        fake.import_local.return_value = {
            "imported": [], "updated": [], "message": "没找到本机豆包登录态"}
        with mock.patch.object(app, "_load_doubao", return_value=fake):
            ok, report = app._reimport_local("doubao")
        self.assertFalse(ok)
        self.assertIn("没找到", report)

        fake.import_local.return_value = {"imported": [], "updated": []}
        with mock.patch.object(app, "_load_doubao", return_value=fake):
            ok, report = app._reimport_local("doubao")
        self.assertFalse(ok)
        self.assertEqual(report, "本机豆包登录态不可用")

        fake.import_local.side_effect = RuntimeError("boom")
        with mock.patch.object(app, "_load_doubao", return_value=fake):
            ok, report = app._reimport_local("doubao")
        self.assertFalse(ok)
        self.assertIn("RuntimeError: boom", report)


class DesktopDetectionTest(DoubaoBase):

    def test_registry_icon_detects_doubao_install_and_running(self):
        folder = os.path.join(self.root, "HRSoftstore", "Install", "doubao")
        os.makedirs(folder, exist_ok=True)
        exe = os.path.join(folder, "Doubao.exe")
        icon = os.path.join(folder, "icon.ico")
        for path, data in ((exe, b"MZ"), (icon, b"ico")):
            with open(path, "wb") as fh:
                fh.write(data)

        rows = [("豆包", "", '"%s",0' % icon)]
        with mock.patch.object(app, "_registry_installs", return_value=rows), \
             mock.patch.object(app, "_process_images",
                               return_value={"doubao.exe", "explorer.exe"}), \
             mock.patch.dict(app._DESKTOP_HINTS["doubao"], {"dirs": ()}):
            state = app._desktop_state("doubao")
        self.assertEqual(state["installed"], True)
        self.assertEqual(state["running"], True)
        self.assertEqual(state["source"], "注册表")
        self.assertEqual(os.path.normcase(state["path"]), os.path.normcase(exe))


class MonitorTest(DoubaoBase):

    def test_monitor_missing_script(self):
        with mock.patch.object(app, "DOUBAO",
                               os.path.join(self.root, "missing.py")):
            result = self.api.doubao_monitor()
        self.assertFalse(result["ok"])
        self.assertIn("doubao_signin.py", result["error"])
        self.assertIn("searched", result)
        self.assertEqual(result["path"], os.path.join(self.root, "missing.py"))
        self.assertIn("desktop", result)
        self.assertIn("log", result)

    def test_monitor_reads_status_doctor_and_public_accounts(self):
        script = self._write_script()
        d.add_account("sessionid=monitor-session-12345; sid_tt=abc",
                      name="监控号", seed="seed-1")
        calls = []

        def fake_invoke(action, dry_run=False, once=False, profile=None):
            calls.append((action, profile))
            if action == "status":
                return 0, json.dumps({
                    "result": "OK", "report": "今日可签到",
                    "accounts": 1, "per_account": [],
                    "time_zone": "Asia/Shanghai", "day": "2026-12-28",
                }, ensure_ascii=False)
            if action == "doctor":
                return 0, json.dumps({
                    "result": "OK", "report": "检测到 1 个账号",
                    "accounts": 1, "stored": True,
                }, ensure_ascii=False)
            raise AssertionError(action)

        desktop = {"installed": True, "running": True,
                   "path": script, "source": "test"}
        with mock.patch.object(app, "DOUBAO", script), \
             mock.patch.object(app, "_invoke_doubao",
                               side_effect=fake_invoke), \
             mock.patch.object(app, "_desktop_state", return_value=desktop):
            result = self.api.doubao_monitor(profile="Profile 1")

        self.assertTrue(result["ok"])
        self.assertTrue(result["healthy"])
        self.assertEqual(result["status"]["report"], "今日可签到")
        self.assertEqual(result["doctor"]["result"], "OK")
        self.assertIsNone(result["errors"])
        self.assertTrue(result["at"])
        self.assertEqual(result["desktop"], desktop)
        self.assertEqual(result["path"], script)
        self.assertEqual(calls, [("status", "Profile 1"),
                                 ("doctor", "Profile 1")])
        self.assertEqual(len(result["accounts"]), 1)
        row = result["accounts"][0]
        self.assertEqual(row["name"], "监控号")
        self.assertEqual(row["source"], "manual")
        self.assertNotIn("cookie", row)
        self.assertNotIn("seed", row)
        self.assertTrue(row["id"].startswith("db-"))
        self.assertTrue(row["added_at"])
        self.assertEqual(self.api._doubao_last["accounts"], result["accounts"])

    def test_monitor_busy_returns_cached_data(self):
        desktop = {"installed": False, "running": False}
        self.api._doubao_busy = True
        self.api._doubao_last = {
            "ok": True, "healthy": True,
            "status": {"result": "OK", "report": "上次结果"},
            "accounts": [{"id": "db-x", "name": "缓存号"}],
        }
        with mock.patch.object(app, "_invoke_doubao") as invoke, \
             mock.patch.object(app, "_desktop_state", return_value=desktop):
            result = self.api.doubao_monitor()
        invoke.assert_not_called()
        self.assertTrue(result["busy"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"]["report"], "上次结果")
        self.assertEqual(result["accounts"][0]["name"], "缓存号")
        self.assertEqual(result["desktop"], desktop)
        self.assertIn("log", result)

        self.api._doubao_last = None
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            empty = self.api.doubao_monitor()
        self.assertTrue(empty["busy"])
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["error"], "豆包任务正在执行，请稍后再刷新")

    def test_monitor_reports_partial_errors(self):
        script = self._write_script()

        def fake_invoke(action, dry_run=False, once=False, profile=None):
            if action == "status":
                raise RuntimeError("sboom")
            return 0, json.dumps({"result": "OK", "report": "doctor ok"},
                                 ensure_ascii=False)

        with mock.patch.object(app, "DOUBAO", script), \
             mock.patch.object(app, "_invoke_doubao",
                               side_effect=fake_invoke), \
             mock.patch.object(app, "_desktop_state",
                               return_value={"installed": False}):
            result = self.api.doubao_monitor()
        self.assertTrue(result["ok"])
        self.assertFalse(result["healthy"])
        self.assertIsNone(result["status"])
        self.assertEqual(result["doctor"]["result"], "OK")
        self.assertIn("status: RuntimeError: sboom",
                      "\n".join(result["errors"]))

        with mock.patch.object(app, "DOUBAO", script), \
             mock.patch.object(app, "_invoke_doubao",
                               return_value=(1, "not json")), \
             mock.patch.object(app, "_desktop_state",
                               return_value={"installed": False}):
            broken = self.api.doubao_monitor()
        self.assertFalse(broken["ok"])
        self.assertFalse(broken["healthy"])
        self.assertIn("status 未返回 JSON", "\n".join(broken["errors"]))
        self.assertIn("doctor 未返回 JSON", "\n".join(broken["errors"]))


class ClaimTest(DoubaoBase):

    def test_claim_dispatch_and_guards(self):
        with mock.patch.object(app, "DOUBAO",
                               os.path.join(self.root, "missing.py")):
            missing = self.api.doubao_claim()
        self.assertFalse(missing["ok"])
        self.assertIn("doubao_signin.py", missing["error"])

        script = self._write_script()
        self.api._doubao_busy = True
        with mock.patch.object(app, "DOUBAO", script):
            busy = self.api.doubao_claim()
        self.assertFalse(busy["ok"])
        self.assertIn("已经在执行", busy["error"])

        self.api._doubao_busy = False
        created = []

        class DummyThread(object):
            def __init__(self, target=None, args=(), daemon=None, **kwargs):
                created.append([target, args, daemon])

            def start(self):
                created[-1].append("started")

        with mock.patch.object(app, "DOUBAO", script), \
             mock.patch.object(app.threading, "Thread", DummyThread):
            result = self.api.doubao_claim(dry_run=True,
                                           profile="Profile 2")
        self.assertEqual(result, {"ok": True, "dry_run": True})
        self.assertTrue(self.api._doubao_busy)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0][0], self.api._doubao_claim_worker)
        self.assertEqual(created[0][1], (True, "Profile 2"))
        self.assertTrue(created[0][2])
        self.assertEqual(created[0][3], "started")
        self.api._doubao_busy = False

    def test_claim_worker_success_pushes_events_and_logs(self):
        self.api._doubao_busy = True
        events = []
        self.api._push = lambda kind, payload: events.append((kind, payload))
        payload = {
            "result": "CLAIMED", "report": "签到完成", "points": 12,
            "signed": 1, "already": 0, "no_task": 0, "failed": 0,
            "accounts": 1,
            "per_account": [{
                "id": "db-1", "name": "账号一", "ok": True,
                "outcome": "signed", "points": 12, "message": "+12",
            }],
        }
        with mock.patch.object(app, "_invoke_doubao",
                               return_value=(0, json.dumps(
                                   payload, ensure_ascii=False))) as invoke:
            self.api._doubao_claim_worker(dry_run=False,
                                          profile="Profile 1")

        invoke.assert_called_once_with("auto", dry_run=False,
                                       profile="Profile 1")
        self.assertFalse(self.api._doubao_busy)
        kinds = [kind for kind, _ in events]
        self.assertIn("doubao_log", kinds)
        self.assertEqual(kinds[-1], "doubao_done")
        done = events[-1][1]
        self.assertEqual(done["exit"], 0)
        self.assertFalse(done["dry_run"])
        self.assertEqual(done["payload"]["result"], "CLAIMED")
        self.assertTrue(done["at"])
        self.assertEqual(len(done["log"]["lines"]), 1)
        self.assertIn("CLAIMED", done["log"]["lines"][0])
        pushed_text = "\n".join(str(p) for k, p in events
                               if k == "doubao_log")
        self.assertIn("签到完成", pushed_text)
        self.assertIn("账号一", pushed_text)

    def test_claim_worker_exception_marks_error(self):
        self.api._doubao_busy = True
        events = []
        self.api._push = lambda kind, payload: events.append((kind, payload))
        with mock.patch.object(app, "_invoke_doubao",
                               side_effect=RuntimeError("boom")):
            self.api._doubao_claim_worker()

        self.assertFalse(self.api._doubao_busy)
        self.assertEqual(events[-1][0], "doubao_done")
        event = events[-1][1]
        self.assertEqual(event["exit"], 2)
        self.assertIn("RuntimeError: boom", event["error"])
        self.assertIn("豆包签到异常",
                      "\n".join(str(p) for k, p in events
                                if k == "doubao_log"))
        lines = app._doubao_log_snapshot()["lines"]
        self.assertIn("ERROR", lines[-1])
        self.assertIn("boom", lines[-1])


class ImportTest(DoubaoBase):

    def test_import_missing_and_busy(self):
        with mock.patch.object(app, "DOUBAO",
                               os.path.join(self.root, "missing.py")):
            missing = self.api.doubao_import()
        self.assertFalse(missing["ok"])
        self.assertIn("doubao_signin.py", missing["error"])

        script = self._write_script()
        self.api._doubao_busy = True
        with mock.patch.object(app, "DOUBAO", script):
            busy = self.api.doubao_import()
        self.assertFalse(busy["ok"])
        self.assertIn("正在执行", busy["error"])
        self.api._doubao_busy = False

    def test_import_override_cookie_db_round_trip(self):
        script = self._write_script()
        db = self._make_cookie_db()
        os.environ["DOUBAO_COOKIE_DB"] = db
        with mock.patch.object(app, "DOUBAO", script), \
             mock.patch.object(d, "_windows_key",
                               return_value=b"\x00" * 32):
            first = self.api.doubao_import()
            second = self.api.doubao_import()
        self.assertTrue(first["ok"])
        self.assertEqual(first["result"], "OK")
        self.assertEqual(first["found"], 1)
        self.assertEqual(len(first["imported"]), 1)
        self.assertEqual(first["updated"], [])
        self.assertEqual(first["errors"], [])
        self.assertIn("导入 1 个", first["report"])
        self.assertTrue(second["ok"])
        self.assertEqual(second["result"], "OK")
        self.assertEqual(second["imported"], [])
        self.assertEqual(len(second["updated"]), 1)
        self.assertIn("更新 1 个", second["report"])
        stored = d.load_accounts()
        self.assertEqual(len(stored), 1)
        self.assertIn("sessionid=local-sess-7391", stored[0]["cookie"])
        snapshot = app._doubao_log_snapshot()
        self.assertGreaterEqual(len(snapshot["lines"]), 2)
        self.assertIn('"result": "OK"', snapshot["lines"][-1])

    def test_import_no_login_and_exception(self):
        script = self._write_script()
        os.environ.pop("DOUBAO_COOKIE_DB", None)
        with mock.patch.object(app, "DOUBAO", script), \
             mock.patch.object(d, "find_doubao_logins", return_value=[]):
            none = self.api.doubao_import()
        self.assertFalse(none["ok"])
        self.assertEqual(none["result"], "NO_AUTH")
        self.assertIn("没找到", none["report"])
        self.assertEqual(none["imported"], [])
        self.assertEqual(none["found"], 0)

        with mock.patch.object(app, "DOUBAO", script), \
             mock.patch.object(d, "import_local",
                               side_effect=RuntimeError("boom")):
            failed = self.api.doubao_import()
        self.assertFalse(failed["ok"])
        self.assertIn("RuntimeError: boom", failed["error"])


class AccountActionTest(DoubaoBase):

    def test_invalid_and_busy_actions(self):
        invalid = self.api.doubao_account_action("edit")
        self.assertFalse(invalid["ok"])
        self.assertIn("未知账号操作", invalid["error"])

        self.api._doubao_busy = True
        busy = self.api.doubao_account_action("add", payload={})
        self.assertFalse(busy["ok"])
        self.assertIn("正在执行", busy["error"])
        self.api._doubao_busy = False

    def test_add_rename_remove_round_trip(self):
        cookie = "sessionid=manual-sess-98765; sid_tt=tt1"
        added = self.api.doubao_account_action("add", payload={
            "cookie": cookie, "name": "手动号", "seed": "manual-seed"})
        self.assertTrue(added["ok"])
        self.assertIn("手动号", added["report"])
        summary = added["account"]
        self.assertTrue(summary["id"].startswith("db-"))
        self.assertNotIn("cookie", summary)
        self.assertNotIn("manual-sess-98765", json.dumps(added,
                                                        ensure_ascii=False))
        stored = d.load_accounts()
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["name"], "手动号")
        self.assertEqual(stored[0]["seed"], "manual-seed")
        self.assertIn("sessionid=manual-sess-98765", stored[0]["cookie"])
        lines = app._doubao_log_snapshot()["lines"]
        self.assertNotIn("manual-sess-98765", "\n".join(lines))

        account_id = summary["id"]
        renamed = self.api.doubao_account_action(
            "rename", account_id=account_id,
            payload={"name": "改名号"})
        self.assertTrue(renamed["ok"])
        self.assertIn("已重命名", renamed["report"])
        self.assertEqual(d.load_accounts()[0]["name"], "改名号")

        missing_rename = self.api.doubao_account_action(
            "rename", account_id="db-missing", payload={"name": "x"})
        self.assertFalse(missing_rename["ok"])
        self.assertEqual(missing_rename["error"], "账号不存在")

        removed = self.api.doubao_account_action(
            "remove", account_id=account_id)
        self.assertTrue(removed["ok"])
        self.assertIn("已删除", removed["report"])
        self.assertEqual(d.load_accounts(), [])

        missing_remove = self.api.doubao_account_action(
            "remove", account_id=account_id)
        self.assertFalse(missing_remove["ok"])
        self.assertEqual(missing_remove["error"], "账号不存在")

    def test_add_invalid_cookie_reports_error(self):
        result = self.api.doubao_account_action(
            "add", payload={"cookie": "sid_tt=only"})
        self.assertFalse(result["ok"])
        self.assertIn("SetupError", result["error"])
        self.assertIn("sessionid", result["error"])
        self.assertEqual(d.load_accounts(), [])


class ServiceTest(DoubaoBase):

    def test_service_status_success_and_failure(self):
        fake = self._fake_win_service()
        with mock.patch.dict(sys.modules, {"win_service": fake}):
            status = self.api.doubao_service_status()
        self.assertTrue(status["ok"])
        self.assertEqual(status["log"], self.log_path)
        self.assertEqual(status["tasks"], [])

        fake.doubao_status = mock.Mock(
            side_effect=RuntimeError("nope"))
        with mock.patch.dict(sys.modules, {"win_service": fake}):
            failed = self.api.doubao_service_status()
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["supported"], os.name == "nt")
        self.assertIn("tasks", failed)
        self.assertIn("code", failed)
        self.assertIn("hint", failed)
        self.assertIn("nope", failed["error"])

    def test_service_action_invalid_and_install_missing(self):
        invalid = self.api.doubao_service_action("refresh")
        self.assertFalse(invalid["ok"])
        self.assertIn("未知服务操作", invalid["error"])

        fake = self._fake_win_service()
        with mock.patch.dict(sys.modules, {"win_service": fake}), \
             mock.patch.object(app, "DOUBAO",
                               os.path.join(self.root, "missing.py")):
            missing = self.api.doubao_service_action("install")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["code"], "file-missing")
        self.assertIn("doubao_signin.py", missing["hint"])
        self.assertTrue(missing["status"]["ok"])

    def test_service_action_install_and_enable(self):
        script = self._write_script()
        fake = self._fake_win_service()
        with mock.patch.dict(sys.modules, {"win_service": fake}), \
             mock.patch.object(app, "DOUBAO", script):
            installed = self.api.doubao_service_action("install")
        self.assertTrue(installed["ok"])
        install_calls = [c for c in fake.calls if c[0] == "install"]
        self.assertEqual(len(install_calls), 1)
        self.assertEqual(install_calls[0][1], script)
        self.assertEqual(install_calls[0][3][-1], "--doubao-service")
        self.assertEqual(installed["status"]["log"], self.log_path)

        with mock.patch.dict(sys.modules, {"win_service": fake}):
            enabled = self.api.doubao_service_action("enable")
        self.assertTrue(enabled["ok"])
        self.assertIn("已执行 enable", enabled["message"])
        self.assertTrue(enabled["status"]["ok"])


class SideEntryTest(DoubaoBase):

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
        code = app._run_side_once("doubao", "silent",
                                  loader=lambda: fake, budget=120)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [(["silent"], 120.0)])
        self.assertEqual(fake.BUDGET_SECONDS, 300.0)
        self.assertGreater(fake._started_at, 0)

    def test_side_service_main_dispatches_doubao(self):
        loader = lambda: d  # noqa: E731
        self.assertEqual(
            app._side_service_main("doubao-service", loader, ["bogus"]), 2)
        original = app._run_side_once
        try:
            app._run_side_once = mock.Mock(return_value=0)
            with mock.patch.object(app, "_idle_skipped", return_value=False), \
                 mock.patch.object(app, "_handle_service_failure",
                                   return_value=0) as handle, \
                 mock.patch.object(app, "_record_idle") as record_idle, \
                 mock.patch.object(app, "_reshuffle_schedule") as reshuffle:
                code = app._side_service_main("doubao-service", loader,
                                              ["silent"])
            self.assertEqual(code, 0)
            app._run_side_once.assert_called_once_with(
                "doubao", "silent", loader=loader)
            self.assertEqual(handle.call_args.args[:3],
                             ("doubao", "silent", 0))
            record_idle.assert_called_once_with("doubao", True)
            reshuffle.assert_called_once_with("doubao")
        finally:
            app._run_side_once = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
