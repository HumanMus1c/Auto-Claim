import base64
import contextlib
import hashlib
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minimax_signin as m  # noqa: E402


NOW_MS = 1_800_000_000_000

DESKTOP_IDENTITY = {
    "user_id": "560579473186934786",
    "uuid": "4fa4d7ae-f074-43d7-ae00-05572a8107b9",
    "device_id": "12345678",
    "os_name": "Windows",
    "browser_name": "Chrome",
    "device_memory": "8",
    "cpu_core_num": "16",
    "browser_language": "zh-CN",
    "browser_platform": "Win32",
    "screen_width": "1920",
    "screen_height": "1080",
    "timezone_offset": "28800",
}


def _b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def make_jwt(payload, sig_len=90):
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64url(json.dumps(payload).encode())
    return "%s.%s.%s" % (header, body, "a" * sig_len)


def write_json(path, data):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def make_record(token="acc-1", refresh="ref-1", gen=1, expires_in_ms=3_600_000,
                login_epoch="epoch-1", scopes=None, now_ms=None):
    now_ms = NOW_MS if now_ms is None else now_ms
    record = {
        "schemaVersion": 1,
        "accessToken": token,
        "refreshToken": refresh,
        "tokenType": "Bearer",
        "clientId": m.CLIENT_ID,
        "scopes": scopes or list(m.OAUTH_SCOPES),
        "audience": m.OAUTH_AUDIENCE,
        "expiresAtMs": now_ms + expires_in_ms,
        "generation": gen,
    }
    if login_epoch:
        record["loginEpoch"] = login_epoch
    return record


def write_auth(ns, record=None, state=None, key=None):
    record = record or make_record()
    record_key = key or m.credential_key(ns["buildEnv"], ns["region"],
                                          ns["authHome"])
    payload = {"schemaVersion": 1, "records": {record_key: record}}
    write_json(ns["credentialPath"], payload)
    if state is not None:
        write_json(ns["statePath"], state)
    return record_key


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status = status
        self._body = body if isinstance(body, bytes) else str(body).encode()
        self.headers = headers or {}

    def read(self, limit=-1):
        return self._body if limit is None or limit < 0 else self._body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    def __init__(self, results):
        self.results = list(results)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


class EnvCase(unittest.TestCase):
    """隔离环境：临时目录 + 清空相关环境变量，避免碰到真实本机凭据。"""

    ENV_KEYS = (
        "MINIMAX_DATA_DIR", "MINIMAX_CODE_DATA_DIR", "MINIMAX_AUTH_FILE",
        "MINIMAX_TOKEN", "MINIMAX_REGION", "MINIMAX_BUILD_ENV",
        "MINIMAX_UID", "MINIMAX_LEGACY_CONFIG", "MINIMAX_LEGACY_LEVELDB",
        "MINIMAX_LS_LEVELDB", "MINIMAX_LEGACY_ORIGIN", "MINIMAX_SEND_YY",
        "MINIMAX_SIGNIN_LOG", "MINIMAX_SIGNIN_LOG_EMPTY", "MINIMAX_READONLY",
        "MINIMAX_DESKTOP_CONFIG", "MINIMAX_UNIQUE_USER_ID",
        "MINIMAX_TAB_DEVICE_ID", "APPDATA", "LOCALAPPDATA", "USERPROFILE",
    )

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mmtest-")
        self.root = self._tmp.name
        self.home = os.path.join(self.root, "home")
        self.appdata = os.path.join(self.root, "appdata")
        self.local = os.path.join(self.root, "local")
        for path in (self.home, self.appdata, self.local):
            os.makedirs(path, exist_ok=True)
        self.data_dir = os.path.join(self.home, ".minimax")
        os.makedirs(self.data_dir, exist_ok=True)
        env = {key: None for key in self.ENV_KEYS}
        env.update({
            "USERPROFILE": self.home,
            "HOME": self.home,
            "APPDATA": self.appdata,
            "LOCALAPPDATA": self.local,
        })
        self._env = {k: v for k, v in env.items() if v is not None}
        self._unset = [k for k, v in env.items() if v is None]
        self._saved_env = {}
        for key in self.ENV_KEYS:
            self._saved_env[key] = os.environ.pop(key, None)
        os.environ.update(self._env)
        self._saved_sensitive = set(m._sensitive_values)
        m._sensitive_values.clear()
        self._saved_started = m._started_at
        m._started_at = time.monotonic()
        self._targets = []

    def tearDown(self):
        for target, name, original in reversed(self._targets):
            setattr(target, name, original)
        for key, value in self._saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
        m._sensitive_values.clear()
        m._sensitive_values.update(self._saved_sensitive)
        m._started_at = self._saved_started
        self._tmp.cleanup()

    def patch(self, target, name, value):
        self._targets.append((target, name, getattr(target, name)))
        setattr(target, name, value)

    def ns(self, build_env="prod", region="cn", data_dir=None):
        return m.namespace_paths(build_env, region, data_dir or self.data_dir)

    def set_env(self, **values):
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class CredentialStoreTests(EnvCase):
    def test_credential_key_and_account(self):
        auth_home = os.path.join(self.data_dir, "auth")
        expected_account = _b64url(hashlib.sha256(
            (os.path.abspath(auth_home) + "\0mcode-public").encode()).digest())
        self.assertEqual(m.credential_account(auth_home), expected_account)
        self.assertEqual(m.credential_account(auth_home + os.sep),
                         expected_account)
        key = m.credential_key("prod", "cn", auth_home)
        self.assertEqual(
            key, "com.minimax.mcode.oauth.prod.cn\0" + expected_account)

    def test_pick_record_exact_then_prefix_highest_generation(self):
        auth_home = os.path.join(self.data_dir, "auth")
        exact = m.credential_key("prod", "cn", auth_home)
        other_home = os.path.join(self.root, "elsewhere", "auth")
        other_key = m.credential_key("prod", "cn", other_home)
        records = {
            other_key: make_record(token="prefix-high", gen=5),
            "com.minimax.mcode.oauth.prod.cn\0bad%d" % 1:
                make_record(token="old", gen=2),
            "com.minimax.mcode.oauth.prod.en\0x": make_record(token="en", gen=50),
            "com.minimax.mcode.oauth.prod.cn\0nogen": {
                "accessToken": "", "generation": 20},
        }
        picked = m.pick_record(records, "prod", "cn", auth_home)
        self.assertEqual(picked["key"], other_key)
        self.assertEqual(picked["raw"]["accessToken"], "prefix-high")
        self.assertEqual(picked["matched"], "prefix")
        records[exact] = make_record(token="exact", gen=1)
        picked = m.pick_record(records, "prod", "cn", auth_home)
        self.assertEqual(picked["matched"], "exact")
        self.assertEqual(picked["raw"]["accessToken"], "exact")
        self.assertIsNone(m.pick_record({}, "prod", "cn", auth_home))
        self.assertIsNone(m.pick_record(None, "prod", "cn", auth_home))

    def test_read_and_write_credential_prefix_key_and_state(self):
        ns = self.ns()
        os.makedirs(ns["home"], exist_ok=True)
        foreign_home = os.path.join(self.root, "foreign", "auth")
        foreign_key = m.credential_key("prod", "cn", foreign_home)
        other_key = m.credential_key("prod", "cn", os.path.join(
            self.root, "other-ns", "auth"))
        payload = {
            "schemaVersion": 1,
            "records": {
                foreign_key: make_record(token="tok", gen=4,
                                         expires_in_ms=600_000),
                other_key: make_record(token="other", gen=1),
            },
        }
        write_json(ns["credentialPath"], payload)
        write_json(ns["statePath"], {"schemaVersion": 2,
                                     "generation": 8, "loginEpoch": "e-old"})
        cred = m.read_credential(ns)
        self.assertEqual(cred["accessToken"], "tok")
        self.assertEqual(cred["matched"], "prefix")
        self.assertEqual(cred["key"], foreign_key)
        self.assertEqual(cred["generation"], 4)
        self.assertEqual(cred["scopes"], list(m.OAUTH_SCOPES))
        self.assertEqual(m.read_state(ns)["generation"], 8)

        m._write_credential_unlocked(ns, {
            "accessToken": "tok2", "refreshToken": "ref2",
            "expiresAtMs": NOW_MS + 60_000, "scopes": ["agent.default"],
            "generation": 9, "loginEpoch": "e-old",
        })
        saved = json.loads(Path(ns["credentialPath"]).read_text(encoding="utf-8"))
        self.assertEqual(saved["schemaVersion"], 1)
        self.assertEqual(sorted(saved["records"]), sorted([foreign_key, other_key]))
        rec = saved["records"][foreign_key]
        self.assertEqual(rec["accessToken"], "tok2")
        self.assertEqual(rec["refreshToken"], "ref2")
        self.assertEqual(rec["clientId"], "mcode-public")
        self.assertEqual(rec["audience"], "agent-backend")
        self.assertEqual(rec["generation"], 9)
        self.assertEqual(rec["loginEpoch"], "e-old")
        state = m.read_state(ns)
        self.assertEqual(state["schemaVersion"], 2)
        self.assertEqual(state["status"], "authenticated")
        self.assertEqual(state["storeKind"], "file")
        self.assertEqual(state["generation"], 9)
        self.assertEqual(state["expiresAtMs"], NOW_MS + 60_000)
        self.assertEqual(state["loginEpoch"], "e-old")
        self.assertEqual(state["buildEnv"], "prod")
        self.assertEqual(state["region"], "cn")
        leftovers = [n for n in os.listdir(ns["home"]) if n.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_save_credential_generation_lock_and_bump(self):
        ns = self.ns()
        write_auth(ns, make_record(token="old", gen=4, login_epoch=""),
                   state={"schemaVersion": 2, "generation": 6,
                          "loginEpoch": "e-1"})
        cred = m.save_credential(
            ns,
            {"accessToken": "new", "refreshToken": "ref-new",
             "expiresAtMs": NOW_MS + 1000, "scopes": ["agent.default"]},
            now_ms=NOW_MS)
        # max(current 4, state 6) + 1 = 7; loginEpoch inherited
        self.assertEqual(cred["generation"], 7)
        self.assertEqual(cred["loginEpoch"], "e-1")
        self.assertFalse(os.path.exists(ns["lockPath"] + ".lock"))
        self.assertTrue(os.path.isfile(ns["lockPath"]))
        again = m.save_credential(ns, {
            "accessToken": "new2", "expiresAtMs": NOW_MS + 2000,
            "generation": 100,
        }, bump_generation=False)
        self.assertEqual(again["generation"], 7)
        self.assertEqual(m.read_state(ns)["generation"], 7)
        # 新的 loginEpoch 覆盖旧值
        third = m.save_credential(ns, {
            "accessToken": "new3", "expiresAtMs": NOW_MS + 3000,
            "loginEpoch": "e-2"})
        self.assertEqual(third["generation"], 8)
        self.assertEqual(m.read_state(ns)["loginEpoch"], "e-2")

    def test_corrupt_auth_file_and_read_state(self):
        ns = self.ns()
        os.makedirs(ns["home"], exist_ok=True)
        Path(ns["credentialPath"]).write_text("{not json", encoding="utf-8")
        with self.assertRaises(m.CredentialError) as ctx:
            m.read_credential(ns)
        self.assertEqual(ctx.exception.code, "AUTH_STORE_CORRUPT")
        Path(ns["statePath"]).write_text("broken", encoding="utf-8")
        self.assertIsNone(m.read_state(ns))

    def test_active_namespace_and_auth_file_override(self):
        ns_en = self.ns("prod", "en")
        ns_cn = self.ns("prod", "cn")
        write_auth(ns_cn, make_record(token="cn"), state={"generation": 1})
        os.utime(ns_cn["credentialPath"], (NOW_MS / 1000, NOW_MS / 1000))
        write_auth(ns_en, make_record(token="en"), state={"generation": 1})
        os.utime(ns_en["credentialPath"], (NOW_MS / 1000 + 50,
                                          NOW_MS / 1000 + 50))
        active = m.active_namespace()
        self.assertEqual(active["region"], "en")
        self.assertTrue(active["loggedIn"])
        files = m._credential_files()
        self.assertEqual(len(files), 2)

        self.set_env(MINIMAX_AUTH_FILE=ns_cn["credentialPath"])
        active = m.active_namespace()
        self.assertEqual(active["region"], "cn")
        self.assertEqual(active["buildEnv"], "prod")
        self.assertEqual(active["credentialPath"], ns_cn["credentialPath"])
        self.assertEqual(active["lockPath"], ns_cn["lockPath"])

    def test_auth_file_override_reverse_env_staging(self):
        override = os.path.join(self.root, "custom", "auth", "staging", "cn",
                                "mcode-public", "auth.json")
        self.set_env(MINIMAX_AUTH_FILE=override)
        ns = m.active_namespace()
        self.assertEqual(ns["buildEnv"], "staging")
        self.assertEqual(ns["region"], "cn")
        self.assertEqual(ns["credentialPath"], override)
        self.assertEqual(ns["statePath"], os.path.join(
            os.path.dirname(override), "auth-state.json"))

    def test_namespace_defaults_without_files(self):
        active = m.active_namespace()
        self.assertFalse(active.get("loggedIn"))
        self.assertEqual(active["buildEnv"], "prod")
        self.assertEqual(active["region"], "en")
        self.assertTrue(active["credentialPath"].startswith(
            os.path.abspath(self.data_dir)))

    def test_candidate_data_dirs_include_profiles(self):
        extra = os.path.join(self.home, ".minimax-work")
        os.makedirs(extra)
        dirs = m.candidate_data_dirs()
        self.assertIn(os.path.abspath(extra), dirs)
        self.assertIn(os.path.abspath(self.data_dir), dirs)
        self.set_env(MINIMAX_DATA_DIR=extra)
        self.assertEqual(m.candidate_data_dirs(), [os.path.abspath(extra)])

    def test_multi_account_profile_and_legacy_mavis_dir(self):
        mavis = os.path.join(self.home, ".mavis")
        ns = m.namespace_paths("prod", "cn", mavis)
        write_auth(ns, make_record(token="mavis"))
        self.set_env(MINIMAX_DATA_DIR=None)
        active = m.active_namespace()
        self.assertEqual(active["dataDir"], os.path.abspath(mavis))
        self.assertEqual(active["region"], "cn")
        # 两处都有凭据时取最近改过的
        main_ns = self.ns()
        write_auth(main_ns, make_record(token="main"))
        future = time.time() + 100
        os.utime(main_ns["credentialPath"], (future, future))
        self.assertEqual(m.active_namespace()["dataDir"],
                         os.path.abspath(self.data_dir))
        os.utime(ns["credentialPath"], (future + 50, future + 50))
        self.assertEqual(m.active_namespace()["dataDir"],
                         os.path.abspath(mavis))


class AuthLockTests(EnvCase):
    def test_lock_acquired_released_and_reentrant_after_release(self):
        ns = self.ns()
        calls = []
        result = m.with_auth_lock(ns["lockPath"], lambda: calls.append(1) or "ok")
        self.assertEqual(result, "ok")
        self.assertEqual(calls, [1])
        self.assertFalse(os.path.exists(ns["lockPath"] + ".lock"))
        self.assertTrue(os.path.isfile(ns["lockPath"]))
        self.assertEqual(m.with_auth_lock(ns["lockPath"], lambda: 2), 2)

    def test_lock_released_when_callback_raises(self):
        ns = self.ns()
        with self.assertRaises(RuntimeError):
            m.with_auth_lock(ns["lockPath"], lambda: (_ for _ in ()).throw(
                RuntimeError("boom")))
        self.assertFalse(os.path.exists(ns["lockPath"] + ".lock"))

    def test_lock_timeout_when_fresh_lock_held(self):
        ns = self.ns()
        os.makedirs(ns["home"], exist_ok=True)
        lock_dir = ns["lockPath"] + ".lock"
        os.mkdir(lock_dir)
        self.patch(m, "LOCK_WAIT_MS", 40)
        start = time.monotonic()
        with self.assertRaises(m.CredentialError) as ctx:
            m.with_auth_lock(ns["lockPath"], lambda: True)
        self.assertEqual(ctx.exception.code, "AUTH_LOCK_TIMEOUT")
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertTrue(os.path.isdir(lock_dir))

    def test_stale_lock_is_reclaimed(self):
        ns = self.ns()
        os.makedirs(ns["home"], exist_ok=True)
        lock_dir = ns["lockPath"] + ".lock"
        os.mkdir(lock_dir)
        old = time.time() - 120
        os.utime(lock_dir, (old, old))
        self.patch(m, "LOCK_STALE_MS", 30_000)
        self.assertEqual(m.with_auth_lock(ns["lockPath"], lambda: "got"), "got")
        self.assertFalse(os.path.exists(lock_dir))

    def test_lock_is_exclusive_between_threads(self):
        ns = self.ns()
        active = []
        peak = []
        guard = threading.Lock()

        def work():
            def critical():
                with guard:
                    active.append(1)
                    peak.append(len(active))
                time.sleep(0.08)
                with guard:
                    active.pop()
                return True
            return m.with_auth_lock(ns["lockPath"], critical)

        threads = [threading.Thread(target=work) for _ in range(3)]
        start = time.monotonic()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertEqual(max(peak or [0]), 1)
        self.assertLess(time.monotonic() - start, 4.0)
        self.assertFalse(os.path.exists(ns["lockPath"] + ".lock"))


class OAuthTests(EnvCase):
    def test_post_form_success_http_error_and_network_error(self):
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.full_url
            captured["data"] = request.data
            captured["headers"] = {k.lower(): v for k, v in request.header_items()}
            return FakeResponse(200, json.dumps({"ok": 1}).encode())

        with mock.patch.object(m.urllib.request, "urlopen", fake_urlopen):
            res = m.post_form("https://account.minimax.cn/oauth2/token",
                              {"grant_type": "refresh_token", "a": "b c"},
                              headers={"X-Test": "1"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], 200)
        self.assertEqual(res["body"], {"ok": 1})
        self.assertEqual(captured["url"], "https://account.minimax.cn/oauth2/token")
        self.assertEqual(captured["data"], b"grant_type=refresh_token&a=b+c")
        self.assertEqual(captured["headers"]["content-type"],
                         "application/x-www-form-urlencoded")
        self.assertEqual(captured["headers"]["x-test"], "1")

        def err_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 400, "Bad Request", {},
                io.BytesIO(b'{"error":"invalid_grant"}'))

        with mock.patch.object(m.urllib.request, "urlopen", err_urlopen):
            res = m.post_form("https://account.minimax.cn/oauth2/token", {})
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], 400)
        self.assertEqual(res["body"], {"error": "invalid_grant"})

        def net_urlopen(request, timeout=None):
            raise urllib.error.URLError("offline")

        with mock.patch.object(m.urllib.request, "urlopen", net_urlopen):
            with self.assertRaises(m.ApiError) as ctx:
                m.post_form("https://account.minimax.cn/oauth2/token", {})
        self.assertEqual(ctx.exception.code, "NETWORK")

    def test_refresh_credential_contract(self):
        ns = self.ns("prod", "cn")
        seen = {}

        def fake_post(url, fields, **kwargs):
            seen.update(url=url, fields=fields)
            return {"ok": True, "status": 200, "text": "{}", "body": {
                "access_token": "new-acc", "refresh_token": "new-ref",
                "expires_in": 1800, "scope": "agent.default extra"}}

        self.patch(m, "post_form", fake_post)
        grant = m.refresh_credential(ns, {"refreshToken": "old-ref"},
                                     now_ms=NOW_MS)
        self.assertEqual(seen["url"], "https://account.minimax.cn/oauth2/token")
        self.assertEqual(seen["fields"], {
            "grant_type": "refresh_token", "refresh_token": "old-ref",
            "client_id": "mcode-public", "scope": "agent.default",
            "audience": "agent-backend"})
        self.assertEqual(grant["accessToken"], "new-acc")
        self.assertEqual(grant["refreshToken"], "new-ref")
        self.assertEqual(grant["expiresAtMs"], NOW_MS + 1800 * 1000)
        self.assertEqual(grant["scopes"], ["agent.default", "extra"])

        # 省略 refresh_token / expires_in 时沿用旧 refresh token 并默认 1 小时
        self.patch(m, "post_form", lambda url, fields, **k: {
            "ok": True, "status": 200, "text": "{}",
            "body": {"access_token": "a2"}})
        grant = m.refresh_credential(ns, {"refreshToken": "r-old"},
                                     now_ms=NOW_MS)
        self.assertEqual(grant["refreshToken"], "r-old")
        self.assertEqual(grant["expiresAtMs"], NOW_MS + 3600 * 1000)
        self.assertEqual(grant["scopes"], list(m.OAUTH_SCOPES))

        with self.assertRaises(m.CredentialError) as ctx:
            m.refresh_credential(ns, {}, now_ms=NOW_MS)
        self.assertEqual(ctx.exception.code, "AUTH_NO_REFRESH_TOKEN")

    def test_refresh_credential_errors(self):
        ns = self.ns("prod", "en")
        seen = {}
        self.patch(m, "post_form", lambda url, fields, **k: seen.update(url=url) or {
            "ok": False, "status": 400, "text": "{}",
            "body": {"error": "invalid_grant"}})
        with self.assertRaises(m.CredentialError) as ctx:
            m.refresh_credential(ns, {"refreshToken": "r"})
        self.assertEqual(ctx.exception.code, "AUTH_INVALID_GRANT")
        self.assertEqual(seen["url"], "https://account.minimax.io/oauth2/token")

        self.patch(m, "post_form", lambda url, fields, **k: {
            "ok": False, "status": 503, "text": "", "body": None})
        with self.assertRaises(m.CredentialError) as ctx:
            m.refresh_credential(ns, {"refreshToken": "r"})
        self.assertEqual(ctx.exception.code, "OAUTH_REFRESH_FAILED")

        self.patch(m, "post_form", lambda url, fields, **k: {
            "ok": True, "status": 200, "text": "{}",
            "body": {"token_type": "Bearer"}})
        with self.assertRaises(m.CredentialError) as ctx:
            m.refresh_credential(ns, {"refreshToken": "r"})
        self.assertEqual(ctx.exception.code, "OAUTH_BAD_GRANT")

    def test_device_login_pkce_and_polling(self):
        ns = self.ns("prod", "cn")
        calls = []
        responses = [
            {"ok": True, "status": 200, "text": "{}", "body": {
                "device_code": "dev-123", "user_code": "ABCD-EFGH",
                "verification_uri": "https://account.minimax.cn/verify",
                "verification_uri_complete": "https://account.minimax.cn/verify?c=1",
                "expires_in": 300, "interval": 2}},
            {"ok": True, "status": 200, "text": "{}",
             "body": {"error": "authorization_pending"}},
            {"ok": True, "status": 200, "text": "{}",
             "body": {"error": "slow_down"}},
            {"ok": True, "status": 200, "text": "{}", "body": {
                "access_token": "acc-device", "refresh_token": "ref-device",
                "expires_in": 3600, "scope": "agent.default"}},
        ]

        def fake_post(url, fields, **kwargs):
            calls.append((url, dict(fields)))
            return responses.pop(0)

        sleeps = []
        self.patch(m, "post_form", fake_post)
        self.patch(m.time, "sleep", lambda seconds: sleeps.append(seconds))
        device = m.start_device_login(ns, now_ms=NOW_MS)
        self.assertEqual(device["deviceCode"], "dev-123")
        self.assertEqual(device["userCode"], "ABCD-EFGH")
        self.assertEqual(device["verificationUriComplete"],
                         "https://account.minimax.cn/verify?c=1")
        self.assertEqual(device["expiresInSec"], 300)
        self.assertEqual(device["intervalSec"], 2)
        ticks = []
        grant = device["poll"](on_tick=ticks.append)
        self.assertEqual(grant["accessToken"], "acc-device")
        self.assertEqual(grant["refreshToken"], "ref-device")
        self.assertEqual(grant["expiresAtMs"], NOW_MS + 3600 * 1000)
        self.assertEqual(len(grant["loginEpoch"]), 36)
        # 首次是 device/code，之后三次 poll token
        self.assertEqual(len(calls), 4)
        start_url, start_fields = calls[0]
        self.assertEqual(start_url, "https://account.minimax.cn/oauth2/device/code")
        self.assertEqual(start_fields["client_id"], "mcode-public")
        self.assertEqual(start_fields["scope"], "agent.default")
        self.assertEqual(start_fields["audience"], "agent-backend")
        self.assertEqual(start_fields["code_challenge_method"], "S256")
        challenge = start_fields["code_challenge"]
        self.assertEqual(len(challenge), 43)
        token_url, token_fields = calls[1]
        self.assertEqual(token_url, "https://account.minimax.cn/oauth2/token")
        self.assertEqual(token_fields, {
            "grant_type": m.DEVICE_GRANT, "device_code": "dev-123",
            "client_id": "mcode-public",
            "code_verifier": token_fields["code_verifier"]})
        verifier = token_fields["code_verifier"]
        self.assertEqual(
            _b64url(hashlib.sha256(verifier.encode("ascii")).digest()), challenge)
        self.assertEqual(len(verifier), 43)
        # 间隔 2s，一次 slow_down 后 +5s => 7s
        self.assertEqual(sleeps, [2.0, 2.0, 7.0])
        self.assertTrue(ticks)
        self.assertEqual(ticks[0]["userCode"], "ABCD-EFGH")

    def test_device_login_error_branches(self):
        ns = self.ns("prod", "en")
        start_body = {
            "device_code": "d", "user_code": "U", "expires_in": 300,
            "interval": 1, "verification_uri": "https://account.minimax.io/v"}

        def setup(poll_body, poll_status=200):
            queue = [
                {"ok": True, "status": 200, "text": "{}", "body": start_body},
                {"ok": poll_status < 400, "status": poll_status,
                 "text": "{}", "body": poll_body},
            ]
            self.patch(m, "post_form",
                       lambda url, fields, **k: queue.pop(0))

        self.patch(m.time, "sleep", lambda seconds: None)
        self.patch(m, "_now_ms", lambda: NOW_MS)

        setup({"error": "access_denied"})
        device = m.start_device_login(ns, now_ms=NOW_MS)
        with self.assertRaises(m.CredentialError) as ctx:
            device["poll"]()
        self.assertEqual(ctx.exception.code, "OAUTH_DENIED")

        setup({"error": "expired_token"})
        device = m.start_device_login(ns, now_ms=NOW_MS)
        with self.assertRaises(m.CredentialError) as ctx:
            device["poll"]()
        self.assertEqual(ctx.exception.code, "OAUTH_EXPIRED")

        setup({"error": "weird_failure"})
        device = m.start_device_login(ns, now_ms=NOW_MS)
        with self.assertRaises(m.CredentialError) as ctx:
            device["poll"]()
        self.assertEqual(ctx.exception.code, "OAUTH_DEVICE_FAILED")

        setup({})
        device = m.start_device_login(ns, now_ms=NOW_MS)
        with self.assertRaises(m.CredentialError) as ctx:
            device["poll"]()
        self.assertEqual(ctx.exception.code, "OAUTH_DEVICE_FAILED")

        # 服务端 5xx 继续等待，随后成功
        queue = [
            {"ok": True, "status": 200, "text": "{}", "body": start_body},
            {"ok": False, "status": 502, "text": "", "body": None},
            {"ok": True, "status": 200, "text": "{}", "body": {
                "access_token": "tok", "refresh_token": "ref", "expires_in": 60}},
        ]
        self.patch(m, "post_form", lambda url, fields, **k: queue.pop(0))
        device = m.start_device_login(ns, now_ms=NOW_MS)
        grant = device["poll"]()
        self.assertEqual(grant["accessToken"], "tok")

        # timeout_ms=0 立即过期
        self.patch(m, "post_form", lambda url, fields, **k: {
            "ok": True, "status": 200, "text": "{}", "body": start_body})
        device = m.start_device_login(ns, now_ms=NOW_MS)
        with self.assertRaises(m.CredentialError) as ctx:
            device["poll"](timeout_ms=0)
        self.assertEqual(ctx.exception.code, "OAUTH_EXPIRED")

    def test_device_login_start_failure(self):
        ns = self.ns("prod", "cn")
        self.patch(m, "post_form", lambda url, fields, **k: {
            "ok": False, "status": 500, "text": "", "body": None})
        with self.assertRaises(m.CredentialError) as ctx:
            m.start_device_login(ns)
        self.assertEqual(ctx.exception.code, "OAUTH_DEVICE_START_FAILED")
        self.patch(m, "post_form", lambda url, fields, **k: {
            "ok": True, "status": 200, "text": "{}", "body": {"user_code": "X"}})
        with self.assertRaises(m.CredentialError) as ctx:
            m.start_device_login(ns)
        self.assertEqual(ctx.exception.code, "OAUTH_DEVICE_START_FAILED")

    def test_usable_credential_paths(self):
        ns = self.ns()
        write_auth(ns, make_record(token="tok", gen=3,
                                   expires_in_ms=600_000))
        write_json(ns["statePath"], {"schemaVersion": 2, "generation": 3})
        # 未快过期：直接用
        self.patch(m, "refresh_credential",
                   lambda *a, **k: (_ for _ in ()).throw(AssertionError("no")))
        out = m.usable_credential(ns, now_ms=NOW_MS)
        self.assertFalse(out["refreshed"])
        self.assertEqual(out["credential"]["accessToken"], "tok")

        # 快过期：刷新并写回，generation+1，state 同步
        write_auth(ns, make_record(token="tok", gen=3,
                                   expires_in_ms=60_000))
        self.patch(m, "refresh_credential", lambda ns_, cred, now_ms=None: {
            "accessToken": "fresh", "refreshToken": "ref2",
            "expiresAtMs": NOW_MS + 3600_000, "scopes": ["agent.default"]})
        out = m.usable_credential(ns, now_ms=NOW_MS)
        self.assertTrue(out["refreshed"])
        self.assertEqual(out["credential"]["accessToken"], "fresh")
        self.assertEqual(out["credential"]["generation"], 4)
        self.assertEqual(m.read_credential(ns)["accessToken"], "fresh")
        self.assertEqual(m.read_credential(ns)["refreshToken"], "ref2")
        self.assertEqual(m.read_state(ns)["generation"], 4)

        # 强制刷新：即使未快过期也刷新
        self.patch(m, "refresh_credential", lambda ns_, cred, now_ms=None: {
            "accessToken": "forced", "refreshToken": "ref3",
            "expiresAtMs": NOW_MS + 7200_000})
        out = m.usable_credential(ns, force=True, now_ms=NOW_MS + 1000)
        self.assertTrue(out["refreshed"])
        self.assertEqual(out["credential"]["generation"], 5)

    def test_usable_credential_readonly_and_no_refresh(self):
        ns = self.ns()
        write_auth(ns, make_record(token="tok", gen=1,
                                   expires_in_ms=60_000))
        self.patch(m, "refresh_credential",
                   lambda *a, **k: (_ for _ in ()).throw(AssertionError("no")))
        out = m.usable_credential(ns, read_only=True, now_ms=NOW_MS)
        self.assertFalse(out["refreshed"])
        self.assertEqual(out["credential"]["accessToken"], "tok")
        out = m.usable_credential(ns, allow_refresh=False, now_ms=NOW_MS)
        self.assertFalse(out["refreshed"])
        # 已过期且只读：报错
        with self.assertRaises(m.CredentialError) as ctx:
            m.usable_credential(ns, read_only=True,
                                now_ms=NOW_MS + 120_000)
        self.assertEqual(ctx.exception.code, "AUTH_READONLY_EXPIRED")
        with self.assertRaises(m.CredentialError) as ctx:
            m.usable_credential(ns, allow_refresh=False,
                                now_ms=NOW_MS + 120_000)
        self.assertEqual(ctx.exception.code, "AUTH_READONLY_EXPIRED")
        with self.assertRaises(m.NoAuthError):
            m.usable_credential(self.ns("test", "en"), now_ms=NOW_MS)

    def test_usable_credential_refresh_failure_fallback(self):
        ns = self.ns()
        write_auth(ns, make_record(token="still-valid", gen=2,
                                   expires_in_ms=120_000))

        def boom(*args, **kwargs):
            raise m.CredentialError("OAUTH_REFRESH_FAILED", "temporary")

        self.patch(m, "refresh_credential", boom)
        out = m.usable_credential(ns, now_ms=NOW_MS)
        self.assertFalse(out["refreshed"])
        self.assertEqual(out["credential"]["accessToken"], "still-valid")
        self.assertIn("temporary", out["warning"])
        # 已过期则把刷新失败抛出去
        with self.assertRaises(m.CredentialError):
            m.usable_credential(ns, now_ms=NOW_MS + 300_000)

        def invalid(*args, **kwargs):
            raise m.CredentialError("AUTH_INVALID_GRANT", "revoked")

        self.patch(m, "refresh_credential", invalid)
        with self.assertRaises(m.CredentialError) as ctx:
            m.usable_credential(ns, now_ms=NOW_MS)
        self.assertEqual(ctx.exception.code, "AUTH_INVALID_GRANT")

    def test_usable_credential_double_check_avoids_double_refresh(self):
        ns = self.ns()
        write_auth(ns, make_record(token="old", gen=2, expires_in_ms=10_000))
        fresh = make_record(token="already-refreshed", gen=3,
                            expires_in_ms=3_600_000)
        real_read = m.read_credential
        calls = {"n": 0}

        def fake_read(ns_):
            calls["n"] += 1
            if calls["n"] == 1:
                return real_read(ns_)
            return {
                "accessToken": fresh["accessToken"],
                "refreshToken": fresh["refreshToken"],
                "expiresAtMs": fresh["expiresAtMs"],
                "generation": fresh["generation"],
                "loginEpoch": fresh["loginEpoch"],
                "scopes": list(m.OAUTH_SCOPES),
            }

        self.patch(m, "read_credential", fake_read)
        self.patch(m, "refresh_credential",
                   lambda *a, **k: (_ for _ in ()).throw(AssertionError("no")))
        out = m.usable_credential(ns, now_ms=NOW_MS)
        self.assertFalse(out["refreshed"])
        self.assertEqual(out["credential"]["accessToken"], "already-refreshed")
        self.assertEqual(calls["n"], 2)


# ------------------------------------------------------------------ 旧版凭据

class LegacyCredentialTests(EnvCase):
    def test_read_legacy_config(self):
        path = os.path.join(self.appdata, "MiniMax",
                            "minimax-agent-cn-config.json")
        future_exp = NOW_MS // 1000 + 3600
        token = make_jwt({"exp": future_exp, "user": {"id": 42}})
        write_json(path, {"user": {"realUserID": "real-9"},
                          "tokens": {"accessToken": token}})
        self.set_env(MINIMAX_LEGACY_CONFIG=path)
        item = m.read_legacy_config(now_ms=NOW_MS)
        self.assertEqual(item["token"], token)
        self.assertEqual(item["uid"], "real-9")
        self.assertEqual(item["source"], "legacy-config")
        self.assertTrue(item["legacy"])
        self.assertEqual(item["expiresAtMs"],
                         int(future_exp * 1000))
        # 已过期 -> 跳过
        self.assertIsNone(m.read_legacy_config(
            now_ms=int(future_exp * 1000) + 1))
        # 默认路径（APPDATA）
        self.set_env(MINIMAX_LEGACY_CONFIG=None)
        item = m.read_legacy_config(now_ms=NOW_MS)
        self.assertEqual(item["source"], "legacy-config")
        # 文件格式不对 / 缺 token
        write_json(path, {"tokens": {}})
        self.assertIsNone(m.read_legacy_config(now_ms=NOW_MS))
        Path(path).write_text("not-json", encoding="utf-8")
        self.assertIsNone(m.read_legacy_config(now_ms=NOW_MS))

    def test_extract_token_from_leveldb(self):
        folder = os.path.join(self.root, "leveldb")
        os.makedirs(folder)
        now = NOW_MS // 1000
        low = make_jwt({"exp": now + 100, "user": {"id": "u-low"}})
        high = make_jwt({"exp": now + 5000, "user": {"id": "u-high"}})
        expired = make_jwt({"exp": now - 10, "user": {"id": "u-exp"}})
        no_user = make_jwt({"exp": now + 9999})
        blob = (b"\x00\x01\x02" + expired.encode() + b"\x00" + low.encode()
                + b"\xff" + high.encode() + b"\x00" + no_user.encode())
        with open(os.path.join(folder, "000003.log"), "wb") as handle:
            handle.write(blob)
        with open(os.path.join(folder, "MANIFEST"), "wb") as handle:
            handle.write(b"no tokens here")
        self.set_env(MINIMAX_LEGACY_LEVELDB=folder)
        item = m.extract_token_from_leveldb(now_ms=NOW_MS)
        self.assertEqual(item["token"], high)
        self.assertEqual(item["uid"], "u-high")
        self.assertEqual(item["source"], "legacy-leveldb")
        self.assertTrue(item["legacy"])
        self.assertEqual(item["expiresAtMs"], (now + 5000) * 1000)
        self.assertEqual(m.load_legacy_token(now_ms=NOW_MS)["token"], high)
        # 全过期 -> None
        write_json(os.path.join(folder, "000003.log"), {})  # 覆盖为 JSON 文本字节
        with open(os.path.join(folder, "000003.log"), "wb") as handle:
            handle.write(expired.encode())
        self.assertIsNone(m.extract_token_from_leveldb(now_ms=NOW_MS))

    def test_resolve_token_env_auth_legacy_and_errors(self):
        token = "mmoat_" + "x" * 40
        self.set_env(MINIMAX_TOKEN=token, MINIMAX_REGION="en",
                     MINIMAX_UID="u-env")
        client = m.resolve_token(read_only=True, now_ms=NOW_MS)
        self.assertEqual(client.token, token)
        self.assertFalse(client.legacy)
        self.assertEqual(client.uid, "u-env")
        self.assertEqual(client.source, "env")
        self.assertEqual(client.ns["region"], "en")
        self.assertIn(token, m._sensitive_values)

        jwt = make_jwt({"exp": NOW_MS // 1000 + 600, "user": {"id": "u"}})
        self.set_env(MINIMAX_TOKEN=jwt)
        client = m.resolve_token(now_ms=NOW_MS)
        self.assertTrue(client.legacy)
        self.assertEqual(client.origin, m.LEGACY_ORIGIN)
        expired = make_jwt({"exp": NOW_MS // 1000 - 600,
                            "user": {"id": "u"}})
        self.set_env(MINIMAX_TOKEN=expired)
        with self.assertRaises(m.NoAuthError):
            m.resolve_token(now_ms=NOW_MS)

        # OAuth auth.json
        self.set_env(MINIMAX_TOKEN=None)
        ns = self.ns()
        write_auth(ns, make_record(token="oauth-token",
                                   expires_in_ms=3_600_000))
        client = m.resolve_token(now_ms=NOW_MS)
        self.assertFalse(client.legacy)
        self.assertEqual(client.token, "oauth-token")
        self.assertEqual(client.source, "client")
        self.assertEqual(client.credential["generation"], 1)
        self.assertFalse(client.refreshed)
        self.assertIsNone(client.warning)
        self.assertEqual(client.expires_at_ms, NOW_MS + 3_600_000)

        # 凭据损坏但有旧版兜底
        Path(ns["credentialPath"]).write_text("{bad", encoding="utf-8")
        with self.assertRaises(m.CredentialError):
            m.resolve_token(now_ms=NOW_MS)
        cfg = os.path.join(self.appdata, "MiniMax",
                           "minimax-agent-cn-config.json")
        write_json(cfg, {"user": {"realUserID": "legacy-uid"},
                         "tokens": {"accessToken": jwt}})
        self.set_env(MINIMAX_LEGACY_CONFIG=cfg)
        client = m.resolve_token(now_ms=NOW_MS)
        self.assertTrue(client.legacy)
        self.assertEqual(client.uid, "legacy-uid")
        self.assertEqual(client.source, "legacy-config")

        # 彻底没有登录态（损坏文件也移走）
        os.remove(cfg)
        os.remove(ns["credentialPath"])
        with self.assertRaises(m.NoAuthError):
            m.resolve_token(now_ms=NOW_MS)


# ------------------------------------------------------------------ 协议与接口

def _req_headers(request):
    return {k.lower(): v for k, v in request.header_items()}


class ApiTests(EnvCase):
    def test_sign_request_and_yy_signature(self):
        headers = m.sign_request(1700000000, "{}")
        self.assertEqual(headers["x-timestamp"], "1700000000")
        expected = hashlib.md5(
            b"1700000000I*7Cf%WZ#S&%1RlZJ&C2{}").hexdigest()
        self.assertEqual(headers["x-signature"], expected)
        get_sig = m.sign_request(1700000000)["x-signature"]
        self.assertEqual(get_sig, hashlib.md5(
            b"1700000000I*7Cf%WZ#S&%1RlZJ&C2").hexdigest())
        path_query = "/minimax-cloud/api/v1/signin/status"
        yy = m._yy_signature(path_query, "GET", None, 1700000000000)
        expected_yy = hashlib.md5((
            m._encode_uri_component(path_query) + "_" + "{}"
            + hashlib.md5(b"1700000000000").hexdigest() + "ooui"
        ).encode()).hexdigest()
        self.assertEqual(yy, expected_yy)
        self.assertNotEqual(
            yy, m._yy_signature(path_query, "POST", '{"a":1}', 1700000000000))
        self.assertEqual(
            yy, m._yy_signature(path_query, "POST", "{}", 1700000000000))
        self.assertEqual(
            yy, m._yy_signature(path_query, "POST", None, 1700000000000))
        self.assertEqual(m._encode_uri_component("a b/c?d=e&f"),
                         "a%20b%2Fc%3Fd%3De%26f")

    def test_origin_tables_and_urls(self):
        self.assertEqual(m.matrix_origin("prod", "cn"),
                         "https://code.minimax.cn")
        self.assertEqual(m.matrix_origin("staging", "cn"),
                         "https://matrix-pre.xaminim.com")
        self.assertEqual(m.matrix_origin("test", "cn"),
                         "https://matrix-test.xaminim.com")
        self.assertEqual(m.matrix_origin("prod", "en"),
                         "https://code.minimax.io")
        self.assertEqual(m.matrix_origin("staging", "en"),
                         "https://matrix-overseas-pre.xaminim.com")
        self.assertEqual(m.matrix_origin("test", "en"),
                         "https://matrix-overseas-test.xaminim.com")
        self.assertEqual(m.matrix_origin("weird", "xx"),
                         "https://code.minimax.io")
        self.assertEqual(m.account_origin("prod", "cn"),
                         "https://account.minimax.cn")
        self.assertEqual(m.account_origin("staging", "cn"),
                         "https://account-pre.xaminim.com")
        self.assertEqual(m.account_origin("test", "cn"),
                         "https://account-test.xaminim.com")
        self.assertEqual(m.account_origin("prod", "en"),
                         "https://account.minimax.io")
        self.assertEqual(m.account_origin("staging", "en"),
                         "https://account-overseas-pre.xaminim.com")
        self.assertEqual(m.account_origin("test", "en"),
                         "https://account-overseas-test.xaminim.com")
        self.assertEqual(
            m.status_url("https://code.minimax.cn"),
            "https://code.minimax.cn/minimax-cloud/api/v1/signin/status")
        self.assertEqual(
            m.claim_url("https://code.minimax.cn"),
            "https://code.minimax.cn/minimax-cloud/api/v1/signin/claim")
        self.assertEqual(
            m.status_url("https://agent.minimaxi.com", m.CHECKIN_TZ),
            "https://agent.minimaxi.com/minimax-cloud/api/v1/signin/status"
            "?timezone_id=Asia%2FShanghai")
        self.assertEqual(
            m.claim_url("https://agent.minimaxi.com", m.CHECKIN_TZ),
            "https://agent.minimaxi.com/minimax-cloud/api/v1/signin/claim"
            "?timezone_id=Asia%2FShanghai")
        self.assertEqual(
            m.credits_url("https://code.minimax.cn", 2, 50),
            "https://code.minimax.cn/minimax-cloud/api/v1/credit/details"
            "?page=2&page_size=50")

    def test_desktop_params_order_and_apply(self):
        params = m.desktop_query_params(
            NOW_MS, identity=DESKTOP_IDENTITY, region="cn")
        self.assertEqual([key for key, _ in params], [
            "device_platform", "biz_id", "app_id", "version_code", "unix",
            "timezone_offset", "is_desktop", "desktop_version",
            "sys_language", "lang", "uuid", "device_id", "os_name",
            "browser_name", "device_memory", "cpu_core_num",
            "browser_language", "browser_platform", "user_id",
            "screen_width", "screen_height", "client",
        ])
        values = dict(params)
        self.assertEqual(values["unix"], str(NOW_MS))
        self.assertEqual(values["biz_id"], "3")
        self.assertEqual(values["app_id"], "3001")
        self.assertEqual(values["version_code"], "22201")
        self.assertEqual(values["desktop_version"], "3.1.30")
        self.assertEqual(values["timezone_offset"], "28800")
        self.assertEqual(values["uuid"], DESKTOP_IDENTITY["uuid"])
        self.assertEqual(values["user_id"], DESKTOP_IDENTITY["user_id"])
        self.assertEqual(values["client"], "desktop")
        self.assertEqual(values["sys_language"], "zh")
        self.assertEqual(values["lang"], "zh")

        url = m.apply_desktop_params(
            "https://code.minimax.cn/minimax-cloud/api/v1/credit/details"
            "?page=1&page_size=2&client=web&unix=1",
            NOW_MS, identity=DESKTOP_IDENTITY, region="cn")
        split = urllib.parse.urlsplit(url)
        self.assertEqual(split.path,
                         "/minimax-cloud/api/v1/credit/details")
        query = urllib.parse.parse_qsl(split.query, keep_blank_values=True)
        self.assertEqual(query[:2], [("page", "1"), ("page_size", "2")])
        self.assertEqual(query[2:], params)
        self.assertEqual(len(query), len(params) + 2)

        en = dict(m.desktop_query_params(
            NOW_MS, identity=DESKTOP_IDENTITY, region="en"))
        self.assertEqual(en["sys_language"], "en")
        self.assertEqual(en["lang"], "en")

    def test_desktop_identity_reads_config_and_leveldb(self):
        folder = os.path.join(self.appdata, "MiniMax")
        write_json(os.path.join(folder, "minimax-agent-cn-config.json"), {
            "sharedUser": {
                "realUserID": "560579473186934786",
                "userID": "u-1",
                "deviceID": "dev-1",
                "accessToken": "secret-token-must-not-leak",
            },
            "tokens": {"accessToken": "secret-token-must-not-leak"},
        })
        leveldb = os.path.join(folder, "Local Storage", "leveldb")
        os.makedirs(leveldb, exist_ok=True)
        raw = (b"meta\x00UNIQUE_USER_ID\x01\x0d\x09\x3f\xf0>\x01"
               b"4fa4d7ae-f074-43d7-ae00-05572a8107b9\x0b\x00"
               b"USER_HARD_WARE_INFO\x01\x0e\x00\x00\x00\x00\x00\x00"
               b"\x01560579473186934786")
        with open(os.path.join(leveldb, "000005.ldb"), "wb") as handle:
            handle.write(raw)
        identity = m.desktop_identity(self.ns("prod", "cn"))
        self.assertEqual(identity["user_id"], "560579473186934786")
        self.assertEqual(identity["uuid"],
                         "4fa4d7ae-f074-43d7-ae00-05572a8107b9")
        self.assertRegex(identity["device_id"], r"^\d{8}$")
        self.assertEqual(identity["os_name"], "Windows")
        self.assertEqual(identity["browser_name"], "Chrome")
        self.assertEqual(identity["browser_platform"], "Win32")
        self.assertNotIn("secret-token-must-not-leak",
                         json.dumps(identity))
        # 显式环境变量优先；uid 参数最高优先。
        self.set_env(MINIMAX_UID="111", MINIMAX_UNIQUE_USER_ID="env-uuid",
                     MINIMAX_TAB_DEVICE_ID="87654321")
        identity = m.desktop_identity(self.ns("prod", "cn"), uid="999")
        self.assertEqual(identity["user_id"], "999")
        self.assertEqual(identity["uuid"], "env-uuid")
        self.assertEqual(identity["device_id"], "87654321")
        # staging 读带后缀的配置文件
        write_json(os.path.join(folder, "minimax-agent-cn-config-staging.json"), {
            "sharedUser": {"realUserID": "777"}})
        self.set_env(MINIMAX_UID=None)
        identity = m.desktop_identity(self.ns("staging", "cn"))
        self.assertEqual(identity["user_id"], "777")

    def test_normalize_panel_and_describe(self):
        raw = {
            "scene": 7,
            "days": [
                {"day_no": 2, "points": 20, "bonus_points": 5,
                 "status": 3},
                {"day_no": 1, "points": 10, "bonus_points": 0,
                 "status": 3},
                {"day_no": 3, "points": 30, "bonus_points": 10,
                 "status": 2, "is_today": True},
                {"day_no": 4, "points": 40, "status": 1},
                {"day_no": 5, "points": 50},
            ],
        }
        panel = m.normalize_panel(raw)
        self.assertEqual([d["dayNo"] for d in panel["days"]], [1, 2, 3, 4, 5])
        self.assertEqual(panel["scene"], 7)
        self.assertEqual(panel["today"]["dayNo"], 3)
        self.assertEqual(panel["today"]["status"], 2)
        self.assertTrue(panel["claimable"])
        self.assertEqual(panel["claimedDays"], 2)
        self.assertEqual(panel["totalPoints"], 35)
        self.assertEqual(panel["days"][4]["status"], 4)
        self.assertIn("可以领 40 分", m.describe_panel(panel))
        claimed = m.normalize_panel({"days": [
            {"day_no": 1, "points": 10, "bonus_points": 2, "status": 3,
             "is_today": True}]})
        self.assertFalse(claimed["claimable"])
        self.assertIn("已经签过了，+12 分", m.describe_panel(claimed))
        pending = m.normalize_panel({"days": [
            {"day_no": 1, "points": 10, "status": 1, "is_today": True}]})
        self.assertIn("不可领", m.describe_panel(pending))
        self.assertEqual(m.describe_panel(None), "签到表读不出来")
        self.assertEqual(m.describe_panel({"days": []}), "签到表读不出来")
        self.assertEqual(
            m.describe_panel(m.normalize_panel({"days": [
                {"day_no": 1, "points": 1, "status": 1}]})),
            "签到表里没有今天")

    def test_fetch_keeping_auth_headers_and_307_redirect(self):
        opener = FakeOpener([
            urllib.error.HTTPError(
                "https://agent.minimax.cn/a", 307, "Temporary Redirect",
                {"location": "https://agent.minimax.cn/b?x=1"},
                io.BytesIO(b"")),
            FakeResponse(200, b'{"data":{"ok":true}}'),
        ])
        self.patch(m.urllib.request, "build_opener", lambda *a, **k: opener)
        self.patch(m, "desktop_identity",
                   lambda *a, **k: dict(DESKTOP_IDENTITY))
        clock = iter([NOW_MS + 123, NOW_MS + 5123])
        self.patch(m, "_now_ms", lambda: next(clock))
        status, payload, raw = m.fetch_keeping_auth(
            "https://agent.minimax.cn/a", "GET", token="tok-1")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"data": {"ok": True}})
        self.assertEqual(len(opener.requests), 2)
        q1 = NOW_MS
        q2 = NOW_MS + 5000
        first = opener.requests[0]
        expected_url = m.apply_desktop_params(
            "https://agent.minimax.cn/a", q1,
            identity=DESKTOP_IDENTITY, region="cn")
        self.assertEqual(first.full_url, expected_url)
        headers = _req_headers(first)
        self.assertEqual(headers["authorization"], "Bearer tok-1")
        self.assertEqual(headers["accept"],
                         "application/json, text/plain, */*")
        self.assertEqual(headers["user-agent"], m.DESKTOP_USER_AGENT)
        self.assertEqual(headers["origin"], "https://agent.minimax.cn")
        self.assertEqual(headers["referer"], "https://agent.minimax.cn/")
        self.assertEqual(headers["accept-language"], "zh-CN")
        self.assertNotIn("x-mavis-desktop-channel", headers)
        self.assertNotIn("token", headers)
        self.assertNotIn("content-type", headers)
        self.assertEqual(headers["x-timestamp"], str(q1 // 1000))
        self.assertEqual(
            headers["x-signature"],
            hashlib.md5(("%d%s" % (q1 // 1000, m.SIGN_SALT)).encode()
                        ).hexdigest())
        split = urllib.parse.urlsplit(first.full_url)
        path_query = split.path + "?" + split.query
        expected_yy = hashlib.md5((
            m._encode_uri_component(path_query) + "_{}"
            + hashlib.md5(str(q1).encode()).hexdigest() + "ooui"
        ).encode()).hexdigest()
        self.assertEqual(headers["yy"], expected_yy)

        second = opener.requests[1]
        expected_url2 = m.apply_desktop_params(
            "https://agent.minimax.cn/b?x=1", q2,
            identity=DESKTOP_IDENTITY, region="cn")
        self.assertEqual(second.full_url, expected_url2)
        query2 = urllib.parse.parse_qsl(
            urllib.parse.urlsplit(second.full_url).query)
        self.assertEqual(query2[0], ("x", "1"))
        self.assertEqual([k for k, _ in query2[1:]],
                         [k for k, _ in m.desktop_query_params(
                             q2, identity=DESKTOP_IDENTITY, region="cn")])
        headers2 = _req_headers(second)
        self.assertEqual(headers2["authorization"], "Bearer tok-1")
        self.assertEqual(headers2["x-timestamp"], str(q2 // 1000))
        self.assertEqual(
            headers2["x-signature"],
            hashlib.md5(("%d%s" % (q2 // 1000, m.SIGN_SALT)).encode()
                        ).hexdigest())
        split2 = urllib.parse.urlsplit(second.full_url)
        path_query2 = split2.path + "?" + split2.query
        expected_yy2 = hashlib.md5((
            m._encode_uri_component(path_query2) + "_{}"
            + hashlib.md5(str(q2).encode()).hexdigest() + "ooui"
        ).encode()).hexdigest()
        self.assertEqual(headers2["yy"], expected_yy2)

    def test_fetch_keeping_auth_303_post_to_get_and_legacy_headers(self):
        opener = FakeOpener([
            urllib.error.HTTPError(
                "https://agent.minimax.cn/claim", 303, "See Other",
                {"location": "/result"}, io.BytesIO(b"")),
            FakeResponse(200, b'{"ok":1}'),
        ])
        self.patch(m.urllib.request, "build_opener", lambda *a, **k: opener)
        self.patch(m, "desktop_identity",
                   lambda *a, **k: dict(DESKTOP_IDENTITY))
        clock = iter([NOW_MS, NOW_MS + 1000])
        self.patch(m, "_now_ms", lambda: next(clock))
        status, payload, _ = m.fetch_keeping_auth(
            "https://agent.minimax.cn/claim", "POST", token="tok",
            body="{}")
        self.assertEqual(status, 200)
        post = opener.requests[0]
        self.assertEqual(post.get_method(), "POST")
        self.assertEqual(post.data, b"{}")
        self.assertTrue(post.full_url.startswith(
            "https://agent.minimax.cn/claim?device_platform=web&"))
        post_headers = _req_headers(post)
        self.assertEqual(post_headers["content-type"], "application/json")
        self.assertEqual(post_headers["accept-language"], "zh-CN")
        self.assertEqual(post_headers["origin"], "https://agent.minimax.cn")
        self.assertEqual(post_headers["referer"],
                         "https://agent.minimax.cn/")
        self.assertNotIn("x-mavis-desktop-channel", post_headers)
        self.assertEqual(
            post_headers["x-signature"],
            hashlib.md5(("%d%s{}" % (NOW_MS // 1000, m.SIGN_SALT)).encode()
                        ).hexdigest())
        post_split = urllib.parse.urlsplit(post.full_url)
        post_path_query = post_split.path + "?" + post_split.query
        self.assertEqual(post_headers["yy"], hashlib.md5((
            m._encode_uri_component(post_path_query) + "_{}"
            + hashlib.md5(str(NOW_MS).encode()).hexdigest() + "ooui"
        ).encode()).hexdigest())

        get = opener.requests[1]
        self.assertEqual(get.get_method(), "GET")
        self.assertIsNone(get.data)
        self.assertTrue(get.full_url.startswith(
            "https://agent.minimax.cn/result?device_platform=web&"))
        get_headers = _req_headers(get)
        self.assertNotIn("content-type", get_headers)
        self.assertEqual(get_headers["authorization"], "Bearer tok")
        self.assertEqual(
            get_headers["x-signature"],
            hashlib.md5(("%d%s" % ((NOW_MS + 1000) // 1000,
                                   m.SIGN_SALT)).encode()).hexdigest())
        get_split = urllib.parse.urlsplit(get.full_url)
        get_path_query = get_split.path + "?" + get_split.query
        self.assertEqual(get_headers["yy"], hashlib.md5((
            m._encode_uri_component(get_path_query) + "_{}"
            + hashlib.md5(str(NOW_MS + 1000).encode()).hexdigest() + "ooui"
        ).encode()).hexdigest())

        # 旧版 JWT：token 头 + x-user-id + yy + origin/referer，不追加桌面公参
        opener = FakeOpener([FakeResponse(200, b'{"ok":true}')])
        self.patch(m.urllib.request, "build_opener", lambda *a, **k: opener)
        self.patch(m, "_now_ms", lambda: NOW_MS)
        url = m.status_url(m.LEGACY_ORIGIN, m.CHECKIN_TZ)
        status, payload, _ = m.fetch_keeping_auth(
            url, "GET", token="jwt-token", legacy=True, uid="uid-7")
        self.assertEqual(payload, {"ok": True})
        request = opener.requests[0]
        self.assertEqual(request.full_url, url)
        headers = _req_headers(request)
        self.assertEqual(headers["authorization"], "Bearer jwt-token")
        self.assertEqual(headers["token"], "jwt-token")
        self.assertEqual(headers["x-user-id"], "uid-7")
        self.assertEqual(headers["user-agent"], m.DESKTOP_USER_AGENT)
        self.assertEqual(headers["x-mavis-desktop-channel"], "desktop")
        self.assertEqual(headers["origin"], "https://agent.minimaxi.com")
        self.assertEqual(headers["referer"], "https://agent.minimaxi.com/")
        path_query = ("/minimax-cloud/api/v1/signin/status"
                      "?timezone_id=Asia%2FShanghai")
        expected_yy = hashlib.md5((
            m._encode_uri_component(path_query) + "_{}"
            + hashlib.md5(str(NOW_MS).encode()).hexdigest() + "ooui"
        ).encode()).hexdigest()
        self.assertEqual(headers["yy"], expected_yy)

    def test_fetch_keeping_auth_errors_and_redirect_loop(self):
        opener = FakeOpener([FakeResponse(401, b'{"error":"expired"}')])
        self.patch(m.urllib.request, "build_opener", lambda *a, **k: opener)
        status, payload, raw = m.fetch_keeping_auth(
            "https://agent.minimax.cn/x", "GET", token="t")
        self.assertEqual(status, 401)
        self.assertEqual(payload, {"error": "expired"})

        opener = FakeOpener([
            urllib.error.HTTPError(
                "https://agent.minimax.cn/a", 302, "Found",
                {"location": "/b"}, io.BytesIO(b"")),
            urllib.error.HTTPError(
                "https://agent.minimax.cn/b", 302, "Found",
                {"location": "/a"}, io.BytesIO(b"")),
        ])
        self.patch(m.urllib.request, "build_opener", lambda *a, **k: opener)
        with self.assertRaises(m.ApiError) as ctx:
            m.fetch_keeping_auth("https://agent.minimax.cn/a", "GET",
                                 token="t", max_hops=1)
        self.assertEqual(ctx.exception.code, "REDIRECT_LOOP")

        def fail_net(request, timeout=None):
            raise urllib.error.URLError("offline")

        fake = types.SimpleNamespace(open=fail_net)
        self.patch(m.urllib.request, "build_opener", lambda *a, **k: fake)
        with self.assertRaises(m.ApiError) as ctx:
            m.fetch_keeping_auth("https://agent.minimax.cn/a", "GET",
                                 token="t")
        self.assertEqual(ctx.exception.code, "NETWORK")

        # 跳转无 location：直接返回 3xx 原始响应
        opener = FakeOpener([urllib.error.HTTPError(
            "https://agent.minimax.cn/a", 302, "Found", {},
            io.BytesIO(b"moved"))])
        self.patch(m.urllib.request, "build_opener", lambda *a, **k: opener)
        status, payload, raw = m.fetch_keeping_auth(
            "https://agent.minimax.cn/a", "GET", token="t")
        self.assertEqual(status, 302)
        self.assertIsNone(payload)
        self.assertEqual(raw, "moved")

    def test_parse_payload_statuses(self):
        ns = self.ns()
        with self.assertRaises(m.ApiError) as ctx:
            m._parse_payload(ns, "t", 401, None, "{}")
        self.assertEqual(ctx.exception.code, "AUTH_REJECTED")
        with self.assertRaises(m.ApiError) as ctx:
            m._parse_payload(ns, "t", 403, None, '{"error":"no access"}')
        self.assertEqual(ctx.exception.code, "FORBIDDEN")
        self.assertIn("no access", str(ctx.exception))
        with self.assertRaises(m.ApiError) as ctx:
            m._parse_payload(ns, "t", 500, None, "")
        self.assertEqual(ctx.exception.code, "HTTP_ERROR")
        self.assertEqual(ctx.exception.detail["http"], 500)
        with self.assertRaises(m.ApiError) as ctx:
            m._parse_payload(ns, "t", 200, None, "<html>")
        self.assertEqual(ctx.exception.code, "BAD_RESPONSE")
        payload = {"x": 1}
        self.assertIs(m._parse_payload(ns, "t", 200, payload, "{}"), payload)
        with self.assertRaises(m.ApiError) as ctx:
            m._parse_payload(ns, "t", 429, None, "")
        self.assertEqual(ctx.exception.detail["http"], 429)

    def test_api_retry(self):
        ns = self.ns()
        sleeps = []
        self.patch(m.time, "sleep", lambda s: sleeps.append(s))
        calls = mock.Mock(side_effect=[
            m.ApiError("NETWORK", "a"),
            m.ApiError("HTTP_ERROR", "b", {"http": 503}),
            {"ok": 1},
        ])
        self.patch(m, "_call_api", calls)
        out = m._api_retry(ns, "t", "https://x", method="POST", body="{}",
                           legacy=True, uid="u")
        self.assertEqual(out, {"ok": 1})
        self.assertEqual(sleeps, [3, 8])
        self.assertEqual(calls.call_count, 3)
        self.assertEqual(calls.call_args.kwargs["legacy"], True)
        self.assertEqual(calls.call_args.kwargs["uid"], "u")

        sleeps.clear()
        calls = mock.Mock(side_effect=[
            m.ApiError("HTTP_ERROR", "limited", {"http": 429}), {"ok": 2}])
        self.patch(m, "_call_api", calls)
        self.assertEqual(m._api_retry(ns, "t", "https://x"), {"ok": 2})
        self.assertEqual(sleeps, [3])

        sleeps.clear()
        calls = mock.Mock(side_effect=[
            m.ApiError("HTTP_ERROR", "bad", {"http": 400})])
        self.patch(m, "_call_api", calls)
        with self.assertRaises(m.ApiError):
            m._api_retry(ns, "t", "https://x")
        self.assertEqual(sleeps, [])
        self.assertEqual(calls.call_count, 1)

        sleeps.clear()
        calls = mock.Mock(side_effect=[m.ApiError("NETWORK", "x")])
        self.patch(m, "_call_api", calls)
        with self.assertRaises(m.ApiError):
            m._api_retry(ns, "t", "https://x", retry=False)
        self.assertEqual(calls.call_count, 1)

        sleeps.clear()
        calls = mock.Mock(side_effect=[m.ApiError("NETWORK", "x")] * 4)
        self.patch(m, "_call_api", calls)
        with self.assertRaises(m.ApiError):
            m._api_retry(ns, "t", "https://x")
        self.assertEqual(calls.call_count, 4)
        self.assertEqual(sleeps, [3, 8, 20])

        # 预算不足时不再重试
        sleeps.clear()
        self.patch(m, "_remaining", lambda: 1.0)
        calls = mock.Mock(side_effect=[m.ApiError("NETWORK", "x")])
        self.patch(m, "_call_api", calls)
        with self.assertRaises(m.ApiError):
            m._api_retry(ns, "t", "https://x")
        self.assertEqual(sleeps, [])

    def test_fetch_panel_claim_and_credits(self):
        ns = self.ns("prod", "cn")
        api = mock.Mock()
        self.patch(m, "_api_retry", api)
        panel_data = {"scene": 1, "days": [
            {"day_no": 1, "points": 10, "bonus_points": 0, "status": 3},
            {"day_no": 2, "points": 20, "bonus_points": 5, "status": 2,
             "is_today": True}]}
        api.return_value = {"base_resp": {"status_code": 0},
                            "data": panel_data}
        fetched = m.fetch_panel(ns, "tok")
        self.assertEqual(fetched["origin"], "https://code.minimax.cn")
        self.assertEqual(fetched["timeZone"], "Asia/Shanghai")
        self.assertEqual(fetched["panel"]["today"]["dayNo"], 2)
        self.assertTrue(fetched["panel"]["claimable"])
        args = api.call_args
        self.assertEqual(args.args[2],
                         "https://code.minimax.cn/minimax-cloud/api/v1/"
                         "signin/status")
        self.assertEqual(args.kwargs["retry"], True)
        self.assertFalse(args.kwargs["legacy"])

        api.return_value = {"base_resp": {"status_code": 1022100011,
                                          "status_msg": "not login"},
                            "data": {}}
        with self.assertRaises(m.ApiError) as ctx:
            m.fetch_panel(ns, "tok")
        self.assertEqual(ctx.exception.code, "API_ERROR")
        self.assertEqual(ctx.exception.detail["statusCode"], 1022100011)
        api.return_value = {"base_resp": {"status_code": 0}}
        with self.assertRaises(m.ApiError) as ctx:
            m.fetch_panel(ns, "tok")
        self.assertEqual(ctx.exception.code, "BAD_RESPONSE")

        # 旧版 origin 保留 timezone_id
        api.return_value = {"base_resp": {"status_code": 0}, "data": panel_data}
        m.fetch_panel(ns, "jwt", legacy=True, uid="u")
        self.assertTrue(api.call_args.args[2].startswith(
            "https://agent.minimaxi.com/minimax-cloud/api/v1/signin/status"))
        self.assertIn("?timezone_id=Asia%2FShanghai",
                      api.call_args.args[2])

        # claim
        api.reset_mock()
        api.return_value = {
            "base_resp": {"status_code": 0},
            "data": {"claim_result": 1, "claim_id": "cid-1", "day_no": 2,
                     "points": 25, "expire_at_ms": 1234,
                     "panel": panel_data}}
        claimed = m.claim(ns, "tok")
        self.assertTrue(claimed["claimed"])
        self.assertFalse(claimed["alreadyClaimed"])
        self.assertEqual(claimed["claimResult"], 1)
        self.assertEqual(claimed["claimId"], "cid-1")
        self.assertEqual(claimed["dayNo"], 2)
        self.assertEqual(claimed["points"], 25)
        self.assertEqual(claimed["expireAtMs"], 1234)
        self.assertEqual(claimed["panel"]["today"]["dayNo"], 2)
        self.assertEqual(api.call_args.args[3], "POST")
        self.assertEqual(api.call_args.kwargs["body"], "{}")
        self.assertEqual(api.call_args.args[2],
                         "https://code.minimax.cn/minimax-cloud/api/v1/"
                         "signin/claim")
        api.return_value = {"base_resp": {"status_code": 0},
                            "data": {"claim_result": 2, "day_no": 2}}
        second = m.claim(ns, "tok")
        self.assertFalse(second["claimed"])
        self.assertTrue(second["alreadyClaimed"])
        self.assertIsNone(second["panel"])
        api.return_value = {"base_resp": {"status_code": 5,
                                          "status_msg": "bad"}}
        with self.assertRaises(m.ApiError) as ctx:
            m.claim(ns, "tok")
        self.assertEqual(ctx.exception.code, "API_ERROR")
        api.return_value = {"base_resp": {"status_code": 0}}
        with self.assertRaises(m.ApiError) as ctx:
            m.claim(ns, "tok")
        self.assertEqual(ctx.exception.code, "BAD_RESPONSE")

    def test_fetch_credits_paging_and_both_shapes(self):
        ns = self.ns("prod", "en")
        api = mock.Mock(side_effect=[
            {"base_resp": {"status_code": 0}, "total_count": 3, "details": [
                {"credit_type": "2", "granted_amount": "200",
                 "remaining_amount": "150", "consumed_amount": "50",
                 "granted_at_ms": "1800000000000", "expire_at_ms": "1800003600000"},
                {"credit_type": 1, "granted_amount": 10, "remaining_amount": 10},
            ]},
            {"base_resp": {"status_code": 0}, "total_count": 3,
             "data": {"details": [
                 {"credit_type": 2, "granted_amount": 400,
                  "remaining_amount": 400, "consumed_amount": 0,
                  "granted_at_ms": 1800000100000, "expire_at_ms": 0}]}},
        ])
        self.patch(m, "_api_retry", api)
        out = m.fetch_credits(ns, "tok", page_size=2, max_pages=5)
        self.assertEqual(api.call_count, 2)
        self.assertEqual(out["totalCount"], 3)
        self.assertEqual(len(out["entries"]), 3)
        self.assertEqual(out["entries"][0], {
            "creditType": 2, "granted": 200.0, "remaining": 150.0,
            "consumed": 50.0, "grantedAtMs": 1800000000000,
            "expireAtMs": 1800003600000})
        self.assertEqual(out["entries"][2]["creditType"], 2)
        self.assertEqual(out["entries"][2]["granted"], 400.0)
        self.assertEqual(out["granted"], 610.0)
        self.assertEqual(out["remaining"], 560.0)
        first_url = api.call_args_list[0].args[2]
        second_url = api.call_args_list[1].args[2]
        self.assertEqual(
            first_url,
            "https://code.minimax.io/minimax-cloud/api/v1/credit/details"
            "?page=1&page_size=2")
        self.assertEqual(
            second_url,
            "https://code.minimax.io/minimax-cloud/api/v1/credit/details"
            "?page=2&page_size=2")

        # 单页 data.details 兼容 + 总数缺省
        api.reset_mock()
        api.side_effect = None
        api.return_value = {"base_resp": {"status_code": 0},
                            "data": {"details": [
                                {"credit_type": 2, "granted_amount": 5}]}}
        out = m.fetch_credits(ns, "tok")
        self.assertEqual(len(out["entries"]), 1)
        self.assertEqual(out["totalCount"], 1)
        self.assertEqual(out["granted"], 5.0)

        api.side_effect = None
        api.return_value = {"base_resp": {"status_code": 40001,
                                          "status_msg": "denied"}}
        with self.assertRaises(m.ApiError) as ctx:
            m.fetch_credits(ns, "tok")
        self.assertEqual(ctx.exception.code, "CREDITS_ERROR")

    def test_count_credited_today_uses_beijing_day(self):
        from datetime import datetime
        bj = lambda *a: int(datetime(*a, tzinfo=m.TZ_CN).timestamp() * 1000)
        today = "2026-12-27"
        entries = [
            {"creditType": 2, "granted": 200, "grantedAtMs": bj(2026, 12, 27, 0, 5)},
            {"creditType": 2, "granted": 200, "grantedAtMs": bj(2026, 12, 26, 23, 55)},
            {"creditType": 1, "granted": 200, "grantedAtMs": bj(2026, 12, 27, 9, 0)},
            {"creditType": 2, "granted": 0, "grantedAtMs": bj(2026, 12, 27, 9, 0)},
            {"creditType": 2, "granted": 50, "grantedAtMs": 0},
            {"creditType": 2, "granted": 400, "grantedAtMs": bj(2026, 12, 27, 23, 59)},
        ]
        self.assertEqual(m.count_credited_today(entries, day_key=today), 2)
        self.assertEqual(m.count_credited_today(entries, day_key="2026-12-26"), 1)
        self.assertEqual(m.count_credited_today([], day_key=today), 0)
        self.assertEqual(m.count_credited_today(None, day_key=today), 0)
        # 2026-12-26 16:30 UTC == 2026-12-27 00:30 北京时间
        utc_ms = int(datetime(2026, 12, 26, 16, 30,
                              tzinfo=m.timezone.utc).timestamp() * 1000)
        self.assertEqual(m._beijing_day_key(utc_ms), today)

    def test_credited_today_count_and_wait_for_credit(self):
        ns = self.ns()
        self.patch(m, "fetch_credits", lambda *a, **k: {"entries": []})
        self.assertEqual(
            m.credited_today_count(ns, "tok", day_key="2026-12-27"), 0)
        self.patch(m, "fetch_credits",
                   lambda *a, **k: (_ for _ in ()).throw(m.ApiError("X", "y")))
        self.assertIsNone(
            m.credited_today_count(ns, "tok", day_key="2026-12-27"))

        reader = mock.Mock()
        self.patch(m, "credited_today_count", reader)
        reader.return_value = 3
        self.assertTrue(m.wait_for_credit(ns, "tok", 1, sleep=lambda s: None))
        self.assertEqual(reader.call_count, 0)
        self.assertIsNone(m.wait_for_credit(ns, "tok", None,
                                            sleep=lambda s: None))
        self.assertEqual(reader.call_count, 0)

        reader.reset_mock()
        reader.side_effect = [0, 0, 1]
        sleeps = []
        out = m.wait_for_credit(ns, "tok", 0, poll_attempts=3,
                                poll_interval=1.5, sleep=sleeps.append)
        self.assertTrue(out)
        self.assertEqual(sleeps, [1.5, 1.5])
        self.assertEqual(reader.call_count, 3)

        reader.reset_mock()
        reader.side_effect = [0, 0]
        sleeps = []
        self.assertFalse(m.wait_for_credit(ns, "tok", 0, poll_attempts=2,
                                           sleep=sleeps.append))
        self.assertEqual(sleeps, [1.5])
        self.assertEqual(reader.call_count, 2)

        reader.reset_mock()
        reader.side_effect = [0, None, 1]
        self.assertIsNone(m.wait_for_credit(ns, "tok", 0, poll_attempts=3,
                                            sleep=lambda s: None))
        self.assertEqual(reader.call_count, 2)

        reader.reset_mock()
        reader.side_effect = [0] * 6
        sleeps = []
        self.assertFalse(m.wait_for_credit(ns, "tok", 0, poll_attempts=6,
                                           sleep=sleeps.append))
        self.assertEqual(reader.call_count, 6)
        self.assertEqual(len(sleeps), 5)


# ------------------------------------------------------------------ 流程

def panel_data(today_status=2, is_today=True):
    return {"scene": 1, "days": [
        {"day_no": 1, "points": 100, "bonus_points": 0, "status": 3},
        {"day_no": 3, "points": 120, "bonus_points": 30,
         "status": today_status, "is_today": is_today},
    ]}


def claim_obj(claim_result=1, points=120, day_no=3, panel=None):
    return {
        "claimResult": claim_result,
        "claimed": claim_result == 1,
        "alreadyClaimed": claim_result == 2,
        "claimId": "cid-1",
        "dayNo": day_no,
        "points": points,
        "expireAtMs": 0,
        "panel": panel,
        "timeZone": m.CHECKIN_TZ,
    }


class StubClient:
    def __init__(self, panel=None, credits_seq=None, claim_result=None,
                 wait_result=True, credits_info=None):
        self.source = "client"
        self.legacy = False
        self.refreshed = False
        self.warning = None
        self.expires_at_ms = 0
        self.ns = {"region": "cn", "buildEnv": "prod"}
        self.panel_raw = panel if panel is not None else panel_data()
        self.credits_seq = credits_seq
        self.claim_result = claim_result
        self.wait_result = wait_result
        self.credits_info = credits_info
        self.calls = []

    def panel(self, retry=True, time_zone=None):
        self.calls.append("panel")
        if isinstance(self.panel_raw, Exception):
            raise self.panel_raw
        return {"panel": m.normalize_panel(self.panel_raw),
                "timeZone": m.CHECKIN_TZ,
                "origin": "https://agent.minimax.cn"}

    def claim(self, retry=True, time_zone=None):
        self.calls.append("claim")
        if isinstance(self.claim_result, Exception):
            raise self.claim_result
        return self.claim_result

    def credits(self, retry=True):
        self.calls.append("credits")
        if isinstance(self.credits_info, Exception):
            raise self.credits_info
        return self.credits_info

    def credited_today(self, retry=True, day_key=None):
        self.calls.append(("credited", day_key))
        value = self.credits_seq
        if isinstance(value, list):
            value = value.pop(0)
        return value

    def wait_credit(self, before, sleep=None, day_key=None):
        self.calls.append(("wait", before))
        return self.wait_result


class FlowTests(EnvCase):
    def test_run_status_with_and_without_credits(self):
        entries = [
            {"creditType": 2, "granted": 200.0, "grantedAtMs": int(time.time() * 1000)},
            {"creditType": 1, "granted": 10.0, "grantedAtMs": int(time.time() * 1000)},
        ]
        client = StubClient(credits_info={
            "entries": entries, "remaining": 77.0, "granted": 100.0})
        out = m.run_status(client, retry=True)
        self.assertEqual(out["result"], "OK")
        self.assertEqual(out["day"], m._beijing_day_key())
        self.assertEqual(out["timeZone"], m.CHECKIN_TZ)
        self.assertEqual(out["panel"]["today"]["dayNo"], 3)
        self.assertEqual(out["credits"], {
            "remaining": 77.0, "granted": 100.0, "count": 2, "todayCount": 1})
        self.assertEqual(out["accountCredits"], 77.0)
        self.assertEqual(out["creditEntries"], 2)
        self.assertIn("可以领 150 分", out["report"])
        self.assertEqual(out["description"], out["report"])
        self.assertEqual(out["region"], "cn")
        self.assertEqual(out["build_env"], "prod")
        self.assertFalse(out["legacy"])
        self.assertEqual(out["source"], "client")

        client = StubClient(credits_info=m.ApiError("CREDITS_ERROR", "no"))
        out = m.run_status(client)
        self.assertEqual(out["result"], "OK")
        self.assertIsNone(out["credits"])
        self.assertNotIn("accountCredits", out)
        self.assertIn("credits", client.calls)

        client = StubClient(panel=panel_data(today_status=3))
        out = m.run_status(client)
        self.assertEqual(out["result"], "OK")
        self.assertIn("已经签过了", out["report"])

    def test_claim_once_dry_run_and_ledger_already(self):
        client = StubClient(panel=panel_data(today_status=2))
        out = m.claim_once(client, dry_run=True)
        self.assertEqual(out["result"], "DRY_RUN")
        self.assertFalse(out["needs_attention"])
        self.assertTrue(out["claimable"])
        self.assertEqual(out["day"], m._beijing_day_key())
        self.assertTrue(out["report"].startswith("[dry-run]"))
        self.assertIn("今日可领取", out["report"])
        self.assertIn("next_step", out)
        self.assertEqual(client.calls, ["panel"])

        client = StubClient(panel=panel_data(today_status=3))
        out = m.claim_once(client, dry_run=True)
        self.assertEqual(out["result"], "DRY_RUN")
        self.assertFalse(out["claimable"])
        self.assertTrue(out["report"].startswith("[dry-run] 今天"))
        self.assertEqual(client.calls, ["panel"])

        client = StubClient(panel=panel_data(today_status=2), credits_seq=[1])
        out = m.claim_once(client)
        self.assertEqual(out["result"], "ALREADY")
        self.assertTrue(out["ledger_verified"])
        self.assertEqual(out["points"], 0)
        self.assertEqual(out["day_no"], 3)
        self.assertEqual(out["consecutive_days"], 3)
        self.assertEqual(client.calls, ["panel", ("credited", m._beijing_day_key())])

    def test_claim_once_panel_claimed_and_reclaim(self):
        client = StubClient(panel=panel_data(today_status=3), credits_seq=None)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "ALREADY")
        self.assertTrue(out["panel_only"])
        self.assertEqual(out["day_no"], 3)
        self.assertEqual(client.calls, ["panel", ("credited", m._beijing_day_key())])

        # 面板说已领但账本今天没有入账：补领
        client = StubClient(panel=panel_data(today_status=3), credits_seq=[0],
                            claim_result=claim_obj(1, points=150),
                            wait_result=True)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "CLAIMED")
        self.assertEqual(out["points"], 150)
        self.assertTrue(out["ledger_verified"])
        self.assertEqual([c for c in client.calls if isinstance(c, str)],
                         ["panel", "claim"])
        self.assertIn(("wait", 0), client.calls)

        client = StubClient(panel=panel_data(today_status=3), credits_seq=[0],
                            claim_result=claim_obj(2, points=0),
                            wait_result=False)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "FAILED")
        self.assertTrue(out["needs_attention"])
        self.assertFalse(out["ledger_verified"])
        self.assertIn("服务端账本没有今天的签到入账", out["report"])
        self.assertEqual(out["claim_result"], 2)

        client = StubClient(panel=panel_data(today_status=3), credits_seq=[0],
                            claim_result=claim_obj(2, points=0),
                            wait_result=True)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "CLAIMED")
        self.assertTrue(out["ledger_verified"])
        self.assertEqual(out["points"], 150)

    def test_claim_once_normal_and_gateway_downgrade(self):
        client = StubClient(panel=panel_data(today_status=2), credits_seq=[0],
                            claim_result=claim_obj(1, points=150),
                            wait_result=True)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "CLAIMED")
        self.assertEqual(out["points"], 150)
        self.assertEqual(out["day_no"], 3)
        self.assertEqual(out["consecutive_days"], 3)
        self.assertTrue(out["ledger_verified"])
        self.assertEqual(out["claim_id"], "cid-1")
        self.assertEqual(out["claim_result"], 1)
        self.assertEqual(out["day"], m._beijing_day_key())
        self.assertEqual(
            [c for c in client.calls if isinstance(c, str)],
            ["panel", "claim"])
        self.assertIn(("credited", m._beijing_day_key()), client.calls)
        self.assertEqual(client.calls[-1], ("wait", 0))
        self.assertIn("签到成功", out["report"])

        # 网关降级：claim 说成功但账本无入账 -> 失败
        client = StubClient(panel=panel_data(today_status=2), credits_seq=[0],
                            claim_result=claim_obj(1, points=150),
                            wait_result=False)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "FAILED")
        self.assertTrue(out["needs_attention"])
        self.assertFalse(out["ledger_verified"])
        self.assertEqual(out["points"], 0)
        self.assertEqual(out["claim_result"], 1)
        self.assertIn("网关降级", out["report"])
        self.assertEqual(out["day_no"], 3)

        client = StubClient(panel=panel_data(today_status=2), credits_seq=[0],
                            claim_result=claim_obj(2, points=0),
                            wait_result=False)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "FAILED")
        self.assertIn("服务端账本没有今天的签到入账", out["report"])
        self.assertEqual(out["claim_result"], 2)

        # 账本读不到：声称成功且未过期 -> 仍算成功，标记未复核
        client = StubClient(panel=panel_data(today_status=2), credits_seq=[None],
                            claim_result=claim_obj(1, points=150),
                            wait_result=None)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "CLAIMED")
        self.assertFalse(out["ledger_verified"])
        self.assertIn("未能复核", out["report"])

        client = StubClient(panel=panel_data(today_status=2), credits_seq=[None],
                            claim_result=claim_obj(2, points=0),
                            wait_result=None)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "ALREADY")
        self.assertFalse(out["needs_attention"])

        client = StubClient(panel=panel_data(today_status=2), credits_seq=[None],
                            claim_result=claim_obj(0, points=0),
                            wait_result=None)
        out = m.claim_once(client)
        self.assertEqual(out["result"], "ERROR")
        self.assertTrue(out["needs_attention"])
        self.assertIn("未知结果", out["report"])

    def test_claim_once_claim_errors(self):
        day_calls = []
        for exc, expected in [
            (m.ApiError("NETWORK", "offline"), "NETWORK"),
            (m.ApiError("AUTH_REJECTED", "denied", {"http": 401}),
             "AUTH_REJECTED"),
            (m.ApiError("BAD_RESPONSE", "odd"), "ERROR"),
        ]:
            client = StubClient(panel=panel_data(today_status=2),
                                credits_seq=[0], claim_result=exc)
            out = m.claim_once(client)
            self.assertEqual(out["result"], expected)
            self.assertTrue(out["needs_attention"])
            self.assertEqual(out["day"], m._beijing_day_key())
            self.assertNotIn("wait", [c[0] for c in client.calls
                                      if isinstance(c, tuple)])
            if expected == "AUTH_REJECTED":
                self.assertEqual(out["http"], 401)
            day_calls.append(out)

    def test_claim_once_day_no_falls_back_to_today(self):
        client = StubClient(panel=panel_data(today_status=2), credits_seq=[0],
                            claim_result=claim_obj(1, points=150, day_no=0),
                            wait_result=True)
        out = m.claim_once(client)
        self.assertEqual(out["day_no"], 3)
        self.assertEqual(out["consecutive_days"], 3)


# ------------------------------------------------------------------ 输出 / CLI

class FakeIdle:
    def __init__(self, skip=False, skipped=False):
        self.skip = skip
        self.is_skipped = skipped
        self.logs = []
        self.records = []

    def should_skip(self, kind):
        self.logs.append(("should_skip", kind))
        return self.skip

    def log(self, message):
        self.logs.append(("log", message))

    def record(self, kind, ok):
        self.records.append((kind, ok))

    def skipped(self, kind):
        self.logs.append(("skipped", kind))
        return self.is_skipped


def parse_stdout_json(text):
    lines = [line for line in text.splitlines() if line.strip()]
    return json.loads(lines[-1])


class DoctorEmitTests(EnvCase):
    def test_run_doctor_no_auth_and_env_token(self):
        out = m.run_doctor(now_ms=NOW_MS)
        self.assertEqual(out["result"], "NO_AUTH")
        self.assertTrue(out["needs_attention"])
        self.assertEqual(out["version"], m.VERSION)
        self.assertEqual(out["time_zone"], m.CHECKIN_TZ)
        self.assertEqual(out["looked_in"], [])

        self.set_env(MINIMAX_TOKEN="mmoat_secret_env_value")
        out = m.run_doctor(now_ms=NOW_MS)
        self.assertEqual(out["result"], "OK")
        self.assertFalse(out["needs_attention"])
        self.assertEqual(out["token_source"], "env")
        self.assertIn("mmoat_secret_env_value", m._sensitive_values)
        self.assertNotIn("mmoat_secret_env_value", json.dumps(out))

    def test_run_doctor_oauth_credential(self):
        ns = self.ns("prod", "en")
        write_auth(ns, make_record(token="access-secret-xyz",
                                   refresh="refresh-secret-xyz",
                                   gen=9, expires_in_ms=3_600_000),
                   state={"schemaVersion": 2, "generation": 9,
                          "loginEpoch": "epoch-1"})
        out = m.run_doctor(now_ms=NOW_MS)
        self.assertEqual(out["result"], "OK")
        self.assertFalse(out["needs_attention"])
        self.assertEqual(out["token_source"], "client")
        self.assertEqual(out["credential_path"], ns["credentialPath"])
        self.assertEqual(out["build_env"], "prod")
        self.assertEqual(out["region"], "en")
        self.assertEqual(out["generation"], 9)
        self.assertEqual(out["matched"], "exact")
        self.assertEqual(out["credential_format"], "oauth")
        self.assertEqual(out["expires_at_ms"], NOW_MS + 3_600_000)
        self.assertTrue(out["token_expires_at"])
        self.assertTrue(out["has_refresh_token"])
        self.assertEqual(out["looked_in"], [ns["credentialPath"]])
        dump = json.dumps(out, ensure_ascii=False)
        self.assertNotIn("access-secret-xyz", dump)
        self.assertNotIn("refresh-secret-xyz", dump)
        self.assertIn("access-secret-xyz", m._sensitive_values)

    def test_run_doctor_prefix_match_and_expired(self):
        ns = self.ns("prod", "cn")
        os.makedirs(ns["home"], exist_ok=True)
        foreign = m.credential_key("prod", "cn", os.path.join(
            self.root, "other-machine", "auth"))
        write_json(ns["credentialPath"], {
            "schemaVersion": 1,
            "records": {foreign: make_record(token="pref-token", gen=5,
                                             expires_in_ms=3_600_000)}})
        out = m.run_doctor(now_ms=NOW_MS)
        self.assertEqual(out["result"], "OK")
        self.assertEqual(out["matched"], "prefix")
        self.assertIn("前缀匹配", out["report"])
        self.assertEqual(out["generation"], 5)

        write_auth(ns, make_record(token="expired-token", gen=6,
                                   expires_in_ms=-1000))
        out = m.run_doctor(now_ms=NOW_MS)
        self.assertEqual(out["result"], "AUTH_REJECTED")
        self.assertTrue(out["needs_attention"])
        self.assertIn("过期", out["report"])
        self.assertEqual(out["token_source"], "client")

    def test_run_doctor_legacy_and_corrupt(self):
        cfg = os.path.join(self.appdata, "MiniMax",
                           "minimax-agent-cn-config.json")
        token = make_jwt({"exp": NOW_MS // 1000 + 3600,
                          "user": {"id": "legacy-id"}})
        write_json(cfg, {"user": {"realUserID": "legacy-uid"},
                         "tokens": {"accessToken": token}})
        self.set_env(MINIMAX_LEGACY_CONFIG=cfg)
        out = m.run_doctor(now_ms=NOW_MS)
        self.assertEqual(out["result"], "OK")
        self.assertEqual(out["token_source"], "legacy-config")
        self.assertEqual(out["credential_format"], "legacy-jwt")
        self.assertEqual(out["region"], "cn")
        self.assertEqual(out["user_id"], "legacy-uid")
        self.assertTrue(out["token_expires_at"])
        self.assertNotIn(token, json.dumps(out, ensure_ascii=False))

        ns = self.ns()
        os.makedirs(ns["home"], exist_ok=True)
        Path(ns["credentialPath"]).write_text("{broken", encoding="utf-8")
        out = m.run_doctor(now_ms=NOW_MS)
        # 旧版兜底仍在，所以先走旧版；把旧版去掉才报损坏
        self.assertEqual(out["result"], "OK")
        os.remove(cfg)
        out = m.run_doctor(now_ms=NOW_MS)
        self.assertEqual(out["result"], "AUTH_ERROR")
        self.assertTrue(out["needs_attention"])
        self.assertIn("looked_in", out)
        self.assertEqual(out["looked_in"], [ns["credentialPath"]])

    def test_emit_redaction_and_silent_log(self):
        m._sensitive_values.update({"secret-token-123", "abcdef", "abc"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            m.emit({"result": "OK", "report": "leaked secret-token-123 abcdef abc"},
                   "auto")
        out = parse_stdout_json(buf.getvalue())
        self.assertEqual(out["report"],
                         "leaked [REDACTED] [REDACTED] [REDACTED]")
        self.assertNotIn("secret-token-123", buf.getvalue())

        log = os.path.join(self.root, "minimax.log")
        self.set_env(MINIMAX_SIGNIN_LOG=log)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            m.emit({"result": "CLAIMED", "report": "token secret-token-123"},
                   "silent")
        self.assertEqual(buf.getvalue(), "")
        content = Path(log).read_text(encoding="utf-8")
        self.assertEqual(len(content.splitlines()), 1)
        self.assertTrue(content.startswith("["))
        payload = json.loads(content.split("] ", 1)[1])
        self.assertEqual(payload["result"], "CLAIMED")
        self.assertEqual(payload["report"], "token [REDACTED]")
        self.assertNotIn("secret-token-123", content)

        # quiet 的 silent（已签）默认不写日志
        with contextlib.redirect_stdout(io.StringIO()):
            m.emit({"result": "ALREADY", "report": "今天已签"}, "silent",
                   quiet=True)
        self.assertEqual(len(Path(log).read_text(encoding="utf-8").splitlines()),
                         1)
        self.set_env(MINIMAX_SIGNIN_LOG_EMPTY="1")
        with contextlib.redirect_stdout(io.StringIO()):
            m.emit({"result": "ALREADY", "report": "今天已签"}, "silent",
                   quiet=True)
        self.assertEqual(len(Path(log).read_text(encoding="utf-8").splitlines()),
                         2)
        # 非 silent 即使 quiet 也打印
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            m.emit({"result": "ALREADY", "report": "今天已签"}, "auto",
                   quiet=True)
        self.assertEqual(parse_stdout_json(buf.getvalue())["result"], "ALREADY")

    def test_idle_helpers_and_run_wrapper(self):
        fake = FakeIdle(skip=True, skipped=True)
        self.patch(m, "idle_trigger", fake)
        self.assertFalse(m._idle_skip("auto"))
        self.assertEqual(fake.logs, [])
        self.assertTrue(m._idle_skip("silent"))
        self.assertEqual(fake.logs[0], ("should_skip", "minimax"))
        self.assertEqual(fake.logs[1][0], "log")
        self.assertIn("MiniMax", fake.logs[1][1])
        self.assertTrue(m._idle_skipped())
        self.assertEqual(fake.logs[-1], ("skipped", "minimax"))

        fake.skip = False
        self.assertFalse(m._idle_skip("silent"))
        m._record_idle("status", 0)
        self.assertEqual(fake.records, [])
        m._record_idle("auto", 0)
        m._record_idle("silent", 1)
        self.assertEqual(fake.records, [("minimax", True), ("minimax", False)])

        fake = FakeIdle()
        self.patch(m, "idle_trigger", fake)
        action = mock.Mock(return_value=0)
        self.patch(m, "_run_action", action)
        self.assertEqual(m.run("auto", read_only=True), 0)
        action.assert_called_once_with("auto", dry_run=False, once=False,
                                       read_only=True, allow_refresh=True)
        self.assertEqual(fake.records, [("minimax", True)])

        fake.records.clear()
        action = mock.Mock(return_value=1)
        self.patch(m, "_run_action", action)
        self.assertEqual(m.run("auto", dry_run=True), 1)
        self.assertEqual(fake.records, [])
        self.assertTrue(action.call_args.kwargs["dry_run"])

        fake.records.clear()

        def boom(*args, **kwargs):
            raise RuntimeError("run failed")

        self.patch(m, "_run_action", boom)
        with self.assertRaises(RuntimeError):
            m.run("auto")
        self.assertEqual(fake.records, [("minimax", False)])

        fake = FakeIdle(skip=True)
        self.patch(m, "idle_trigger", fake)
        action = mock.Mock(return_value=0)
        self.patch(m, "_run_action", action)
        self.assertEqual(m.run("silent"), 0)
        action.assert_not_called()

        self.patch(m, "idle_trigger", None)
        self.assertFalse(m._idle_skip("silent"))
        self.assertFalse(m._idle_skipped())
        m._record_idle("auto", 0)


class RunActionTests(EnvCase):
    def make_client(self, **attrs):
        client = StubClient()
        for key, value in attrs.items():
            setattr(client, key, value)
        return client

    def test_status_claim_and_auth_failures(self):
        client = self.make_client(expires_at_ms=NOW_MS, warning="warn-text",
                                  refreshed=True)
        self.patch(m, "resolve_token", lambda **kwargs: client)
        self.patch(m, "run_status", mock.Mock(return_value={
            "result": "OK", "report": "panel ok"}))
        err = io.StringIO()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            code = m._run_action("status")
        self.assertEqual(code, 0)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["token_source"], "client")
        self.assertEqual(payload["token_expires_at"], m._fmt_ms(NOW_MS))
        self.assertEqual(payload["result"], "OK")
        self.assertIn("warn-text", err.getvalue())
        client.warning = None

        status_impl = mock.Mock(return_value={"result": "OK", "report": "ok"})
        self.patch(m, "run_status", status_impl)
        api = mock.Mock(side_effect=[
            {"result": "CLAIMED", "report": "ok"},
            {"result": "ALREADY", "report": "ok"},
            {"result": "DRY_RUN", "report": "ok"},
            {"result": "FAILED", "report": "no"},
            {"result": "ERROR", "report": "err"},
            m.CredentialError("AUTH_READONLY_EXPIRED", "readonly"),
            m.NoAuthError("no auth"),
            m.ApiError("NETWORK", "net down"),
        ])
        self.patch(m, "claim_once", api)
        status_impl.side_effect = m.ApiError("AUTH_REJECTED", "denied")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = m._run_action("status")
        self.assertEqual(code, 1)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "AUTH_REJECTED")
        self.assertTrue(payload["needs_attention"])

        for expected_code, expected_result in [
            (0, "CLAIMED"), (0, "ALREADY"), (0, "DRY_RUN"),
            (1, "FAILED"), (1, "ERROR")]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = m._run_action("auto")
            self.assertEqual(code, expected_code, expected_result)
            payload = parse_stdout_json(buf.getvalue())
            self.assertEqual(payload["result"], expected_result)
            self.assertEqual(payload["token_source"], "client")
            self.assertTrue(payload["token_refreshed"])

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = m._run_action("auto")
        self.assertEqual(code, 2)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "AUTH_ERROR")
        self.assertTrue(payload["needs_attention"])

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = m._run_action("auto")
        self.assertEqual(code, 2)
        self.assertEqual(parse_stdout_json(buf.getvalue())["result"], "NO_AUTH")

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = m._run_action("auto")
        self.assertEqual(code, 1)
        self.assertEqual(parse_stdout_json(buf.getvalue())["result"], "NETWORK")

    def test_resolve_token_failures_and_unknown_action(self):
        for exc, expected_code, expected_result in [
            (m.NoAuthError("missing"), 2, "NO_AUTH"),
            (m.CredentialError("OAUTH_REFRESH_FAILED", "failed"), 1,
             "AUTH_ERROR"),
            (m.CredentialError("AUTH_READONLY_EXPIRED", "ro"), 2, "AUTH_ERROR"),
            (m.ApiError("NETWORK", "offline"), 1, "NETWORK"),
        ]:
            def raiser(**kwargs):
                raise exc

            self.patch(m, "resolve_token", raiser)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = m._run_action("auto")
            self.assertEqual(code, expected_code, expected_result)
            payload = parse_stdout_json(buf.getvalue())
            self.assertEqual(payload["result"], expected_result)
            self.assertTrue(payload["needs_attention"])

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = m._run_action("bogus")
        self.assertEqual(code, 2)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "ERROR")
        self.assertIn("未知命令", payload["report"])

    def test_doctor_and_login_dispatch(self):
        doctor = mock.Mock(side_effect=[
            {"result": "OK", "report": "ok"},
            {"result": "NO_AUTH", "report": "none"},
            {"result": "AUTH_ERROR", "report": "bad"},
        ])
        self.patch(m, "run_doctor", doctor)
        for expected in (0, 2, 1):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = m._run_action("doctor")
            self.assertEqual(code, expected)
            parse_stdout_json(buf.getvalue())
        self.assertEqual(doctor.call_count, 3)

        login = mock.Mock(return_value={"result": "OK", "report": "logged in"})
        self.patch(m, "_do_login", login)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = m._run_action("login")
        self.assertEqual(code, 0)
        self.assertEqual(parse_stdout_json(buf.getvalue())["report"], "logged in")

        for exc, expected_code, expected_result in [
            (m.LoginTimeoutError("timeout"), 1, "AUTH_ERROR"),
            (m.CredentialError("OAUTH_DENIED", "denied"), 1, "AUTH_ERROR"),
            (m.NoAuthError("none"), 2, "NO_AUTH"),
        ]:
            def raiser(*args, **kwargs):
                raise exc

            self.patch(m, "_do_login", raiser)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = m._run_action("login")
            self.assertEqual(code, expected_code)
            self.assertEqual(parse_stdout_json(buf.getvalue())["result"],
                             expected_result)

    def test_silent_logging_and_quiet(self):
        log = os.path.join(self.root, "silent.log")
        self.set_env(MINIMAX_SIGNIN_LOG=log)
        client = StubClient(panel=panel_data(today_status=3), credits_seq=None)
        self.patch(m, "resolve_token", lambda **kwargs: client)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = m._run_action("silent")
        self.assertEqual(code, 0)
        self.assertEqual(buf.getvalue(), "")
        # ALREADY 且不需要注意：quiet -> 默认不写日志
        self.assertFalse(os.path.exists(log))

        self.set_env(MINIMAX_SIGNIN_LOG_EMPTY="1")
        with contextlib.redirect_stdout(io.StringIO()):
            code = m._run_action("silent")
        self.assertEqual(code, 0)
        content = Path(log).read_text(encoding="utf-8").strip()
        payload = json.loads(content.split("] ", 1)[1])
        self.assertEqual(payload["result"], "ALREADY")
        self.assertEqual(payload["day_no"], 3)

        # 正常 CLAIMED 写日志
        self.set_env(MINIMAX_SIGNIN_LOG_EMPTY=None)
        client = StubClient(panel=panel_data(today_status=2), credits_seq=[0],
                            claim_result=claim_obj(1, points=150),
                            wait_result=True)
        self.patch(m, "resolve_token", lambda **kwargs: client)
        with contextlib.redirect_stdout(io.StringIO()):
            code = m._run_action("silent")
        self.assertEqual(code, 0)
        lines = Path(log).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[-1].split("] ", 1)[1])["result"],
                         "CLAIMED")

    def test_do_login_writes_credentials(self):
        ns = self.ns("prod", "cn")
        self.set_env(MINIMAX_AUTH_FILE=ns["credentialPath"])
        poll = mock.Mock()
        grant = {"accessToken": "login-access-secret",
                 "refreshToken": "login-refresh-secret",
                 "expiresAtMs": NOW_MS + 3_600_000,
                 "scopes": ["agent.default"], "loginEpoch": "epoch-new"}
        poll.return_value = grant
        device = {
            "deviceCode": "dev", "userCode": "ABCD-1234",
            "verificationUri": "https://account.minimax.cn/oauth-authorize",
            "verificationUriComplete":
                "https://account.minimax.cn/oauth-authorize?code=1",
            "expiresInSec": 300, "intervalSec": 2, "poll": poll,
        }
        self.patch(m, "start_device_login", mock.Mock(return_value=device))
        opened = mock.Mock()
        self.patch(m.webbrowser, "open", opened)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            out = m._do_login(now_ms=NOW_MS)
        self.assertEqual(out["result"], "OK")
        self.assertIn("登录成功", out["report"])
        self.assertEqual(out["credential_path"], ns["credentialPath"])
        self.assertEqual(out["build_env"], "prod")
        self.assertEqual(out["region"], "cn")
        self.assertEqual(out["generation"], 1)
        self.assertEqual(out["expires_at_ms"], NOW_MS + 3_600_000)
        self.assertNotIn("login-access-secret", json.dumps(out))
        opened.assert_called_once_with(
            "https://account.minimax.cn/oauth-authorize?code=1")
        self.assertEqual(poll.call_args.kwargs["timeout_ms"], 300_000)
        on_tick = poll.call_args.kwargs["on_tick"]
        with contextlib.redirect_stderr(io.StringIO()):
            on_tick({"secondsLeft": 42, "userCode": "ABCD-1234"})
        self.assertIn("ABCD-1234", err.getvalue())
        self.assertIn("https://account.minimax.cn/oauth-authorize?code=1",
                      err.getvalue())
        saved = m.read_credential(ns)
        self.assertEqual(saved["accessToken"], "login-access-secret")
        self.assertEqual(saved["refreshToken"], "login-refresh-secret")
        self.assertEqual(saved["generation"], 1)
        self.assertEqual(saved["loginEpoch"], "epoch-new")
        self.assertEqual(m.read_state(ns)["loginEpoch"], "epoch-new")
        self.assertIn("login-access-secret", m._sensitive_values)

        # 第二次登录不带 loginEpoch：沿用已有纪元，generation+1
        grant2 = dict(grant)
        grant2.pop("loginEpoch")
        grant2["accessToken"] = "login-access-2"
        grant2["expiresAtMs"] = NOW_MS + 7_200_000
        poll.return_value = grant2
        with contextlib.redirect_stderr(io.StringIO()):
            out2 = m._do_login(now_ms=NOW_MS)
        self.assertEqual(out2["generation"], 2)
        saved = m.read_credential(ns)
        self.assertEqual(saved["loginEpoch"], "epoch-new")
        self.assertEqual(m.read_state(ns)["generation"], 2)

    def test_main_cli_flags_errors_and_reshuffle(self):
        run = mock.Mock(return_value=0)
        self.patch(m, "run", run)
        reshuffle = mock.Mock()
        self.patch(m, "_reshuffle_schedule", reshuffle)
        self.patch(m, "_idle_skipped", mock.Mock(return_value=False))

        self.assertEqual(m.main([]), 0)
        run.assert_called_once_with("auto", dry_run=False, once=False,
                                    read_only=False, allow_refresh=True)

        run.reset_mock()
        self.assertEqual(m.main([
            "--dry-run", "silent", "--once", "--no-refresh", "--readonly",
            "--region", "en"]), 0)
        run.assert_called_once_with("silent", dry_run=True, once=True,
                                    read_only=True, allow_refresh=False)
        self.assertEqual(os.environ.get("MINIMAX_REGION"), "en")
        reshuffle.assert_called_once_with()

        reshuffle.reset_mock()
        self.patch(m, "_idle_skipped", mock.Mock(return_value=True))
        self.assertEqual(m.main(["silent"]), 0)
        reshuffle.assert_not_called()
        reshuffle.reset_mock()
        self.assertEqual(m.main(["auto"]), 0)
        reshuffle.assert_not_called()

        for argv, fragment in [
            (["--watch"], "参数无效"),
            (["--region"], "缺少参数"),
            (["--region", "fr"], "cn 或 en"),
            (["auto", "extra"], "参数无效"),
            (["-x"], "参数无效"),
        ]:
            run.reset_mock()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = m.main(argv)
            self.assertEqual(code, 2, argv)
            run.assert_not_called()
            payload = parse_stdout_json(buf.getvalue())
            self.assertEqual(payload["result"], "ERROR")
            self.assertIn(fragment, payload["report"])

        run.configure_mock(side_effect=KeyboardInterrupt)
        self.assertEqual(m.main(["auto"]), 130)

        run.configure_mock(side_effect=RuntimeError("kaboom"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = m.main(["auto"])
        self.assertEqual(code, 2)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "ERROR")
        self.assertIn("RuntimeError", payload["report"])
        self.assertIn("kaboom", payload["report"])

        run.configure_mock(side_effect=None, return_value=1)
        self.assertEqual(m.main(["auto"]), 1)


if __name__ == "__main__":
    unittest.main()
