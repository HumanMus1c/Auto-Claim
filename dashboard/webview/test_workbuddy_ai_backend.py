"""WorkBuddy AI 版后端回归测试（signin / 多账号 / 历史 / 计划任务 / 控制台 API）。

全部使用临时目录与合成凭据，不联网、不读取真实登录态、不操作本机计划任务。
"""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DASHBOARD = os.path.dirname(HERE)
REPO = os.path.dirname(DASHBOARD)
for _path in (HERE, DASHBOARD, REPO):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import app  # noqa: E402
import client_launcher  # noqa: E402
import idle_trigger  # noqa: E402
import signin  # noqa: E402
import win_service  # noqa: E402

_ENV_KEYS = (
    "WORKBUDDY_ACCOUNTS_DIR", "WORKBUDDY_AI_ACCOUNTS_DIR",
    "WORKBUDDY_AUTH_FILE", "WORKBUDDY_AI_AUTH_FILE",
    "WORKBUDDY_SIGNIN_LOG", "WORKBUDDY_AI_SIGNIN_LOG",
    "WORKBUDDY_EDITION", "WORKBUDDY_EXE", "WORKBUDDY_AI_EXE",
    "WORKBUDDY_BUDGET_SECONDS", "WORKBUDDY_GROWTH_LOG_EMPTY",
    "WORKBUDDY_SERVERCHAN_SENDKEY", "WORKBUDDY_SURFACE_CONSOLE",
    "WORKBUDDY_NO_SURFACE", "WORKBUDDY_DEBUG",
    "AUTO_CLAIM_LAUNCH_CLIENT", "AUTO_CLAIM_LAUNCH_VIA_SHELL",
    "XDG_DATA_HOME", "LOCALAPPDATA", "APPDATA", "HOME", "USERPROFILE",
    "HOMEDRIVE", "HOMEPATH", "ProgramFiles", "ProgramFiles(x86)",
    "QODER_SIGNIN_LOG", "TRAE_SIGNIN_LOG",
)


def make_session(uid="ai-user-0001", domain="www.workbuddy.ai",
                 endpoint="https://www.workbuddy.ai", token="synthetic-token"):
    return {
        "auth": {"accessToken": token, "domain": domain, "endpoint": endpoint},
        "account": {"uid": uid},
    }


class WorkBuddyAITestBase(unittest.TestCase):
    """隔离环境变量、模块级版次状态、缓存与日志目录。"""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="wb_ai_backend_")
        self.home = self._mkdir("home")
        self.local = self._mkdir("localappdata")
        self.appdata = self._mkdir("appdata")
        self.progfiles = self._mkdir("programfiles")
        self.progfiles_x86 = self._mkdir("programfiles_x86")
        self.xdg = self._mkdir("xdg")
        self.accounts_cn = os.path.join(self.root, "accounts")
        self.accounts_ai = os.path.join(self.root, "accounts-ai")
        self.cn_log = os.path.join(self.root, "signin.log")
        self.ai_log = os.path.join(self.root, "signin-ai.log")

        self._saved_env = {key: os.environ.get(key) for key in _ENV_KEYS}
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update({
            "LOCALAPPDATA": self.local,
            "APPDATA": self.appdata,
            "USERPROFILE": self.home,
            "HOME": self.home,
            "XDG_DATA_HOME": self.xdg,
            "ProgramFiles": self.progfiles,
            "ProgramFiles(x86)": self.progfiles_x86,
            "WORKBUDDY_ACCOUNTS_DIR": self.accounts_cn,
            "WORKBUDDY_AI_ACCOUNTS_DIR": self.accounts_ai,
            "WORKBUDDY_SIGNIN_LOG": self.cn_log,
            "WORKBUDDY_AI_SIGNIN_LOG": self.ai_log,
            "AUTO_CLAIM_LAUNCH_CLIENT": "0",
        })

        self._saved_globals = {
            "edition": signin._EDITION,
            "pinned": signin._EDITION_PINNED,
            "started_at": signin._started_at,
            "budget_seconds": signin._budget_seconds,
            "config_warning": signin._config_warning,
            "scheduled": signin._SCHEDULED_LAUNCH,
            "launch_done": signin._CLIENT_LAUNCH_DONE,
            "sensitive": set(signin._sensitive_values),
            "app_desktop": dict(app._DESKTOP_CACHE),
            "app_proc": app._PROC_CACHE,
            "app_reg": app._REG_CACHE,
            "reshuffled": set(win_service.RESHUFFLED_IN_PROCESS),
        }
        signin._EDITION = signin.EDITION_CN
        signin._EDITION_PINNED = False
        signin._SCHEDULED_LAUNCH = False
        signin._CLIENT_LAUNCH_DONE = False
        signin._sensitive_values.clear()
        signin._start_budget()
        app._DESKTOP_CACHE.clear()
        app._PROC_CACHE = (0.0, set())
        app._REG_CACHE = (0.0, [])
        win_service.RESHUFFLED_IN_PROCESS.clear()
        idle_trigger.reset_skipped()
        self.addCleanup(self._teardown)

    def _teardown(self):
        idle_trigger.reset_skipped()
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        saved = self._saved_globals
        signin._EDITION = saved["edition"]
        signin._EDITION_PINNED = saved["pinned"]
        signin._started_at = saved["started_at"]
        signin._budget_seconds = saved["budget_seconds"]
        signin._config_warning = saved["config_warning"]
        signin._SCHEDULED_LAUNCH = saved["scheduled"]
        signin._CLIENT_LAUNCH_DONE = saved["launch_done"]
        signin._sensitive_values.clear()
        signin._sensitive_values.update(saved["sensitive"])
        app._DESKTOP_CACHE.clear()
        app._DESKTOP_CACHE.update(saved["app_desktop"])
        app._PROC_CACHE = saved["app_proc"]
        app._REG_CACHE = saved["app_reg"]
        win_service.RESHUFFLED_IN_PROCESS.clear()
        win_service.RESHUFFLED_IN_PROCESS.update(saved["reshuffled"])
        shutil.rmtree(self.root, ignore_errors=True)

    def _mkdir(self, name):
        path = os.path.join(self.root, name)
        os.makedirs(path, exist_ok=True)
        return path

    def write_json(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        return path

    def write_session(self, name, session=None):
        return self.write_json(os.path.join(self.root, name),
                               session or make_session())

    def write_dummy_exe(self, relative):
        path = os.path.join(self.root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(b"MZ")
        return path


class EditionAndCredentialTest(WorkBuddyAITestBase):

    def test_parse_edition_aliases_and_invalid_values(self):
        for value in ("ai", " AI ", "workbuddy-ai", "workbuddy_ai",
                      "workbuddy ai", "international", "intl",
                      "ai版", "AI 版", "国际", "国际版"):
            with self.subTest(value=value):
                self.assertEqual(signin.parse_edition(value), signin.EDITION_AI)
        for value in ("cn", "CN", "workbuddy", "workbuddy-cn",
                      "workbuddy_cn", "workbuddy cn", "domestic",
                      "国内", "国内版"):
            with self.subTest(value=value):
                self.assertEqual(signin.parse_edition(value), signin.EDITION_CN)
        self.assertEqual(signin.parse_edition(None), signin.EDITION_CN)
        self.assertEqual(signin.parse_edition(""), signin.EDITION_CN)
        self.assertEqual(signin.parse_edition("  ", default="ai"), "ai")
        for bad in ("global", "ai2", "国内AI"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                signin.parse_edition(bad)

    def test_edition_precedence_and_scope_restores_context(self):
        self.assertEqual(signin._edition(), "cn")
        self.assertEqual(signin.edition_label(), "国内版")
        os.environ["WORKBUDDY_EDITION"] = "ai"
        self.assertEqual(signin._edition(), "ai")
        self.assertEqual(signin._edition("cn"), "cn")
        self.assertEqual(signin.edition_label("ai"), "AI 版")
        with signin.edition_scope("ai"):
            self.assertTrue(signin._EDITION_PINNED)
            self.assertEqual(signin._edition(), "ai")
            # 固定的运行上下文优先于环境变量，嵌套退出只恢复本层快照。
            os.environ["WORKBUDDY_EDITION"] = "cn"
            self.assertEqual(signin._edition(), "ai")
            with signin.edition_scope("cn"):
                self.assertEqual(signin._edition(), "cn")
            self.assertEqual(signin._edition(), "ai")
        self.assertFalse(signin._EDITION_PINNED)
        self.assertEqual(signin._edition(), "cn")

    def test_find_auth_file_isolated_by_edition_and_override(self):
        cn_path = self.write_session(os.path.join(signin.AUTH_BASENAME),
                                     make_session(uid="cn-0001", domain="www.workbuddy.cn"))
        ai_path = self.write_session(os.path.join(signin.AI_AUTH_BASENAME),
                                     make_session(uid="ai-0001"))
        # write_session 在 self.root 下，复制到 LOCALAPPDATA 的真实候选位置。
        target_cn = os.path.join(self.local, signin.AUTH_BASENAME)
        target_ai = os.path.join(self.local, signin.AI_AUTH_BASENAME)
        os.makedirs(os.path.dirname(target_cn), exist_ok=True)
        shutil.copyfile(cn_path, target_cn)
        os.makedirs(os.path.dirname(target_ai), exist_ok=True)
        shutil.copyfile(ai_path, target_ai)

        self.assertEqual(signin.find_auth_file("cn")[0], target_cn)
        self.assertEqual(signin.find_auth_file("ai")[0], target_ai)
        # 历史探测顺序仍优先国内版，仅剩 AI 时自动落到 AI。
        self.assertEqual(signin.find_auth_file()[0], target_cn)
        os.remove(target_cn)
        self.assertEqual(signin.find_auth_file()[0], target_ai)

        missing = os.path.join(self.root, "missing-ai.info")
        os.environ["WORKBUDDY_AI_AUTH_FILE"] = missing
        self.assertEqual(signin.find_auth_file("ai"), (None, [missing]))
        os.environ["WORKBUDDY_AI_AUTH_FILE"] = target_ai
        self.assertEqual(signin.find_auth_file("ai")[0], target_ai)
        # AI 覆盖不影响国内版，反之亦然。
        self.assertIsNone(signin.find_auth_file("cn")[0])

    def test_find_auth_file_honors_edition_env_and_pinned_scope(self):
        target_cn = os.path.join(self.local, signin.AUTH_BASENAME)
        target_ai = os.path.join(self.local, signin.AI_AUTH_BASENAME)
        for target, session in ((target_cn, make_session(domain="www.workbuddy.cn")),
                                (target_ai, make_session())):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as fh:
                json.dump(session, fh)
        os.environ["WORKBUDDY_EDITION"] = "ai"
        self.assertEqual(signin.find_auth_file()[0], target_ai)
        with signin.edition_scope("cn"):
            os.environ["WORKBUDDY_EDITION"] = "ai"
            self.assertEqual(signin.find_auth_file()[0], target_cn)
        self.assertEqual(signin.find_auth_file()[0], target_ai)

    def test_session_region_endpoint_and_doctor_for_ai(self):
        ai_session = make_session(endpoint="https://api.workbuddy.ai")
        cn_session = make_session(domain="www.workbuddy.cn",
                                  endpoint="https://copilot.tencent.com")
        self.assertEqual(signin._session_edition(ai_session), "ai")
        self.assertEqual(signin._region_fields(ai_session),
                         {"region": "AI", "region_label": "AI 版", "region_kind": "ai"})
        self.assertEqual(signin.session_endpoint(ai_session),
                         "https://api.workbuddy.ai")
        self.assertEqual(signin.session_endpoint(make_session(endpoint=None)),
                         signin.AI_ENDPOINT)
        self.assertEqual(signin._session_edition(cn_session), "cn")
        self.assertEqual(signin._region_fields(cn_session),
                         {"region": "CN", "region_label": "国内", "region_kind": "cn"})
        self.assertEqual(signin.session_endpoint(cn_session),
                         "https://copilot.tencent.com")

        # 无版本特征时回落当前上下文；endpoint 主机名也能识别 AI。
        anonymous = {"auth": {"accessToken": "synthetic-token",
                              "endpoint": "https://www.workbuddy.ai/v1"},
                     "account": {"uid": "ai-user-0001"}}
        with signin.edition_scope("cn"):
            self.assertEqual(signin._session_edition(anonymous), "ai")
        neutral = {"auth": {"accessToken": "synthetic-token", "endpoint": None},
                   "account": {"uid": "ai-user-0001"}}
        with signin.edition_scope("ai"):
            self.assertEqual(signin._session_edition(neutral), "ai")
        doctor = signin.run_doctor(ai_session)
        self.assertEqual(doctor["result"], "AUTH_READY")
        self.assertEqual(doctor["region"], "AI")
        self.assertEqual(doctor["region_label"], "AI 版")
        self.assertEqual(doctor["region_kind"], "ai")
        self.assertEqual(doctor["account"]["region_kind"], "ai")
        self.assertEqual(doctor["account"]["uid_masked"], "ai-u…0001")
        self.assertEqual(doctor["account"]["endpoint"], "https://api.workbuddy.ai")
        self.assertNotIn("synthetic-token", json.dumps(doctor))

    def test_accounts_dir_and_log_paths_are_isolated(self):
        self.assertEqual(signin.accounts_dir("ai"), self.accounts_ai)
        self.assertEqual(signin.accounts_dir("cn"), self.accounts_cn)
        signin_dir = os.path.dirname(os.path.abspath(signin.__file__))
        with signin.edition_scope("ai"):
            self.assertEqual(signin._log_paths(),
                             (self.ai_log, os.path.join(signin_dir, "signin-ai.log")))
        with signin.edition_scope("cn"):
            self.assertEqual(signin._log_paths(),
                             (self.cn_log, os.path.join(signin_dir, "signin.log")))

        del os.environ["WORKBUDDY_ACCOUNTS_DIR"]
        del os.environ["WORKBUDDY_AI_ACCOUNTS_DIR"]
        del os.environ["WORKBUDDY_SIGNIN_LOG"]
        del os.environ["WORKBUDDY_AI_SIGNIN_LOG"]
        self.assertTrue(signin.accounts_dir("ai").endswith(os.path.join("", "accounts-ai")))
        self.assertTrue(signin.accounts_dir("cn").endswith(os.path.join("", "accounts")))
        with signin.edition_scope("ai"):
            override, default = signin._log_paths()
            self.assertEqual(override, "")
            self.assertEqual(os.path.basename(default), "signin-ai.log")
        with signin.edition_scope("cn"):
            override, default = signin._log_paths()
            self.assertEqual(override, "")
            self.assertEqual(os.path.basename(default), "signin.log")

    def test_guess_edition_sources_and_order(self):
        self.assertEqual(signin._guess_edition(), "cn")
        os.environ["WORKBUDDY_EDITION"] = "ai"
        self.assertEqual(signin._guess_edition(), "ai")
        del os.environ["WORKBUDDY_EDITION"]

        ai_registry = os.path.join(self.accounts_ai, signin.ACCOUNTS_REGISTRY_NAME)
        cn_registry = os.path.join(self.accounts_cn, signin.ACCOUNTS_REGISTRY_NAME)
        os.makedirs(self.accounts_ai, exist_ok=True)
        with open(ai_registry, "w", encoding="utf-8") as fh:
            fh.write("{}")
        self.assertEqual(signin._guess_edition(), "ai")
        # 两边清单都存在时保持国内优先。
        os.makedirs(self.accounts_cn, exist_ok=True)
        with open(cn_registry, "w", encoding="utf-8") as fh:
            fh.write("{}")
        self.assertEqual(signin._guess_edition(), "cn")
        os.remove(ai_registry)
        os.remove(cn_registry)

        ai_auth = self.write_session("ai.info", make_session())
        cn_auth = self.write_session("cn.info", make_session(domain="www.workbuddy.cn"))
        os.environ["WORKBUDDY_AI_AUTH_FILE"] = ai_auth
        self.assertEqual(signin._guess_edition(), "ai")
        os.environ["WORKBUDDY_AUTH_FILE"] = cn_auth
        self.assertEqual(signin._guess_edition(), "cn")
        del os.environ["WORKBUDDY_AI_AUTH_FILE"]
        del os.environ["WORKBUDDY_AUTH_FILE"]

        target_ai = os.path.join(self.local, signin.AI_AUTH_BASENAME)
        os.makedirs(os.path.dirname(target_ai), exist_ok=True)
        shutil.copyfile(ai_auth, target_ai)
        self.assertEqual(signin._guess_edition(), "ai")

    def test_runtime_lookup_uses_edition_override_without_fallback(self):
        cn_exe = os.path.join(self.local, "Programs", "WorkBuddy", "WorkBuddy.exe")
        ai_exe = os.path.join(self.local, "Programs", "WorkBuddyAI", "WorkBuddyAI.exe")
        for path in (cn_exe, ai_exe):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(b"MZ")
        self.assertEqual(signin.find_workbuddy_runtime("cn"), os.path.abspath(cn_exe))
        self.assertEqual(signin.find_workbuddy_runtime("ai"), os.path.abspath(ai_exe))

        os.environ["WORKBUDDY_EXE"] = cn_exe
        os.environ["WORKBUDDY_AI_EXE"] = ai_exe
        self.assertEqual(signin.find_workbuddy_runtime("cn"), os.path.abspath(cn_exe))
        self.assertEqual(signin.find_workbuddy_runtime("ai"), os.path.abspath(ai_exe))

        os.environ["WORKBUDDY_AI_EXE"] = os.path.join(self.root, "missing.exe")
        with self.assertRaises(signin.AuthError) as ctx:
            signin.find_workbuddy_runtime("ai")
        self.assertEqual(ctx.exception.reason, "INVALID_RUNTIME_PATH")
        # 国内版仍能正常工作，不跟随 AI 的非法覆盖。
        self.assertEqual(signin.find_workbuddy_runtime("cn"), os.path.abspath(cn_exe))

    def test_idle_kind_and_client_launch_follow_edition_once_per_round(self):
        with signin.edition_scope("ai"):
            self.assertEqual(signin._idle_kind(), "workbuddy-ai")
        with signin.edition_scope("cn"):
            self.assertEqual(signin._idle_kind(), "workbuddy")

        signin._SCHEDULED_LAUNCH = True
        signin._CLIENT_LAUNCH_DONE = False
        with mock.patch.object(signin, "find_workbuddy_runtime",
                               return_value="runtime-ai") as runtime, \
             mock.patch.object(signin, "client_launcher") as launcher:
            with signin.edition_scope("ai"):
                signin._ensure_client_running()
                signin._ensure_client_running()
            runtime.assert_called_once_with("ai")
            launcher.ensure_client_running.assert_called_once_with(
                "workbuddy-ai", exe="runtime-ai")

        signin._CLIENT_LAUNCH_DONE = False
        with mock.patch.object(signin, "find_workbuddy_runtime",
                               return_value="runtime-cn") as runtime, \
             mock.patch.object(signin, "client_launcher") as launcher:
            with signin.edition_scope("cn"):
                signin._ensure_client_running()
            runtime.assert_called_once_with("cn")
            launcher.ensure_client_running.assert_called_once_with(
                "workbuddy", exe="runtime-cn")

        signin._SCHEDULED_LAUNCH = False
        signin._CLIENT_LAUNCH_DONE = False
        with mock.patch.object(signin, "client_launcher") as launcher:
            signin._ensure_client_running()
        launcher.ensure_client_running.assert_not_called()


class AccountAndHistoryTest(WorkBuddyAITestBase):

    def test_bind_list_use_unbind_scoped_to_ai(self):
        src1 = self.write_session("src1.info", make_session(uid="ai-user-0001"))
        src2 = self.write_session("src2.info", make_session(uid="ai-user-0002"))
        with signin.edition_scope("ai"):
            first = signin.bind_account("alice", src1)
            self.assertEqual(first["account"], "alice")
            self.assertEqual(first["active"], "alice")
            self.assertEqual(first["endpoint"], "https://www.workbuddy.ai")
            self.assertNotIn("synthetic-token", json.dumps(first))
            second = signin.bind_account("bob", src2)
            self.assertEqual(second["active"], "alice")
            listed = signin.list_accounts()
            self.assertEqual(listed["count"], 2)
            self.assertEqual(listed["active"], "alice")
            self.assertEqual(listed["directory"], self.accounts_ai)
            self.assertEqual({row["name"] for row in listed["accounts"]},
                             {"alice", "bob"})
            bob_row = next(row for row in listed["accounts"]
                           if row["name"] == "bob")
            self.assertEqual(bob_row["uid"], "ai-user-…")
            self.assertNotIn("ai-user-0002", json.dumps(listed))

            used = signin.use_account("bob")
            self.assertEqual(used["active"], "bob")
            self.assertEqual(signin.list_accounts()["active"], "bob")
            bob_cred = signin.credential_path(signin.find_account("bob"))
            self.assertTrue(os.path.isfile(bob_cred))
            removed = signin.unbind_account("bob")
            self.assertTrue(removed["credential_removed"])
            self.assertEqual(removed["active"], "alice")
            self.assertFalse(os.path.exists(bob_cred))
            self.assertEqual(signin.list_accounts()["count"], 1)

        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_cn, signin.ACCOUNTS_REGISTRY_NAME)))
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_cn, signin.CHECKIN_HISTORY_NAME)))

    def test_bind_validation_and_force_replacement(self):
        src1 = self.write_session("v1.info", make_session(uid="ai-user-0001"))
        src2 = self.write_session("v2.info", make_session(uid="ai-user-0002"))
        with signin.edition_scope("ai"):
            for bad in ("current", "client", "-bad", "bad name", "a" * 33):
                with self.subTest(bad=bad), self.assertRaises(signin.AccountsError):
                    signin.bind_account(bad, src1)
            signin.bind_account("alice", src1)
            old_cred = signin.credential_path(signin.find_account("alice"))

            with self.assertRaises(signin.AccountsError):
                signin.bind_account("alice", src1)
            with self.assertRaises(signin.AccountsError):
                signin.bind_account("bob", src1)
            with self.assertRaises(signin.AccountsError):
                signin.bind_account("Alice", src2)
            with self.assertRaises(signin.AccountsError) as ctx:
                signin.bind_account("carol", os.path.join(self.root, "missing.info"))
            self.assertEqual(ctx.exception.result, "NO_AUTH")

            updated = signin.bind_account("alice", src2, force=True)
            self.assertEqual(updated["account"], "alice")
            self.assertEqual(signin.list_accounts()["count"], 1)
            new_cred = signin.credential_path(signin.find_account("alice"))
            self.assertNotEqual(old_cred, new_cred)
            self.assertFalse(os.path.exists(old_cred))
            self.assertEqual(signin.find_account("alice")["uid"], "ai-user-0002")

    def test_cli_argv_parsing_and_help(self):
        self.assertEqual(
            signin._parse_argv(["bind", "alice", "--edition", "ai",
                                "--from", "src.info", "--force"]),
            ("bind", "alice", "src.info", True, "ai"))
        self.assertEqual(
            signin._parse_argv(["--edition=ai", "silent", "--account", "work"]),
            ("silent", "work", None, False, "ai"))
        self.assertEqual(
            signin._parse_argv(["use", "bob", "--edition", "international"]),
            ("use", "bob", None, False, "ai"))
        self.assertEqual(signin._parse_argv([]),
                         ("auto", None, None, False, None))
        self.assertEqual(signin._parse_argv(["--help"])[0], "help")
        for argv in (["silent", "--edition"], ["--edition", "bad", "--help"],
                     ["silent", "--force"], ["silent", "--from", "x"],
                     ["bind", "a", "b", "c"]):
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                signin._parse_argv(argv)

    def test_main_ai_silent_isolated_from_cn_accounts_logs_history(self):
        cn_src = self.write_session(
            "cn-src.info",
            make_session(uid="cn-user-0001", domain="www.workbuddy.cn",
                         endpoint="https://copilot.tencent.com"))
        ai_src1 = self.write_session("ai-src1.info", make_session(uid="ai-user-0001"))
        ai_src2 = self.write_session("ai-src2.info", make_session(uid="ai-user-0002"))
        with signin.edition_scope("cn"):
            signin.bind_account("cn-account", cn_src)
        with signin.edition_scope("ai"):
            signin.bind_account("ai-account", ai_src1)
            signin.bind_account("ai-second", ai_src2)

        calls = []

        def fake_dispatch(action, headers, endpoint):
            calls.append((action, headers.get("X-Domain"), endpoint))
            return 0, {"result": "CLAIMED", "credit": 100,
                       "report": "领取成功"}, False, []

        with mock.patch.object(signin, "_dispatch", side_effect=fake_dispatch), \
             mock.patch.object(idle_trigger, "should_skip", return_value=False):
            code = signin.main(["silent", "--edition", "ai"])

        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        for action, domain, endpoint in calls:
            self.assertEqual(action, "silent")
            self.assertEqual(domain, "www.workbuddy.ai")
            self.assertEqual(endpoint, "https://www.workbuddy.ai")
        self.assertTrue(os.path.isfile(self.ai_log))
        self.assertFalse(os.path.exists(self.cn_log))
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            line = fh.read().splitlines()[-1]
        row = json.loads(line.split("] ", 1)[1])
        self.assertEqual(row["result"], "ALL")
        self.assertEqual([item["account"] for item in row["accounts"]],
                         ["ai-account", "ai-second"])
        self.assertEqual({item["result"] for item in row["accounts"]},
                         {"CLAIMED"})

        with signin.edition_scope("ai"):
            history = signin.checkin_history()
            by_name = {item["name"]: item for item in history["accounts"]}
            self.assertEqual(set(by_name), {"ai-account", "ai-second"})
            today = datetime.now().strftime("%Y-%m-%d")
            for item in by_name.values():
                self.assertEqual(item["days"][-1]["date"], today)
                self.assertEqual(item["days"][-1]["result"], "CLAIMED")
                self.assertEqual(item["days"][-1]["credit"], 100)
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_cn, signin.CHECKIN_HISTORY_NAME)))

    def test_main_ai_missing_auth_writes_ai_log_only(self):
        with mock.patch.object(idle_trigger, "should_skip", return_value=False):
            code = signin.main(["silent", "--edition", "ai"])
        self.assertEqual(code, 2)
        self.assertTrue(os.path.isfile(self.ai_log))
        self.assertFalse(os.path.exists(self.cn_log))
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            line = fh.read().splitlines()[-1]
        row = json.loads(line.split("] ", 1)[1])
        self.assertEqual(row["result"], "NO_AUTH")
        self.assertIn("WorkBuddy AI 版", row["report"])
        self.assertTrue(any("workbuddy-desktop-ai.info" in path
                            for path in row.get("looked_in", [])))

    def test_extract_and_record_history_rules(self):
        today = datetime.now().strftime("%Y-%m-%d")
        two_days = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
        old = (datetime.now() - timedelta(days=121)).strftime("%Y-%m-%d")
        session = make_session(uid="ai-user-0001")
        self.assertEqual(
            signin._extract_checkin_dates(
                {"body": {"data": {"checkin_dates": ["2026-12-01", "bad"]}}}),
            {"2026-12-01"})
        self.assertEqual(signin._history_account_key(None, session),
                         "uid:ai-u…0001")
        self.assertEqual(signin._history_account_key("alice", session), "alice")

        with signin.edition_scope("ai"):
            self.write_json(signin.checkin_history_path(), {
                "version": 1,
                "accounts": {"alice": {
                    "name": "alice", "uid": "ai-u…0001",
                    "days": {
                        old: {"result": "CLAIMED", "credit": 1, "at": "old"},
                        today: {"result": "CLAIMED", "credit": 99, "at": "old"},
                    }}}})
            signin._record_checkin_history(
                "alice", session, {"result": "ALREADY", "today_credit": 50})
            signin._record_checkin_history(
                "alice", session,
                {"result": "AUTH_READY",
                 "body": {"data": {"checkin_dates": [today, two_days, old]}}})
            days = signin.load_checkin_history()["accounts"]["alice"]["days"]
            self.assertNotIn(old, days)
            self.assertEqual(days[today]["result"], "ALREADY")
            self.assertEqual(days[today]["credit"], 50)
            self.assertEqual(days[two_days]["result"], "CHECKED")

            signin._record_checkin_history(
                "alice", session, {"result": "CLAIMED", "credit": 100})
            days = signin.load_checkin_history()["accounts"]["alice"]["days"]
            self.assertEqual(days[today]["result"], "CLAIMED")
            self.assertEqual(days[today]["credit"], 100)

            signin._record_checkin_history(
                None, session, {"result": "CLAIMED", "credit": 5})
            history = signin.load_checkin_history()
            self.assertIn("uid:ai-u…0001", history["accounts"])
            self.assertEqual(history["accounts"]["uid:ai-u…0001"]["name"], "")
            self.assertNotIn("ai-user-0001", json.dumps(history))
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_cn, signin.CHECKIN_HISTORY_NAME)))

    def test_history_summary_order_limit_and_invalid_month(self):
        now = datetime.now()
        month = now.strftime("%Y-%m")
        year, mon = (int(part) for part in month.split("-"))

        def day(number):
            return "%04d-%02d-%02d" % (year, mon, number)

        buckets = {}
        for name, count in (("alpha", 30), ("bravo", 30), ("charlie", 30),
                            ("delta", 30), ("echo", 10)):
            days = {}
            for number in range(1, count + 1):
                days[day(number)] = {
                    "result": "CLAIMED", "credit": number,
                    "at": "%s-%02d 09:00:00" % (month, number)}
            buckets[name] = {"name": name, "uid": "uid-" + name,
                             "days": days, "updated_at": "stamp"}
        old_day = (now - timedelta(days=121)).strftime("%Y-%m-%d")
        buckets["alpha"]["days"][old_day] = {
            "result": "CLAIMED", "credit": 1, "at": "old"}

        with signin.edition_scope("ai"):
            self.write_json(signin.checkin_history_path(),
                            {"version": 1, "accounts": buckets})
            summary = signin.checkin_history(month)
            self.assertEqual(summary["month"], month)
            self.assertEqual([item["name"] for item in summary["accounts"]],
                             ["alpha", "bravo", "charlie", "delta", "echo"])
            self.assertEqual(summary["accounts"][0]["count"], 30)
            self.assertEqual(summary["accounts"][-1]["count"], 10)
            self.assertEqual(len(summary["events"]), 120)
            keys = [(item["date"], item["at"]) for item in summary["events"]]
            self.assertEqual(keys, sorted(keys, reverse=True))
            self.assertEqual(summary["directory"], self.accounts_ai)
            for event in summary["events"]:
                self.assertTrue(event["date"].startswith(month + "-"))
                self.assertIn(event["account"],
                              ("alpha", "bravo", "charlie", "delta", "echo"))
                self.assertTrue(event["uid"].startswith("uid-"))
            invalid = signin.checkin_history("not-a-month")
            self.assertEqual(invalid["month"], month)

    def test_history_corruption_and_lock_failure_are_safe(self):
        session = make_session(uid="ai-user-0001")
        with signin.edition_scope("ai"):
            os.makedirs(self.accounts_ai, exist_ok=True)
            with open(signin.checkin_history_path(), "w", encoding="utf-8") as fh:
                fh.write("{broken")
            self.assertEqual(signin.load_checkin_history(),
                             {"version": 1, "accounts": {}})
            self.assertIsNone(signin._record_checkin_history(
                "alice", session, None))
            with mock.patch.object(signin, "_registry_lock",
                                   side_effect=OSError("locked")):
                signin._record_checkin_history(
                    "alice", session, {"result": "CLAIMED", "credit": 1})
            self.assertEqual(signin.load_checkin_history(),
                             {"version": 1, "accounts": {}})


class RotationAndAccountErrorsTest(WorkBuddyAITestBase):

    def test_rotation_budget_deferred_and_restore(self):
        contexts = [("a", "pa", {"name": "a"}),
                    ("b", "pb", {"name": "b"}),
                    ("c", None, {"name": "c"})]
        emit = mock.Mock()
        record_run = mock.Mock()
        restore = mock.Mock()
        with mock.patch.object(signin, "_budget_snapshot",
                               return_value=(123.0, 100.0)), \
             mock.patch.object(signin, "_budget_left",
                               side_effect=[100.0, 10.0]), \
             mock.patch.object(signin, "_budget_slice") as slice_budget, \
             mock.patch.object(signin, "_budget_restore", restore), \
             mock.patch.object(signin, "_run_one_account", return_value=(
                 0, {"result": "CLAIMED", "report": "ok",
                     "credits_gained": 5, "uid_hint": "u"}, False, [])), \
             mock.patch.object(signin, "_record_account_run", record_run), \
             mock.patch.object(signin, "emit", emit):
            code = signin._run_rotation("silent", contexts, [])

        self.assertEqual(code, 0)
        slice_budget.assert_called_once()
        restore.assert_called_once()
        self.assertEqual(record_run.call_count, 1)
        out = emit.call_args.args[0]
        self.assertEqual(emit.call_args.args[1], "silent")
        self.assertEqual(out["result"], "ALL")
        self.assertEqual(out["total"], 3)
        self.assertEqual([row["account"] for row in out["accounts"]],
                         ["a", "b", "c"])
        self.assertEqual(out["accounts"][0]["result"], "CLAIMED")
        self.assertEqual(out["accounts"][0]["uid"], "u")
        self.assertEqual(out["accounts"][1]["result"], "DEFERRED")
        self.assertEqual(out["accounts"][2]["result"], "DEFERRED")
        self.assertEqual(out["credits_gained"], 5)

    def test_rotation_isolates_exceptions_and_poll_emits_failure(self):
        contexts = [("bad", None, {}), ("good", "p", {})]
        calls = []

        def run_one(action, path, label, entry):
            calls.append(label)
            if label == "bad":
                raise RuntimeError("boom")
            return 0, {"result": "CLAIMED", "report": "ok",
                       "credits_gained": 1}, True, []

        emit = mock.Mock()
        with mock.patch.object(signin, "_budget_snapshot",
                               return_value=(0.0, 100.0)), \
             mock.patch.object(signin, "_budget_left",
                               side_effect=[100.0, 100.0]), \
             mock.patch.object(signin, "_budget_slice"), \
             mock.patch.object(signin, "_budget_restore"), \
             mock.patch.object(signin, "_run_one_account", side_effect=run_one), \
             mock.patch.object(signin, "_record_account_run"), \
             mock.patch.object(signin, "emit", emit):
            code = signin._run_rotation("silent-poll", contexts, ["warn"])

        self.assertEqual(code, 1)
        self.assertEqual(calls, ["bad", "good"])
        out = emit.call_args.args[0]
        self.assertEqual(out["result"], "ALL")
        self.assertEqual(out["trigger"], "poll")
        self.assertEqual(out["accounts"][0]["result"], "ERROR")
        self.assertIn("boom", out["accounts"][0]["report"])
        self.assertEqual(out["accounts"][1]["result"], "CLAIMED")
        self.assertEqual(out["account_warnings"], ["warn"])

    def test_rotation_poll_quiet_success_and_empty_log_switch(self):
        contexts = [("a", "p", None)]
        emit = mock.Mock()

        def patches():
            return {
                "_budget_snapshot": mock.Mock(return_value=(0.0, 100.0)),
                "_budget_left": mock.Mock(return_value=100.0),
                "_budget_slice": mock.Mock(),
                "_budget_restore": mock.Mock(),
                "_run_one_account": mock.Mock(return_value=(
                    0, {"result": "ALREADY", "report": "已签"}, True, [])),
                "_record_account_run": mock.Mock(),
            }

        with mock.patch.multiple(signin, **patches()), \
             mock.patch.object(signin, "emit", emit):
            self.assertEqual(
                signin._run_rotation("silent-poll", contexts, []), 0)
        emit.assert_not_called()

        os.environ["WORKBUDDY_GROWTH_LOG_EMPTY"] = "1"
        with mock.patch.multiple(signin, **patches()), \
             mock.patch.object(signin, "emit", emit):
            self.assertEqual(
                signin._run_rotation("silent-poll", contexts, []), 0)
        self.assertEqual(emit.call_args.args[0]["trigger"], "poll")
        self.assertEqual(emit.call_args.args[1], "silent-poll")

    def test_run_one_account_error_paths(self):
        missing_code, missing_out, _quiet, _steps = signin._run_one_account(
            "silent", None)
        self.assertEqual(missing_code, 1)
        self.assertEqual(missing_out["result"], "MISSING")

        bad = os.path.join(self.root, "bad.info")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        code, out, _quiet, _steps = signin._run_one_account("silent", bad)
        self.assertEqual(code, 2)
        self.assertEqual(out["result"], "ERROR")

        mismatch = self.write_session(
            "mismatch.info", make_session(uid="ai-user-9999"))
        code, out, _quiet, _steps = signin._run_one_account(
            "silent", mismatch, "alice", {"uid": "ai-user-0001"})
        self.assertEqual(code, 1)
        self.assertEqual(out["reason"], "UID_MISMATCH")

        expired_session = make_session()
        expired_session["auth"]["expiresAt"] = 1
        expired = self.write_session("expired.info", expired_session)
        code, out, _quiet, _steps = signin._run_one_account(
            "status", expired, "alice", {"uid": "ai-user-0001"})
        self.assertEqual(code, 1)
        self.assertEqual(out["result"], "EXPIRED")
        self.assertIn("bind alice --force", out["report"])


class ClientLauncherAndIdleTest(WorkBuddyAITestBase):

    def test_ai_client_spec_and_cn_exclusions(self):
        spec = client_launcher._CLIENTS["workbuddy-ai"]
        self.assertEqual(spec["processes"],
                         ("workbuddyai.exe", "workbuddyai-app.exe"))
        self.assertEqual(spec["env"], "WORKBUDDY_AI_EXE")
        self.assertEqual(spec["registry_tokens"],
                         ("workbuddy ai", "workbuddyai"))
        self.assertEqual(spec["exe_names"],
                         ("WorkBuddyAI.exe", "WorkBuddyAI-app.exe"))
        self.assertEqual(spec["folders"], ("WorkBuddyAI",))

        cn = client_launcher._CLIENTS["workbuddy"]
        self.assertIn("workbuddy ai", cn["registry_exclude"])
        self.assertIn("workbuddyai", cn["registry_exclude"])
        self.assertIn("workbuddyai", cn["folders_exclude"])
        self.assertIn("workbuddy-ai", idle_trigger.KINDS)
        self.assertIn("workbuddy", idle_trigger.KINDS)

    def test_find_client_exe_ai_and_cn_do_not_cross_overrides(self):
        ai_exe = os.path.join(self.local, "Programs", "WorkBuddyAI",
                              "WorkBuddyAI.exe")
        os.makedirs(os.path.dirname(ai_exe), exist_ok=True)
        with open(ai_exe, "wb") as fh:
            fh.write(b"MZ")
        with mock.patch.object(client_launcher, "_registry_candidates",
                               return_value=[]):
            self.assertEqual(client_launcher.find_client_exe("workbuddy-ai"),
                             os.path.abspath(ai_exe))
            # 只有 AI 版安装目录时，国内版不能把它当成自己的客户端。
            self.assertIsNone(client_launcher.find_client_exe("workbuddy"))

        cn_exe = os.path.join(self.local, "Programs", "WorkBuddy",
                              "WorkBuddy.exe")
        os.makedirs(os.path.dirname(cn_exe), exist_ok=True)
        with open(cn_exe, "wb") as fh:
            fh.write(b"MZ")
        with mock.patch.object(client_launcher, "_registry_candidates",
                               return_value=[]):
            self.assertEqual(client_launcher.find_client_exe("workbuddy"),
                             os.path.abspath(cn_exe))

        os.environ["WORKBUDDY_AI_EXE"] = ai_exe
        os.environ["WORKBUDDY_EXE"] = cn_exe
        self.assertEqual(client_launcher.find_client_exe("workbuddy-ai"),
                         os.path.abspath(ai_exe))
        self.assertEqual(client_launcher.find_client_exe("workbuddy"),
                         os.path.abspath(cn_exe))
        os.environ["WORKBUDDY_AI_EXE"] = os.path.join(self.root, "missing.exe")
        self.assertIsNone(client_launcher.find_client_exe("workbuddy-ai"))
        self.assertEqual(client_launcher.find_client_exe("workbuddy"),
                         os.path.abspath(cn_exe))

    def test_ensure_client_running_ai_launch_and_running_shortcut(self):
        os.environ["AUTO_CLAIM_LAUNCH_CLIENT"] = "1"
        ai_exe = os.path.join(self.local, "Programs", "WorkBuddyAI",
                              "WorkBuddyAI.exe")
        os.makedirs(os.path.dirname(ai_exe), exist_ok=True)
        with open(ai_exe, "wb") as fh:
            fh.write(b"MZ")
        os.environ["WORKBUDDY_AI_EXE"] = ai_exe
        with mock.patch.object(client_launcher, "IS_WINDOWS", True), \
             mock.patch.object(client_launcher, "_wintypes", object()), \
             mock.patch.object(client_launcher, "is_client_running",
                               side_effect=[False, True]) as running, \
             mock.patch.object(client_launcher, "_launch") as launch, \
             mock.patch.object(client_launcher, "_hide_client_windows") as hide:
            self.assertEqual(
                client_launcher.ensure_client_running("workbuddy-ai"),
                "launched")
            self.assertEqual(
                client_launcher.ensure_client_running("workbuddy-ai"),
                "running")
        self.assertEqual(running.call_args_list,
                         [mock.call("workbuddy-ai"), mock.call("workbuddy-ai")])
        launch.assert_called_once_with(os.path.abspath(ai_exe))
        hide.assert_called_once_with("workbuddy-ai", None)


class WinServiceAITest(WorkBuddyAITestBase):

    def test_ai_task_constants_are_independent(self):
        self.assertEqual(
            win_service.AI_TASK_NAMES,
            ("WorkBuddyAIAutoSignin", "WorkBuddyAIGrowthPoll"))
        self.assertEqual(
            set(win_service.AI_TASK_BY_NAME),
            {"WorkBuddyAIAutoSignin", "WorkBuddyAIGrowthPoll"})
        self.assertNotIn("WorkBuddyAIAutoSignin", win_service.TASK_NAMES)
        self.assertNotIn("WorkBuddyAutoSignin", win_service.AI_TASK_NAMES)
        self.assertEqual(win_service.AI_TASKS[0]["action"], "silent")
        self.assertEqual(win_service.AI_TASKS[1]["action"], "silent-poll")
        self.assertTrue(win_service.AI_TASKS[0]["fallback"])
        self.assertIn("WorkBuddyAIAutoSignin", win_service.IDLE_PLANNERS)
        self.assertNotIn("WorkBuddyAIGrowthPoll", win_service.IDLE_PLANNERS)
        self.assertEqual(win_service.RESHUFFLE_TABLES["workbuddy-ai"],
                         win_service.AI_TASKS)
        self.assertIn("workbuddy-ai", win_service.ALERT_KINDS)
        alert = win_service._normalize_alert({
            "kind": "workbuddy-ai", "result": "ERROR",
            "report": "AI 任务失败", "exit": 1})
        self.assertEqual(alert["kind"], "workbuddy-ai")
        self.assertEqual(alert["report"], "AI 任务失败")

    def test_install_ai_script_targets_ai_tasks_and_remembers_base(self):
        seen = []

        def remember(kind, mapping, data_dir=None):
            seen.append((kind, mapping))

        raw = json.dumps({"ok": True, "message": "已安装 AI 任务", "tasks": []})
        with mock.patch.object(win_service, "supported", return_value=True), \
             mock.patch.object(win_service, "_run_ps",
                               return_value=raw) as run_ps, \
             mock.patch.object(win_service, "remember_base",
                               side_effect=remember):
            result = win_service.install_ai(
                sys.executable, ["--workbuddy-ai-service"], workdir=self.root)

        self.assertTrue(result["ok"])
        self.assertEqual(result["message"], "已安装 AI 任务")
        script = run_ps.call_args.args[0]
        for name in ("WorkBuddyAIAutoSignin", "WorkBuddyAIGrowthPoll"):
            self.assertIn(name, script)
        self.assertNotIn("WorkBuddyAutoSignin", script)
        self.assertNotIn("WorkBuddyGrowthPoll", script)
        self.assertIn("--workbuddy-ai-service", script)
        self.assertEqual(seen, [("workbuddy-ai", {
            "WorkBuddyAIAutoSignin": win_service.AI_TASKS[0]["base_times"],
            "WorkBuddyAIGrowthPoll": win_service.AI_TASKS[1]["base_times"],
        })])

        with mock.patch.object(win_service, "supported", return_value=True), \
             mock.patch.object(win_service, "_run_ps", return_value=json.dumps(
                 {"ok": False, "error": "拒绝访问"})), \
             mock.patch.object(win_service, "remember_base") as remember_mock:
            with self.assertRaises(win_service.ServiceError):
                win_service.install_ai(sys.executable,
                                       ["--workbuddy-ai-service"],
                                       workdir=self.root)
        remember_mock.assert_not_called()

    def test_ai_status_action_delegation_and_remember_base_isolated(self):
        marker = {"ok": True, "tasks": []}
        with mock.patch.object(win_service, "status",
                               return_value=marker) as status_mock:
            self.assertIs(win_service.ai_status("log-ai"), marker)
        status_mock.assert_called_once_with("log-ai", win_service.AI_TASKS)

        action_marker = {"ok": True, "message": "done"}
        with mock.patch.object(win_service, "action",
                               return_value=action_marker) as action_mock:
            self.assertIs(win_service.ai_action("disable"), action_marker)
        action_mock.assert_called_once_with("disable", win_service.AI_TASKS)
        with self.assertRaises(ValueError):
            win_service._action_script("bogus", win_service.AI_TASKS)

        win_service.remember_base(
            "workbuddy-ai", {"WorkBuddyAIAutoSignin": ["00:05", "00:10"]},
            data_dir=self.root)
        state = win_service.read_jitter_state(self.root)
        self.assertEqual(
            state["workbuddy-ai"]["base"]["WorkBuddyAIAutoSignin"],
            ["00:05", "00:10"])
        self.assertNotIn("workbuddy", state)


class AppDesktopAndServiceTest(WorkBuddyAITestBase):

    def test_desktop_state_ai_and_cn_isolation(self):
        ai_folder = os.path.join(self.progfiles, "WorkBuddyAI")
        ai_exe = os.path.join(ai_folder, "WorkBuddyAI.exe")
        os.makedirs(ai_folder, exist_ok=True)
        with open(ai_exe, "wb") as fh:
            fh.write(b"MZ")

        with mock.patch.object(app, "_process_images",
                               return_value={"workbuddyai.exe", "explorer.exe"}), \
             mock.patch.object(app, "_registry_installs", return_value=[]):
            ai_state = app._desktop_state("workbuddy-ai")
            cn_state = app._desktop_state("workbuddy")
        self.assertEqual(ai_state, {"installed": True, "running": True,
                                    "path": os.path.abspath(ai_exe),
                                    "source": "目录"})
        self.assertEqual(cn_state, {"installed": False, "running": False,
                                    "path": None, "source": None})

        # 注册表里带 AI 关键字的条目只能被 AI 版识别，不能顶替国内版安装。
        app._DESKTOP_CACHE.clear()
        registry_rows = [("WorkBuddy AI", ai_folder, ai_exe)]
        with mock.patch.object(app, "_process_images",
                               return_value={"workbuddyai-app.exe"}), \
             mock.patch.object(app, "_registry_installs",
                               return_value=registry_rows):
            ai_reg = app._desktop_state("workbuddy-ai")
            cn_reg = app._desktop_state("workbuddy")
        self.assertTrue(ai_reg["installed"])
        self.assertTrue(ai_reg["running"])
        self.assertEqual(ai_reg["source"], "目录")
        self.assertFalse(cn_reg["installed"])
        self.assertFalse(cn_reg["running"])

        # 目录不存在时，AI 版仍能从注册表 DisplayName / 安装目录定位。
        app._DESKTOP_CACHE.clear()
        shutil.rmtree(ai_folder)
        custom = self._mkdir("custom-ai")
        custom_exe = os.path.join(custom, "WorkBuddyAI.exe")
        with open(custom_exe, "wb") as fh:
            fh.write(b"MZ")
        custom_rows = [("WorkBuddy AI", custom, custom_exe)]
        with mock.patch.object(app, "_process_images",
                               return_value={"explorer.exe"}), \
             mock.patch.object(app, "_registry_installs",
                               return_value=custom_rows):
            ai_reg = app._desktop_state("workbuddy-ai")
            cn_reg = app._desktop_state("workbuddy")
        self.assertEqual(ai_reg, {"installed": True, "running": False,
                                  "path": os.path.abspath(custom_exe),
                                  "source": "注册表"})
        self.assertFalse(cn_reg["installed"])
        self.assertFalse(cn_reg["running"])

    def test_bootstrap_desktop_contains_workbuddy_ai(self):
        api = app.Api(initial_theme={"dark": True, "accent": [10, 20, 30]})
        with mock.patch.object(app, "_process_images",
                               return_value={"workbuddy.exe"}), \
             mock.patch.object(app, "_registry_installs", return_value=[]):
            data = api.bootstrap()
        self.assertEqual(set(data["desktop"]),
                         {"workbuddy", "workbuddy-ai", "qoder", "trae",
                          "minimax", "doubao"})
        self.assertEqual(data["desktop"]["workbuddy"]["running"], True)
        self.assertEqual(data["desktop"]["workbuddy-ai"]["running"], False)
        self.assertEqual(data["desktop"]["workbuddy-ai"]["installed"], False)
        self.assertEqual(data["accent"], [10, 20, 30])

    def test_desktop_icon_uses_detected_exe_path(self):
        exe = os.path.join(self.root, "FakeWorkBuddy.exe")
        with open(exe, "wb") as fh:
            fh.write(b"MZ")
        state = {"installed": True, "running": False,
                 "path": os.path.abspath(exe), "source": "目录"}
        with mock.patch.object(app, "_desktop_state", return_value=state), \
             mock.patch("win_icon.exe_icon_data_url",
                        return_value="data:image/png;base64,AAA") as extract:
            self.assertEqual(app._desktop_icon("workbuddy"),
                             "data:image/png;base64,AAA")
        extract.assert_called_once_with(os.path.abspath(exe))

    def test_desktop_icon_missing_or_failure_returns_none(self):
        no_path = {"installed": False, "running": False,
                   "path": None, "source": None}
        with mock.patch.object(app, "_desktop_state", return_value=no_path):
            self.assertIsNone(app._desktop_icon("qoder"))

        missing = dict(no_path, path=os.path.join(self.root, "missing.exe"))
        with mock.patch.object(app, "_desktop_state", return_value=missing):
            self.assertIsNone(app._desktop_icon("trae"))

        with mock.patch.object(app, "_desktop_state",
                               side_effect=RuntimeError("boom")):
            self.assertIsNone(app._desktop_icon("workbuddy-ai"))

        with open(missing["path"], "wb") as fh:
            fh.write(b"MZ")
        with mock.patch.object(app, "_desktop_state", return_value=missing), \
             mock.patch("win_icon.exe_icon_data_url",
                        side_effect=ValueError("bad pe")):
            self.assertIsNone(app._desktop_icon("trae"))

    def test_bootstrap_desktop_icons_map_all_platforms(self):
        api = app.Api(initial_theme={"dark": False, "accent": [1, 2, 3]})
        kinds = {"workbuddy", "workbuddy-ai", "qoder", "trae",
                 "minimax", "doubao"}
        icons = {
            "workbuddy": "data:image/png;base64,W",
            "workbuddy-ai": None,
            "qoder": "data:image/png;base64,Q",
            "trae": None,
            "minimax": None,
            "doubao": None,
        }
        with mock.patch.object(app, "_process_images", return_value=set()), \
             mock.patch.object(app, "_registry_installs", return_value=[]), \
             mock.patch.object(app, "_desktop_icon",
                               side_effect=lambda kind: icons[kind]) as icon:
            data = api.bootstrap()
        self.assertEqual(set(data["desktop_icons"]), kinds)
        self.assertEqual(data["desktop_icons"], icons)
        self.assertEqual(icon.call_count, len(kinds))
        self.assertEqual({call.args[0] for call in icon.call_args_list},
                         set(icons))
        for item in data["desktop"].values():
            self.assertEqual(set(item),
                             {"installed", "running", "path", "source"})

    def test_reimport_local_ai_uses_only_ai_auth(self):
        ai_src = self.write_session("ai-auth.info", make_session())
        cn_src = self.write_session(
            "cn-auth.info",
            make_session(domain="www.workbuddy.cn",
                         endpoint="https://copilot.tencent.com"))
        os.environ["WORKBUDDY_AUTH_FILE"] = cn_src
        os.environ["WORKBUDDY_AI_AUTH_FILE"] = ai_src

        with mock.patch.object(app, "_load_signin", return_value=signin):
            ok, report = app._reimport_local("workbuddy-ai")
            cn_ok, cn_report = app._reimport_local("workbuddy")
        self.assertTrue(ok)
        self.assertEqual(report, "已重新读取本机 WorkBuddy AI 版 登录态")
        self.assertTrue(cn_ok)
        self.assertIn("WorkBuddy", cn_report)
        self.assertNotIn("AI 版", cn_report)

        del os.environ["WORKBUDDY_AI_AUTH_FILE"]
        with mock.patch.object(app, "_load_signin", return_value=signin):
            ok, report = app._reimport_local("workbuddy-ai")
            cn_ok, cn_report = app._reimport_local("workbuddy")
        self.assertFalse(ok)
        self.assertEqual(report, "未找到本机 WorkBuddy AI 版登录凭据")
        self.assertTrue(cn_ok)
        del os.environ["WORKBUDDY_AUTH_FILE"]
        with mock.patch.object(app, "_load_signin", return_value=signin):
            ok, report = app._reimport_local("workbuddy")
        self.assertFalse(ok)
        self.assertEqual(report, "未找到本机 WorkBuddy 登录凭据")

    def test_service_constants_and_runner_for_ai(self):
        self.assertEqual(app.SERVICE_ENTRY["workbuddy-ai"],
                         "--workbuddy-ai-service")
        self.assertEqual(app.SERVICE_TASK_NAME["workbuddy-ai"],
                         "WorkBuddyAIAutoSignin")
        self.assertEqual(app.SERVICE_TIME_LIMIT["workbuddy-ai"], 540)
        self.assertEqual(app._service_log_path("workbuddy-ai"), self.ai_log)
        self.assertEqual(app._service_log_path("workbuddy"), self.cn_log)
        runner, prefix = app._service_runner("workbuddy-ai")
        self.assertTrue(runner)
        self.assertEqual(prefix[0], os.path.abspath(app.__file__))
        self.assertEqual(prefix[1], "--workbuddy-ai-service")
        self.assertEqual(app._signin_ai_log_path(), self.ai_log)

    def test_retry_service_action_ai_budget_and_edition_restored(self):
        seen = []

        def fake_invoke(action, edition=None):
            seen.append((action, edition,
                         os.environ.get("WORKBUDDY_BUDGET_SECONDS")))
            return 0, json.dumps({"result": "CLAIMED",
                                  "report": "AI 重试成功"}), ""

        with mock.patch.object(app.Api, "_invoke", staticmethod(fake_invoke)):
            code, report = app._retry_service_action(
                "workbuddy-ai", "silent", 10)
        self.assertEqual(code, 0)
        self.assertEqual(report, "AI 重试成功")
        self.assertEqual(seen, [("silent", "ai", "240")])
        self.assertNotIn("WORKBUDDY_BUDGET_SECONDS", os.environ)

        os.environ["WORKBUDDY_BUDGET_SECONDS"] = "77"
        seen.clear()
        with mock.patch.object(app.Api, "_invoke", staticmethod(fake_invoke)):
            code, report = app._retry_service_action(
                "workbuddy-ai", "silent", 300)
        self.assertEqual(code, 0)
        self.assertEqual(seen, [("silent", "ai", "210")])
        self.assertEqual(os.environ["WORKBUDDY_BUDGET_SECONDS"], "77")
        del os.environ["WORKBUDDY_BUDGET_SECONDS"]

        before = list(seen)
        with mock.patch.object(app.Api, "_invoke", staticmethod(fake_invoke)):
            code, report = app._retry_service_action(
                "workbuddy-ai", "silent", 500)
        self.assertIsNone(code)
        self.assertIn("未自动重试", report)
        self.assertEqual(seen, before)

    def test_service_main_ai_dispatch_logs_and_idle_skip(self):
        calls = {}

        def fake_invoke(action, edition=None):
            calls["invoke"] = (action, edition)
            return 0, "", "stderr-ai line"

        with mock.patch.object(app.Api, "_invoke", staticmethod(fake_invoke)), \
             mock.patch.object(app, "_handle_service_failure",
                               return_value=0) as handle, \
             mock.patch.object(app, "_record_idle") as record, \
             mock.patch.object(app, "_reshuffle_schedule") as reshuffle, \
             mock.patch.object(app, "_idle_skipped", return_value=False):
            code = app._service_main(["silent"], edition="ai",
                                     kind="workbuddy-ai")
        self.assertEqual(code, 0)
        self.assertEqual(calls["invoke"], ("silent", "ai"))
        args = handle.call_args.args
        self.assertEqual(args[:4], ("workbuddy-ai", "silent", 0, ""))
        self.assertIsInstance(args[4], float)
        record.assert_called_once_with("workbuddy-ai", True)
        reshuffle.assert_called_once_with("workbuddy-ai")
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            ai_text = fh.read()
        self.assertIn("[service] stderr-ai line", ai_text)

        with mock.patch.object(app.Api, "_invoke",
                               staticmethod(fake_invoke)), \
             mock.patch.object(app, "_idle_skipped", return_value=True), \
             mock.patch.object(app, "_handle_service_failure") as handle, \
             mock.patch.object(app, "_record_idle") as record, \
             mock.patch.object(app, "_reshuffle_schedule") as reshuffle:
            code = app._service_main(["silent"], edition="ai",
                                     kind="workbuddy-ai")
        self.assertEqual(code, 0)
        handle.assert_not_called()
        record.assert_not_called()
        reshuffle.assert_not_called()

        self.assertEqual(
            app._service_main(["bogus"], edition="ai", kind="workbuddy-ai"), 2)
        with open(app._log_path(), "r", encoding="utf-8") as fh:
            self.assertIn("未知或缺少动作", fh.read())

    def test_log_recovery_ai_writes_ai_log_only(self):
        app._log_recovery("workbuddy-ai", {
            "report": "AI 任务失败",
            "reimport_report": "重导失败",
            "retry_report": "重试失败",
        })
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("【自动恢复】计划任务失败：AI 任务失败", text)
        self.assertIn("【自动恢复】重新导入本机登录态：重导失败", text)
        self.assertIn("【自动恢复】重试一次：重试失败", text)
        self.assertFalse(os.path.exists(self.cn_log))

    def test_handle_service_failure_ai_alert_recovery_and_degraded(self):
        diag = self._mkdir("diag")
        stdout = json.dumps({"result": "AUTH_ERROR",
                             "report": "AI 登录态已失效"})
        with mock.patch.object(app, "_diag_dir", return_value=diag), \
             mock.patch.object(app, "_surface_console",
                               return_value="skipped"), \
             mock.patch.object(app, "_reimport_local",
                               return_value=(True, "已重新读取本机 WorkBuddy AI 版登录态")), \
             mock.patch.object(app, "_retry_service_action",
                               return_value=(0, "重试成功")):
            code = app._handle_service_failure(
                "workbuddy-ai", "silent", 1, stdout, 12.5)
        self.assertEqual(code, 0)
        alerts = win_service.read_alerts(diag)
        self.assertEqual(len(alerts), 1)
        record = alerts[0]
        self.assertEqual(record["kind"], "workbuddy-ai")
        self.assertEqual(record["task"], "WorkBuddyAIAutoSignin")
        self.assertEqual(record["action"], "silent")
        self.assertEqual(record["result"], "AUTH_ERROR")
        self.assertEqual(record["report"], "AI 登录态已失效")
        self.assertEqual(record["exit"], 1)
        self.assertTrue(record["reimport_ok"])
        self.assertEqual(record["retry_report"], "重试成功")
        self.assertEqual(record["retry_exit"], 0)
        self.assertTrue(record["recovered"])
        self.assertEqual(record["stage"], "done")
        self.assertEqual(record["surface"], "skipped")
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            ai_text = fh.read()
        self.assertIn("【自动恢复】", ai_text)

        degraded_stdout = json.dumps({"result": "CLAIMED",
                                      "report": "签到成功但成长失败"})
        with mock.patch.object(app, "_diag_dir", return_value=diag), \
             mock.patch.object(app, "_reimport_local") as reimport, \
             mock.patch.object(app, "_retry_service_action") as retry:
            code = app._handle_service_failure(
                "workbuddy-ai", "silent", 1, degraded_stdout, 5)
        self.assertEqual(code, 0)
        reimport.assert_not_called()
        retry.assert_not_called()
        with open(os.path.join(diag, "run.log"), "r",
                  encoding="utf-8") as fh:
            self.assertIn("[workbuddy-ai] 签到已成功，附加任务未完成",
                          fh.read())


class WorkBuddyAIApiTest(WorkBuddyAITestBase):

    def setUp(self):
        super().setUp()
        self.api = app.Api()
        self._signin_patch = mock.patch.object(app, "_load_signin",
                                               return_value=signin)
        self._signin_patch.start()
        self.addCleanup(self._signin_patch.stop)

    def _ai_source(self, name="local-ai.info", uid="ai-user-0001"):
        path = self.write_session(name, make_session(uid=uid))
        os.environ["WORKBUDDY_AI_AUTH_FILE"] = path
        return path

    def test_invoke_passes_edition_and_captures_stdout(self):
        seen = []

        def fake_run(action, account=None, source=None, force=False,
                     edition=None):
            seen.append((action, edition, account))
            print(json.dumps({"result": "CLAIMED", "edition": edition,
                              "action": action, "account": account}))
            return 0

        before = sys.stdout
        with mock.patch.object(signin, "_run", side_effect=fake_run):
            code, stdout, stderr = app.Api._invoke("status")
            code_ai, stdout_ai, stderr_ai = app.Api._invoke(
                "claim", edition="ai")
            code_acc, stdout_acc, stderr_acc = app.Api._invoke(
                "status", edition="ai", account="bob")
        self.assertEqual(seen, [("status", "cn", None), ("claim", "ai", None),
                                ("status", "ai", "bob")])
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual((code_ai, stderr_ai), (0, ""))
        self.assertEqual((code_acc, stderr_acc), (0, ""))
        self.assertEqual(json.loads(stdout.strip())["edition"], "cn")
        self.assertEqual(json.loads(stdout_ai.strip())["edition"], "ai")
        self.assertEqual(json.loads(stdout_acc.strip())["account"], "bob")
        self.assertIs(sys.stdout, before)

    def test_invoke_restores_streams_on_exceptions_and_system_exit(self):
        before_out, before_err = sys.stdout, sys.stderr
        with mock.patch.object(signin, "_run",
                               side_effect=RuntimeError("boom")):
            code, stdout, stderr = app.Api._invoke("status", edition="ai")
        self.assertEqual(code, 1)
        self.assertIn("异常：RuntimeError: boom", stdout)
        self.assertEqual(stderr, "")
        self.assertIs(sys.stdout, before_out)
        self.assertIs(sys.stderr, before_err)

        with mock.patch.object(signin, "_run", side_effect=SystemExit(3)):
            code, stdout, stderr = app.Api._invoke("status")
        self.assertEqual(code, 3)
        self.assertEqual(stderr, "")
        self.assertIs(sys.stdout, before_out)
        self.assertIs(sys.stderr, before_err)

    def test_invoke_load_failure_and_missing_run(self):
        with mock.patch.object(app, "_load_signin",
                               side_effect=RuntimeError("load fail")):
            code, stdout, stderr = app.Api._invoke("status")
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("无法加载 signin.py", stderr)
        self.assertIn("load fail", stderr)

        fake = mock.Mock(spec=["__file__"])
        fake.__file__ = "fake-signin.py"
        with mock.patch.object(app, "_load_signin", return_value=fake):
            code, stdout, stderr = app.Api._invoke("status")
        self.assertEqual(code, 1)
        self.assertIn("signin 模块缺少 _run()", stderr)
        self.assertIn("fake-signin.py", stderr)

    def test_wbai_local_auth_ai_only_and_error_path(self):
        none = self.api._wbai_local_auth(signin)
        self.assertFalse(none["found"])
        self.assertEqual(none["path"], "")
        self.assertTrue(any("workbuddy-desktop-ai.info" in path
                            for path in none["looked_in"]))

        cn_src = self.write_session(
            "cn-local.info", make_session(domain="www.workbuddy.cn"))
        os.environ["WORKBUDDY_AUTH_FILE"] = cn_src
        still_none = self.api._wbai_local_auth(signin)
        self.assertFalse(still_none["found"])
        self.assertEqual(still_none["path"], "")

        ai_src = self._ai_source()
        found = self.api._wbai_local_auth(signin)
        self.assertTrue(found["found"])
        self.assertEqual(found["path"], ai_src)
        self.assertEqual(found["uid_masked"], "ai-u…0001")
        self.assertEqual(found["endpoint"], "https://www.workbuddy.ai")
        self.assertEqual(found["region"], "AI")
        self.assertEqual(found["region_label"], "AI 版")
        self.assertEqual(found["region_kind"], "ai")
        self.assertEqual(found["credential_format"], "plaintext")
        self.assertNotIn("synthetic-token", json.dumps(found))

        bad = os.path.join(self.root, "bad-ai.info")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{broken")
        os.environ["WORKBUDDY_AI_AUTH_FILE"] = bad
        broken = self.api._wbai_local_auth(signin)
        self.assertTrue(broken["found"])
        self.assertEqual(broken["path"], bad)
        self.assertIn("error", broken)

    def test_account_action_manages_accounts_without_bind_or_unbind(self):
        self.assertEqual(self.api.workbuddy_ai_account_action("bogus", "x"),
                         {"ok": False, "error": "未知账号操作：bogus"})
        for action in ("bind", "unbind"):
            rejected = self.api.workbuddy_ai_account_action(action, " alice ")
            self.assertEqual(rejected,
                             {"ok": False, "error": "未知账号操作：%s" % action})
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_ai, signin.ACCOUNTS_REGISTRY_NAME)))

        with signin.edition_scope("ai"):
            signin.bind_account("alice", self._ai_source("src1.info", "ai-user-0001"))
            signin.bind_account("bob", self._ai_source("src2.info", "ai-user-0002"))

        accounts = self.api.workbuddy_ai_account_action("accounts")
        self.assertTrue(accounts["ok"])
        self.assertEqual(accounts["result"], "ACCOUNTS")
        self.assertEqual(accounts["count"], 2)
        self.assertEqual(accounts["directory"], self.accounts_ai)
        self.assertEqual(accounts["active"], "alice")
        self.assertNotIn("synthetic-token", json.dumps(accounts))

        used = self.api.workbuddy_ai_account_action("use", "bob")
        self.assertTrue(used["ok"])
        self.assertEqual(used["result"], "ACTIVE")
        self.assertEqual(used["active"], "bob")
        self.assertIn("UID ai-user-…", used["report"])
        self.assertNotIn("bob", used["report"])

        unbound = self.api.workbuddy_ai_account_action("unbind", "bob")
        self.assertEqual(unbound,
                         {"ok": False, "error": "未知账号操作：unbind"})
        with signin.edition_scope("ai"):
            listed = signin.list_accounts()
        self.assertEqual(listed["count"], 2)
        self.assertEqual(listed["active"], "bob")

        with open(self.ai_log, "r", encoding="utf-8") as fh:
            ai_lines = [line for line in fh.read().splitlines() if line]
        self.assertEqual(len(ai_lines), 1)
        self.assertIn('"result": "ACTIVE"', ai_lines[0])
        self.assertNotIn("UNBOUND", "\n".join(ai_lines))
        with open(app._log_path(), "r", encoding="utf-8") as fh:
            run_log = fh.read()
        self.assertIn("WorkBuddy AI 账号 use：", run_log)
        self.assertNotIn("WorkBuddy AI 账号 unbind：", run_log)
        self.assertNotIn("WorkBuddy AI 账号 bind：", run_log)
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_cn, signin.ACCOUNTS_REGISTRY_NAME)))

        self.api._wbai_busy = True
        blocked = self.api.workbuddy_ai_account_action("accounts")
        self.assertEqual(blocked, {"ok": False,
                                   "error": "WorkBuddy AI 版任务正在执行，请稍后再试"})

    def test_monitor_aggregates_accounts_history_local_and_cache(self):
        ai_src = self._ai_source("monitor-ai.info", "ai-user-0001")
        session = make_session(uid="ai-user-0001")
        with signin.edition_scope("ai"):
            signin.bind_account("alice", ai_src)
            signin.bind_account(
                "bob", self.write_session(
                    "monitor-bob.info", make_session(uid="ai-user-0002")))
            signin._record_checkin_history(
                "alice", session, {"result": "CLAIMED", "credit": 30})
            signin._record_checkin_history(
                "bob", make_session(uid="ai-user-0002"),
                {"result": "ALREADY", "today_credit": 10})

        desktop = {"installed": True, "running": True,
                   "path": "x.exe", "source": "目录"}
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            data = self.api.workbuddy_ai_monitor()
        self.assertTrue(data["ok"])
        self.assertFalse(data["busy"])
        self.assertEqual(data["active"], "alice")
        self.assertEqual(data["directory"], self.accounts_ai)
        self.assertEqual(data["account_count"], 2)
        by_name = {row["name"]: row for row in data["accounts"]}
        self.assertEqual(set(by_name), {"alice", "bob"})
        self.assertEqual(by_name["alice"]["month_days"], 1)
        self.assertEqual(by_name["alice"]["days"][0]["result"], "CLAIMED")
        self.assertEqual(by_name["alice"]["days"][0]["credit"], 30)
        self.assertEqual(by_name["bob"]["month_days"], 1)
        self.assertEqual(by_name["bob"]["days"][0]["result"], "ALREADY")
        self.assertEqual(by_name["bob"]["days"][0]["credit"], 10)
        today = time.strftime("%Y-%m-%d")
        self.assertEqual(data["today"], today)
        self.assertEqual(set(data["today_checked"]), {"alice", "bob"})
        self.assertEqual(data["today_count"], 2)
        self.assertEqual(data["history"]["month"], time.strftime("%Y-%m"))
        self.assertEqual(data["local"]["found"], True)
        self.assertEqual(data["local"]["uid_masked"], "ai-u…0001")
        self.assertEqual(data["desktop"], desktop)
        self.assertEqual(data["log"]["path"], self.ai_log)
        self.assertEqual(self.api._wbai_last["ok"], True)

        self.api._wbai_busy = True
        app._append_ai_log_line("[monitor] tail")
        desktop2 = {"installed": True, "running": False,
                    "path": "x.exe", "source": "目录"}
        with mock.patch.object(app, "_desktop_state", return_value=desktop2):
            cached = self.api.workbuddy_ai_monitor()
        self.assertTrue(cached["ok"])
        self.assertTrue(cached["busy"])
        self.assertEqual(cached["desktop"], desktop2)
        self.assertTrue(any("[monitor] tail" in line
                            for line in cached["log"]["lines"]))
        self.assertEqual(cached["account_count"], 2)
        self.assertEqual(cached["local"]["uid_masked"], "ai-u…0001")

        self.api._wbai_busy = False
        with mock.patch.object(signin, "list_accounts",
                               side_effect=RuntimeError("db broke")), \
             mock.patch.object(app, "_desktop_state", return_value=desktop):
            failed = self.api.workbuddy_ai_monitor()
        self.assertFalse(failed["ok"])
        self.assertFalse(failed["busy"])
        self.assertIn("RuntimeError: db broke", failed["error"])
        self.assertEqual(failed["desktop"], desktop)

        with mock.patch.object(app, "SIGNIN",
                               os.path.join(self.root, "nope.py")), \
             mock.patch.object(app, "_desktop_state", return_value=desktop):
            missing = self.api.workbuddy_ai_monitor()
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"], "未找到 signin.py")
        self.assertFalse(missing["exists"])

    def test_history_api_returns_month_data_and_errors(self):
        session = make_session()
        with signin.edition_scope("ai"):
            signin._record_checkin_history(
                "alice", session, {"result": "CLAIMED", "credit": 20})
        month = time.strftime("%Y-%m")
        data = self.api.workbuddy_ai_history()
        self.assertTrue(data["ok"])
        self.assertEqual(data["month"], month)
        self.assertEqual(data["directory"], self.accounts_ai)
        self.assertEqual(len(data["accounts"]), 1)
        self.assertEqual(data["accounts"][0]["name"], "alice")
        self.assertGreaterEqual(len(data["events"]), 1)
        self.assertEqual(data["events"][0]["account"], "alice")

        other = self.api.workbuddy_ai_history("2026-01")
        self.assertTrue(other["ok"])
        self.assertEqual(other["month"], "2026-01")
        self.assertEqual(other["accounts"][0]["count"], 0)
        self.assertEqual(other["events"], [])
        with mock.patch.object(app, "SIGNIN",
                               os.path.join(self.root, "nope.py")):
            missing = self.api.workbuddy_ai_history()
        self.assertEqual(missing, {"ok": False, "error": "未找到 signin.py"})

    def test_run_validates_busy_and_starts_thread(self):
        started = []

        class FakeThread:
            def __init__(self, target=None, args=(), daemon=None):
                started.append([target, args, daemon])

            def start(self):
                started[-1].append("started")

        with mock.patch.object(app.threading, "Thread", FakeThread):
            self.assertEqual(self.api.workbuddy_ai_run("auto"),
                             {"ok": True, "action": "auto"})
        self.assertEqual(started, [[self.api._workbuddy_ai_worker,
                                    ("auto", None), True, "started"]])
        self.assertTrue(self.api._wbai_busy)
        busy = self.api.workbuddy_ai_run("claim")
        self.assertEqual(busy, {"ok": False,
                                "error": "WorkBuddy AI 版任务正在执行，请稍后再试"})
        self.api._wbai_busy = False
        with mock.patch.object(app.threading, "Thread", FakeThread):
            self.assertEqual(self.api.workbuddy_ai_run("claim", " bob "),
                             {"ok": True, "action": "claim"})
        self.assertEqual(started[-1][1], ("claim", "bob"))
        self.assertTrue(self.api._wbai_busy)
        self.api._wbai_busy = False
        with mock.patch.object(app.threading, "Thread", FakeThread):
            self.assertEqual(self.api.workbuddy_ai_run("refresh", "alice"),
                             {"ok": True, "action": "refresh"})
        self.assertEqual(started[-1][1], ("refresh", "alice"))
        self.api._wbai_busy = False
        self.assertEqual(self.api.workbuddy_ai_run("bogus"),
                         {"ok": False, "error": "未知命令：bogus"})
        with mock.patch.object(app, "SIGNIN",
                               os.path.join(self.root, "nope.py")):
            self.assertEqual(self.api.workbuddy_ai_run("status"),
                             {"ok": False, "error": "未找到 signin.py"})

    def test_worker_success_pushes_events_and_logs(self):
        parsed = {"result": "CLAIMED", "report": "签到成功",
                  "credits_gained": 5}
        pushes = []
        self.api._wbai_busy = True
        with mock.patch.object(
                self.api, "_invoke",
                return_value=(0, json.dumps(parsed), "warn line\n")) as invoke, \
             mock.patch.object(
                self.api, "_push",
                side_effect=lambda kind, payload: pushes.append((kind, payload))):
            self.api._workbuddy_ai_worker("auto")
        invoke.assert_called_once_with("auto", edition="ai")
        self.assertFalse(self.api._wbai_busy)
        log_lines = [payload for kind, payload in pushes if kind == "wbai_log"]
        self.assertIn("签到 + 成长中心", log_lines[0])
        self.assertTrue(any("CLAIMED" in line for line in log_lines))
        self.assertTrue(any("签到成功" in line for line in log_lines))
        self.assertTrue(any("credits_gained" in line for line in log_lines))
        self.assertTrue(any(line == "[stderr] warn line" for line in log_lines))
        done = [payload for kind, payload in pushes if kind == "wbai_done"]
        self.assertEqual(len(done), 1)
        event = done[0]
        self.assertEqual(event["action"], "auto")
        self.assertEqual(event["exit"], 0)
        self.assertEqual(event["payload"], parsed)
        self.assertNotIn("error", event)
        self.assertTrue(event["at"])
        self.assertEqual(event["log"]["path"], self.ai_log)
        self.assertTrue(any("[stderr] warn line" in line
                            for line in event["log"]["lines"]))
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            log_text = fh.read()
        self.assertIn('"result": "CLAIMED"', log_text)
        self.assertIn("[stderr] warn line", log_text)

    def test_worker_passes_account_and_refresh_runs_doctor_then_status(self):
        pushes = []

        def push(kind, payload):
            pushes.append((kind, payload))

        claim_payload = {"result": "CLAIMED", "report": "签到成功",
                         "account": "alt", "credit": 20}
        follow_status = {"result": "ALREADY", "today_checked_in": True,
                         "today_credit": 20, "report": "今日已签到"}
        claim_calls = []

        def fake_claim(action, edition=None, account=None):
            claim_calls.append((action, edition, account))
            if action == "claim":
                return 0, json.dumps(claim_payload), ""
            return 0, json.dumps(follow_status), ""

        self.api._wbai_busy = True
        with mock.patch.object(self.api, "_invoke",
                               side_effect=fake_claim), \
             mock.patch.object(self.api, "_push", side_effect=push):
            self.api._workbuddy_ai_worker("claim", "alt")
        self.assertEqual(claim_calls, [("claim", "ai", "alt"),
                                       ("status", "ai", "alt")])
        lines = [payload for kind, payload in pushes
                 if kind == "wbai_log" and isinstance(payload, str)]
        self.assertTrue(any("签到成功" in line for line in lines))
        self.assertTrue(any("ALREADY" in line for line in lines))
        event = [payload for kind, payload in pushes if kind == "wbai_done"][0]
        self.assertEqual(event["action"], "claim")
        self.assertEqual(event["exit"], 0)
        self.assertEqual(event["payload"], claim_payload)

        pushes.clear()
        doctor_payload = {"result": "AUTH_READY", "credential_format": "plaintext",
                          "report": "凭据可用"}
        status_payload = {"result": "ALREADY", "today_checked_in": True,
                          "today_credit": 20, "report": "今日已签到"}
        calls = []

        def fake_invoke(action, edition=None, account=None):
            calls.append((action, edition, account))
            if action == "doctor":
                return 0, json.dumps(doctor_payload), ""
            return 0, json.dumps(status_payload), ""

        self.api._wbai_busy = True
        with mock.patch.object(self.api, "_invoke", side_effect=fake_invoke), \
             mock.patch.object(self.api, "_push", side_effect=push):
            self.api._workbuddy_ai_worker("refresh", "main")
        self.assertEqual(calls, [("doctor", "ai", "main"),
                                 ("status", "ai", "main")])
        lines = [payload for kind, payload in pushes
                 if kind == "wbai_log" and isinstance(payload, str)]
        self.assertTrue(any("AUTH_READY" in line for line in lines))
        self.assertTrue(any("ALREADY" in line for line in lines))
        event = [payload for kind, payload in pushes if kind == "wbai_done"][0]
        self.assertEqual(event["action"], "refresh")
        self.assertEqual(event["exit"], 0)
        self.assertEqual(event["payload"], status_payload)
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            ai_log = fh.read().splitlines()
        self.assertTrue(any('"AUTH_READY"' in line for line in ai_log))
        self.assertTrue(any('"ALREADY"' in line for line in ai_log))

        # 本机兜底 / 全局动作不传 account，保持旧调用形式
        pushes.clear()
        calls.clear()

        def fake_invoke_no_account(action, edition=None, **kwargs):
            calls.append((action, edition, kwargs))
            return 0, json.dumps({"result": "OK"}), ""

        self.api._wbai_busy = True
        with mock.patch.object(self.api, "_invoke",
                               side_effect=fake_invoke_no_account), \
             mock.patch.object(self.api, "_push", side_effect=push):
            self.api._workbuddy_ai_worker("refresh")
        self.assertEqual(calls, [("doctor", "ai", {}),
                                 ("status", "ai", {})])

    def test_worker_empty_payload_and_exception(self):
        pushes = []
        awsl = lambda kind, payload: pushes.append((kind, payload))
        with mock.patch.object(self.api, "_invoke",
                               return_value=(0, "plain one\nplain two\n", "")), \
             mock.patch.object(self.api, "_push", side_effect=awsl):
            self.api._workbuddy_ai_worker("status")
        log_lines = [payload for kind, payload in pushes if kind == "wbai_log"]
        self.assertTrue(any("plain one" in line for line in log_lines))
        self.assertTrue(any("plain two" in line for line in log_lines))
        event = [payload for kind, payload in pushes
                 if kind == "wbai_done"][0]
        self.assertIsNone(event["payload"])
        self.assertEqual(event["exit"], 0)
        self.assertNotIn("error", event)
        self.assertFalse(os.path.exists(self.ai_log))

        pushes.clear()
        self.api._wbai_busy = True
        with mock.patch.object(self.api, "_invoke",
                               side_effect=RuntimeError("boom")), \
             mock.patch.object(self.api, "_push", side_effect=awsl):
            self.api._workbuddy_ai_worker("claim")
        log_lines = [payload for kind, payload in pushes if kind == "wbai_log"]
        self.assertIn("异常：RuntimeError: boom", log_lines)
        event = [payload for kind, payload in pushes
                 if kind == "wbai_done"][0]
        self.assertEqual(event["error"], "RuntimeError: boom")
        self.assertEqual(event["exit"], 2)
        self.assertIsNone(event["payload"])
        self.assertFalse(self.api._wbai_busy)
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            self.assertIn("异常：RuntimeError: boom", fh.read())

    def test_monitor_auto_detects_and_adds_local_account_without_remark(self):
        session = make_session(uid="ai-user-0001")
        local_src = self._ai_source("monitor-local.info", "ai-user-0001")
        with signin.edition_scope("ai"):
            signin._record_checkin_history(
                None, session, {"result": "CLAIMED", "credit": 75})
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_ai, signin.ACCOUNTS_REGISTRY_NAME)))

        desktop = {"installed": True, "running": False,
                   "path": "x.exe", "source": "目录"}
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            data = self.api.workbuddy_ai_monitor()
        self.assertTrue(data["ok"])
        self.assertEqual(data["account_count"], 1)
        self.assertEqual(len(data["accounts"]), 1)
        row = data["accounts"][0]
        self.assertNotIn("local", row)
        self.assertEqual(row["name"], "ai-u0001")
        self.assertEqual(row["uid"], "ai-user-…")
        self.assertTrue(row["active"])
        self.assertEqual(row["month_days"], 1)
        self.assertEqual(row["days"][0]["credit"], 75)
        self.assertEqual(data["active"], "ai-u0001")
        self.assertEqual(data["today_checked"], ["ai-u0001"])
        self.assertEqual(data["today_count"], 1)
        self.assertEqual(data["local_sync"]["result"], "BOUND")
        self.assertEqual(data["local_sync"]["account"], "ai-u0001")
        self.assertEqual(data["local_sync"]["report"],
                         "已识别并添加本机 AI 版账号（UID ai-u…0001）")
        self.assertNotIn("已绑定账号", data["local_sync"]["report"])
        self.assertNotIn("本机-", data["local_sync"]["report"])
        self.assertTrue(any('"result": "BOUND"' in line
                            for line in data["log"]["lines"]))
        self.assertEqual(data["history"]["accounts"][0]["name"], row["name"])
        self.assertNotIn("uid:ai-u…0001",
                         [item["key"] for item in data["history"]["accounts"]])
        with signin.edition_scope("ai"):
            listed = signin.list_accounts()
            history = signin.checkin_history()
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["active"], "ai-u0001")
        self.assertEqual(history["accounts"][0]["count"], 1)
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_cn, signin.ACCOUNTS_REGISTRY_NAME)))
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            ai_log = fh.read()
        self.assertIn('"result": "BOUND"', ai_log)
        self.assertNotIn("synthetic-token", ai_log)
        with open(app._log_path(), "r", encoding="utf-8") as fh:
            self.assertIn("WorkBuddy AI 自动添加本机账号：", fh.read())

        # 再次扫描：快照已最新，不重复写入账号或刷日志。
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            again = self.api.workbuddy_ai_monitor()
        self.assertEqual(again["local_sync"]["result"], "UNCHANGED")
        self.assertEqual(again["account_count"], 1)
        self.assertEqual(again["accounts"][0]["name"], "ai-u0001")
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read().count('"result": "BOUND"'), 1)

        # 本机客户端刷新令牌后，扫描自动更新同一账号的凭据快照。
        self.write_json(local_src,
                        make_session(uid="ai-user-0001", token="fresh-token"))
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            refreshed = self.api.workbuddy_ai_monitor()
        self.assertEqual(refreshed["local_sync"]["result"], "UPDATED")
        self.assertEqual(refreshed["local_sync"]["account"], "ai-u0001")
        self.assertTrue(refreshed["local_sync"]["updated"])
        self.assertEqual(refreshed["local_sync"]["report"],
                         "已更新本机 AI 版账号（UID ai-u…0001）凭据快照")
        self.assertEqual(refreshed["account_count"], 1)
        with signin.edition_scope("ai"):
            entry = signin.load_registry()["accounts"][0]
            snapshot = signin.load_session(signin.credential_path(entry))
        self.assertEqual(snapshot["auth"]["accessToken"], "fresh-token")

        # 本机切换到另一个 AI 版账号后，扫描自动追加新账号。
        self._ai_source("monitor-local-2.info", "ai-user-0002")
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            second = self.api.workbuddy_ai_monitor()
        self.assertEqual(second["local_sync"]["result"], "BOUND")
        self.assertEqual(second["local_sync"]["account"], "ai-u0002")
        self.assertEqual(second["account_count"], 2)
        self.assertEqual(second["active"], "ai-u0001")
        with signin.edition_scope("ai"):
            self.assertEqual(signin.list_accounts()["count"], 2)

    def test_monitor_syncs_existing_manual_account_without_renaming(self):
        src = self._ai_source("manual-ai.info", "ai-user-0001")
        with signin.edition_scope("ai"):
            signin.bind_account("1", src)
        desktop = {"installed": True, "running": False,
                   "path": "x.exe", "source": "目录"}
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            data = self.api.workbuddy_ai_monitor()
        self.assertTrue(data["ok"])
        self.assertEqual(data["local_sync"]["result"], "UNCHANGED")
        self.assertEqual(data["local_sync"]["account"], "1")
        self.assertEqual(data["account_count"], 1)
        self.assertEqual(data["accounts"][0]["name"], "1")
        self.assertEqual(data["active"], "1")

        self.write_json(src, make_session(uid="ai-user-0001", token="new-token"))
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            refreshed = self.api.workbuddy_ai_monitor()
        self.assertEqual(refreshed["local_sync"]["result"], "UPDATED")
        self.assertEqual(refreshed["local_sync"]["account"], "1")
        self.assertEqual(refreshed["account_count"], 1)
        self.assertEqual(refreshed["accounts"][0]["name"], "1")
        with signin.edition_scope("ai"):
            entry = signin.load_registry()["accounts"][0]
            snapshot = signin.load_session(signin.credential_path(entry))
        self.assertEqual(entry["name"], "1")
        self.assertEqual(snapshot["auth"]["accessToken"], "new-token")

    def test_monitor_does_not_import_non_ai_credential(self):
        cn_src = self.write_session(
            "cn-monitor.info",
            make_session(domain="www.workbuddy.cn",
                         endpoint="https://copilot.tencent.com"))
        os.environ["WORKBUDDY_AI_AUTH_FILE"] = cn_src
        desktop = {"installed": True, "running": False,
                   "path": "x.exe", "source": "目录"}
        with mock.patch.object(app, "_desktop_state", return_value=desktop):
            data = self.api.workbuddy_ai_monitor()
        self.assertTrue(data["ok"])
        self.assertFalse(data["local_sync"]["ok"])
        self.assertIn("不是 WorkBuddy AI 版", data["local_sync"]["report"])
        self.assertEqual(data["account_count"], 0)
        self.assertEqual(data["accounts"], [])
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_ai, signin.ACCOUNTS_REGISTRY_NAME)))

    def test_import_ai_dedupes_updates_and_merges_unbound_history(self):
        self._ai_source("first.info", "ai-user-0001")
        session = make_session(uid="ai-user-0001")
        with signin.edition_scope("ai"):
            signin._record_checkin_history(
                None, session, {"result": "CLAIMED", "credit": 75})
            self.assertIn("uid:ai-u…0001",
                          signin.load_checkin_history()["accounts"])

        imported = self.api.workbuddy_ai_import()
        self.assertTrue(imported["ok"])
        self.assertEqual(imported["result"], "BOUND")
        self.assertTrue(imported["updated"] is False)
        name = imported["account"]
        self.assertEqual(name, "ai-u0001")
        self.assertNotIn("synthetic-token", json.dumps(imported))
        self.assertIn("已识别并添加本机 AI 版账号（UID ai-u…0001）",
                      imported["report"])
        self.assertNotIn("已绑定账号", imported["report"])
        self.assertNotIn("本机-", imported["report"])

        second = self.api.workbuddy_ai_import()
        self.assertTrue(second["ok"])
        self.assertEqual(second["result"], "UPDATED")
        self.assertTrue(second["updated"] is True)
        self.assertEqual(second["account"], name)
        self.assertIn("已更新本机 AI 版账号（UID ai-u…0001）凭据快照",
                      second["report"])
        with signin.edition_scope("ai"):
            listed = signin.list_accounts()
            history = signin.checkin_history()
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["active"], name)
        self.assertEqual([item["name"] for item in history["accounts"]], [name])
        self.assertEqual(history["accounts"][0]["count"], 1)
        self.assertEqual(history["accounts"][0]["days"][0]["credit"], 75)
        self.assertNotIn("uid:ai-u…0001",
                         [item["key"] for item in history["accounts"]])

        self._ai_source("second.info", "ai-user-0002")
        added = self.api.workbuddy_ai_import()
        self.assertTrue(added["ok"])
        self.assertEqual(added["result"], "BOUND")
        self.assertEqual(added["account"], "ai-u0002")
        with signin.edition_scope("ai"):
            self.assertEqual(signin.list_accounts()["count"], 2)
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_cn, signin.ACCOUNTS_REGISTRY_NAME)))
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_cn, signin.CHECKIN_HISTORY_NAME)))

    def test_import_ai_rejects_cn_credential(self):
        cn_src = self.write_session(
            "cn-import.info",
            make_session(domain="www.workbuddy.cn",
                         endpoint="https://copilot.tencent.com"))
        os.environ["WORKBUDDY_AI_AUTH_FILE"] = cn_src
        result = self.api.workbuddy_ai_import()
        self.assertFalse(result["ok"])
        self.assertIn("不是 WorkBuddy AI 版", result["report"])
        self.assertFalse(os.path.exists(
            os.path.join(self.accounts_ai, signin.ACCOUNTS_REGISTRY_NAME)))

    def test_import_ai_auth_and_errors(self):
        missing = os.path.join(self.root, "nope.py")
        with mock.patch.object(app, "SIGNIN", missing):
            self.assertEqual(self.api.workbuddy_ai_import(),
                             {"ok": False, "error": "未找到 signin.py"})

        self._ai_source()
        result = self.api.workbuddy_ai_import()
        self.assertTrue(result["ok"])
        self.assertEqual(result["result"], "BOUND")
        self.assertEqual(result["account"], "ai-u0001")
        self.assertNotIn("synthetic-token", json.dumps(result))
        self.assertIn("已识别并添加本机 AI 版账号（UID ai-u…0001）",
                      result["report"])
        with open(app._log_path(), "r", encoding="utf-8") as fh:
            self.assertIn("WorkBuddy AI 导入账号：已识别并添加本机 AI 版账号",
                          fh.read())
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            self.assertIn('"result": "BOUND"', fh.read())

        del os.environ["WORKBUDDY_AI_AUTH_FILE"]
        failed = self.api.workbuddy_ai_import()
        self.assertEqual(failed, {
            "ok": False,
            "report": "未找到本机 WorkBuddy AI 版登录凭据"})

        self._ai_source("local-ai-2.info", "ai-user-0002")
        with mock.patch.object(signin, "bind_account",
                               side_effect=RuntimeError("kick")):
            broken = self.api.workbuddy_ai_import()
        self.assertEqual(broken, {"ok": False,
                                  "error": "RuntimeError: kick",
                                  "result": "ERROR"})

    def test_service_status_and_actions(self):
        status = {"ok": True, "installed": True, "tasks": [],
                  "enabled": True}
        with mock.patch.object(win_service, "ai_status",
                               return_value=status) as ai_status:
            self.assertIs(self.api.workbuddy_ai_service_status(), status)
        ai_status.assert_called_once_with(app._signin_ai_log_path())

        with mock.patch.object(win_service, "ai_status",
                               side_effect=RuntimeError("denied")):
            failed = self.api.workbuddy_ai_service_status()
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["tasks"], [])
        self.assertFalse(failed["installed"])
        self.assertEqual(failed["code"], "ps-failed")
        self.assertIn("denied", failed["error"])
        self.assertIsNone(failed["log"])

        self.assertEqual(self.api.workbuddy_ai_service_action("bogus"),
                         {"ok": False, "error": "未知服务操作：bogus"})

        with mock.patch.object(self.api, "workbuddy_ai_service_status",
                               return_value=status), \
             mock.patch.object(app, "_service_runner",
                               return_value=("runner.exe",
                                             ["--workbuddy-ai-service"])) as runner, \
             mock.patch.object(win_service, "install_ai",
                               return_value={"ok": True,
                                             "message": "已安装 AI 任务"}) as install:
            res = self.api.workbuddy_ai_service_action("install")
        self.assertTrue(res["ok"])
        self.assertEqual(res["message"], "已安装 AI 任务")
        self.assertEqual(res["status"], status)
        runner.assert_called_once_with("workbuddy-ai")
        install.assert_called_once_with(
            "runner.exe", ["--workbuddy-ai-service"],
            workdir=os.path.dirname(app.SIGNIN))
        with open(app._log_path(), "r", encoding="utf-8") as fh:
            self.assertIn("WorkBuddy AI 计划任务 install: 已安装 AI 任务",
                          fh.read())

        missing = os.path.join(self.root, "nope.py")
        with mock.patch.object(app, "SIGNIN", missing), \
             mock.patch.object(self.api, "workbuddy_ai_service_status",
                               return_value=status):
            res = self.api.workbuddy_ai_service_action("install")
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "file-missing")
        self.assertEqual(res["detail"], "signin.py")
        self.assertEqual(res["status"], status)

        with mock.patch.object(self.api, "workbuddy_ai_service_status",
                               return_value=status), \
             mock.patch.object(win_service, "ai_action",
                               return_value={"ok": True,
                                             "message": "已停用"}) as action:
            res = self.api.workbuddy_ai_service_action("disable")
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], status)
        action.assert_called_once_with("disable")

        with mock.patch.object(self.api, "workbuddy_ai_service_status",
                               return_value=status), \
             mock.patch.object(win_service, "ai_action",
                               side_effect=RuntimeError("denied")):
            res = self.api.workbuddy_ai_service_action("run")
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], status)
        self.assertEqual(res["code"], "ps-failed")
        with open(app._log_path(), "r", encoding="utf-8") as fh:
            self.assertIn("WorkBuddy AI 计划任务 run", fh.read())

    def test_ai_log_snapshot_and_append_helpers(self):
        self.assertEqual(app._signin_ai_log_snapshot(),
                         {"path": self.ai_log, "at": None, "lines": []})
        app._append_ai_log({"result": "BOUND", "account": "alice"})
        app._append_ai_log("not a dict")
        app._append_ai_log_line("[service] hello")
        snap = app._signin_ai_log_snapshot(limit=1)
        self.assertEqual(snap["path"], self.ai_log)
        self.assertTrue(snap["at"])
        self.assertEqual(len(snap["lines"]), 1)
        self.assertIn("[service] hello", snap["lines"][0])
        with open(self.ai_log, "r", encoding="utf-8") as fh:
            content = fh.read()
        self.assertEqual(len(content.splitlines()), 2)
        self.assertIn('"result": "BOUND"', content)
