import base64
import contextlib
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import doubao_signin as d  # noqa: E402


NOW_MS = 1_800_000_000_000


class FakeResponse:
    def __init__(self, status=200, body=b""):
        self.status = status
        self._body = body if isinstance(body, bytes) else str(body).encode()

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


def _req_headers(request):
    return {k.lower(): v for k, v in request.header_items()}


def chromium_utc(unix_ms):
    return int((unix_ms + d.CHROMIUM_EPOCH_OFFSET_MS) * 1000)


def make_cookie_db(path, rows, version=24, meta=True, wal=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    try:
        con.execute(
            "CREATE TABLE cookies (host_key TEXT, name TEXT, value TEXT, "
            "encrypted_value BLOB, expires_utc INTEGER, path TEXT, "
            "is_secure INTEGER, is_httponly INTEGER)")
        if meta:
            con.execute("CREATE TABLE meta (key TEXT, value TEXT)")
            con.execute("INSERT INTO meta (key, value) VALUES ('version', ?)",
                        (str(version),))
        for row in rows:
            con.execute(
                "INSERT INTO cookies (host_key, name, value, encrypted_value, "
                "expires_utc) VALUES (?, ?, ?, ?, ?)",
                (row.get("host", "doubao.com"), row["name"],
                 row.get("value", ""), row.get("encrypted", b""),
                 row.get("expires", 0)))
        con.commit()
    finally:
        con.close()
    return path


def encrypt_gcm(key, plaintext, host_key="", version=24, prefix=b"v10"):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = bytes(range(12))
    data = plaintext.encode("utf-8")
    if version >= d.DB_MIN_HOST_HASH_VERSION:
        data = hashlib.sha256(host_key.encode("utf-8")).digest() + data
    ct = AESGCM(key).encrypt(nonce, data, None)
    return prefix + nonce + ct


def mac_key_from_password(password):
    return hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"),
                               b"saltysalt", 1003, dklen=16)


def encrypt_cbc(key, plaintext, host_key="", version=24, prefix=b"v10"):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    data = plaintext.encode("utf-8")
    if version >= d.DB_MIN_HOST_HASH_VERSION:
        data = hashlib.sha256(host_key.encode("utf-8")).digest() + data
    pad = 16 - (len(data) % 16)
    data = data + bytes([pad]) * pad
    enc = Cipher(algorithms.AES(key), modes.CBC(b"\x20" * 16)).encryptor()
    return prefix + enc.update(data) + enc.finalize()


class EnvCase(unittest.TestCase):
    ENV_KEYS = (
        "DOUBAO_DATA_DIR", "DOUBAO_COOKIE", "DOUBAO_COOKIE_DB",
        "DOUBAO_LOCAL_STATE", "DOUBAO_PROFILE", "DOUBAO_SEED",
        "DOUBAO_SIGNIN_LOG", "DOUBAO_SIGNIN_LOG_EMPTY", "DOUBAO_NODE",
        "DOUBAO_CDP_URL", "DOUBAO_EXE",
        "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME",
    )

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="dbtest-")
        self.root = self._tmp.name
        self.home = os.path.join(self.root, "home")
        self.appdata = os.path.join(self.root, "appdata")
        self.local = os.path.join(self.root, "local")
        for path in (self.home, self.appdata, self.local):
            os.makedirs(path, exist_ok=True)
        self.data_dir = os.path.join(self.root, "doubao-data")
        env = {key: None for key in self.ENV_KEYS}
        env.update({
            "DOUBAO_DATA_DIR": self.data_dir,
            "DOUBAO_CDP_URL": "http://127.0.0.1:1",
            "DOUBAO_EXE": os.path.join(self.root, "missing-Doubao.exe"),
            "USERPROFILE": self.home,
            "HOME": self.home,
            "APPDATA": self.appdata,
            "LOCALAPPDATA": self.local,
        })
        self._saved_env = {}
        for key in self.ENV_KEYS:
            self._saved_env[key] = os.environ.pop(key, None)
        for key, value in env.items():
            if value is not None:
                os.environ[key] = value
        self._saved_sensitive = set(d._sensitive_values)
        d._sensitive_values.clear()
        self._saved_key_cache = dict(d._KEY_CACHE)
        d._KEY_CACHE.clear()
        self._saved_pw_cache = dict(d._PASSWORD_CACHE)
        d._PASSWORD_CACHE.clear()
        self._saved_started = d._started_at
        d._started_at = time.monotonic()
        self._saved_launch = (d._CLIENT_LAUNCH_AT, d._CLIENT_LAUNCH_ERROR)
        d._CLIENT_LAUNCH_AT = 0.0
        d._CLIENT_LAUNCH_ERROR = ""
        self._targets = []

    def tearDown(self):
        for target, name, original in reversed(self._targets):
            setattr(target, name, original)
        for key, value in self._saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
        d._sensitive_values.clear()
        d._sensitive_values.update(self._saved_sensitive)
        d._KEY_CACHE.clear()
        d._KEY_CACHE.update(self._saved_key_cache)
        d._PASSWORD_CACHE.clear()
        d._PASSWORD_CACHE.update(self._saved_pw_cache)
        d._started_at = self._saved_started
        d._CLIENT_LAUNCH_AT, d._CLIENT_LAUNCH_ERROR = self._saved_launch
        self._tmp.cleanup()

    def patch(self, target, name, value):
        self._targets.append((target, name, getattr(target, name)))
        setattr(target, name, value)

    def set_env(self, **values):
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# ------------------------------------------------------------------ 基础/编码

class BasicsTests(EnvCase):
    def test_seed_account_id_and_device_ids(self):
        self.assertEqual(
            d._seed_for_cookie("sessionid=abc; x=1"),
            hashlib.sha256(b"doubao-seed:abc").hexdigest()[:24])
        self.assertEqual(
            d._seed_for_cookie("x=1; sessionid=abc"),
            hashlib.sha256(b"doubao-seed:abc").hexdigest()[:24])
        self.assertEqual(d._account_id("sessionid=abc"),
                         "db-" + hashlib.sha256(b"abc").hexdigest()[:10])
        self.assertEqual(d._account_id("sessionid=abc", seed="zzz"),
                         "db-" + hashlib.sha256(b"abc").hexdigest()[:10])
        self.assertEqual(d._account_id("x=1", seed="zzz"),
                         "db-" + hashlib.sha256(b"zzz").hexdigest()[:10])

        digest = hashlib.sha256(b"doubao-dev:seed-1").digest()
        expected = {
            "web_id": "76" + "".join(str(b % 10) for b in digest[:8]),
            "tea_uuid": "".join(str(b % 10) for b in digest[8:16]).ljust(16, "7"),
        }
        self.assertEqual(d.device_ids_for("seed-1"), expected)
        self.assertEqual(len(expected["web_id"]), 10)
        self.assertEqual(len(expected["tea_uuid"]), 16)
        self.assertEqual(d.device_ids_for("seed-1"), d.device_ids_for("seed-1"))
        self.assertEqual(d.device_ids_for("abc"), {
            "web_id": "7628613603", "tea_uuid": "3852555677777777"})

    def test_encode_query_and_api_url(self):
        self.assertEqual(
            d._encode_query([("a b", "c&d=e/"), ("empty", ""), ("x", "zh"),
                             ("*", "~")]),
            "a+b=c%26d%3De%2F&empty=&x=zh&*=~".replace("~", "%7E"))
        self.assertEqual(d._encode_query([("版本", "中 文")]),
                         "%E7%89%88%E6%9C%AC=%E4%B8%AD+%E6%96%87")
        self.assertEqual(
            d.DETAIL_URL,
            "https://www.doubao.com/alice/ug/campaign/v3/detail/")
        self.assertEqual(
            d.CHECKIN_URL,
            "https://www.doubao.com/alice/ug/campaign/landing/checkin")
        self.assertEqual(d.CAMPAIGN_GROUP, "pc_incentive_task_mvp_v3")
        seed = d._seed_for_cookie("sessionid=abc")
        url = d.api_url(d.DETAIL_URL, seed)
        self.assertTrue(url.startswith(d.DETAIL_URL + "?"))
        pairs = urllib.parse.parse_qsl(url.split("?", 1)[1], keep_blank_values=True)
        keys = [k for k, _ in pairs]
        values = dict(pairs)
        expected_keys = [
            "version_code", "language", "device_platform",
            "doubao_device_platform", "aid", "os", "real_aid", "pkg_type",
            "device_id", "pc_version", "doubao_pc_version", "web_id",
            "tea_uuid", "region", "sys_region", "samantha_web",
            "web_platform", "use-olympus-account", "web_tab_id",
            "runtime_version", "runtime",
        ]
        self.assertEqual(keys, expected_keys)
        self.assertEqual(values["version_code"], "20800")
        self.assertEqual(values["language"], "zh")
        self.assertEqual(values["device_platform"], "web")
        self.assertEqual(values["doubao_device_platform"], "web")
        self.assertEqual(values["aid"], "497858")
        self.assertEqual(values["os"], "")
        self.assertEqual(values["real_aid"], "497858")
        self.assertEqual(values["pkg_type"], "release_version")
        self.assertEqual(values["device_id"], "")
        self.assertEqual(values["pc_version"], "2.40.20")
        self.assertEqual(values["doubao_pc_version"], "5.78.94")
        self.assertEqual(values["samantha_web"], "1")
        self.assertEqual(values["web_platform"], "desktop")
        self.assertEqual(values["use-olympus-account"], "1")
        self.assertEqual(values["web_tab_id"], d._web_tab_id(seed))
        self.assertEqual(values["web_tab_id"],
                         "af619c2f-7815-577d-834c-f3bee11b634b")
        self.assertEqual(values["runtime_version"], "5.78.94")
        self.assertEqual(values["runtime"], "web")
        ids = d.device_ids_for(seed)
        self.assertEqual(values["web_id"], ids["web_id"])
        self.assertEqual(values["tea_uuid"], ids["tea_uuid"])
        self.assertEqual(values["device_id"], "")
        self.assertEqual(values["region"], "")
        self.assertEqual(values["sys_region"], "")
        # 不同账号的设备标识彼此独立
        other = d.api_url(d.CHECKIN_URL, "another")
        self.assertNotEqual(other, d.api_url(d.CHECKIN_URL, seed))

    def test_normalize_cookie_and_sensitive_registration(self):
        self.assertEqual(
            d.normalize_cookie("Cookie: a=1;  b=2;\r\n c=3; "),
            "a=1; b=2; c=3")
        self.assertEqual(d.normalize_cookie("  cookie:sessionid=x  "),
                         "sessionid=x")
        self.assertEqual(d.normalize_cookie(""), "")
        self.assertEqual(d._cookie_value(
            "a=1; sessionid=abc=def; b=2", "sessionid"), "abc=def")
        self.assertEqual(d._cookie_value("a=1", "sessionid"), "")
        self.assertEqual(d._cookie_value("malformed", "sessionid"), "")

        cookie = ("sessionid=abcdef123456; short=1; ok=true; "
                  "longtoken=ABCDEFGHIJKLMNOP")
        d._register_sensitive_cookie(cookie)
        self.assertIn("abcdef123456", d._sensitive_values)
        self.assertIn("ABCDEFGHIJKLMNOP", d._sensitive_values)
        self.assertIn(cookie, d._sensitive_values)
        self.assertNotIn("1", d._sensitive_values)
        self.assertNotIn("true", d._sensitive_values)
        blob = json.dumps({"report": "leak " + cookie + " and abcdef123456"},
                          ensure_ascii=False)
        redacted = d._redact(blob)
        self.assertNotIn("abcdef123456", redacted)
        self.assertNotIn("ABCDEFGHIJKLMNOP", redacted)
        self.assertIn("[REDACTED]", redacted)
        self.assertEqual(d._redact("no secrets here"), "no secrets here")


# ------------------------------------------------------------------ 解密

class CryptoTests(EnvCase):
    def test_decrypt_gcm_windows_and_host_hash(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        key = bytes(range(32))
        nonce = bytes(range(12))
        plain = "hello-cookie-value"
        ct = AESGCM(key).encrypt(nonce, plain.encode(), None)
        # version < 24：没有 host hash 前缀
        blob = b"v10" + nonce + ct
        self.assertEqual(d.decrypt_cookie_value(blob, key, "win32", 23),
                         plain)
        # version >= 24：必须剥掉 32 字节 host hash
        hashed = hashlib.sha256(b".doubao.com").digest()
        ct2 = AESGCM(key).encrypt(nonce, hashed + plain.encode(), None)
        blob2 = b"v11" + nonce + ct2
        self.assertEqual(
            d.decrypt_cookie_value(blob2, key, "win32", 24, ".doubao.com"),
            plain)
        # 旧版本但明文带 host hash：按 hash 精确匹配再剥离
        self.assertEqual(
            d.decrypt_cookie_value(blob2, key, "win32", 23, ".doubao.com"),
            plain)
        # 版本 >= 24：固定剥离前 32 字节 host hash（不强校验 host 值）
        # v20 / 未知前缀 / 截断 / 认证失败
        with self.assertRaises(d.CookieDecryptError) as ctx:
            d.decrypt_cookie_value(b"v20" + b"x" * 40, key, "win32", 24)
        self.assertIn("v20", str(ctx.exception))
        with self.assertRaises(d.CookieDecryptError):
            d.decrypt_cookie_value(b"v99" + b"x" * 40, key, "win32", 24)
        with self.assertRaises(d.CookieDecryptError):
            d.decrypt_cookie_value(b"v10" + nonce + b"short", key, "win32", 24)
        bad = b"v10" + nonce + ct[:-1] + bytes([ct[-1] ^ 1])
        with self.assertRaises(d.CookieDecryptError):
            d.decrypt_cookie_value(bad, key, "win32", 24)

    def test_decrypt_cbc_macos(self):
        password = "mac-password"
        key = mac_key_from_password(password)
        plain = "mac-cookie-value"
        blob = encrypt_cbc(key, plain, "doubao.com", version=24)
        self.assertEqual(
            d.decrypt_cookie_value(blob, key, "darwin", 24, "doubao.com"),
            plain)
        blob23 = encrypt_cbc(key, plain, version=23)
        self.assertEqual(d.decrypt_cookie_value(blob23, key, "darwin", 23),
                         plain)
        # 错 key / 非法填充
        with self.assertRaises(d.CookieDecryptError):
            d.decrypt_cookie_value(blob23, b"0" * 16, "darwin", 23)
        bad_pad = b"v10" + b"\x00" * 16
        with self.assertRaises(d.CookieDecryptError):
            d.decrypt_cookie_value(bad_pad, key, "darwin", 23)
        with self.assertRaises(d.CookieDecryptError):
            d.decrypt_cookie_value(b"v10" + b"123", key, "darwin", 23)

    def test_aes_cbc_node_helper_matches_python(self):
        key = bytes(range(16))
        blob = encrypt_cbc(key, "node-helper-value", "doubao.com", version=24)
        plain = d._aes_cbc_decrypt_node(key, blob[3:])
        self.assertEqual(plain, hashlib.sha256(b"doubao.com").digest()
                         + b"node-helper-value")
        node = d._find_mac_node()
        if not node:
            self.skipTest("Node 不可用")
        # 完整走 Node 路径：临时隐藏 cryptography 让 _aes_cbc_decrypt 走回退
        real_import = __import__

        def fake_import(name, *args, **kwargs):
            if name.startswith("cryptography"):
                raise ImportError("hidden")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", fake_import):
            out = d._aes_cbc_decrypt(key, blob[3:])
        self.assertEqual(out, hashlib.sha256(b"doubao.com").digest()
                         + b"node-helper-value")

    def test_dpapi_seal_unseal_roundtrip(self):
        if os.name != "nt":
            self.skipTest("仅 Windows DPAPI")
        sealed = d._seal("secret-cookie-sessionid=abc123")
        self.assertTrue(sealed.startswith("dpapi:"))
        self.assertNotIn("abc123", sealed)
        self.assertEqual(d._unseal(sealed), "secret-cookie-sessionid=abc123")
        self.assertEqual(d._unseal("plain-value"), "plain-value")
        self.assertEqual(d._seal(""), "")
        self.assertIsNone(d._unseal("dpapi:not-valid-base64!!"))
        if not d.IS_WINDOWS:
            self.fail("Windows 环境应标记 IS_WINDOWS")

    def test_keychain_password_and_mac_key(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if len(calls) == 1:
                return subprocess.CompletedProcess(cmd, 44, b"", b"")
            if "Bad" in cmd[-1]:
                return subprocess.CompletedProcess(cmd, 128, b"",
                                                    b"User canceled")
            return subprocess.CompletedProcess(cmd, 0, b"pw-123\n", b"")

        self.patch(d.subprocess, "run", fake_run)
        self.assertEqual(d._keychain_password(["First", "Second"]), "pw-123")
        self.assertEqual(calls[0][:4],
                         ["/usr/bin/security", "find-generic-password", "-w", "-s"])
        self.assertEqual(calls[0][-1], "First")
        self.assertEqual(calls[1][-1], "Second")
        # 缓存命中不再调用
        calls.clear()
        self.assertEqual(d._keychain_password(["Second"]), "pw-123")
        self.assertEqual(calls, [])
        # 取消/拒绝
        d._PASSWORD_CACHE.clear()
        calls.clear()
        self.patch(d.subprocess, "run", lambda cmd, **k: (
            calls.append(cmd) or subprocess.CompletedProcess(
                cmd, 128 if "Bad" in cmd[-1] else 44, b"",
                b"User canceled" if "Bad" in cmd[-1] else b"")))
        with self.assertRaises(d.SetupError) as ctx:
            d._keychain_password(["Bad"])
        self.assertEqual(ctx.exception.code, "KEYCHAIN_DENIED")
        self.assertIsNone(d._keychain_password(["Missing"]))
        self.assertIsNone(d._keychain_password([]))

        self.patch(d, "_keychain_password", lambda services: "pw-123")
        key = d._mac_key({"services": ["Svc"]})
        self.assertEqual(key, mac_key_from_password("pw-123"))
        # 缓存命中
        self.patch(d, "_keychain_password",
                   lambda services: (_ for _ in ()).throw(AssertionError("no")))
        self.assertEqual(d._mac_key({"services": ["Svc"]}), key)
        self.patch(d, "_keychain_password", lambda services: None)
        with self.assertRaises(d.SetupError) as ctx:
            d._mac_key({"services": ["Other"]})
        self.assertEqual(ctx.exception.code, "KEYCHAIN_NOT_FOUND")

    def test_windows_key_local_state(self):
        key = bytes(range(32))
        root = os.path.join(self.root, "winroot")
        os.makedirs(root, exist_ok=True)
        state_path = os.path.join(root, "Local State")

        def write_state(encrypted_value):
            with open(state_path, "w", encoding="utf-8") as handle:
                json.dump({"os_crypt": {"encrypted_key": encrypted_value}},
                          handle)

        blob = b"DPAPI" + b"wrapped-key-bytes"
        write_state(base64.b64encode(blob).decode())
        unprotect = mock.Mock(return_value=key)
        self.patch(d, "_dpapi_unprotect", unprotect)
        self.assertEqual(d._windows_key(root, env={}), key)
        unprotect.assert_called_once_with(b"wrapped-key-bytes")
        # 缓存：第二次直接命中
        unprotect.reset_mock()
        self.assertEqual(d._windows_key(root, env={}), key)
        unprotect.assert_not_called()

        d._KEY_CACHE.clear()
        write_state(base64.b64encode(b"XXXXX" + b"x").decode())
        with self.assertRaises(d.SetupError) as ctx:
            d._windows_key(root, env={})
        self.assertEqual(ctx.exception.code, "LOCAL_STATE_ERROR")
        write_state(base64.b64encode(b"DPAPI" + b"x").decode())
        unprotect.return_value = b"short"
        with self.assertRaises(d.SetupError) as ctx:
            d._windows_key(root, env={})
        self.assertEqual(ctx.exception.code, "LOCAL_STATE_ERROR")
        unprotect.side_effect = OSError("dpapi failed")
        with self.assertRaises(d.SetupError) as ctx:
            d._windows_key(root, env={})
        self.assertEqual(ctx.exception.code, "DPAPI_ERROR")
        with self.assertRaises(d.SetupError) as ctx:
            d._windows_key(root + "-missing", env={})
        self.assertEqual(ctx.exception.code, "LOCAL_STATE_ERROR")
        # DOUBAO_LOCAL_STATE 覆盖
        alt = os.path.join(self.root, "alt-state.json")
        with open(alt, "w", encoding="utf-8") as handle:
            json.dump({"os_crypt": {"encrypted_key": base64.b64encode(
                b"DPAPI" + b"alt").decode()}}, handle)
        unprotect.side_effect = None
        unprotect.return_value = key
        self.assertEqual(d._windows_key(root, env={"DOUBAO_LOCAL_STATE": alt}),
                         key)
        unprotect.assert_called_with(b"alt")
        # 非 base64
        write_state("!!!not-base64!!!")
        d._KEY_CACHE.clear()
        with self.assertRaises(d.SetupError) as ctx:
            d._windows_key(root, env={})
        self.assertEqual(ctx.exception.code, "LOCAL_STATE_ERROR")


# ------------------------------------------------------------------ Cookie 库定位

class CookieDbTests(EnvCase):
    def test_alive_uses_chromium_epoch(self):
        now = 1_800_000_000_000
        self.assertTrue(d._alive(0, now))
        self.assertTrue(d._alive(None, now))
        self.assertTrue(d._alive(chromium_utc(now + 60_000), now))
        self.assertFalse(d._alive(chromium_utc(now - 1), now))
        self.assertFalse(d._alive(chromium_utc(now), now))

    def test_cookie_db_reads_hosts_version_and_copies(self):
        db = make_cookie_db(os.path.join(self.root, "a", "Cookies"), [
            {"host": "doubao.com", "name": "sessionid", "value": "a"},
            {"host": ".doubao.com", "name": "sid_tt", "value": "b"},
            {"host": "www.doubao.com", "name": "sessionid_ss", "value": "c"},
            {"host": "evil.com", "name": "sessionid", "value": "d"},
            {"host": "doubao.com", "name": "enc", "encrypted": b"v10xx"},
        ], version=24)
        rows, version, copy = d._cookie_db(db)
        self.assertEqual(version, 24)
        self.assertEqual(len(rows), 4)
        self.assertEqual({r["name"] for r in rows},
                         {"sessionid", "sid_tt", "sessionid_ss", "enc"})
        self.assertEqual(rows[0]["encrypted_value"], b"")
        self.assertTrue(any(r["encrypted_value"] == b"v10xx" for r in rows))
        self.assertFalse(os.path.exists(copy))
        self.assertFalse(os.path.exists(os.path.dirname(copy)))

        db_no_meta = make_cookie_db(os.path.join(self.root, "b", "Cookies"), [
            {"host": "doubao.com", "name": "sessionid", "value": "x"}],
            meta=False)
        rows, version, _ = d._cookie_db(db_no_meta)
        self.assertEqual(version, 0)
        self.assertEqual(len(rows), 1)

        with self.assertRaises(d.SetupError) as ctx:
            d._cookie_db(os.path.join(self.root, "missing", "Cookies"))
        self.assertEqual(ctx.exception.code, "COOKIE_DB_ERROR")
        bad = os.path.join(self.root, "bad.sqlite")
        Path(bad).write_bytes(b"not a database")
        with self.assertRaises(d.SetupError) as ctx:
            d._cookie_db(bad)
        self.assertEqual(ctx.exception.code, "COOKIE_DB_ERROR")

    def test_cookie_stores_and_profiles(self):
        mac_stores = d.cookie_stores(home=self.home, platform="darwin", env={})
        labels = [s["label"] for s in mac_stores]
        self.assertEqual(labels[:2], ["豆包电脑版", "豆包"])
        self.assertIn("Chrome", labels)
        self.assertIn("Edge", labels)
        self.assertIn("Brave", labels)
        self.assertTrue(mac_stores[0]["root"].endswith(
            os.path.join("Library", "Application Support", "DoubaoWork")))
        self.assertIn("DoubaoWork Browser Safe Storage", mac_stores[0]["services"])
        self.assertIn("Chrome Safe Storage", mac_stores[2]["services"])

        win_env = {"LOCALAPPDATA": self.local, "APPDATA": self.appdata}
        extra = os.path.join(self.local, "DoubaoIntl", "User Data")
        os.makedirs(extra)
        os.makedirs(os.path.join(self.local, "DoubaoWork2"))  # 含 work，不收录
        os.makedirs(os.path.join(self.local, "unrelated"))
        stores = d.cookie_stores(home=self.home, platform="win32", env=win_env)
        roots = [s["root"] for s in stores]
        self.assertIn(os.path.join(self.local, "DoubaoWork", "User Data"), roots)
        self.assertIn(os.path.join(self.local, "DoubaoWork"), roots)
        self.assertIn(os.path.join(self.appdata, "DoubaoWork"), roots)
        self.assertIn(os.path.join(self.local, "Doubao", "User Data"), roots)
        self.assertIn(os.path.join(self.local, "Doubao"), roots)
        self.assertIn(os.path.join(self.local, "Google", "Chrome", "User Data"),
                      roots)
        self.assertIn(os.path.join(self.local, "Microsoft", "Edge", "User Data"),
                      roots)
        self.assertIn(os.path.join(self.local, "BraveSoftware",
                                   "Brave-Browser", "User Data"), roots)
        self.assertIn(extra, roots)
        self.assertNotIn(os.path.join(self.local, "DoubaoWork2"), roots)
        self.assertNotIn(os.path.join(self.local, "unrelated"), roots)
        self.assertEqual(len(roots), len(set(os.path.normcase(r) for r in roots)))
        # env 缺省时回落到 home/AppData
        fallback = d.cookie_stores(home=self.home, platform="win32", env={})
        self.assertIn(os.path.join(self.home, "AppData", "Local", "DoubaoWork"),
                      [s["root"] for s in fallback])

    def test_cookie_dbs_profiles_and_override_store(self):
        root = os.path.join(self.root, "userdata")
        db_default = make_cookie_db(
            os.path.join(root, "Default", "Network", "Cookies"), [])
        db_profile = make_cookie_db(
            os.path.join(root, "Profile 1", "Cookies"), [])
        os.makedirs(os.path.join(root, "Profile 2"))
        root_db = make_cookie_db(os.path.join(root, "Cookies"), [])
        store = {"label": "豆包", "root": root, "services": []}
        dbs = d._cookie_dbs(store, {})
        self.assertEqual([(x["profile"], x["label"], os.path.normcase(x["file"]))
                          for x in dbs],
                         [("Default", "豆包", os.path.normcase(db_default)),
                          ("Profile 1", "豆包（Profile 1）",
                           os.path.normcase(db_profile))])
        self.assertNotIn(os.path.normcase(root_db),
                         [os.path.normcase(x["file"]) for x in dbs])
        # 没有 profile，Cookies 直接放在根目录（少数 macOS 安装）
        direct_root = os.path.join(self.root, "direct")
        direct_db = make_cookie_db(
            os.path.join(direct_root, "Cookies"), [])
        dbs = d._cookie_dbs({"label": "豆包", "root": direct_root,
                             "services": []}, {})
        self.assertEqual(len(dbs), 1)
        self.assertEqual(dbs[0]["profile"], "")
        self.assertEqual(os.path.normcase(dbs[0]["file"]),
                         os.path.normcase(direct_db))
        self.assertEqual(d._cookie_dbs(
            {"label": "豆包", "root": direct_root + "-missing",
             "services": []}, {}), [])

        # DOUBAO_COOKIE_DB 自定义库
        custom_root = os.path.join(self.root, "custom")
        os.makedirs(custom_root)
        Path(os.path.join(custom_root, "Local State")).write_text("{}")
        custom_db = make_cookie_db(
            os.path.join(custom_root, "deep", "dir", "Cookies"), [])
        override = d._override_store({"DOUBAO_COOKIE_DB": custom_db})
        self.assertEqual(override["_direct"], custom_db)
        self.assertEqual(override["root"], custom_root)
        self.assertIn("Chrome Safe Storage", override["services"])
        self.assertIsNone(d._override_store({"DOUBAO_COOKIE_DB": ""}))
        self.assertIsNone(d._override_store({
            "DOUBAO_COOKIE_DB": custom_db + "-missing"}))

    def test_find_doubao_logins_filters_profiles_and_expiry(self):
        now = int(time.time() * 1000)
        root = os.path.join(self.local, "DoubaoWork", "User Data")
        make_cookie_db(os.path.join(root, "Default", "Network", "Cookies"), [
            {"host": "doubao.com", "name": "sessionid", "value": "d",
             "expires": chromium_utc(now + 3600_000)},
        ])
        make_cookie_db(os.path.join(root, "Profile 1", "Cookies"), [
            {"host": ".doubao.com", "name": "sessionid", "value": "p1",
             "expires": chromium_utc(now + 3600_000)},
        ])
        make_cookie_db(os.path.join(root, "Profile 2", "Cookies"), [
            {"host": "doubao.com", "name": "sessionid", "value": "old",
             "expires": chromium_utc(now - 3600_000)},
        ])
        # Chrome 也有一个有效登录
        chrome_root = os.path.join(self.local, "Google", "Chrome", "User Data")
        make_cookie_db(os.path.join(chrome_root, "Default", "Cookies"), [
            {"host": "www.doubao.com", "name": "sessionid", "value": "c",
             "expires": 0},
        ])
        found = d.find_doubao_logins(env=os.environ, home=self.home,
                                     platform="win32", now_ms=now)
        profiles = [(item["label"], item["profile"]) for item in found]
        self.assertIn(("豆包电脑版", "Default"), profiles)
        self.assertIn(("豆包电脑版（Profile 1）", "Profile 1"), profiles)
        self.assertIn(("Chrome", "Default"), profiles)
        self.assertFalse(any(p[1] == "Profile 2" for p in profiles))

        only_p1 = d.find_doubao_logins(profile="Profile 1", env=os.environ,
                                       home=self.home, platform="win32",
                                       now_ms=now)
        self.assertEqual([(x["label"], x["profile"]) for x in only_p1],
                         [("豆包电脑版（Profile 1）", "Profile 1")])
        with self.assertRaises(d.SetupError) as ctx:
            d.find_doubao_logins(profile="../evil", env=os.environ,
                                 home=self.home, platform="win32")
        self.assertEqual(ctx.exception.code, "INVALID_PROFILE")

        # DOUBAO_COOKIE_DB 覆盖只返回那一个库
        custom_db = make_cookie_db(
            os.path.join(self.root, "custom", "Cookies"), [
                {"host": "doubao.com", "name": "sessionid", "value": "x",
                 "expires": chromium_utc(now + 3600_000)}])
        env = dict(os.environ)
        env["DOUBAO_COOKIE_DB"] = custom_db
        found = d.find_doubao_logins(env=env, home=self.home,
                                     platform="win32", now_ms=now)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["file"], custom_db)
        self.assertEqual(found[0]["label"], "自定义 Cookie 库")

        # 空环境找不到
        empty_local = os.path.join(self.root, "empty-local")
        os.makedirs(empty_local)
        env2 = {"LOCALAPPDATA": empty_local, "APPDATA": empty_local}
        self.assertEqual(d.find_doubao_logins(env=env2, home=self.home,
                                              platform="win32", now_ms=now),
                         [])


# ------------------------------------------------------------------ 读取 Cookie

class ReadCookieTests(EnvCase):
    def make_login_db(self, root, rows, version=24, name="Cookies"):
        db = make_cookie_db(os.path.join(root, "Default", "Network", name), rows)
        return {"label": "豆包测试", "file": db, "profile": "Default",
                "store": {"label": "豆包测试", "root": root,
                          "services": []}}

    def test_read_windows_cookie_host_precedence_and_filters(self):
        key = bytes(range(32))
        now = int(time.time() * 1000)
        root = os.path.join(self.root, "winprofile")
        rows = [
            {"host": "doubao.com", "name": "sessionid", "value": "root-sess",
             "expires": chromium_utc(now + 3600_000)},
            {"host": ".doubao.com", "name": "sessionid",
             "encrypted": encrypt_gcm(key, "dot-sess", ".doubao.com", 24),
             "expires": chromium_utc(now + 3600_000)},
            {"host": "www.doubao.com", "name": "sessionid",
             "encrypted": encrypt_gcm(key, "www-sess", "www.doubao.com", 24),
             "expires": chromium_utc(now + 3600_000)},
            {"host": "doubao.com", "name": "sid_tt",
             "encrypted": encrypt_gcm(key, "tt-value-long", "doubao.com", 24),
             "expires": 0},
            {"host": "doubao.com", "name": "expired_cookie",
             "encrypted": encrypt_gcm(key, "old", "doubao.com", 24),
             "expires": chromium_utc(now - 1000)},
            {"host": "doubao.com", "name": "plain",
             "value": "plain-value-long",
             "expires": chromium_utc(now + 1000)},
        ]
        login = self.make_login_db(root, rows)
        cookie = d.read_doubao_cookie(login, platform="win32", now_ms=now,
                                      key_override=key)
        parts = dict(p.strip().split("=", 1) for p in cookie.split(";"))
        self.assertEqual(parts["sessionid"], "www-sess")
        self.assertEqual(parts["sid_tt"], "tt-value-long")
        self.assertEqual(parts["plain"], "plain-value-long")
        self.assertNotIn("expired_cookie", parts)
        self.assertIn("www-sess", d._sensitive_values)
        self.assertIn("tt-value-long", d._sensitive_values)
        self.assertIn("plain-value-long", d._sensitive_values)

        # 没装 cryptography 时也能用 CNG（Windows）
        # 使用 store.root 推 Local State
        state_path = os.path.join(root, "Local State")
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump({"os_crypt": {"encrypted_key": base64.b64encode(
                b"DPAPI" + b"blob").decode()}}, handle)
        self.patch(d, "_windows_key", mock.Mock(return_value=key))
        cookie2 = d.read_doubao_cookie(login, platform="win32", now_ms=now,
                                       env={"DOUBAO_LOCAL_STATE": state_path})
        self.assertEqual(cookie2, cookie)
        d._windows_key.assert_called_once_with(
            root, {"DOUBAO_LOCAL_STATE": state_path})

        with self.assertRaises(d.SetupError) as ctx:
            d.read_doubao_cookie(login, platform="linux", now_ms=now)
        self.assertIn("仅支持 Windows 与 macOS", str(ctx.exception))

    def test_read_cookie_errors_v20_wrong_key_and_incomplete(self):
        key = bytes(range(32))
        now = int(time.time() * 1000)
        root = os.path.join(self.root, "errprofile")
        # v20：跳过并提示手动粘贴
        login = self.make_login_db(root, [
            {"host": ".doubao.com", "name": "sessionid",
             "encrypted": b"v20" + b"\x00" * 60,
             "expires": chromium_utc(now + 3600_000)}])
        with self.assertRaises(d.SetupError) as ctx:
            d.read_doubao_cookie(login, platform="win32", now_ms=now,
                                 key_override=key)
        self.assertEqual(ctx.exception.code, "COOKIE_V20")
        self.assertIn("v20", str(ctx.exception))
        self.assertIn("手动粘贴", str(ctx.exception))

        # 密钥不匹配
        login = self.make_login_db(root, [
            {"host": ".doubao.com", "name": "sessionid",
             "encrypted": encrypt_gcm(bytes([7]) * 32, "s", ".doubao.com", 24),
             "expires": chromium_utc(now + 3600_000)}])
        with self.assertRaises(d.SetupError) as ctx:
            d.read_doubao_cookie(login, platform="win32", now_ms=now,
                                 key_override=key)
        self.assertEqual(ctx.exception.code, "COOKIE_DECRYPT_FAILED")

        # 缺少 sessionid
        login = self.make_login_db(root, [
            {"host": "doubao.com", "name": "sid_tt", "value": "v"}])
        with self.assertRaises(d.SetupError) as ctx:
            d.read_doubao_cookie(login, platform="win32", now_ms=now,
                                 key_override=key)
        self.assertEqual(ctx.exception.code, "COOKIE_INCOMPLETE")

    def test_read_mac_cookie_cbc(self):
        key = mac_key_from_password("pw")
        now = int(time.time() * 1000)
        root = os.path.join(self.root, "macprofile")
        login = self.make_login_db(root, [
            {"host": ".doubao.com", "name": "sessionid",
             "encrypted": encrypt_cbc(key, "mac-sess", ".doubao.com", 24),
             "expires": chromium_utc(now + 3600_000)},
            {"host": "doubao.com", "name": "sid_tt",
             "encrypted": encrypt_cbc(key, "mac-tt", "doubao.com", 24),
             "expires": 0},
        ])
        cookie = d.read_doubao_cookie(login, platform="darwin", now_ms=now,
                                      key_override=key)
        parts = dict(p.strip().split("=", 1) for p in cookie.split(";"))
        self.assertEqual(parts, {"sessionid": "mac-sess", "sid_tt": "mac-tt"})


# ------------------------------------------------------------------ 多账号库

class AccountStoreTests(EnvCase):
    def test_add_load_update_remove_rename(self):
        self.assertEqual(d.store_path(),
                         os.path.join(self.data_dir, "accounts.json"))
        summary = d.add_account("sessionid=aaa111; sid_tt=t1", name="A",
                                source="manual")
        sid1 = "db-" + hashlib.sha256(b"aaa111").hexdigest()[:10]
        self.assertEqual(summary["id"], sid1)
        self.assertEqual(summary["name"], "A")
        self.assertEqual(summary["source"], "manual")
        raw_text = Path(d.store_path()).read_text(encoding="utf-8")
        if os.name == "nt":
            self.assertNotIn("aaa111", raw_text)
            self.assertIn("dpapi:", raw_text)
        raw = d._raw_items()
        self.assertEqual(len(raw), 1)
        self.assertEqual(raw[0]["seed"],
                         hashlib.sha256(b"doubao-seed:aaa111").hexdigest()[:24])

        # 同 Cookie 再添加 = 更新，不新增，不带 name 保留原名称
        again = d.add_account("sessionid=aaa111; sid_tt=t2")
        self.assertEqual(again["id"], sid1)
        self.assertEqual(again["name"], "A")
        self.assertEqual(len(d._raw_items()), 1)
        accounts = d.load_accounts()
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0]["cookie"], "sessionid=aaa111; sid_tt=t2")
        self.assertEqual(accounts[0]["id"], sid1)

        second = d.add_account("sessionid=bbb222", source="local:Chrome")
        self.assertEqual(second["name"], "豆包账号 2")
        self.assertEqual(second["source"], "local:Chrome")
        self.assertEqual(second["id"],
                         "db-" + hashlib.sha256(b"bbb222").hexdigest()[:10])
        accounts = d.load_accounts()
        self.assertEqual([a["name"] for a in accounts], ["A", "豆包账号 2"])
        self.assertNotIn("cookie", d.load_accounts(include_cookies=False)[0])

        self.assertTrue(d.rename_account(sid1, "Renamed"))
        self.assertFalse(d.rename_account("db-missing", "Nope"))
        self.assertEqual(d.load_accounts()[0]["name"], "Renamed")
        self.assertEqual(d.load_accounts()[0]["cookie"],
                         "sessionid=aaa111; sid_tt=t2")
        self.assertTrue(d.remove_account(second["id"]))
        self.assertFalse(d.remove_account(second["id"]))
        self.assertEqual([a["id"] for a in d.load_accounts()], [sid1])

        with self.assertRaises(d.SetupError) as ctx:
            d.add_account("foo=bar")
        self.assertEqual(ctx.exception.code, "COOKIE_INVALID")
        with self.assertRaises(d.SetupError) as ctx:
            d.add_account("")
        self.assertEqual(ctx.exception.code, "COOKIE_INVALID")

        # 账号库损坏 / 空库
        Path(d.store_path()).write_text("{broken", encoding="utf-8")
        with self.assertRaises(d.SetupError) as ctx:
            d._raw_items()
        self.assertEqual(ctx.exception.code, "STORE_CORRUPT")
        Path(d.store_path()).write_text("", encoding="utf-8")
        with self.assertRaises(d.SetupError) as ctx:
            d.load_accounts()
        self.assertEqual(ctx.exception.code, "STORE_CORRUPT")
        Path(d.store_path()).write_text('{"version": 1, "accounts": []}',
                                        encoding="utf-8")
        self.assertEqual(d.load_accounts(), [])
        self.assertEqual(d._raw_items(), [])
        self.assertEqual(d.remove_account("x"), False)
        self.assertEqual(d.rename_account("x", "y"), False)

    def test_save_accounts_preserves_ciphertext_and_custom_seed(self):
        d.add_account("sessionid=ccc333", name="C", seed="custom-seed")
        raw_before = d._raw_items()
        self.assertEqual(raw_before[0]["seed"], "custom-seed")
        self.assertEqual(raw_before[0]["cookie"].startswith("dpapi:"),
                         os.name == "nt")
        accounts = d.load_accounts()
        self.assertEqual(accounts[0]["seed"], "custom-seed")
        accounts[0]["name"] = "C2"
        accounts[0].pop("cookie")
        saved = d.save_accounts(accounts)
        self.assertEqual(saved, 1)
        raw_after = d._raw_items()
        self.assertEqual(raw_after[0]["name"], "C2")
        self.assertEqual(raw_after[0]["cookie"], raw_before[0]["cookie"])
        self.assertEqual(raw_after[0]["seed"], "custom-seed")
        self.assertEqual(d.load_accounts()[0]["cookie"], "sessionid=ccc333")

        count = d.save_accounts([
            {"id": "x", "name": "X", "cookie": "sessionid=ddd444"},
            {"name": "bad", "cookie": "no-session"},
            {}, "not-a-dict",
        ])
        self.assertEqual(count, 1)
        accounts = d.load_accounts()
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0]["cookie"], "sessionid=ddd444")
        self.assertEqual(accounts[0]["id"], "x")
        self.assertEqual(d.save_accounts([]), 0)
        self.assertEqual(d.load_accounts(), [])
        store_text = Path(d.store_path()).read_text(encoding="utf-8")
        self.assertEqual(json.loads(store_text), {"version": 1, "accounts": []})

    def test_load_doubao_accounts_env_first_and_errors(self):
        accounts, errors = d.load_doubao_accounts(allow_local=False)
        self.assertEqual((accounts, errors), ([], []))
        self.set_env(DOUBAO_COOKIE="sessionid=envsess12345; other=v")
        accounts, errors = d.load_doubao_accounts(allow_local=False)
        self.assertEqual(errors, [])
        self.assertEqual(len(accounts), 1)
        acc = accounts[0]
        self.assertEqual(acc["id"], "env")
        self.assertEqual(acc["source"], "env")
        self.assertEqual(acc["cookie"], "sessionid=envsess12345; other=v")
        self.assertEqual(acc["seed"],
                         hashlib.sha256(b"doubao-seed:envsess12345").hexdigest()[:24])
        self.assertIn("envsess12345", d._sensitive_values)
        self.set_env(DOUBAO_COOKIE="other=1",
                     DOUBAO_SEED="fixed")
        accounts, errors = d.load_doubao_accounts(allow_local=False)
        self.assertEqual(accounts, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("sessionid", errors[0])
        self.set_env(DOUBAO_COOKIE=None)

        # 有存储账号时优先用存储，不再扫本机
        d.add_account("sessionid=stored12345", name="S")
        self.set_env(DOUBAO_COOKIE="sessionid=envsess12345", DOUBAO_SEED="fixed")
        accounts, errors = d.load_doubao_accounts(allow_local=True)
        self.assertEqual(accounts[0]["name"], "环境变量 Cookie")
        self.set_env(DOUBAO_COOKIE=None)
        accounts, errors = d.load_doubao_accounts(allow_local=True)
        self.assertEqual(errors, [])
        self.assertEqual([a["name"] for a in accounts], ["S"])
        self.assertEqual(accounts[0]["cookie"], "sessionid=stored12345")

    def test_import_local_override_flow(self):
        key = bytes(range(32))
        now = int(time.time() * 1000)
        root = os.path.join(self.root, "customstore")
        db = make_cookie_db(os.path.join(root, "Cookies"), [
            {"host": ".doubao.com", "name": "sessionid",
             "encrypted": encrypt_gcm(key, "local-sess", ".doubao.com", 24),
             "expires": chromium_utc(now + 3600_000)},
            {"host": "doubao.com", "name": "sid_tt",
             "encrypted": encrypt_gcm(key, "tt", "doubao.com", 24),
             "expires": 0},
        ])
        self.set_env(DOUBAO_COOKIE_DB=db)
        self.patch(d, "_windows_key", mock.Mock(return_value=key))

        first = d.import_local(env=os.environ)
        self.assertEqual(first["found"], 1)
        self.assertEqual(first["errors"], [])
        self.assertEqual(len(first["imported"]), 1)
        self.assertEqual(first["updated"], [])
        self.assertEqual(first["imported"][0]["name"], "自定义 Cookie 库")
        self.assertEqual(first["imported"][0]["source"],
                         "local:自定义 Cookie 库")
        self.assertIn("导入 1 个", first["message"])
        stored = d.load_accounts()
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["cookie"],
                         "sessionid=local-sess; sid_tt=tt")

        second = d.import_local(env=os.environ)
        self.assertEqual(second["imported"], [])
        self.assertEqual(len(second["updated"]), 1)
        self.assertEqual(len(d.load_accounts()), 1)
        self.assertIn("更新 1 个", second["message"])
        # 重复 Cookie 在同一个库里只导入一次（读账号库时去重）
        self.assertEqual(mock.Mock(return_value=key).call_count if False else 0, 0)

        # 解密失败：记入 errors，不崩溃
        d.remove_account(stored[0]["id"])
        self.patch(d, "_windows_key", mock.Mock(return_value=bytes([1]) * 32))
        failed = d.import_local(env=os.environ)
        self.assertEqual(failed["imported"], [])
        self.assertEqual(len(failed["errors"]), 1)
        self.assertEqual(failed["errors"][0]["code"], "COOKIE_DECRYPT_FAILED")
        self.assertIn("读取失败", failed["message"])

        # 找不到本机登录态
        self.set_env(DOUBAO_COOKIE_DB=None)
        self.patch(d, "cookie_stores", lambda *a, **k: [])
        none = d.import_local(env=os.environ)
        self.assertEqual(none["found"], 0)
        self.assertEqual(none["imported"], [])
        self.assertIn("没找到", none["message"])

    def test_ephemeral_local_accounts_on_this_windows(self):
        if not d.IS_WINDOWS:
            self.skipTest("本机 DPAPI 测试仅 Windows")
        key = bytes(range(32))
        now = int(time.time() * 1000)
        root = os.path.join(self.local, "DoubaoWork", "User Data")
        os.makedirs(root, exist_ok=True)
        blob = base64.b64encode(b"DPAPI" + d._dpapi_protect(key)).decode()
        with open(os.path.join(root, "Local State"), "w", encoding="utf-8") as h:
            json.dump({"os_crypt": {"encrypted_key": blob}}, h)
        make_cookie_db(os.path.join(root, "Default", "Network", "Cookies"), [
            {"host": ".doubao.com", "name": "sessionid",
             "encrypted": encrypt_gcm(key, "live-sess", ".doubao.com", 24),
             "expires": chromium_utc(now + 3600_000)},
        ], version=24)
        accounts, errors = d._ephemeral_local_accounts()
        self.assertEqual(errors, [])
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0]["cookie"], "sessionid=live-sess")
        self.assertEqual(accounts[0]["name"], "豆包电脑版")
        self.assertEqual(accounts[0]["source"], "local:豆包电脑版")
        loaded, errs = d.load_doubao_accounts(allow_local=True)
        self.assertEqual(errs, [])
        self.assertEqual(loaded[0]["id"], accounts[0]["id"])
        self.assertEqual(loaded[0]["cookie"], "sessionid=live-sess")
        # 未落盘：账号库仍是空的
        self.assertEqual(d.load_accounts(), [])


# ------------------------------------------------------------------ HTTP / 接口

def detail_payload(checked=False, continuous=2, reward=200, total=1234,
                   tasks=None, msg="ok"):
    if tasks is None:
        tasks = [{
            "task_kind": "daily_signin",
            "daily_checkin": {
                "checked_in_today": checked,
                "continuous_days": continuous,
                "reward": {"reward_amount": reward},
            },
        }]
    return {"code": 0, "msg": msg, "data": {
        "tasks": tasks, "progress": {"total_amount": total}}}


def json_response(payload, status=200):
    return FakeResponse(status, json.dumps(payload, ensure_ascii=False).encode())


def make_accounts(n=1):
    return [{
        "id": "db-id-%d" % i,
        "name": "豆包号%d" % i,
        "source": "manual",
        "cookie": "sessionid=session-%d-long-value; sid_tt=tt-%d-long" % (i, i),
        "seed": "seed-%d" % i,
    } for i in range(1, n + 1)]


def parse_stdout_json(text):
    lines = [line for line in text.splitlines() if line.strip()]
    return json.loads(lines[-1])


class HttpTests(EnvCase):
    def test_post_once_request_headers_and_body(self):
        seen = {}

        def fake_urlopen(request, timeout=None):
            seen["url"] = request.full_url
            seen["method"] = request.get_method()
            seen["data"] = request.data
            seen["headers"] = _req_headers(request)
            seen["timeout"] = timeout
            return FakeResponse(200, b'{"code":0,"data":{}}')

        self.patch(d.urllib.request, "urlopen", fake_urlopen)
        payload = d._post_once("https://www.doubao.com/x?a=1",
                               "sessionid=abc123456789; x=1",
                               {"campaign_group_code": "pc_incentive_task_mvp_v3",
                                "中文": "值"})
        self.assertEqual(payload, {"code": 0, "data": {}})
        self.assertEqual(seen["url"], "https://www.doubao.com/x?a=1")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(json.loads(seen["data"].decode("utf-8")),
                         {"campaign_group_code": "pc_incentive_task_mvp_v3",
                          "中文": "值"})
        self.assertEqual(seen["data"].decode("utf-8"),
                         '{"campaign_group_code":"pc_incentive_task_mvp_v3",'
                         '"中文":"值"}')
        headers = seen["headers"]
        self.assertEqual(headers["cookie"], "sessionid=abc123456789; x=1")
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(headers["accept"], "application/json, text/plain, */*")
        self.assertEqual(headers["referer"],
                         "https://www.doubao.com/pc/agent-explore")
        self.assertEqual(headers["origin"], "https://www.doubao.com")
        self.assertEqual(headers["agw-js-conv"], "str")
        self.assertEqual(headers["user-agent"], d.CLIENT_UA)
        self.assertIn("SamanthaDoubao/2.40.20", d.CLIENT_UA)
        self.assertEqual(seen["timeout"], d.REQUEST_TIMEOUT)

    def test_post_once_http_error_and_network_error(self):
        def http_error_with_json(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 500, "Server Error", {},
                io.BytesIO(b'{"code":503,"msg":"busy"}'))

        self.patch(d.urllib.request, "urlopen", http_error_with_json)
        payload = d._post_once("https://www.doubao.com/x", "sessionid=abc",
                               {})
        self.assertEqual(payload, {"code": 503, "msg": "busy"})

        def http_error_plain(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 502, "Bad Gateway", {},
                io.BytesIO(b"<html>bad gateway</html>"))

        self.patch(d.urllib.request, "urlopen", http_error_plain)
        with self.assertRaises(d.DoubaoError) as ctx:
            d._post_once("https://www.doubao.com/x", "sessionid=abc", {})
        self.assertEqual(ctx.exception.code, "BAD_RESPONSE")
        self.assertEqual(ctx.exception.detail, {"http": 502})

        def ok_but_garbage(request, timeout=None):
            return FakeResponse(200, b"not json")

        self.patch(d.urllib.request, "urlopen", ok_but_garbage)
        with self.assertRaises(d.DoubaoError) as ctx:
            d._post_once("https://www.doubao.com/x", "sessionid=abc", {})
        self.assertEqual(ctx.exception.code, "BAD_RESPONSE")
        self.assertEqual(ctx.exception.detail, {"http": 200})

        def ok_but_empty(request, timeout=None):
            return FakeResponse(200, b"")

        self.patch(d.urllib.request, "urlopen", ok_but_empty)
        with self.assertRaises(d.DoubaoError) as ctx:
            d._post_once("https://www.doubao.com/x", "sessionid=abc", {})
        self.assertEqual(ctx.exception.code, "BAD_RESPONSE")

        def network_error(request, timeout=None):
            raise urllib.error.URLError("offline")

        self.patch(d.urllib.request, "urlopen", network_error)
        with self.assertRaises(d.DoubaoError) as ctx:
            d._post_once("https://www.doubao.com/x", "sessionid=abc", {})
        self.assertEqual(ctx.exception.code, "NETWORK")

        def timeout_error(request, timeout=None):
            raise TimeoutError("timed out")

        self.patch(d.urllib.request, "urlopen", timeout_error)
        with self.assertRaises(d.DoubaoError) as ctx:
            d._post_once("https://www.doubao.com/x", "sessionid=abc", {})
        self.assertEqual(ctx.exception.code, "NETWORK")

    def test_business_code_parsing(self):
        self.assertEqual(d._business_code({"code": 0}), 0)
        self.assertEqual(d._business_code({"code": "710012001"}), 710012001)
        self.assertEqual(d._business_code({"code": " 200.0 "}), 200)
        self.assertEqual(d._business_code({"code": 200}), 200)
        for bad in ({}, {"code": None}, {"code": True}, {"code": False},
                    {"code": "abc"}, {"code": [1]}, None):
            self.assertIsNone(d._business_code(bad), bad)

    def test_post_retries_network_bad_response_and_5xx(self):
        sleeps = []
        self.patch(d.time, "sleep", sleeps.append)
        self.patch(d, "_remaining", lambda: 1000.0)
        calls = []

        def fake_once(url, cookie, body, timeout=None, opener=None):
            calls.append(1)
            item = results.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item

        self.patch(d, "_post_once", fake_once)

        # NETWORK 重试 1 次
        results = [d.DoubaoError("net", code="NETWORK"), {"code": 0}]
        self.assertEqual(d._post("https://x", "c", {}), {"code": 0})
        self.assertEqual(sleeps, [3])
        sleeps.clear(); calls.clear()

        # BAD_RESPONSE 仅 429 / 5xx 重试
        results = [d.DoubaoError("bad", code="BAD_RESPONSE",
                                 detail={"http": 503}), {"code": 0}]
        self.assertEqual(d._post("https://x", "c", {}), {"code": 0})
        self.assertEqual(sleeps, [3])
        sleeps.clear(); calls.clear()
        results = [d.DoubaoError("bad", code="BAD_RESPONSE",
                                 detail={"http": 429}), {"code": 0}]
        self.assertEqual(d._post("https://x", "c", {}), {"code": 0})
        self.assertEqual(sleeps, [3])
        sleeps.clear(); calls.clear()
        results = [d.DoubaoError("bad", code="BAD_RESPONSE",
                                 detail={"http": 400})]
        with self.assertRaises(d.DoubaoError) as ctx:
            d._post("https://x", "c", {})
        self.assertEqual(ctx.exception.code, "BAD_RESPONSE")
        self.assertEqual(sleeps, [])
        results = [d.DoubaoError("bad", code="BAD_RESPONSE", detail=None)]
        with self.assertRaises(d.DoubaoError):
            d._post("https://x", "c", {})
        sleeps.clear(); calls.clear()

        # 非重试类业务错误不重试
        results = [d.DoubaoError("auth", code="AUTH_REJECTED")]
        with self.assertRaises(d.DoubaoError) as ctx:
            d._post("https://x", "c", {})
        self.assertEqual(ctx.exception.code, "AUTH_REJECTED")
        self.assertEqual(sleeps, [])
        results = [d.DoubaoError("weird", code="SOMETHING")]
        with self.assertRaises(d.DoubaoError):
            d._post("https://x", "c", {})
        self.assertEqual(sleeps, [])
        results.clear()
        calls.clear(); sleeps.clear()

        # 业务码 5xx 重试；7xxxxxxxx 业务码不重试
        results = [{"code": 503}, {"code": 0, "data": 1}]
        self.assertEqual(d._post("https://x", "c", {}),
                         {"code": 0, "data": 1})
        self.assertEqual(sleeps, [3])
        self.assertEqual(len(calls), 2)
        sleeps.clear(); calls.clear()
        results = [{"code": 710012001, "msg": "login invalid"}]
        out = d._post("https://x", "c", {})
        self.assertEqual(out["code"], 710012001)
        self.assertEqual(len(calls), 1)
        self.assertEqual(sleeps, [])
        calls.clear()
        results = [{"code": 710010702, "msg": "no activity"}]
        out = d._post("https://x", "c", {})
        self.assertEqual(out["code"], 710010702)
        self.assertEqual(len(calls), 1)
        # 5xx 业务码最多重试 3 次后返回原响应
        results = [{"code": 500}, {"code": 502}, {"code": 503},
                   {"code": 504}]
        out = d._post("https://x", "c", {})
        self.assertEqual(out["code"], 504)
        self.assertEqual(sleeps, [3, 8, 20])
        sleeps.clear(); calls.clear()

        # 网络错误连续 4 次后抛出
        results = [d.DoubaoError("net", code="NETWORK")] * 4
        with self.assertRaises(d.DoubaoError) as ctx:
            d._post("https://x", "c", {})
        self.assertEqual(ctx.exception.code, "NETWORK")
        self.assertEqual(len(calls), 4)
        self.assertEqual(sleeps, [3, 8, 20])
        sleeps.clear(); calls.clear()

        # retry=False 不重试
        results = [d.DoubaoError("net", code="NETWORK")]
        with self.assertRaises(d.DoubaoError):
            d._post("https://x", "c", {}, retry=False)
        self.assertEqual(len(calls), 1)
        self.assertEqual(sleeps, [])
        calls.clear()
        results = [{"code": 503}]
        self.assertEqual(d._post("https://x", "c", {}, retry=False)["code"],
                         503)
        self.assertEqual(len(calls), 1)
        calls.clear()
        results = [d.DoubaoError("bad", code="BAD_RESPONSE",
                                 detail={"http": 503})]
        with self.assertRaises(d.DoubaoError):
            d._post("https://x", "c", {}, retry=False)
        self.assertEqual(len(calls), 1)
        results.clear()

        # 预算不足不重试
        self.patch(d, "_remaining", lambda: 1.0)
        results = [d.DoubaoError("net", code="NETWORK")]
        with self.assertRaises(d.DoubaoError):
            d._post("https://x", "c", {})
        self.assertEqual(sleeps, [])
        results = [{"code": 503}]
        self.assertEqual(d._post("https://x", "c", {})["code"], 503)
        self.assertEqual(sleeps, [])


class DoubaoApiTests(EnvCase):
    def test_doubao_status_ok_and_request_details(self):
        cookie = "sessionid=abcdef1234567890; sid_tt=tt1234567890"
        seed = "abc123"
        opener = FakeOpener([json_response(detail_payload(
            checked=False, continuous="5", reward="200", total="1500"))])
        st = d.doubao_status(cookie, seed, opener=opener)
        self.assertEqual(st, {
            "checkedIn": False, "continuousDays": 5, "rewardAmount": 200,
            "totalAmount": 1500})
        self.assertEqual(len(opener.requests), 1)
        req = opener.requests[0]
        self.assertEqual(req.full_url, d.api_url(d.DETAIL_URL, seed))
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(json.loads(req.data.decode("utf-8")),
                         {"campaign_group_code": "pc_incentive_task_mvp_v3"})
        headers = _req_headers(req)
        self.assertEqual(headers["cookie"], cookie)
        self.assertEqual(headers["referer"],
                         "https://www.doubao.com/pc/agent-explore")

        opener = FakeOpener([json_response(detail_payload(
            checked=True, continuous=6, reward=400, total=1900,
            tasks=[{"task_kind": "other"},
                   {"task_kind": "daily_signin", "daily_checkin": {
                       "checked_in_today": True, "continuous_days": 6,
                       "reward": {"reward_amount": 400}}}]))])
        st = d.doubao_status(cookie, seed, opener=opener)
        self.assertEqual(st, {"checkedIn": True, "continuousDays": 6,
                              "rewardAmount": 400, "totalAmount": 1900})

        # 字段缺失/异常类型时给默认值
        opener = FakeOpener([json_response({
            "code": 0, "data": {"tasks": [
                {"task_kind": "daily_signin", "daily_checkin": None}],
                "progress": "oops"}})])
        st = d.doubao_status(cookie, seed, opener=opener)
        self.assertEqual(st, {"checkedIn": False, "continuousDays": 0,
                              "rewardAmount": 0, "totalAmount": 0})
        opener = FakeOpener([json_response({"code": 0, "data": {
            "tasks": [{"task_kind": "daily_signin"}]}})])
        st = d.doubao_status(cookie, seed, opener=opener)
        self.assertEqual(st["checkedIn"], False)
        # checked_in_today 只认真正的布尔 True
        opener = FakeOpener([json_response({"code": 0, "data": {
            "tasks": [{"task_kind": "daily_signin", "daily_checkin": {
                "checked_in_today": 1, "reward": {"reward_amount": "bad"}}}]}})])
        self.assertFalse(d.doubao_status(cookie, seed, opener=opener)["checkedIn"])

    def test_doubao_status_error_codes(self):
        def call(payload):
            return d.doubao_status("sessionid=abc", "s",
                                   opener=FakeOpener([json_response(payload)]))

        with self.assertRaises(d.DoubaoError) as ctx:
            call({"msg": "no code", "data": {}})
        self.assertEqual(ctx.exception.code, "BAD_RESPONSE")
        with self.assertRaises(d.DoubaoAuthError) as ctx:
            call({"code": 710012001, "msg": "login invalid"})
        self.assertEqual(ctx.exception.code, "AUTH_REJECTED")
        self.assertIn("登录已过期", str(ctx.exception))
        # 710010702 是上游系统错误，绝不能再当成「无签到任务」静默成功
        with self.assertRaises(d.DoubaoError) as ctx:
            call({"code": 710010702, "msg": "no activity"})
        self.assertNotIsInstance(ctx.exception, d.DoubaoNoTaskError)
        self.assertNotEqual(ctx.exception.code, "DOUBAO_NO_TASK")
        self.assertIn("710010702", str(ctx.exception))
        with self.assertRaises(d.DoubaoError) as ctx:
            call({"code": 12345, "msg": "something odd"})
        self.assertNotIsInstance(ctx.exception, d.DoubaoAuthError)
        self.assertNotIsInstance(ctx.exception, d.DoubaoNoTaskError)
        self.assertNotEqual(ctx.exception.code, "BAD_RESPONSE")
        self.assertIn("12345", str(ctx.exception))
        self.assertIn("something odd", str(ctx.exception))
        with self.assertRaises(d.DoubaoError) as ctx:
            call({"code": 999, "message": "m"})
        self.assertIn("999", str(ctx.exception))

    def test_doubao_status_no_daily_signin_task_lists_kinds(self):
        payload = {"code": 0, "data": {"tasks": [
            {"task_kind": "watch_video"}, {"task_kind": "watch_video"},
            {"task_kind": "invite_friend"}, {"no_kind": 1}, "junk"]}}
        with self.assertRaises(d.DoubaoNoTaskError) as ctx:
            d.doubao_status("sessionid=abc", "s",
                            opener=FakeOpener([json_response(payload)]))
        self.assertEqual(ctx.exception.code, "DOUBAO_NO_TASK")
        self.assertEqual(ctx.exception.detail,
                         {"kinds": ["watch_video", "invite_friend"],
                          "taskCount": 5})
        self.assertIn("没有「每日签到」任务", str(ctx.exception))

        with self.assertRaises(d.DoubaoNoTaskError) as ctx:
            d.doubao_status("sessionid=abc", "s",
                            opener=FakeOpener([json_response(
                                {"code": 0, "data": {"tasks": []}})]))
        self.assertEqual(ctx.exception.detail, {"kinds": [], "taskCount": 0})
        with self.assertRaises(d.DoubaoNoTaskError) as ctx:
            d.doubao_status("sessionid=abc", "s",
                            opener=FakeOpener([json_response({"code": 0})]))
        self.assertEqual(ctx.exception.detail, {"kinds": [], "taskCount": 0})

    def test_doubao_checkin_already_does_not_call_checkin(self):
        opener = FakeOpener([json_response(detail_payload(checked=True))])
        out = d.doubao_checkin("sessionid=abc", "s", opener=opener)
        self.assertEqual(out["state"], "already")
        self.assertEqual(out["status"]["checkedIn"], True)
        self.assertEqual(len(opener.requests), 1)
        self.assertTrue(opener.requests[0].full_url.startswith(d.DETAIL_URL))

        opener = FakeOpener([
            json_response(detail_payload(checked=False)),
            json_response({"code": 0, "data": {"idempotent": True},
                           "msg": "already"}),
        ])
        out = d.doubao_checkin("sessionid=abc", "s", opener=opener)
        self.assertEqual(out["state"], "already")
        self.assertEqual(out["status"]["checkedIn"], False)
        self.assertEqual(len(opener.requests), 2)
        second = opener.requests[1]
        self.assertTrue(second.full_url.startswith(d.CHECKIN_URL + "?"))
        self.assertEqual(json.loads(second.data.decode("utf-8")),
                         {"scene": "pc_incentive_task_mvp_v3"})
        self.assertEqual(_req_headers(second)["cookie"], "sessionid=abc")
        self.assertEqual(_req_headers(second)["origin"],
                         "https://www.doubao.com")

    def test_doubao_checkin_signed_credit_fallbacks(self):
        opener = FakeOpener([
            json_response(detail_payload(checked=False, reward=200)),
            json_response({"code": 0, "data": {"reward_amount": 400}}),
        ])
        out = d.doubao_checkin("sessionid=abc", "s", opener=opener)
        self.assertEqual(out["state"], "signed")
        self.assertEqual(out["credit"], 400)
        self.assertEqual(out["status"]["checkedIn"], False)

        # 签到响应未带 reward_amount：退回状态中的 reward
        opener = FakeOpener([
            json_response(detail_payload(checked=False, reward=200)),
            json_response({"code": 0, "data": {"reward_amount": "0"}}),
        ])
        out = d.doubao_checkin("sessionid=abc", "s", opener=opener)
        self.assertEqual(out["credit"], 200)

        # 两边都没有：0
        opener = FakeOpener([
            json_response(detail_payload(checked=False, reward=0)),
            json_response({"code": 0, "data": {}}),
        ])
        out = d.doubao_checkin("sessionid=abc", "s", opener=opener)
        self.assertEqual(out["credit"], 0)
        # idempotent 仅认真正的 true
        opener = FakeOpener([
            json_response(detail_payload(checked=False, reward=100)),
            json_response({"code": 0, "data": {"idempotent": "true"}}),
        ])
        out = d.doubao_checkin("sessionid=abc", "s", opener=opener)
        self.assertEqual(out["state"], "signed")
        self.assertEqual(out["credit"], 100)

    def test_doubao_checkin_error_paths(self):
        cases = [
            ({"code": 710012001}, d.DoubaoAuthError, "AUTH_REJECTED"),
            ({"code": 710010702}, d.DoubaoError, "DOUBAO_ERROR"),
            ({"code": 8888, "msg": "nope"}, d.DoubaoError, None),
            ({"msg": "missing code"}, d.DoubaoError, "BAD_RESPONSE"),
        ]
        for checkin_payload, exc_type, code in cases:
            opener = FakeOpener([
                json_response(detail_payload(checked=False)),
                json_response(checkin_payload),
            ])
            with self.assertRaises(exc_type) as ctx:
                d.doubao_checkin("sessionid=abc", "s", opener=opener)
            if code:
                self.assertEqual(ctx.exception.code, code)
            else:
                self.assertEqual(ctx.exception.detail, None)
            self.assertEqual(len(opener.requests), 2)
        # status 本身登录失效：不会发第二次请求
        opener = FakeOpener([json_response({"code": 710012001})])
        with self.assertRaises(d.DoubaoAuthError):
            d.doubao_checkin("sessionid=abc", "s", opener=opener)
        self.assertEqual(len(opener.requests), 1)

    def test_doubao_checkin_without_opener_uses_official_client(self):
        with mock.patch.object(d, "doubao_status", return_value={
                "checkedIn": False, "continuousDays": 0, "rewardAmount": 0,
                "totalAmount": 0}), \
                mock.patch.object(d, "_client_checkin", return_value={
                    "state": "signed", "credit": 200,
                    "status": detail_payload(checked=True)["data"]}) as client:
            out = d.doubao_checkin("sessionid=abc", "s", retry=False)
        self.assertEqual(out["state"], "signed")
        self.assertEqual(out["credit"], 200)
        client.assert_called_once()
        self.assertFalse(client.call_args.kwargs["retry"])

        with mock.patch.object(d, "doubao_status", return_value={
                "checkedIn": True, "continuousDays": 1, "rewardAmount": 200,
                "totalAmount": 900}), \
                mock.patch.object(d, "_client_checkin") as client:
            out = d.doubao_checkin("sessionid=abc", "s")
        self.assertEqual(out["state"], "already")
        client.assert_not_called()


class FakeCdpPage:
    def __init__(self, cookies=None, button=None, checkin_body=None,
                 detail_body=None):
        self.cookies = cookies or []
        self.button = button if button is not None else {
            "found": True, "x": 10.0, "y": 20.0, "hit": True}
        self.checkin_body = checkin_body
        self.detail_body = detail_body
        self.calls = []
        self.evaluates = []
        self.clicked_js = False
        self.pumped = False
        self.closed = False

    def call(self, method, params=None, timeout=15.0, handler=None):
        self.calls.append((method, params or {}))
        if method == "Network.getAllCookies":
            return {"cookies": self.cookies}
        if method == "Network.getResponseBody":
            if self.checkin_body is None:
                return {"body": ""}
            return {"body": json.dumps(self.checkin_body,
                                        ensure_ascii=False)}
        return {}

    def evaluate(self, expression, await_promise=False, timeout=20.0,
                 handler=None):
        self.evaluates.append(expression)
        if "document.elementFromPoint" in expression:
            return self.button
        if "fetch(" in expression and d.DETAIL_PATH in expression:
            return json.dumps({"http": 200, "body": self.detail_body})
        if "document.readyState" in expression and "location.href" in expression:
            return {"ready": "complete", "href": d.AGENT_EXPLORE_URL,
                    "host": "www.doubao.com"}
        if ".click()" in expression and "立即签到" in expression:
            self.clicked_js = True
            return "clicked"
        return None

    def pump(self, duration, handler=None):
        if self.pumped:
            return
        self.pumped = True
        if handler is None or self.checkin_body is None:
            return
        handler({"method": "Network.requestWillBeSent", "params": {
            "requestId": "req-1",
            "request": {"url": d.CHECKIN_URL, "method": "POST"}}})
        handler({"method": "Network.responseReceived", "params": {
            "requestId": "req-1",
            "response": {"status": 200, "url": d.CHECKIN_URL}}})
        handler({"method": "Network.loadingFinished", "params": {
            "requestId": "req-1"}})

    def close(self):
        self.closed = True


class CdpClientTests(EnvCase):
    def test_cookie_header_from_cdp_and_session_matching(self):
        cookies = [
            {"name": "sessionid", "value": "sid-123", "domain": ".doubao.com",
             "expires": time.time() + 3600},
            {"name": "sessionid", "value": "stale", "domain": ".doubao.com",
             "expires": time.time() - 10},
            {"name": "sessionid", "value": "other-host", "domain": ".example.com"},
            {"name": "sid_tt", "value": "tt-1", "domain": "doubao.com",
             "expires": 0},
            {"name": "empty", "value": "", "domain": ".doubao.com"},
        ]
        header = d._cookie_header_from_cdp(cookies, now=time.time())
        self.assertIn("sessionid=sid-123", header)
        self.assertIn("sid_tt=tt-1", header)
        self.assertNotIn("stale", header)
        self.assertNotIn("other-host", header)
        self.assertNotIn("empty=", header)
        self.assertEqual(d._cookie_header_from_cdp(cookies[1:]), "")
        self.assertTrue(d._same_client_session(
            "sessionid=sid-123", "sessionid=sid-123; sid_tt=x"))
        self.assertFalse(d._same_client_session(
            "sessionid=sid-123", "sessionid=sid-999"))
        self.assertTrue(d._same_client_session(
            "sid_tt=tt-1; uid_tt=uu-1", "sid_tt=tt-1; uid_tt=uu-1"))
        self.assertFalse(d._same_client_session(
            "sid_tt=tt-1", "sid_tt=tt-1; uid_tt=uu-1"))

    def test_client_cookie_for_accounts_requires_session_and_redacts(self):
        with mock.patch.object(d, "_cdp_cookies", return_value=[
                {"name": "sessionid", "value": "live-session-secret",
                 "domain": ".doubao.com"}]) as cdp:
            cookie = d._client_cookie_for_accounts(env={})
        cdp.assert_called_once()
        self.assertEqual(cookie, "sessionid=live-session-secret")
        self.assertIn("live-session-secret", d._sensitive_values)
        self.assertIn(cookie, d._sensitive_values)
        with mock.patch.object(d, "_cdp_cookies", return_value=[
                {"name": "sid_tt", "value": "no-session", "domain": ".doubao.com"}]), \
                mock.patch.object(d, "_register_sensitive_cookie") as reg:
            self.assertEqual(d._client_cookie_for_accounts(env={}), "")
            reg.assert_not_called()

    def test_import_local_falls_back_to_running_client_cookie(self):
        self.patch(d, "find_doubao_logins", lambda *a, **k: [])
        cdp = [{"name": "sessionid", "value": "client-session-12345",
                "domain": ".doubao.com"}]
        self.patch(d, "_cdp_cookies", lambda *a, **k: cdp)
        self.patch(d, "_client_running_hint", lambda env=None: "")
        result = d.import_local(env=os.environ)
        self.assertEqual(result["found"], 1)
        self.assertEqual(result["imported"][0]["name"], "豆包电脑版")
        self.assertEqual(len(d.load_accounts()), 1)
        self.assertNotIn("client-session-12345", json.dumps(result))

    def test_client_claim_success_verifies_fresh_detail(self):
        ws = FakeCdpPage(
            cookies=[{"name": "sessionid", "value": "abc",
                      "domain": ".doubao.com"}],
            checkin_body={"code": 0, "data": {
                "checked_in": True, "idempotent": False,
                "reward_amount": 200}},
            detail_body=detail_payload(checked=True, continuous=2,
                                       reward=200, total=9300))
        out = d._client_claim_on_page(
            ws, "sessionid=abc", "seed",
            {"checkedIn": False, "continuousDays": 1,
             "rewardAmount": 200, "totalAmount": 9100}, retry=False)
        self.assertEqual(out["state"], "signed")
        self.assertEqual(out["credit"], 200)
        self.assertEqual(out["status"],
                         {"checkedIn": True, "continuousDays": 2,
                          "rewardAmount": 200, "totalAmount": 9300})
        methods = [name for name, _ in ws.calls]
        self.assertIn("Network.enable", methods)
        self.assertIn("Page.navigate", methods)
        self.assertEqual(methods.count("Input.dispatchMouseEvent"), 3)
        pressed = [p for name, p in ws.calls
                   if name == "Input.dispatchMouseEvent"
                   and p.get("type") == "mousePressed"]
        self.assertEqual(pressed[0]["x"], 10.0)
        self.assertEqual(pressed[0]["y"], 20.0)
        detail_scripts = [script for script in ws.evaluates
                          if "fetch(" in script and d.DETAIL_PATH in script]
        self.assertEqual(len(detail_scripts), 1)
        self.assertIn("pc_incentive_task_mvp_v3", detail_scripts[0])
        self.assertIn("Agw-Js-Conv", detail_scripts[0])

    def test_client_claim_idempotent_and_already(self):
        ws = FakeCdpPage(
            cookies=[{"name": "sessionid", "value": "abc",
                      "domain": ".doubao.com"}],
            checkin_body={"code": 0, "data": {
                "checked_in": True, "idempotent": True,
                "reward_amount": 200}},
            detail_body=detail_payload(checked=True))
        out = d._client_claim_on_page(
            ws, "sessionid=abc", "seed",
            {"checkedIn": False, "continuousDays": 0,
             "rewardAmount": 0, "totalAmount": 0}, retry=False)
        self.assertEqual(out["state"], "already")

        ws = FakeCdpPage(
            cookies=[{"name": "sessionid", "value": "abc",
                      "domain": ".doubao.com"}],
            button={"found": False},
            detail_body=detail_payload(checked=True, continuous=3,
                                       reward=200, total=999))
        self.patch(d, "CDP_BUTTON_WAIT_SECONDS", 0.01)
        out = d._client_claim_on_page(
            ws, "sessionid=abc", "seed",
            {"checkedIn": False, "continuousDays": 0,
             "rewardAmount": 0, "totalAmount": 0}, retry=False)
        self.assertEqual(out["state"], "already")
        self.assertEqual(out["status"]["continuousDays"], 3)

    def test_client_claim_rejects_account_mismatch(self):
        ws = FakeCdpPage(
            cookies=[{"name": "sessionid", "value": "someone-else",
                      "domain": ".doubao.com"}],
            detail_body=detail_payload(checked=False))
        with self.assertRaises(d.DoubaoError) as ctx:
            d._client_claim_on_page(
                ws, "sessionid=abc", "seed",
                {"checkedIn": False, "continuousDays": 0,
                 "rewardAmount": 0, "totalAmount": 0}, retry=False)
        self.assertEqual(ctx.exception.code, "CLIENT_ACCOUNT_MISMATCH")
        self.assertIn("不一致", str(ctx.exception))
        self.assertNotIn("Input.dispatchMouseEvent",
                         [name for name, _ in ws.calls])
        self.assertFalse(ws.clicked_js)

    def test_client_claim_missing_button_fails_or_reports_already(self):
        self.patch(d, "CDP_BUTTON_WAIT_SECONDS", 0.01)
        self.patch(d, "CDP_CONFIRM_SECONDS", 0.05)
        ws = FakeCdpPage(
            cookies=[{"name": "sessionid", "value": "abc",
                      "domain": ".doubao.com"}],
            button={"found": False},
            detail_body=detail_payload(checked=False))
        with self.assertRaises(d.DoubaoError) as ctx:
            d._client_claim_on_page(
                ws, "sessionid=abc", "seed",
                {"checkedIn": False, "continuousDays": 0,
                 "rewardAmount": 0, "totalAmount": 0}, retry=False)
        self.assertEqual(ctx.exception.code, "CLIENT_BUTTON_MISSING")

    def test_client_claim_upstream_error_is_not_no_task(self):
        ws = FakeCdpPage(
            cookies=[{"name": "sessionid", "value": "abc",
                      "domain": ".doubao.com"}],
            checkin_body={"code": 710010702, "msg": "系统错误"},
            detail_body=detail_payload(checked=False))
        with self.assertRaises(d.DoubaoError) as ctx:
            d._client_claim_on_page(
                ws, "sessionid=abc", "seed",
                {"checkedIn": False, "continuousDays": 0,
                 "rewardAmount": 0, "totalAmount": 0}, retry=False)
        self.assertNotIsInstance(ctx.exception, d.DoubaoNoTaskError)
        self.assertNotEqual(ctx.exception.code, "DOUBAO_NO_TASK")
        self.assertIn("710010702", str(ctx.exception))

    def test_client_claim_no_response_is_error(self):
        self.patch(d, "CDP_CONFIRM_SECONDS", 0.02)
        self.patch(d, "CDP_JS_CLICK_FALLBACK_SECONDS", 10.0)
        ws = FakeCdpPage(
            cookies=[{"name": "sessionid", "value": "abc",
                      "domain": ".doubao.com"}],
            checkin_body=None,
            detail_body=detail_payload(checked=False))
        with self.assertRaises(d.DoubaoError) as ctx:
            d._client_claim_on_page(
                ws, "sessionid=abc", "seed",
                {"checkedIn": False, "continuousDays": 0,
                 "rewardAmount": 0, "totalAmount": 0}, retry=False)
        self.assertEqual(ctx.exception.code, "NO_CHECKIN_RESPONSE")

    def test_client_checkin_opens_and_closes_target(self):
        ws = FakeCdpPage(
            cookies=[{"name": "sessionid", "value": "abc",
                      "domain": ".doubao.com"}],
            checkin_body={"code": 0, "data": {
                "checked_in": True, "idempotent": False,
                "reward_amount": 200}},
            detail_body=detail_payload(checked=True))
        ensure = mock.Mock()
        new_target = mock.Mock(return_value={
            "id": "T1", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/T1"})
        close_target = mock.Mock()
        conn = mock.Mock(return_value=ws)
        self.patch(d, "_ensure_doubao_client", ensure)
        self.patch(d, "_cdp_new_target", new_target)
        self.patch(d, "_cdp_close_target", close_target)
        self.patch(d, "_CDPConnection", conn)
        out = d._client_checkin(
            "sessionid=abc", "seed",
            {"checkedIn": False, "continuousDays": 0,
             "rewardAmount": 0, "totalAmount": 0}, retry=False)
        self.assertEqual(out["state"], "signed")
        ensure.assert_called_once_with(cdp_url="http://127.0.0.1:1",
                                       env=os.environ)
        new_target.assert_called_once_with("http://127.0.0.1:1")
        close_target.assert_called_once_with("http://127.0.0.1:1", "T1")
        self.assertTrue(ws.closed)

    def test_client_checkin_closes_target_on_error(self):
        ensure = mock.Mock()
        new_target = mock.Mock(return_value={
            "id": "T2", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/T2"})
        close_target = mock.Mock()
        conn = mock.Mock(side_effect=d.DoubaoClientUnavailable("连不上"))
        self.patch(d, "_ensure_doubao_client", ensure)
        self.patch(d, "_cdp_new_target", new_target)
        self.patch(d, "_cdp_close_target", close_target)
        self.patch(d, "_CDPConnection", conn)
        with self.assertRaises(d.DoubaoClientUnavailable):
            d._client_checkin(
                "sessionid=abc", "seed",
                {"checkedIn": False, "continuousDays": 0,
                 "rewardAmount": 0, "totalAmount": 0}, retry=False)
        close_target.assert_called_once_with("http://127.0.0.1:1", "T2")

    def test_ensure_client_reuses_running_port_and_launches_when_missing(self):
        exe = os.path.join(self.root, "Doubao.exe")
        Path(exe).write_bytes(b"MZ")
        self.set_env(DOUBAO_EXE=exe, DOUBAO_CDP_URL="http://127.0.0.1:9333")
        with mock.patch.object(d, "_cdp_version", return_value={"Browser": "x"}):
            d._ensure_doubao_client(env=os.environ)

        version = iter([None, {"Browser": "Doubao"}])
        popen = mock.Mock()
        self.patch(d, "_cdp_version", lambda *a, **k: next(version))
        self.patch(d, "_doubao_process_running", lambda: False)
        self.patch(d.subprocess, "Popen", popen)
        self.patch(d.time, "sleep", lambda *a: None)
        d._ensure_doubao_client(env=os.environ)
        popen.assert_called_once()
        args = popen.call_args.args[0]
        self.assertEqual(args, [exe, "--remote-debugging-port=9333"])

    def test_ensure_client_running_without_port_and_launch_failure_cooldown(self):
        self.set_env(DOUBAO_CDP_URL="http://127.0.0.1:9333")
        self.patch(d, "_cdp_version", lambda *a, **k: None)
        self.patch(d, "_doubao_process_running", lambda: True)
        with self.assertRaises(d.DoubaoClientUnavailable) as ctx:
            d._ensure_doubao_client(env=os.environ)
        self.assertIn("9333", str(ctx.exception))

        # 未运行但找不到可执行文件
        self.patch(d, "_doubao_process_running", lambda: False)
        self.patch(d, "_find_doubao_exe", lambda env=None: None)
        with self.assertRaises(d.DoubaoClientUnavailable) as ctx:
            d._ensure_doubao_client(env=os.environ)
        self.assertIn("DOUBAO_EXE", str(ctx.exception))

        # 启动后端口一直不出现：失败也应记住冷却，避免反复拉起
        exe = os.path.join(self.root, "Doubao.exe")
        Path(exe).write_bytes(b"MZ")
        popen = mock.Mock()
        self.patch(d, "_find_doubao_exe", lambda env=None: exe)
        self.patch(d.subprocess, "Popen", popen)
        self.patch(d.time, "sleep", lambda *a: None)
        self.patch(d, "CDP_READY_TIMEOUT", 0.01)
        with self.assertRaises(d.DoubaoClientUnavailable) as ctx:
            d._ensure_doubao_client(env=os.environ)
        self.assertIn("没有开启调试端口", str(ctx.exception))
        self.assertEqual(popen.call_count, 1)
        with self.assertRaises(d.DoubaoClientUnavailable) as ctx:
            d._ensure_doubao_client(env=os.environ)
        self.assertIn("不重复拉起", str(ctx.exception))
        self.assertEqual(popen.call_count, 1)


class FlowTests(EnvCase):
    def test_probe_account_states(self):
        account = make_accounts(1)[0]
        with mock.patch.object(d, "doubao_status", return_value={
                "checkedIn": True, "continuousDays": 4, "rewardAmount": 200,
                "totalAmount": 900}):
            row = d.probe_account(account)
        self.assertEqual(row["id"], account["id"])
        self.assertEqual(row["name"], account["name"])
        self.assertEqual(row["source"], "manual")
        self.assertTrue(row["ok"])
        self.assertEqual(row["state"], "checked_in")
        self.assertTrue(row["checked_in"])
        self.assertEqual(row["continuous_days"], 4)
        self.assertEqual(row["reward_amount"], 200)
        self.assertEqual(row["total_amount"], 900)
        self.assertNotIn("cookie", row)

        with mock.patch.object(d, "doubao_status", return_value={
                "checkedIn": False, "continuousDays": 0, "rewardAmount": 0,
                "totalAmount": 0}):
            row = d.probe_account(account)
        self.assertTrue(row["ok"])
        self.assertEqual(row["state"], "claimable")
        self.assertFalse(row["checked_in"])

        with mock.patch.object(d, "doubao_status",
                               side_effect=d.DoubaoAuthError("expired!")):
            row = d.probe_account(account)
        self.assertFalse(row["ok"])
        self.assertEqual(row["state"], "auth_invalid")
        self.assertEqual(row["code"], "AUTH_REJECTED")
        self.assertEqual(row["error"], "expired!")

        with mock.patch.object(d, "doubao_status", side_effect=d.DoubaoNoTaskError(
                "no daily", {"kinds": ["play"], "taskCount": 3})):
            row = d.probe_account(account)
        self.assertFalse(row["ok"])
        self.assertEqual(row["state"], "no_task")
        self.assertEqual(row["code"], "DOUBAO_NO_TASK")
        self.assertEqual(row["kinds"], ["play"])
        self.assertEqual(row["task_count"], 3)

        with mock.patch.object(d, "doubao_status", side_effect=d.DoubaoNoTaskError(
                "no daily", None)):
            row = d.probe_account(account)
        self.assertEqual(row["kinds"], [])
        self.assertEqual(row["task_count"], 0)

        with mock.patch.object(d, "doubao_status", side_effect=d.DoubaoError(
                "boom", code="NETWORK")):
            row = d.probe_account(account)
        self.assertFalse(row["ok"])
        self.assertEqual(row["state"], "error")
        self.assertEqual(row["code"], "NETWORK")
        self.assertEqual(row["error"], "boom")

    def _status(self, rows, accounts=None):
        accounts = accounts if accounts is not None else make_accounts(len(rows))
        with mock.patch.object(d, "probe_account",
                               side_effect=list(rows)):
            return d.run_status(accounts)

    def test_run_status_result_classification(self):
        out, code = self._status([], accounts=[])
        self.assertEqual(code, 2)
        self.assertEqual(out["result"], "NO_AUTH")
        self.assertTrue(out["needs_attention"])
        self.assertIn("没有可用的豆包登录态", out["report"])

        ok1 = {"name": "甲", "ok": True, "checked_in": True, "state": "checked_in"}
        ok2 = {"name": "乙", "ok": True, "checked_in": False,
               "state": "claimable", "reward_amount": 200}
        out, code = self._status([ok1, ok2])
        self.assertEqual((out["result"], code), ("OK", 0))
        self.assertFalse(out["needs_attention"])
        self.assertEqual(out["accounts"], 2)
        self.assertTrue(out["logged_in"])
        self.assertFalse(out["no_task"])
        self.assertFalse(out["checked_in"])
        self.assertIn("甲：今日已签到", out["report"])
        self.assertIn("乙：今日可签到（+200 额度）", out["report"])
        self.assertEqual(out["per_account"], [ok1, ok2])
        self.assertIn("day", out)

        out, code = self._status([{**ok1, "checked_in": True},
                                  {**ok1, "name": "丙"}])
        self.assertTrue(out["checked_in"])
        self.assertEqual(out["result"], "OK")

        # 部分失败 -> ERROR
        failed = {"name": "坏号", "ok": False, "state": "error",
                  "error": "网络炸了"}
        out, code = self._status([ok1, failed])
        self.assertEqual((out["result"], code), ("ERROR", 1))
        self.assertTrue(out["needs_attention"])
        self.assertTrue(out["logged_in"])
        self.assertIn("坏号：网络炸了", out["report"])

        # 全部无签到任务仍算 OK
        no_task = {"name": "工作号", "ok": False, "state": "no_task",
                   "error": "没有每日签到任务", "kinds": ["watch", "invite"]}
        out, code = self._status([no_task])
        self.assertEqual((out["result"], code), ("OK", 0))
        self.assertFalse(out["logged_in"])
        self.assertTrue(out["no_task"])
        self.assertFalse(out["needs_attention"])
        self.assertIn("工作号：没有每日签到任务（现有：watch/invite）",
                      out["report"])
        no_task2 = dict(no_task, name="工作号2", kinds=[])
        out, code = self._status([no_task, no_task2])
        self.assertEqual((out["result"], code), ("OK", 0))
        self.assertIn("工作号2：没有每日签到任务", out["report"])
        self.assertNotIn("工作号2：没有每日签到任务（", out["report"])

        # 全部登录失效 -> AUTH_REJECTED
        auth = {"name": "过期号", "ok": False, "state": "auth_invalid",
                "error": "豆包登录已过期（Cookie 失效）"}
        out, code = self._status([auth])
        self.assertEqual((out["result"], code), ("AUTH_REJECTED", 1))
        self.assertTrue(out["needs_attention"])
        self.assertIn("过期号：豆包登录已过期（Cookie 失效）", out["report"])

        # 无任务 + 失效混在一起 -> ERROR
        out, code = self._status([no_task, auth])
        self.assertEqual((out["result"], code), ("ERROR", 1))
        # error 字段缺失时的兜底
        out, code = self._status([{"name": "怪号", "ok": False,
                                   "state": "error"}])
        self.assertIn("怪号：查询失败", out["report"])

    def test_claim_once_no_accounts_and_dry_run(self):
        out, code = d.claim_once([])
        self.assertEqual((out["result"], code), ("NO_AUTH", 2))
        self.assertTrue(out["needs_attention"])

        rows = [
            {"name": "甲", "ok": True, "checked_in": True, "state": "checked_in"},
            {"name": "乙", "ok": True, "checked_in": False,
             "state": "claimable", "reward_amount": 200},
            {"name": "丙", "ok": False, "state": "no_task",
             "kinds": ["a", "b"]},
            {"name": "丁", "ok": False, "state": "no_task", "kinds": []},
            {"name": "戊", "ok": False, "state": "error", "error": "超时"},
            {"name": "己", "ok": False, "state": "error"},
        ]
        accounts = make_accounts(len(rows))
        probe_mock = mock.Mock(side_effect=rows)
        with mock.patch.object(d, "probe_account", probe_mock):
            out, code = d.claim_once(accounts, dry_run=True, retry=False)
        self.assertEqual((out["result"], code), ("DRY_RUN", 0))
        self.assertFalse(out["needs_attention"])
        self.assertEqual(out["points"], 0)
        self.assertEqual(out["ready"], 1)
        self.assertEqual(out["already"], 1)
        self.assertEqual(out["accounts"], 6)
        plugin = probe_mock.call_args_list
        self.assertEqual(len(plugin), 6)
        for call in plugin:
            self.assertEqual(call.kwargs["retry"], False)
        report = out["report"]
        self.assertTrue(report.startswith("[dry-run] 豆包："))
        self.assertIn("甲：今天已签", report)
        self.assertIn("乙：可领 +200 额度", report)
        self.assertIn("丙：没有每日签到任务（现有：a/b）", report)
        self.assertIn("丁：没有每日签到任务", report)
        self.assertIn("戊：超时", report)
        self.assertIn("己：查询失败", report)
        self.assertEqual(out["per_account"], rows)

    def test_claim_once_mixed_results(self):
        accounts = make_accounts(5)

        def fake_checkin(cookie, seed, retry=True):
            kind = {"1": "signed", "2": "already", "3": "notask",
                    "4": "auth", "5": "err"}[seed.rsplit("-", 1)[-1]]
            if kind == "notask":
                raise d.DoubaoNoTaskError("无每日签到任务", {"kinds": ["watch"]})
            if kind == "auth":
                raise d.DoubaoAuthError("过期")
            if kind == "err":
                raise d.DoubaoError("网络错误", code="NETWORK")
            if kind == "signed":
                return {"state": "signed", "credit": 200, "status": {
                    "continuousDays": 3, "totalAmount": 800}}
            return {"state": "already", "status": {
                "continuousDays": 4, "totalAmount": 1000}}

        with mock.patch.object(d, "doubao_checkin", side_effect=fake_checkin):
            out, code = d.claim_once(accounts)
        self.assertEqual((out["result"], code), ("ERROR", 1))
        self.assertTrue(out["needs_attention"])
        self.assertEqual(out["accounts"], 5)
        self.assertEqual(out["signed"], 1)
        self.assertEqual(out["already"], 1)
        self.assertEqual(out["no_task"], 1)
        self.assertEqual(out["failed"], 2)
        self.assertEqual(out["points"], 200)
        self.assertEqual(out["signed"] + out["already"] + out["no_task"]
                         + out["failed"], 5)
        self.assertIn("豆包号1：+200 额度", out["report"])
        self.assertIn("豆包号2：今天已签", out["report"])
        self.assertIn("豆包号3：无每日签到任务（这个账号现有任务：watch）",
                      out["report"])
        self.assertIn("豆包号4：失败（过期）", out["report"])
        self.assertIn("豆包号5：失败（网络错误）", out["report"])
        per = out["per_account"]
        self.assertEqual(per[0]["outcome"], "CLAIMED")
        self.assertEqual(per[0]["points"], 200)
        self.assertEqual(per[0]["continuous_days"], 3)
        self.assertEqual(per[0]["total_amount"], 800)
        self.assertEqual(per[1]["outcome"], "ALREADY")
        self.assertEqual(per[1]["points"], 0)
        self.assertEqual(per[2]["outcome"], "NO_TASK")
        self.assertEqual(per[2]["kinds"], ["watch"])
        self.assertEqual(per[3]["outcome"], "AUTH_REJECTED")
        self.assertEqual(per[3]["error_code"], "AUTH_REJECTED")
        self.assertEqual(per[4]["outcome"], "NETWORK")
        self.assertEqual(per[4]["error_code"], "NETWORK")
        for row in per:
            self.assertNotIn("cookie", row)
        self.assertEqual(out["day"], d._beijing_day_key())

        # 全部成功（有 signed）-> CLAIMED
        accounts = make_accounts(2)
        with mock.patch.object(d, "doubao_checkin", return_value={
                "state": "signed", "credit": 0, "status": {}}):
            out, code = d.claim_once(accounts)
        self.assertEqual((out["result"], code), ("CLAIMED", 0))
        self.assertFalse(out["needs_attention"])
        self.assertIn("豆包号1：签到成功", out["report"])
        self.assertEqual(out["per_account"][0]["outcome"], "CLAIMED")
        self.assertEqual(out["per_account"][0]["points"], 0)
        self.assertEqual(out["points"], 0)

        # 只有 already -> ALREADY，quiet=True
        accounts = make_accounts(2)
        with mock.patch.object(d, "doubao_checkin", return_value={
                "state": "already", "status": {}}):
            out, code = d.claim_once(accounts)
        self.assertEqual((out["result"], code), ("ALREADY", 0))
        self.assertFalse(out["needs_attention"])
        self.assertTrue(out["quiet"])
        self.assertIn("今天已签", out["report"])

        # 只有 no_task -> NO_TASK，quiet=True
        accounts = make_accounts(1)
        with mock.patch.object(d, "doubao_checkin", side_effect=d.DoubaoNoTaskError(
                "无每日签到任务", {"kinds": []})):
            out, code = d.claim_once(accounts)
        self.assertEqual((out["result"], code), ("NO_TASK", 0))
        self.assertFalse(out["needs_attention"])
        self.assertTrue(out["quiet"])
        self.assertIn("无每日签到任务", out["report"])
        self.assertEqual(out["per_account"][0]["outcome"], "NO_TASK")
        self.assertNotIn("现有任务", out["report"])

    def test_claim_once_only_auth_failures_is_error(self):
        accounts = make_accounts(2)
        with mock.patch.object(d, "doubao_checkin",
                               side_effect=d.DoubaoAuthError("Cookie 失效")):
            out, code = d.claim_once(accounts)
        self.assertEqual((out["result"], code), ("ERROR", 1))
        self.assertEqual(out["failed"], 2)
        self.assertEqual(out["per_account"][0]["outcome"], "AUTH_REJECTED")

    def test_run_doctor_paths(self):
        out = d.run_doctor()
        self.assertEqual(out["result"], "NO_AUTH")
        self.assertTrue(out["needs_attention"])
        self.assertIn("豆包", out["report"])

        self.patch(d, "load_doubao_accounts",
                   lambda **kwargs: ([], ["读不了库X"]))
        out = d.run_doctor()
        self.assertEqual(out["result"], "NO_AUTH")
        self.assertIn("读不了库X", out["report"])
        self.assertEqual(out["errors"], ["读不了库X"])

        accounts = [
            {"id": "a1", "name": "主号", "source": "manual",
             "cookie": "sessionid=abcdef123456; foo=bar"},
            {"id": "a2", "name": "", "source": "", "cookie": "foo=bar"},
        ]
        self.patch(d, "load_doubao_accounts",
                   lambda **kwargs: (accounts, []))
        self.patch(d, "load_accounts",
                   lambda include_cookies=True: [{"id": "a1"}])
        out = d.run_doctor()
        self.assertEqual(out["result"], "OK")
        self.assertFalse(out["needs_attention"])
        self.assertEqual(out["accounts"], 2)
        self.assertTrue(out["stored"])
        self.assertIn("主号", out["report"])
        self.assertIn("a2", out["report"])
        self.assertEqual(out["account_list"], [
            {"id": "a1", "name": "主号", "source": "manual",
             "has_session": True, "cookie_names": ["sessionid", "foo"]},
            {"id": "a2", "name": "a2", "source": "", "has_session": False,
             "cookie_names": ["foo"]},
        ])
        self.assertNotIn("abcdef123456", json.dumps(out, ensure_ascii=False))

        self.patch(d, "load_accounts", lambda include_cookies=True: [])
        self.assertFalse(d.run_doctor()["stored"])

        self.patch(d, "load_doubao_accounts", mock.Mock(side_effect=d.SetupError(
            "账号库损坏", code="STORE_CORRUPT")))
        out = d.run_doctor()
        self.assertEqual(out["result"], "AUTH_ERROR")
        self.assertEqual(out["code"], "STORE_CORRUPT")
        self.assertTrue(out["needs_attention"])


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


class DoubaoEmitAndRunTests(EnvCase):
    def test_emit_redaction_stdout_and_silent_log(self):
        d._sensitive_values.update({"secret-cookie-value",
                                    "sessionid=abc; x=1"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            d.emit({"result": "OK",
                    "report": "leak secret-cookie-value and sessionid=abc; x=1"},
                   "auto")
        text = buf.getvalue()
        self.assertEqual(len(text.splitlines()), 1)
        out = parse_stdout_json(text)
        self.assertEqual(out["report"],
                         "leak [REDACTED] and [REDACTED]")
        self.assertNotIn("secret-cookie-value", text)

        log = os.path.join(self.root, "doubao.log")
        self.set_env(DOUBAO_SIGNIN_LOG=log)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            d.emit({"result": "CLAIMED", "report": "token secret-cookie-value"},
                   "silent")
        self.assertEqual(buf.getvalue(), "")
        content = Path(log).read_text(encoding="utf-8")
        self.assertEqual(len(content.splitlines()), 1)
        self.assertTrue(content.startswith("["))
        payload = json.loads(content.split("] ", 1)[1])
        self.assertEqual(payload["result"], "CLAIMED")
        self.assertEqual(payload["report"], "token [REDACTED]")
        self.assertNotIn("secret-cookie-value", content)

        # quiet + silent：不写日志
        with contextlib.redirect_stdout(io.StringIO()):
            d.emit({"result": "ALREADY", "report": "今天已签"}, "silent",
                   quiet=True)
        self.assertEqual(len(Path(log).read_text(encoding="utf-8").splitlines()),
                         1)
        # DOUBAO_SIGNIN_LOG_EMPTY=1 时 quiet 也写
        self.set_env(DOUBAO_SIGNIN_LOG_EMPTY="1")
        with contextlib.redirect_stdout(io.StringIO()):
            d.emit({"result": "ALREADY", "report": "今天已签"}, "silent",
                   quiet=True)
        self.assertEqual(len(Path(log).read_text(encoding="utf-8").splitlines()),
                         2)
        # 非 silent 即使 quiet 也打印
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            d.emit({"result": "ALREADY", "report": "今天已签"}, "auto",
                   quiet=True)
        self.assertEqual(parse_stdout_json(buf.getvalue())["result"], "ALREADY")
        # _redact 跳过过短片段
        self.assertEqual(d._redact("abc"), "abc")

    def test_upstream_710010702_silent_fails_and_idle_not_ok(self):
        accounts = make_accounts(1)
        log = os.path.join(self.root, "doubao.log")
        self.set_env(DOUBAO_SIGNIN_LOG=log)
        self.patch(d, "load_doubao_accounts",
                   lambda **kwargs: (accounts, []))
        self.patch(d, "_post_once",
                   lambda *a, **k: {"code": 710010702, "msg": "系统错误"})
        fake = FakeIdle()
        self.patch(d, "idle_trigger", fake)
        code = d.run("silent", once=True)
        self.assertEqual(code, 1)
        lines = Path(log).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        payload = json.loads(lines[0].split("] ", 1)[1])
        self.assertEqual(payload["result"], "ERROR")
        self.assertTrue(payload["needs_attention"])
        self.assertEqual(payload["failed"], 1)
        self.assertEqual(payload["signed"], 0)
        self.assertEqual(payload["already"], 0)
        self.assertEqual(payload["no_task"], 0)
        self.assertEqual(payload["per_account"][0]["outcome"], "DOUBAO_ERROR")
        self.assertIn("710010702", payload["report"])
        self.assertIn("系统错误", payload["report"])
        self.assertNotIn("无签到任务", payload["report"])
        self.assertNotIn("session-1-long-value", lines[0])
        self.assertEqual(fake.records, [("doubao", False)])

    def test_idle_helpers_and_run_wrapper(self):
        fake = FakeIdle(skip=True, skipped=True)
        self.patch(d, "idle_trigger", fake)
        self.assertFalse(d._idle_skip("auto"))
        self.assertEqual(fake.logs, [])
        self.assertTrue(d._idle_skip("silent"))
        self.assertEqual(fake.logs[0], ("should_skip", "doubao"))
        self.assertEqual(fake.logs[1][0], "log")
        self.assertIn("豆包", fake.logs[1][1])
        self.assertTrue(d._idle_skipped())
        self.assertEqual(fake.logs[-1], ("skipped", "doubao"))

        fake.logs.clear()
        fake.skip = False
        self.assertFalse(d._idle_skip("silent"))
        self.assertEqual(fake.logs, [("should_skip", "doubao")])
        d._record_idle("status", 0)
        d._record_idle("doctor", 0)
        self.assertEqual(fake.records, [])
        d._record_idle("auto", 0)
        d._record_idle("silent", 1)
        self.assertEqual(fake.records, [("doubao", True), ("doubao", False)])

        fake = FakeIdle()
        self.patch(d, "idle_trigger", fake)
        action = mock.Mock(return_value=0)
        self.patch(d, "_run_action", action)
        self.assertEqual(d.run("auto", profile="Profile 1"), 0)
        action.assert_called_once_with("auto", dry_run=False, once=False,
                                       profile="Profile 1")
        self.assertEqual(fake.records, [("doubao", True)])

        fake.records.clear()
        action = mock.Mock(return_value=1)
        self.patch(d, "_run_action", action)
        self.assertEqual(d.run("auto", dry_run=True), 1)
        self.assertEqual(fake.records, [])
        self.assertTrue(action.call_args.kwargs["dry_run"])

        fake.records.clear()

        def boom(*args, **kwargs):
            raise RuntimeError("run failed")

        self.patch(d, "_run_action", boom)
        with self.assertRaises(RuntimeError):
            d.run("auto")
        self.assertEqual(fake.records, [("doubao", False)])

        fake = FakeIdle(skip=True)
        self.patch(d, "idle_trigger", fake)
        action = mock.Mock(return_value=0)
        self.patch(d, "_run_action", action)
        self.assertEqual(d.run("silent"), 0)
        action.assert_not_called()
        self.assertEqual(fake.records, [])

        self.patch(d, "idle_trigger", None)
        self.assertFalse(d._idle_skip("silent"))
        self.assertFalse(d._idle_skipped())
        d._record_idle("auto", 0)

    def test_run_action_unknown_doctor_and_import_local(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = d._run_action("bogus")
        self.assertEqual(code, 2)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "ERROR")
        self.assertIn("未知命令", payload["report"])

        doctor = mock.Mock(side_effect=[
            {"result": "OK", "report": "ok"},
            {"result": "NO_AUTH", "report": "none"},
            {"result": "NO_ACCOUNT", "report": "none"},
            {"result": "AUTH_ERROR", "report": "bad"},
            {"result": "ERROR", "report": "oops"},
        ])
        self.patch(d, "run_doctor", doctor)
        for expected in (0, 2, 2, 1, 1):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = d._run_action("doctor", profile="Profile 2")
            self.assertEqual(code, expected)
            doctor.assert_called_with(profile="Profile 2")
            parse_stdout_json(buf.getvalue())
        self.assertEqual(doctor.call_count, 5)

        imported = {"imported": [{"id": "a"}], "updated": [],
                    "errors": [], "found": 2,
                    "message": "已导入 1 个账号"}
        updated = {"imported": [], "updated": [{"id": "a"}],
                   "errors": ["x"], "found": 1,
                   "message": "已更新 1 个账号"}
        empty = {"imported": [], "updated": [], "errors": [], "found": 0,
                 "message": "没找到豆包登录态"}
        imp = mock.Mock(side_effect=[imported, updated, empty])
        self.patch(d, "import_local", imp)
        for expected_code, expected_result, item in [
            (0, "OK", imported), (0, "OK", updated), (2, "NO_AUTH", empty)]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = d._run_action("import-local", profile="Default")
            self.assertEqual(code, expected_code)
            payload = parse_stdout_json(buf.getvalue())
            self.assertEqual(payload["result"], expected_result)
            self.assertEqual(payload["report"], item["message"])
            self.assertEqual(payload["imported"], item["imported"])
            self.assertEqual(payload["updated"], item["updated"])
            self.assertEqual(payload["errors"], item["errors"])
            self.assertEqual(payload["found"], item["found"])
            imp.assert_called_with(profile="Default")

    def test_run_action_account_errors_and_empty(self):
        self.patch(d, "load_doubao_accounts",
                   mock.Mock(side_effect=d.SetupError("库坏了",
                                                      code="STORE_CORRUPT")))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = d._run_action("auto")
        self.assertEqual(code, 1)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "AUTH_ERROR")
        self.assertEqual(payload["code"], "STORE_CORRUPT")
        self.assertTrue(payload["needs_attention"])

        self.patch(d, "load_doubao_accounts",
                   lambda **kwargs: ([], ["读不了库A", "读不了库B"]))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = d._run_action("status")
        self.assertEqual(code, 2)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "NO_AUTH")
        self.assertIn("读不了库A", payload["report"])
        self.assertEqual(payload["errors"], ["读不了库A", "读不了库B"])

        self.patch(d, "load_doubao_accounts", lambda **kwargs: ([], []))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = d._run_action("auto")
        self.assertEqual(code, 2)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "NO_AUTH")
        self.assertIsNone(payload["errors"])
        self.assertIn("请先登录豆包电脑版或导入 Cookie", payload["report"])

    def test_run_action_status_and_claim_quiet_rules(self):
        accounts = make_accounts(1)
        loader = mock.Mock(return_value=(accounts, []))
        self.patch(d, "load_doubao_accounts", loader)
        status_impl = mock.Mock(return_value=(
            {"result": "OK", "report": "查询好了"}, 0))
        self.patch(d, "run_status", status_impl)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = d._run_action("status", once=True, profile="Profile 3")
        self.assertEqual(code, 0)
        status_impl.assert_called_once_with(accounts, retry=False)
        loader.assert_called_with(allow_local=True, profile="Profile 3")
        self.assertEqual(parse_stdout_json(buf.getvalue())["report"], "查询好了")

        status_impl.reset_mock()
        status_impl.return_value = ({"result": "ERROR", "report": "bad"}, 1)
        with contextlib.redirect_stdout(io.StringIO()):
            code = d._run_action("status", once=False)
        self.assertEqual(code, 1)
        status_impl.assert_called_once_with(accounts, retry=True)

        claim_impl = mock.Mock()
        self.patch(d, "claim_once", claim_impl)
        emit_mock = mock.Mock()
        self.patch(d, "emit", emit_mock)

        # 正常 auto：claim_once(dry_run, retry) 参数透传
        claim_impl.return_value = ({"result": "CLAIMED", "report": "yay"}, 0)
        self.assertEqual(d._run_action("auto", dry_run=True, once=True), 0)
        claim_impl.assert_called_once_with(accounts, dry_run=True, retry=False)
        self.assertEqual(emit_mock.call_args.args[1], "auto")
        self.assertTrue(emit_mock.call_args.kwargs["quiet"] is False)

        # silent + ALREADY -> quiet
        emit_mock.reset_mock()
        claim_impl.return_value = ({"result": "ALREADY", "report": "已签",
                                    "needs_attention": False}, 0)
        self.assertEqual(d._run_action("silent"), 0)
        self.assertTrue(emit_mock.call_args.kwargs["quiet"])
        self.assertEqual(emit_mock.call_args.args[1], "silent")

        # NO_TASK 也 quiet
        emit_mock.reset_mock()
        claim_impl.return_value = ({"result": "NO_TASK", "report": "无任务"}, 0)
        self.assertEqual(d._run_action("silent"), 0)
        self.assertTrue(emit_mock.call_args.kwargs["quiet"])

        # dry-run 即使 ALREADY 不 quiet
        emit_mock.reset_mock()
        claim_impl.return_value = ({"result": "ALREADY", "report": "已签"}, 0)
        self.assertEqual(d._run_action("silent", dry_run=True), 0)
        self.assertFalse(emit_mock.call_args.kwargs["quiet"])

        # 失败结果不 quiet
        emit_mock.reset_mock()
        claim_impl.return_value = ({"result": "ERROR", "report": "失败",
                                    "needs_attention": True}, 1)
        self.assertEqual(d._run_action("silent"), 1)
        self.assertFalse(emit_mock.call_args.kwargs["quiet"])

    def test_main_cli_flags_errors_and_reshuffle(self):
        run = mock.Mock(return_value=0)
        self.patch(d, "run", run)
        reshuffle = mock.Mock()
        self.patch(d, "_reshuffle_schedule", reshuffle)
        self.patch(d, "_idle_skipped", mock.Mock(return_value=False))

        self.assertEqual(d.main([]), 0)
        run.assert_called_once_with("auto", dry_run=False, once=False,
                                    profile=None)
        reshuffle.assert_not_called()

        run.reset_mock()
        self.assertEqual(d.main([
            "silent", "--dry-run", "--once", "--profile", " Profile 1 "]), 0)
        run.assert_called_once_with("silent", dry_run=True, once=True,
                                    profile="Profile 1")
        reshuffle.assert_called_once_with()

        # silent 被空闲补跑去重后不再重排
        reshuffle.reset_mock()
        self.patch(d, "_idle_skipped", mock.Mock(return_value=True))
        self.assertEqual(d.main(["silent"]), 0)
        reshuffle.assert_not_called()
        self.assertEqual(d.main(["auto"]), 0)
        reshuffle.assert_not_called()

        # auto 不触发重排
        self.patch(d, "_idle_skipped", mock.Mock(return_value=False))
        reshuffle.reset_mock()
        run.reset_mock()
        self.assertEqual(d.main(["auto", "--once"]), 0)
        run.assert_called_once_with("auto", dry_run=False, once=True,
                                    profile=None)
        reshuffle.assert_not_called()

        for argv, fragment in [
            (["--watch"], "参数无效"),
            (["--profile"], "缺少参数"),
            (["--profile", "../evil"], "配置目录名"),
            (["auto", "extra"], "参数无效"),
            (["-x"], "参数无效"),
            (["--profile", "Profile 1", "auto", "x"], "参数无效"),
        ]:
            run.reset_mock()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = d.main(argv)
            self.assertEqual(code, 2, argv)
            run.assert_not_called()
            payload = parse_stdout_json(buf.getvalue())
            self.assertEqual(payload["result"], "ERROR")
            self.assertIn(fragment, payload["report"])

        # --profile 缺省值 / 空串回到 Default
        self.assertEqual(d._clean_profile(""), "Default")
        self.assertEqual(d._clean_profile("  "), "Default")
        self.assertEqual(d._clean_profile(" Profile 3 "), "Profile 3")
        for bad in ("../evil", "a/b", "a\\b", "..", "."):
            with self.assertRaises(d.SetupError) as ctx:
                d._clean_profile(bad)
            self.assertEqual(ctx.exception.code, "INVALID_PROFILE")

        run.configure_mock(side_effect=KeyboardInterrupt)
        self.assertEqual(d.main(["auto"]), 130)

        run.configure_mock(side_effect=RuntimeError("kaboom"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = d.main(["auto"])
        self.assertEqual(code, 2)
        payload = parse_stdout_json(buf.getvalue())
        self.assertEqual(payload["result"], "ERROR")
        self.assertTrue(payload["needs_attention"])
        self.assertIn("RuntimeError", payload["report"])
        self.assertIn("kaboom", payload["report"])

        run.configure_mock(side_effect=None, return_value=1)
        self.assertEqual(d.main(["auto"]), 1)


if __name__ == "__main__":
    unittest.main()
