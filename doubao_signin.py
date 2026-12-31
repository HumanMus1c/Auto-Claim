"""豆包每日签到（「天天领额度」，每天 +200 体验额度）。

协议与 Cookie 解密方案参考 AICivilization/dsh-checkin-all（MIT）与
tututashu/doubao-auto-checkin（MIT）：

  POST https://www.doubao.com/alice/ug/campaign/v3/detail/
  POST https://www.doubao.com/alice/ug/campaign/landing/checkin

鉴权需要 doubao.com 的登录 Cookie（sessionid）。状态查询、账号读取仍走标准库
HTTP / SQLite；2026-10-31 起脚本直接调用 checkin 会被服务端以 710010702 拒绝，
实际领取改用官方豆包电脑版页面里的「立即签到」按钮（本机 CDP 9222，纯标准库
WebSocket 驱动，不依赖 Playwright / Node）：

  * 自动读取本机豆包电脑版 / Chrome / Edge / Brave 的 Cookie SQLite 库；
  * Windows 用当前用户的 DPAPI 解开 Local State 里的密钥，再用系统 CNG
    （或已安装的 cryptography）做 AES-256-GCM 解密；
  * macOS 从钥匙串读取「Safe Storage」口令，PBKDF2-HMAC-SHA1 派生
    AES-128-CBC 密钥，AES 这一小步交给 Node（或 cryptography）完成；
  * 也支持环境变量 DOUBAO_COOKIE 直接提供 Cookie 串，以及把读到的账号
    用 DPAPI 加密保存到本地多账号库（import-local）；
  * 豆包电脑版未运行时自动带 --remote-debugging-port=9222 拉起；若客户端
    已在运行但没开调试端口，会明确报错而不是静默当成已签到。

Cookie 原文不会写日志、不会出现在输出 JSON 里，日志统一脱敏。

用法：
  python doubao_signin.py auto          # 签到，输出一行 JSON
  python doubao_signin.py silent        # 计划任务用，结果写 doubao_signin.log
  python doubao_signin.py status        # 只查签到状态，不领取
  python doubao_signin.py doctor        # 离线检查本机登录态，不联网
  python doubao_signin.py import-local  # 扫描本机浏览器/客户端并导入账号
  python doubao_signin.py auto --dry-run
  python doubao_signin.py auto --once
  python doubao_signin.py import-local --profile "Profile 1"

退出码：0 已领/今日已领/确实没有每日签到任务/查询成功；1 失败（含上游系统错误）；
2 没有登录态、无账号或参数错误。
"""

import base64
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import idle_trigger
except Exception:
    # 计划任务可能直接跑 pythonw doubao_signin.py，此时 dashboard/ 不在 sys.path
    _dashboard_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "dashboard")
    if os.path.isdir(_dashboard_dir) and _dashboard_dir not in sys.path:
        sys.path.insert(0, _dashboard_dir)
    try:
        import idle_trigger
    except Exception:
        idle_trigger = None

# 空闲补跑：计划任务除了随机时刻还挂着空闲触发器，机器空闲就补一次；
# 只在 silent（计划任务）动作上去重，手工 auto / status 永远照常执行。
IDLE_ACTIONS = ("silent",)
RECORD_ACTIONS = ("auto", "silent")

VERSION = "1.0.0"

DETAIL_URL = "https://www.doubao.com/alice/ug/campaign/v3/detail/"
CHECKIN_URL = "https://www.doubao.com/alice/ug/campaign/landing/checkin"
DETAIL_PATH = "/alice/ug/campaign/v3/detail/"
CHECKIN_PATH = "/alice/ug/campaign/landing/checkin"
CAMPAIGN_GROUP = "pc_incentive_task_mvp_v3"
AGENT_EXPLORE_URL = "https://www.doubao.com/pc/agent-explore"
LOGIN_INVALID = 710012001

CHECKIN_TZ = "Asia/Shanghai"
TZ_CN = timezone(timedelta(hours=8))
REQUEST_TIMEOUT = 20
RETRY_DELAYS = (3, 8, 20)
BUDGET_SECONDS = 240.0

CLIENT_PC_VERSION = "2.40.20"
CLIENT_DOUBAO_PC_VERSION = "5.78.94"
CLIENT_RUNTIME_VERSION = "5.78.94"
CLIENT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/147.0.7727.149 Safari/537.36 "
    "SamanthaDoubao/2.40.20"
)

# 与豆包电脑版请求保持一致的固定平台参数（顺序与客户端一致）。
COMMON_PARAMS = (
    ("version_code", "20800"),
    ("language", "zh"),
    ("device_platform", "web"),
    ("doubao_device_platform", "web"),
    ("aid", "497858"),
    ("os", ""),
    ("real_aid", "497858"),
    ("pkg_type", "release_version"),
    ("device_id", ""),
    ("pc_version", CLIENT_PC_VERSION),
    ("doubao_pc_version", CLIENT_DOUBAO_PC_VERSION),
    ("samantha_web", "1"),
    ("web_platform", "desktop"),
    ("use-olympus-account", "1"),
    ("runtime_version", CLIENT_RUNTIME_VERSION),
    ("runtime", "web"),
)

DEFAULT_CDP_URL = "http://127.0.0.1:9222"
CDP_READY_TIMEOUT = 25.0
CDP_LAUNCH_COOLDOWN = 120.0
CDP_PAGE_READY_TIMEOUT = 20.0
CDP_BUTTON_WAIT_SECONDS = 25.0
CDP_CONFIRM_SECONDS = 15.0
CDP_JS_CLICK_FALLBACK_SECONDS = 3.0

HOSTS = ("doubao.com", ".doubao.com", "www.doubao.com")
SESSION_COOKIE = "sessionid"
CHROMIUM_EPOCH_OFFSET_MS = 11_644_473_600_000
DB_MIN_HOST_HASH_VERSION = 24

FAILURE_RESULTS = (
    "ERROR", "NETWORK", "TIMEOUT", "NO_AUTH", "AUTH_ERROR", "AUTH_REJECTED",
    "FAILED", "NO_ACCOUNT", "FORBIDDEN",
)
QUIET_RESULTS = ("ALREADY", "NO_TASK")

IS_WINDOWS = sys.platform == "win32" or os.name == "nt"
_started_at = time.monotonic()
_sensitive_values = set()
_KEY_CACHE = {}
_PASSWORD_CACHE = {}
_CLIENT_LAUNCH_AT = 0.0
_CLIENT_LAUNCH_ERROR = ""


# ---------------------------------------------------------------- 异常

class DoubaoError(Exception):
    def __init__(self, message, code="DOUBAO_ERROR", detail=None):
        super().__init__(message)
        self.code = code
        self.detail = detail


class DoubaoAuthError(DoubaoError):
    def __init__(self, message="豆包登录已过期（Cookie 失效）"):
        super().__init__(message, code="AUTH_REJECTED")


class DoubaoNoTaskError(DoubaoError):
    def __init__(self, message, detail=None):
        super().__init__(message, code="DOUBAO_NO_TASK", detail=detail)


class DoubaoClientUnavailable(DoubaoError):
    """豆包电脑版未安装 / 未启动 / 未开启 CDP 调试端口。"""

    def __init__(self, message):
        super().__init__(message, code="CLIENT_UNAVAILABLE")


class SetupError(DoubaoError):
    """本机 Cookie 库 / 密钥无法读取。"""

    def __init__(self, message, code="COOKIE_READ_FAILED"):
        super().__init__(message, code=code)


class CookieDecryptError(DoubaoError):
    def __init__(self, message, code="COOKIE_DECRYPT_FAILED"):
        super().__init__(message, code=code)


# ---------------------------------------------------------------- 基础工具

def _env_flag(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _remaining():
    return BUDGET_SECONDS - (time.monotonic() - _started_at)


def _now_ms():
    return int(time.time() * 1000)


def _beijing_day_key(ms=None):
    if not ms:
        return datetime.now(TZ_CN).strftime("%Y-%m-%d")
    return datetime.fromtimestamp(float(ms) / 1000.0, TZ_CN).strftime("%Y-%m-%d")


def _short(value, limit=200):
    text = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, default=str)
    text = " ".join(str(text).split())
    return text[:limit] + ("…" if len(text) > limit else "")


def _result(name, report, **extra):
    out = {"result": name, "report": report,
           "needs_attention": name in FAILURE_RESULTS}
    out.update(extra)
    return out


# ---------------------------------------------------------------- 路径

def _home():
    return os.path.expanduser("~")


def data_dir():
    override = os.environ.get("DOUBAO_DATA_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    base = os.environ.get("APPDATA")
    if not base:
        base = os.path.join(_home(), "AppData", "Roaming")
    return os.path.join(base, "Auto-Claim", "doubao")


def store_path():
    return os.path.join(data_dir(), "accounts.json")


def log_path():
    override = os.environ.get("DOUBAO_SIGNIN_LOG")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "doubao_signin.log")


# ---------------------------------------------------------------- 敏感数据保护

if os.name == "nt":
    import ctypes
    import ctypes.wintypes as _wt

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", _wt.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    class _AeadInfo(ctypes.Structure):  # BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO
        _fields_ = [
            ("cbSize", _wt.ULONG), ("dwInfoVersion", _wt.ULONG),
            ("pbNonce", ctypes.POINTER(ctypes.c_ubyte)), ("cbNonce", _wt.ULONG),
            ("pbAuthData", ctypes.POINTER(ctypes.c_ubyte)), ("cbAuthData", _wt.ULONG),
            ("pbTag", ctypes.POINTER(ctypes.c_ubyte)), ("cbTag", _wt.ULONG),
            ("pbMacContext", ctypes.POINTER(ctypes.c_ubyte)), ("cbMacContext", _wt.ULONG),
            ("cbAAD", _wt.ULONG), ("cbData", ctypes.c_ulonglong), ("dwFlags", _wt.ULONG),
        ]

    def _dpapi(data, protect):
        src = _DataBlob(len(data), ctypes.create_string_buffer(data, len(data)))
        dst = _DataBlob()
        func = (ctypes.windll.crypt32.CryptProtectData if protect
                else ctypes.windll.crypt32.CryptUnprotectData)
        # CryptProtectData(pDataIn, description, entropy, reserved, prompt, flags, pDataOut)
        if not func(ctypes.byref(src), None, None, None, None, 0,
                    ctypes.byref(dst)):
            raise OSError("DPAPI 操作失败")
        try:
            return ctypes.string_at(dst.pbData, dst.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(dst.pbData)

    def _dpapi_unprotect(data):
        return _dpapi(data, False)

    def _dpapi_protect(data):
        return _dpapi(data, True)

else:
    def _dpapi_unprotect(data):
        raise OSError("当前平台不支持 DPAPI")

    def _dpapi_protect(data):
        raise OSError("当前平台不支持 DPAPI")


def _seal(value):
    """把敏感值加密落盘；非 Windows 原样保存（仅用于测试/开发，文件 0600）。"""
    if value is None or value == "":
        return value
    if os.name != "nt":
        return value
    try:
        blob = _dpapi_protect(str(value).encode("utf-8"))
        return "dpapi:" + base64.b64encode(blob).decode("ascii")
    except Exception:
        # DPAPI 失败时保留原值，避免直接丢凭据导致下次要重新导入。
        return value


def _unseal(value):
    if value is None or value == "":
        return value
    if not isinstance(value, str) or not value.startswith("dpapi:"):
        return value
    if os.name != "nt":
        return None
    try:
        blob = base64.b64decode(value[6:])
        return _dpapi_unprotect(blob).decode("utf-8")
    except Exception:
        return None


# ---------------------------------------------------------------- AES 解密

def _aes_gcm_decrypt(key, nonce, ciphertext, tag):
    """AES-GCM 解密：优先 cryptography，否则走 Windows 自带 CNG。"""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        AESGCM = None
    if AESGCM is not None:
        try:
            return AESGCM(key).decrypt(nonce, ciphertext + tag, None)
        except Exception as exc:
            raise CookieDecryptError("Cookie AES-GCM 认证失败（%s）"
                                     % type(exc).__name__) from exc
    if os.name != "nt":
        raise CookieDecryptError("缺少 AES-GCM 运行时（安装 cryptography 重试）")
    try:
        import ctypes
        import ctypes.wintypes as wt
    except Exception as exc:
        raise CookieDecryptError("无法加载 Windows CNG：%s" % exc) from exc

    class _AeadInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.ULONG), ("dwInfoVersion", wt.ULONG),
            ("pbNonce", ctypes.POINTER(ctypes.c_ubyte)), ("cbNonce", wt.ULONG),
            ("pbAuthData", ctypes.POINTER(ctypes.c_ubyte)), ("cbAuthData", wt.ULONG),
            ("pbTag", ctypes.POINTER(ctypes.c_ubyte)), ("cbTag", wt.ULONG),
            ("pbMacContext", ctypes.POINTER(ctypes.c_ubyte)), ("cbMacContext", wt.ULONG),
            ("cbAAD", wt.ULONG), ("cbData", ctypes.c_ulonglong), ("dwFlags", wt.ULONG),
        ]

    bcrypt = ctypes.WinDLL("bcrypt.dll")

    def chk(res, what):
        if res != 0:
            raise CookieDecryptError("CNG %s 失败 NTSTATUS=0x%08x"
                                     % (what, res & 0xFFFFFFFF))

    h_alg = ctypes.c_void_p()
    h_key = ctypes.c_void_p()
    try:
        chk(bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(h_alg), "AES", None, 0),
            "OpenAlg")
        mode = "ChainingModeGCM"
        chk(bcrypt.BCryptSetProperty(h_alg, "ChainingMode", mode,
                                     (len(mode) + 1) * 2, 0), "SetProperty")
        kbuf = ctypes.create_string_buffer(key, len(key))
        chk(bcrypt.BCryptGenerateSymmetricKey(h_alg, ctypes.byref(h_key), None, 0,
                                              kbuf, len(key), 0), "GenKey")
        nbuf = (ctypes.c_ubyte * len(nonce)).from_buffer_copy(nonce)
        tbuf = (ctypes.c_ubyte * len(tag)).from_buffer_copy(tag)
        info = _AeadInfo()
        info.cbSize = ctypes.sizeof(_AeadInfo)
        info.dwInfoVersion = 1
        info.pbNonce = ctypes.cast(nbuf, ctypes.POINTER(ctypes.c_ubyte))
        info.cbNonce = len(nonce)
        info.pbTag = ctypes.cast(tbuf, ctypes.POINTER(ctypes.c_ubyte))
        info.cbTag = len(tag)
        ibuf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
        obuf = ctypes.create_string_buffer(max(1, len(ciphertext)))
        done = ctypes.c_ulong()
        chk(bcrypt.BCryptDecrypt(h_key, ibuf, len(ciphertext), ctypes.byref(info),
                                 None, 0, obuf, len(ciphertext), ctypes.byref(done), 0),
            "Decrypt")
        return obuf.raw[:done.value]
    finally:
        if h_key:
            bcrypt.BCryptDestroyKey(h_key)
        if h_alg:
            bcrypt.BCryptCloseAlgorithmProvider(h_alg, 0)


_MAC_NODE_HELPER = r"""
'use strict';
const crypto = require('crypto');
let chunks = [];
process.stdin.on('data', (c) => chunks.push(c));
process.stdin.on('end', () => {
  try {
    const req = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    const key = Buffer.from(req.key, 'hex');
    const data = Buffer.from(req.data, 'hex');
    const d = crypto.createDecipheriv('aes-128-cbc', key, Buffer.alloc(16, 0x20));
    const plain = Buffer.concat([d.update(data), d.final()]);
    process.stdout.write(JSON.stringify({ok: true, plain: plain.toString('base64')}));
  } catch (err) {
    process.stdout.write(JSON.stringify({ok: false, error: String((err && err.message) || err)}));
  }
});
"""


def _find_mac_node():
    override = (os.environ.get("DOUBAO_NODE") or "").strip()
    if override and os.path.isfile(override):
        return override
    found = shutil.which("node") or shutil.which("nodejs")
    if found:
        return found
    if sys.platform == "darwin":
        candidates = [
            "/Applications/Doubao.app/Contents/MacOS/Doubao",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ]
        for path in candidates:
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


def _aes_cbc_decrypt_node(key, blob):
    node = _find_mac_node()
    if not node:
        raise CookieDecryptError(
            "缺少 AES-CBC 解密运行时（安装 Node 或 cryptography 后重试）")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("NODE_", "ELECTRON_"))}
    env["ELECTRON_RUN_AS_NODE"] = "1"
    payload = json.dumps({"key": key.hex(), "data": blob.hex()}).encode("ascii")
    try:
        proc = subprocess.run([node, "-e", _MAC_NODE_HELPER], input=payload,
                              capture_output=True, timeout=20, env=env,
                              shell=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CookieDecryptError("AES-CBC 解密助手启动失败（%s）"
                                 % type(exc).__name__) from exc
    try:
        reply = json.loads((proc.stdout or b"").decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise CookieDecryptError("AES-CBC 解密助手返回无法解析") from exc
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        raise CookieDecryptError("AES-CBC 解密失败（%s）"
                                 % (reply.get("error") if isinstance(reply, dict)
                                    else "unknown"))
    return base64.b64decode(reply.get("plain") or "")


def _aes_cbc_decrypt(key, blob):
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        return _aes_cbc_decrypt_node(key, blob)
    try:
        decryptor = Cipher(algorithms.AES(key),
                           modes.CBC(b"\x20" * 16)).decryptor()
        plain = decryptor.update(blob) + decryptor.finalize()
    except Exception as exc:
        raise CookieDecryptError("Cookie AES-CBC 解密失败（%s）"
                                 % type(exc).__name__) from exc
    if not plain:
        raise CookieDecryptError("Cookie AES-CBC 解密结果为空")
    pad = plain[-1]
    if not 1 <= pad <= 16 or plain[-pad:] != bytes([pad]) * pad:
        raise CookieDecryptError("Cookie AES-CBC 填充无效")
    return plain[:-pad]


def decrypt_cookie_value(encrypted, key, platform, db_version, host_key=""):
    """解开一个 Chromium Cookie 的 encrypted_value。

    返回明文字符串；读不了（如 v20 应用绑定加密）抛 CookieDecryptError。
    """
    tag = bytes(encrypted[:3])
    if tag not in (b"v10", b"v11"):
        if tag == b"v20":
            raise CookieDecryptError(
                "Cookie 用的是新版 v20 加密，脚本暂不支持；请手动粘贴 Cookie 或重新登录")
        raise CookieDecryptError("Cookie 加密格式未知（%r）" % tag)
    body = bytes(encrypted[3:])
    is_windows = platform == "win32"
    if is_windows:
        if len(body) < 12 + 16:
            raise CookieDecryptError("Windows Cookie 密文过短")
        nonce = body[:12]
        ciphertext = body[12:-16]
        auth_tag = body[-16:]
        plain = _aes_gcm_decrypt(key, nonce, ciphertext, auth_tag)
    else:
        if not body or len(body) % 16:
            raise CookieDecryptError("macOS Cookie 密文长度无效")
        plain = _aes_cbc_decrypt(key[:16], body)
    if db_version >= DB_MIN_HOST_HASH_VERSION:
        if len(plain) < 32:
            raise CookieDecryptError("Cookie 明文缺少 host 哈希前缀")
        plain = plain[32:]
    elif host_key and len(plain) >= 32 \
            and plain[:32] == hashlib.sha256(host_key.encode("utf-8")).digest():
        plain = plain[32:]
    try:
        return plain.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CookieDecryptError("Cookie 明文不是 UTF-8") from exc


# ---------------------------------------------------------------- Cookie 库定位

def _clean_profile(profile):
    profile = (profile or "").strip() or "Default"
    if os.path.basename(profile) != profile or profile in (".", "..") \
            or "/" in profile or "\\" in profile:
        raise SetupError("DOUBAO_PROFILE 必须是客户端配置目录名（例如 Default）",
                         code="INVALID_PROFILE")
    return profile


def cookie_stores(home=None, platform=None, env=None):
    """返回本机 Chromium 系 Cookie 库根目录列表：{label, root, services}。"""
    home = home or _home()
    platform = platform or sys.platform
    env = env if env is not None else os.environ
    stores = []
    if platform == "darwin":
        base = os.path.join(home, "Library", "Application Support")
        stores.extend([
            {"label": "豆包电脑版", "root": os.path.join(base, "DoubaoWork"),
             "services": ["DoubaoWork Browser Safe Storage",
                          "DoubaoWork Safe Storage"]},
            {"label": "豆包", "root": os.path.join(base, "Doubao"),
             "services": ["Doubao Browser Safe Storage",
                          "Doubao Safe Storage"]},
            {"label": "Chrome", "root": os.path.join(base, "Google", "Chrome"),
             "services": ["Chrome Safe Storage"]},
            {"label": "Edge", "root": os.path.join(base, "Microsoft", "Edge"),
             "services": ["Microsoft Edge Safe Storage"]},
            {"label": "Brave",
             "root": os.path.join(base, "BraveSoftware", "Brave-Browser"),
             "services": ["Brave Safe Storage"]},
        ])
        return stores
    if platform == "win32":
        local = env.get("LOCALAPPDATA") or os.path.join(
            home, "AppData", "Local")
        roaming = env.get("APPDATA") or os.path.join(
            home, "AppData", "Roaming")
        candidates = [
            ("豆包电脑版", os.path.join(local, "DoubaoWork", "User Data")),
            ("豆包电脑版", os.path.join(local, "DoubaoWork")),
            ("豆包电脑版", os.path.join(roaming, "DoubaoWork")),
            ("豆包电脑版", os.path.join(roaming, "DoubaoWork", "User Data")),
            ("豆包", os.path.join(local, "Doubao", "User Data")),
            ("豆包", os.path.join(local, "Doubao")),
            ("Chrome", os.path.join(local, "Google", "Chrome", "User Data")),
            ("Edge", os.path.join(local, "Microsoft", "Edge", "User Data")),
            ("Brave", os.path.join(local, "BraveSoftware",
                                   "Brave-Browser", "User Data")),
        ]
        seen = set()
        for label, root in candidates:
            key = os.path.normcase(os.path.abspath(root))
            if key in seen:
                continue
            seen.add(key)
            stores.append({"label": label, "root": root, "services": []})
        # 兼容安装目录名带 doubao 的其它非 Work 配置（豆包国际版等）。
        try:
            names = sorted(os.listdir(local))
        except OSError:
            names = []
        for name in names:
            if "doubao" not in name.casefold() or "work" in name.casefold():
                continue
            directory = os.path.join(local, name)
            if not os.path.isdir(directory):
                continue
            for candidate in (directory,
                              os.path.join(directory, "User Data")):
                key = os.path.normcase(os.path.abspath(candidate))
                if key in seen or not os.path.isdir(candidate):
                    continue
                seen.add(key)
                stores.append({"label": "豆包", "root": candidate,
                               "services": []})
        return stores
    return stores


def _cookie_db(path):
    """只读查询一个 Cookies SQLite 库（先拷贝，避免锁库/写锁）。"""
    temp_dir = tempfile.mkdtemp(prefix="doubao-cookie-")
    copy = os.path.join(temp_dir, "Cookies")
    try:
        shutil.copy2(path, copy)
        for suffix in ("-wal", "-journal", "-shm"):
            extra = path + suffix
            if os.path.isfile(extra):
                try:
                    shutil.copy2(extra, copy + suffix)
                except OSError:
                    pass
        rows, version = [], 0
        con = sqlite3.connect(copy, timeout=3)
        try:
            try:
                cur = con.execute(
                    "SELECT host_key, name, value, encrypted_value, expires_utc "
                    "FROM cookies WHERE host_key IN (?, ?, ?)",
                    HOSTS)
                for host, name, value, encrypted, expires in cur.fetchall():
                    rows.append({
                        "host_key": host,
                        "name": name,
                        "value": value or "",
                        "encrypted_value": bytes(encrypted or b""),
                        "expires_utc": int(expires or 0),
                    })
            except sqlite3.DatabaseError as exc:
                raise SetupError("无法读取豆包 Cookie 库：%s" % exc,
                                 code="COOKIE_DB_ERROR") from exc
            try:
                cur = con.execute("SELECT value FROM meta WHERE key = 'version'")
                found = cur.fetchone()
                if found is not None:
                    try:
                        version = int(str(found[0]).strip())
                    except (TypeError, ValueError):
                        version = 0
            except sqlite3.Error:
                version = 0
        finally:
            con.close()
        return rows, version, copy
    except (OSError, sqlite3.Error) as exc:
        if isinstance(exc, SetupError):
            raise
        raise SetupError("无法读取豆包 Cookie 库：%s" % type(exc).__name__,
                         code="COOKIE_DB_ERROR") from exc
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _profiles_in(root):
    """列出某个用户数据目录里的配置目录名（Default、Profile N）。"""
    names = []
    try:
        entries = os.listdir(root)
    except OSError:
        return names
    for name in entries:
        if name == "Default" or re.match(r"^Profile \d+$", name):
            if os.path.isdir(os.path.join(root, name)):
                names.append(name)
    names.sort(key=lambda item: (0 if item == "Default" else 1,
                                 int(item.split()[-1]) if item != "Default" else 0))
    return names


def _db_for_profile(profile_dir):
    for rel in (("Network", "Cookies"), ("Cookies",)):
        candidate = os.path.join(profile_dir, *rel)
        if os.path.isfile(candidate):
            return candidate
    return None


def _override_store(env):
    """DOUBAO_COOKIE_DB 指定的自定义 Cookie 库（测试/便携安装）。"""
    override = (env.get("DOUBAO_COOKIE_DB") or "").strip()
    if not override:
        return None
    db = os.path.abspath(os.path.expanduser(override))
    if not os.path.isfile(db):
        return None
    root = os.path.dirname(db)
    for _ in range(4):
        if os.path.isfile(os.path.join(root, "Local State")):
            break
        parent = os.path.dirname(root)
        if parent == root:
            break
        root = parent
    return {
        "label": "自定义 Cookie 库",
        "root": root,
        "services": ["DoubaoWork Browser Safe Storage",
                     "DoubaoWork Safe Storage",
                     "Doubao Browser Safe Storage", "Doubao Safe Storage",
                     "Chrome Safe Storage", "Microsoft Edge Safe Storage",
                     "Brave Safe Storage"],
        "_direct": db,
    }


def _cookie_dbs(store, env=None):
    """返回 store 下的所有 Cookie 库：{file, profile, label, store}。"""
    out = []
    if store.get("_direct"):
        return [{"file": store["_direct"], "profile": "",
                 "label": store["label"], "store": store}]
    root = store["root"]
    if not os.path.isdir(root):
        return out
    profiles = _profiles_in(root)
    # 少数 macOS 安装直接把 Cookies 放在根目录下。
    direct = _db_for_profile(root)
    if direct and not profiles:
        profiles = [""]
        out.append({"file": direct, "profile": "",
                    "label": store["label"], "store": store})
        return out
    for profile in profiles:
        db = _db_for_profile(os.path.join(root, profile))
        if not db:
            continue
        label = store["label"]
        if profile and profile != "Default":
            label = "%s（%s）" % (label, profile)
        out.append({"file": db, "profile": profile, "label": label,
                    "store": store})
    return out


def _profile_filter(profile=None):
    raw = (profile or os.environ.get("DOUBAO_PROFILE") or "Default").strip()
    return _clean_profile(raw)


def find_doubao_logins(profile=None, env=None, now_ms=None, home=None,
                       platform=None):
    """只看哪些 Cookie 库里有未过期的 sessionid（不解密、不碰钥匙串）。"""
    env = os.environ if env is None else env
    now_ms = _now_ms() if now_ms is None else now_ms
    selected = profile or env.get("DOUBAO_PROFILE")
    wanted = _profile_filter(selected) if selected else None
    override = _override_store(env)
    stores = [override] if override else cookie_stores(home, platform, env)
    found = []
    seen_files = set()
    for store in stores:
        dbs = _cookie_dbs(store, env)
        if not dbs:
            continue
        for db in dbs:
            file_key = os.path.normcase(os.path.abspath(db["file"]))
            if file_key in seen_files:
                continue
            if wanted and db["profile"] and db["profile"] != wanted:
                continue
            try:
                rows, _, _ = _cookie_db(db["file"])
            except DoubaoError:
                continue
            for row in rows:
                if row["name"] != SESSION_COOKIE:
                    continue
                if not _alive(row["expires_utc"], now_ms):
                    continue
                seen_files.add(file_key)
                found.append({"label": db["label"], "file": db["file"],
                              "profile": db["profile"], "store": store})
                break
    return found


def _alive(expires_utc, now_ms):
    """Chromium 时间（1601 起微秒）；0/缺失视为会话 Cookie 不过期。"""
    if not expires_utc:
        return True
    expires_ms = int(expires_utc) // 1000 - CHROMIUM_EPOCH_OFFSET_MS
    return expires_ms > now_ms


# ---------------------------------------------------------------- 密钥获取

def _windows_key(root, env=None):
    env = os.environ if env is None else env
    cache_key = ("win", os.path.normcase(os.path.abspath(root)))
    if cache_key in _KEY_CACHE:
        return _KEY_CACHE[cache_key]
    state_path = (env.get("DOUBAO_LOCAL_STATE")
                  or os.path.join(root, "Local State"))
    try:
        with open(state_path, "r", encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError) as exc:
        raise SetupError("读不到豆包 Cookie 密钥（Local State）：%s"
                         % type(exc).__name__, code="LOCAL_STATE_ERROR") from exc
    crypt = state.get("os_crypt") if isinstance(state, dict) else None
    encrypted_key = crypt.get("encrypted_key") if isinstance(crypt, dict) else None
    try:
        blob = base64.b64decode(encrypted_key or "", validate=True)
    except (ValueError, TypeError) as exc:
        raise SetupError("Local State 里的 Cookie 密钥格式无效",
                         code="LOCAL_STATE_ERROR") from exc
    if blob[:5] != b"DPAPI":
        raise SetupError("Local State 里的 Cookie 密钥不是 DPAPI 格式",
                         code="LOCAL_STATE_ERROR")
    try:
        key = _dpapi_unprotect(blob[5:])
    except Exception as exc:
        raise SetupError("解不开豆包 Cookie 密钥（%s）" % type(exc).__name__,
                         code="DPAPI_ERROR") from exc
    if len(key) not in (16, 32):
        raise SetupError("豆包 Cookie 密钥长度异常", code="LOCAL_STATE_ERROR")
    _KEY_CACHE[cache_key] = key
    return key


def _keychain_password(services):
    for service in services or ():
        cache_key = ("mac", service)
        if cache_key in _PASSWORD_CACHE:
            return _PASSWORD_CACHE[cache_key]
        try:
            result = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-w", "-s", service],
                capture_output=True, timeout=120, shell=False)
        except (OSError, subprocess.SubprocessError):
            continue
        stderr = (result.stderr or b"").decode("utf-8", "replace")
        if result.returncode == 0:
            password = (result.stdout or b"").decode("utf-8", "replace").rstrip("\r\n")
            if password:
                _PASSWORD_CACHE[cache_key] = password
                return password
            continue
        if re.search(r"cancel|denied|拒绝|取消|interaction not allowed", stderr, re.I) \
                or result.returncode == 128:
            raise SetupError("钥匙串读取被取消或拒绝（%s）" % service,
                             code="KEYCHAIN_DENIED")
    return None


def _mac_key(store):
    cache_key = ("mac-key", tuple(store.get("services") or ()))
    if cache_key in _KEY_CACHE:
        return _KEY_CACHE[cache_key]
    password = _keychain_password(store.get("services"))
    if not password:
        raise SetupError("钥匙串里没找到豆包的 Cookie 密钥（%s）"
                         % "、".join(store.get("services") or ["Safe Storage"]),
                         code="KEYCHAIN_NOT_FOUND")
    key = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"),
                              b"saltysalt", 1003, dklen=16)
    _KEY_CACHE[cache_key] = key
    return key


# ---------------------------------------------------------------- Cookie 组装

def normalize_cookie(raw):
    """把粘贴的 Cookie 串规整成 'a=b; c=d'。"""
    text = str(raw or "")
    text = re.sub(r"^\s*cookie\s*:\s*", "", text, flags=re.I)
    text = re.sub(r"[\r\n]+", " ", text)
    text = re.sub(r"\s*;\s*", "; ", text)
    text = re.sub(r";\s*$", "", text).strip()
    return text


def _cookie_value(cookie, name):
    for part in normalize_cookie(cookie).split(";"):
        item = part.strip()
        if not item or "=" not in item:
            continue
        key, value = item.split("=", 1)
        if key.strip() == name:
            return value.strip()
    return ""


def _register_sensitive_cookie(cookie):
    text = normalize_cookie(cookie)
    value = _cookie_value(text, SESSION_COOKIE)
    if value:
        _sensitive_values.add(value)
    for part in text.split(";"):
        if "=" not in part:
            continue
        item = part.split("=", 1)[1].strip()
        # 随机令牌通常很长；短值（zh、1 等）不参与替换以免误伤报告文本。
        if len(item) >= 12 and item not in ("true", "false"):
            _sensitive_values.add(item)
    # 整串也加入脱敏，避免任何拼装后的原文泄漏。
    if text:
        _sensitive_values.add(text)


def read_doubao_cookie(login, platform=None, now_ms=None, key_override=None,
                       env=None):
    """读出一处登录的完整 Cookie 串（a=1; b=2）。"""
    platform = platform or sys.platform
    now_ms = _now_ms() if now_ms is None else now_ms
    env = os.environ if env is None else env
    rows, version, _ = _cookie_db(login["file"])
    store = login.get("store") or {}
    if key_override is not None:
        key = key_override
    elif platform == "win32":
        key = _windows_key(store.get("root") or os.path.dirname(login["file"]),
                           env)
    elif platform == "darwin":
        key = _mac_key(store)
    else:
        raise SetupError("自动读取豆包登录态仅支持 Windows 与 macOS；"
                         "请设置 DOUBAO_COOKIE 手动提供 Cookie")

    by_name = {}
    unreadable = 0
    saw_v20 = False
    for row in rows:
        if not _alive(row["expires_utc"], now_ms):
            continue
        value = row["value"]
        if not value and row["encrypted_value"]:
            try:
                if bytes(row["encrypted_value"][:3]) == b"v20":
                    saw_v20 = True
                value = decrypt_cookie_value(
                    row["encrypted_value"], key, platform, version,
                    host_key=row["host_key"])
            except CookieDecryptError:
                unreadable += 1
                value = None
        if not value:
            continue
        prev = by_name.get(row["name"])
        if prev is None or len(row["host_key"]) > len(prev["host"]):
            by_name[row["name"]] = {"host": row["host_key"], "value": value}
    label = login.get("label") or "豆包"
    if SESSION_COOKIE not in by_name:
        if saw_v20:
            raise SetupError(
                "%s 的 Cookie 用了新版 v20 加密，脚本读不了；请在本脚本里手动粘贴 "
                "Cookie（或重新登录后重试）" % label, code="COOKIE_V20")
        if unreadable:
            raise SetupError(
                "%s 的 Cookie 解密失败（密钥不匹配或加密方式已更新），"
                "请手动粘贴 Cookie" % label, code="COOKIE_DECRYPT_FAILED")
        raise SetupError("%s 里的豆包登录不完整（缺少 sessionid）" % label,
                         code="COOKIE_INCOMPLETE")
    cookie = "; ".join("%s=%s" % (name, item["value"])
                       for name, item in by_name.items())
    _register_sensitive_cookie(cookie)
    return cookie


# ---------------------------------------------------------------- 多账号存储

def _seed_for_cookie(cookie):
    session = _cookie_value(cookie, SESSION_COOKIE) or normalize_cookie(cookie)
    return hashlib.sha256(("doubao-seed:" + session).encode("utf-8")).hexdigest()[:24]


def _account_id(cookie, seed=""):
    session = _cookie_value(cookie, SESSION_COOKIE)
    basis = session or seed or normalize_cookie(cookie)
    return "db-" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:10]


def _write_private_file(path, text):
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, mode=0o700, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    tmp = "%s.%d.%s.tmp" % (path, os.getpid(), uuid.uuid4().hex[:8])
    fd = None
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            fd = None
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _raw_items():
    """读取账号库原始记录（cookie 保持落盘时的密文，不触发解密）。"""
    path = store_path()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise SetupError("豆包账号库读不出来：%s" % type(exc).__name__,
                         code="STORE_CORRUPT") from exc
    items = data.get("accounts") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    return [dict(item) for item in items if isinstance(item, dict)]


def _write_raw_items(items):
    payload = {"version": 1, "accounts": items}
    _write_private_file(store_path(),
                        json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def load_accounts(include_cookies=True):
    """读取本地多账号库；cookie 用 DPAPI 加密保存，读出时才解密。"""
    out = []
    for item in _raw_items():
        cookie = _unseal(item.get("cookie"))
        if not isinstance(cookie, str) or not cookie:
            continue
        cookie = normalize_cookie(cookie)
        if not cookie:
            continue
        seed = item.get("seed") if isinstance(item.get("seed"), str) and \
            item.get("seed") else _seed_for_cookie(cookie)
        account = {
            "id": item.get("id") or _account_id(cookie, seed),
            "name": str(item.get("name") or "").strip(),
            "seed": seed,
            "source": str(item.get("source") or ""),
            "added_at": str(item.get("added_at") or ""),
            "updated_at": str(item.get("updated_at") or ""),
        }
        if include_cookies:
            account["cookie"] = cookie
        out.append(account)
    return out


def save_accounts(accounts):
    """整体替换账号库；缺 cookie 的条目按 id 沿用原密文。"""
    prior = {}
    try:
        for item in _raw_items():
            prior[str(item.get("id") or "")] = item
    except SetupError:
        pass
    items = []
    for account in accounts or []:
        if not isinstance(account, dict):
            continue
        old = prior.get(str(account.get("id") or ""))
        cookie = account.get("cookie")
        if not cookie:
            # 未提供新 Cookie：沿用原密文（重加密会让 DPAPI 密文变化）
            raw = old.get("cookie") if old else None
            if not isinstance(raw, str) or not raw:
                continue
            plain = _unseal(raw) if raw.startswith("dpapi:") else raw
            if not isinstance(plain, str) or not _cookie_value(
                    normalize_cookie(plain), SESSION_COOKIE):
                continue
            plain = normalize_cookie(plain)
            items.append({
                "id": old.get("id") or _account_id(plain),
                "name": account.get("name") or old.get("name") or "",
                "seed": account.get("seed") or old.get("seed")
                or _seed_for_cookie(plain),
                "cookie": raw,
                "source": account.get("source") or old.get("source") or "",
                "added_at": old.get("added_at")
                or account.get("added_at") or "",
                "updated_at": account.get("updated_at")
                or old.get("updated_at") or "",
            })
            continue
        plain = _unseal(cookie) if cookie.startswith("dpapi:") else cookie
        if not isinstance(plain, str):
            continue
        plain = normalize_cookie(plain)
        if not _cookie_value(plain, SESSION_COOKIE):
            continue
        items.append({
            "id": account.get("id") or _account_id(plain),
            "name": account.get("name") or "",
            "seed": account.get("seed") or _seed_for_cookie(plain),
            "cookie": _seal(plain),
            "source": account.get("source") or "",
            "added_at": account.get("added_at") or "",
            "updated_at": account.get("updated_at") or "",
        })
    _write_raw_items(items)
    return len(items)


def add_account(cookie, name="", source="manual", seed=""):
    """新增或更新一个账号；返回账号摘要（不含 Cookie 原文）。"""
    cookie = normalize_cookie(cookie)
    if not cookie or not _cookie_value(cookie, SESSION_COOKIE):
        raise SetupError("Cookie 里缺少 sessionid，请重新复制豆包网页/客户端的 Cookie",
                         code="COOKIE_INVALID")
    seed = seed or _seed_for_cookie(cookie)
    account_id = _account_id(cookie, seed)
    items = _raw_items()
    now_text = time.strftime("%Y-%m-%d %H:%M:%S")
    existing = next((item for item in items if item.get("id") == account_id), None)
    sealed = _seal(cookie)
    if existing is None:
        entry = {
            "id": account_id,
            "name": (name or "豆包账号 %d" % (len(items) + 1)).strip(),
            "seed": seed,
            "cookie": sealed,
            "source": source,
            "added_at": now_text,
            "updated_at": now_text,
        }
        items.append(entry)
    else:
        entry = existing
        if name:
            entry["name"] = name.strip()
        entry["seed"] = entry.get("seed") or seed
        entry["cookie"] = sealed
        if source:
            entry["source"] = source
        entry["updated_at"] = now_text
    _write_raw_items(items)
    return {"id": entry.get("id") or account_id,
            "name": entry.get("name") or "",
            "source": entry.get("source") or ""}


def remove_account(account_id):
    items = _raw_items()
    remaining = [item for item in items if item.get("id") != account_id]
    if len(remaining) == len(items):
        return False
    # 清空时保留文件结构，下次启动不会再自动导入同一个本机账号也无妨。
    _write_raw_items(remaining)
    return True


def rename_account(account_id, name):
    items = _raw_items()
    target = next((item for item in items if item.get("id") == account_id), None)
    if target is None:
        return False
    target["name"] = (name or "").strip() or target.get("name") or account_id
    target["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _write_raw_items(items)
    return True


def import_local(profile=None, env=None):
    """扫描本机客户端/浏览器 Cookie 库并导入到多账号库。"""
    env = os.environ if env is None else env
    override = _override_store(env)
    if override:
        logins = [{
            "label": override["label"], "file": override["_direct"],
            "profile": "", "store": override,
        }]
    else:
        logins = find_doubao_logins(profile=profile, env=env)
    if not logins and not override:
        cdp_cookie = _client_cookie_for_accounts(env=env)
        if cdp_cookie:
            logins = [{
                "label": "豆包电脑版", "file": None, "profile": "",
                "store": {}, "_cookie": cdp_cookie,
            }]
    if not logins:
        hint = _client_running_hint(env=env) if not override else ""
        message = "没找到本机豆包登录态"
        message += "（豆包电脑版 / Chrome / Edge / Brave）"
        if hint:
            message += "；" + hint
        return {"imported": [], "updated": [], "errors": [],
                "found": 0, "message": message}
    imported, updated, errors, seen = [], [], [], set()
    existing_ids = {a["id"] for a in load_accounts(include_cookies=False)}
    for login in logins:
        label = login.get("label") or "豆包"
        try:
            cookie = login.get("_cookie") or read_doubao_cookie(login, env=env)
        except DoubaoError as exc:
            errors.append({"label": label, "error": str(exc),
                           "code": getattr(exc, "code", "COOKIE_READ_FAILED")})
            continue
        seed = _seed_for_cookie(cookie)
        account_id = _account_id(cookie, seed)
        if account_id in seen:
            continue
        seen.add(account_id)
        summary = add_account(cookie, name=label, source="local:" + label,
                              seed=seed)
        if account_id in existing_ids:
            updated.append(summary)
        else:
            imported.append(summary)
            existing_ids.add(account_id)
    message = "导入 %d 个豆包账号" % len(imported)
    if updated:
        message += "，更新 %d 个已存在账号" % len(updated)
    if errors:
        message += "；%d 处读取失败：%s" % (
            len(errors), "；".join("%s（%s）" % (e["label"], e["error"])
                                   for e in errors[:3]))
    return {"imported": imported, "updated": updated, "errors": errors,
            "found": len(logins), "message": message}


def _ephemeral_local_accounts(profile=None):
    """未保存账号时，临时从本机 Cookie 库读取（不落盘）。"""
    env = os.environ
    override = _override_store(env)
    if override:
        logins = [{
            "label": override["label"], "file": override["_direct"],
            "profile": "", "store": override,
        }]
    else:
        logins = find_doubao_logins(profile=profile, env=env)
    accounts, errors = [], []
    for login in logins:
        try:
            cookie = read_doubao_cookie(login, env=env)
        except DoubaoError as exc:
            errors.append(str(exc))
            continue
        seed = _seed_for_cookie(cookie)
        accounts.append({
            "id": _account_id(cookie, seed),
            "name": login.get("label") or "豆包",
            "seed": seed,
            "cookie": cookie,
            "source": "local:" + (login.get("label") or "豆包"),
            "added_at": "", "updated_at": "",
        })
    if not accounts and not override:
        cdp_cookie = _client_cookie_for_accounts(env=env)
        if cdp_cookie:
            seed = _seed_for_cookie(cdp_cookie)
            accounts.append({
                "id": _account_id(cdp_cookie, seed),
                "name": "豆包电脑版",
                "seed": seed,
                "cookie": cdp_cookie,
                "source": "local:豆包电脑版",
                "added_at": "", "updated_at": "",
            })
        else:
            hint = _client_running_hint(env=env)
            if hint:
                errors.append(hint)
    return accounts, errors


def load_doubao_accounts(allow_local=True, profile=None):
    """取本次要签到的账号列表，返回 (accounts, errors)。

    优先级：环境变量 DOUBAO_COOKIE → 本地多账号库 → 本机客户端/浏览器临时读取。
    """
    env = os.environ
    raw_cookie = (env.get("DOUBAO_COOKIE") or "").strip()
    if raw_cookie:
        cookie = normalize_cookie(raw_cookie)
        if not _cookie_value(cookie, SESSION_COOKIE):
            return [], ["环境变量 DOUBAO_COOKIE 里缺少 sessionid"]
        seed = (env.get("DOUBAO_SEED") or "").strip() or _seed_for_cookie(cookie)
        _register_sensitive_cookie(cookie)
        account = {
            "id": "env",
            "name": "环境变量 Cookie",
            "seed": seed,
            "cookie": cookie,
            "source": "env",
            "added_at": "", "updated_at": "",
        }
        return [account], []
    stored = load_accounts()
    if stored:
        for account in stored:
            _register_sensitive_cookie(account["cookie"])
        return stored, []
    if not allow_local:
        return [], []
    accounts, errors = _ephemeral_local_accounts(profile=profile)
    for account in accounts:
        _register_sensitive_cookie(account["cookie"])
    return accounts, errors


# ---------------------------------------------------------------- 协议

def _encode_query(pairs):
    """和 JS URLSearchParams.toString() 一致：空格转 +，其余按表单转义。"""
    safe = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
               "0123456789*-._")
    out = []
    for key, value in pairs:
        pieces = []
        for text in (str(key), str(value)):
            buf = []
            for byte in text.encode("utf-8"):
                char = chr(byte)
                if char in safe:
                    buf.append(char)
                elif char == " ":
                    buf.append("+")
                else:
                    buf.append("%%%02X" % byte)
            pieces.append("".join(buf))
        out.append("%s=%s" % (pieces[0], pieces[1]))
    return "&".join(out)


def device_ids_for(seed):
    """每个账号一组稳定的网页标识（由账号自己的种子派生）。"""
    digest = hashlib.sha256(("doubao-dev:%s" % seed).encode("utf-8")).digest()
    web_id = "76" + "".join(str(byte % 10) for byte in digest[:8])
    tea_uuid = "".join(str(byte % 10) for byte in digest[8:16]).ljust(16, "7")
    return {"web_id": web_id, "tea_uuid": tea_uuid}


def _web_tab_id(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "doubao-web-tab:%s" % seed))


def _query_pairs(seed):
    ids = device_ids_for(seed)
    pairs = []
    for key, value in COMMON_PARAMS:
        pairs.append((key, value))
        if key == "doubao_pc_version":
            pairs.extend([
                ("web_id", ids["web_id"]),
                ("tea_uuid", ids["tea_uuid"]),
                ("region", ""),
                ("sys_region", ""),
            ])
        elif key == "use-olympus-account":
            pairs.append(("web_tab_id", _web_tab_id(seed)))
    return pairs


def api_url(base, seed, env=None):
    env = os.environ if env is None else env
    return "%s?%s" % (base, _encode_query(_query_pairs(seed)))


def _page_query(seed=None):
    return _encode_query(_query_pairs(seed or "doubao-client"))


def _post_once(url, cookie, body, timeout=REQUEST_TIMEOUT, opener=None):
    data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST")
    request.add_header("Cookie", cookie)
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json, text/plain, */*")
    request.add_header("Agw-Js-Conv", "str")
    request.add_header("Referer", "https://www.doubao.com/pc/agent-explore")
    request.add_header("Origin", "https://www.doubao.com")
    request.add_header("User-Agent", CLIENT_UA)
    fetch = opener.open if opener is not None else urllib.request.urlopen
    try:
        with fetch(request, timeout=timeout) as response:
            raw = response.read(2 << 20).decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read(2 << 20).decode("utf-8", "replace")
        except OSError:
            raw = ""
    except (urllib.error.URLError, OSError) as exc:
        raise DoubaoError("豆包接口网络请求失败：%s" % type(exc).__name__,
                          code="NETWORK") from exc
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise DoubaoError("豆包接口返回无法解析（HTTP %s）" % status,
                          code="BAD_RESPONSE", detail={"http": status})
    return payload


def _business_code(payload):
    raw = payload.get("code") if isinstance(payload, dict) else None
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        try:
            return int(float(str(raw).strip()))
        except (TypeError, ValueError):
            return None


def _post(url, cookie, body, retry=True, opener=None):
    attempt = 0
    while True:
        try:
            payload = _post_once(url, cookie, body, opener=opener)
        except DoubaoError as exc:
            if not retry or attempt >= len(RETRY_DELAYS):
                raise
            if exc.code == "NETWORK":
                pass
            elif exc.code == "BAD_RESPONSE":
                http = (exc.detail or {}).get("http") \
                    if isinstance(exc.detail, dict) else None
                if not (isinstance(http, int)
                        and (http == 429 or http >= 500)):
                    raise
            else:
                raise
            delay = RETRY_DELAYS[attempt]
            if _remaining() <= delay + REQUEST_TIMEOUT:
                raise
            time.sleep(delay)
            attempt += 1
            continue
        code = _business_code(payload)
        # 只重试网关 5xx；7xxxxxxxx 这类业务码（登录失效、上游系统错误等）重试没意义。
        if code is not None and 500 <= code < 600 and retry \
                and attempt < len(RETRY_DELAYS):
            delay = RETRY_DELAYS[attempt]
            if _remaining() > delay + REQUEST_TIMEOUT:
                time.sleep(delay)
                attempt += 1
                continue
        return payload


def _number(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- 官方客户端 CDP

def _env_get(env, name):
    if name in env:
        return env.get(name)
    for key in (name.upper(), name.lower()):
        if key in env:
            return env.get(key)
    return None


def _cdp_url(env=None):
    env = os.environ if env is None else env
    value = str(_env_get(env, "DOUBAO_CDP_URL") or "").strip()
    return (value or DEFAULT_CDP_URL).rstrip("/")


def _cdp_port(cdp_url):
    try:
        parts = urllib.parse.urlsplit(cdp_url)
        if parts.port:
            return int(parts.port)
    except (TypeError, ValueError):
        pass
    return 9222


def _is_local_cdp_url(cdp_url):
    try:
        host = (urllib.parse.urlsplit(cdp_url).hostname or "").lower()
    except ValueError:
        return False
    return host in ("127.0.0.1", "localhost", "::1")


def _cdp_http_json(cdp_url, path, method="GET", timeout=5.0):
    url = cdp_url.rstrip("/") + path
    request = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2 << 20)
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8", "replace"))


def _cdp_version(cdp_url, timeout=2.5):
    try:
        data = _cdp_http_json(cdp_url, "/json/version", timeout=timeout)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _doubao_process_running():
    try:
        if IS_WINDOWS:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Doubao.exe", "/NH"],
                capture_output=True, timeout=5, creationflags=flags)
            text = (result.stdout or b"").decode("utf-8", "replace")
            return "doubao.exe" in text.lower()
        result = subprocess.run(["pgrep", "-f", "Doubao"],
                                capture_output=True, timeout=5)
        return result.returncode == 0 and bool(result.stdout.strip())
    except Exception:
        return False


def _registry_path_exe(value):
    text = str(value or "").strip()
    if not text:
        return ""
    if text.startswith('"'):
        end = text.find('"', 1)
        if end > 1:
            text = text[1:end]
    else:
        match = re.match(r"^(.+?\.exe)(?:\s|$)", text, re.I)
        if match:
            text = match.group(1)
        else:
            match = re.match(r"^(.+?\.ico)(?:,|\s|$)", text, re.I)
            if match:
                text = match.group(1)
    text = re.sub(r",\s*-?\d+\s*$", "", text).strip().strip('"')
    if not text:
        return ""
    return os.path.abspath(os.path.expandvars(os.path.expanduser(text)))


def _windows_registry_exes():
    if not IS_WINDOWS:
        return []
    try:
        import winreg
    except Exception:
        return []
    found = []

    def add_path(raw):
        path = _registry_path_exe(raw)
        if not path:
            return
        base = path if os.path.isdir(path) else os.path.dirname(path)
        if path.lower().endswith(".exe") and os.path.isfile(path):
            found.append(path)
        if base:
            for rel in (("Doubao.exe",), ("app", "Doubao.exe")):
                candidate = os.path.join(base, *rel)
                if os.path.isfile(candidate):
                    found.append(candidate)

    uninstall_roots = (
        (winreg.HKEY_LOCAL_MACHINE,
         r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER,
         r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, subkey in uninstall_roots:
        try:
            parent = winreg.OpenKey(hive, subkey)
        except OSError:
            continue
        try:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(parent, index)
                except OSError:
                    break
                index += 1
                try:
                    child = winreg.OpenKey(parent, name)
                except OSError:
                    continue
                try:
                    values = {}
                    for field in ("DisplayName", "DisplayIcon",
                                  "InstallLocation", "UninstallString"):
                        try:
                            values[field] = winreg.QueryValueEx(child, field)[0]
                        except OSError:
                            values[field] = ""
                    display = str(values["DisplayName"] or "")
                    if "doubao" not in display.lower() and "豆包" not in display:
                        continue
                    for field in ("DisplayIcon", "InstallLocation",
                                  "UninstallString"):
                        add_path(values[field])
                finally:
                    try:
                        winreg.CloseKey(child)
                    except OSError:
                        pass
        finally:
            try:
                winreg.CloseKey(parent)
            except OSError:
                pass

    app_paths = (
        r"Software\Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe",
        r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe",
    )
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for subkey in app_paths:
            try:
                key = winreg.OpenKey(hive, subkey)
            except OSError:
                continue
            try:
                try:
                    value = winreg.QueryValueEx(key, "")[0]
                except OSError:
                    value = ""
                if value:
                    add_path(value)
            finally:
                try:
                    winreg.CloseKey(key)
                except OSError:
                    pass
    return found


def _find_doubao_exe(env=None):
    env = os.environ if env is None else env
    override = str(_env_get(env, "DOUBAO_EXE") or "").strip()
    if override:
        path = os.path.abspath(os.path.expandvars(os.path.expanduser(override)))
        return path if os.path.isfile(path) else None
    candidates = []
    for base_name in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)",
                      "ProgramW6432"):
        base = str(_env_get(env, base_name) or "").strip()
        if not base:
            continue
        for rel in (("Doubao", "Doubao.exe"),
                    ("Programs", "Doubao", "Doubao.exe"),
                    ("DoubaoWork", "Doubao.exe")):
            candidates.append(os.path.join(base, *rel))
    candidates.append("/Applications/Doubao.app/Contents/MacOS/Doubao")
    candidates.extend(_windows_registry_exes())
    seen = set()
    for item in candidates:
        path = os.path.abspath(os.path.expandvars(os.path.expanduser(str(item))))
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)
        if os.path.isfile(path):
            return path
    return None


def _ensure_doubao_client(cdp_url=None, env=None):
    global _CLIENT_LAUNCH_AT, _CLIENT_LAUNCH_ERROR
    env = os.environ if env is None else env
    cdp_url = _cdp_url(env) if cdp_url is None else cdp_url
    if _cdp_version(cdp_url, timeout=1.5):
        return
    now = time.monotonic()
    if _CLIENT_LAUNCH_AT and now - _CLIENT_LAUNCH_AT < CDP_LAUNCH_COOLDOWN:
        remain = int(CDP_LAUNCH_COOLDOWN - (now - _CLIENT_LAUNCH_AT))
        detail = ("；上次失败：%s" % _CLIENT_LAUNCH_ERROR) if _CLIENT_LAUNCH_ERROR else ""
        raise DoubaoClientUnavailable(
            "豆包电脑版调试端口 %s 不可用，%d 秒内不重复拉起%s"
            % (cdp_url, max(1, remain), detail))
    if not _is_local_cdp_url(cdp_url):
        raise DoubaoClientUnavailable(
            "无法自动拉起远程调试地址 %s 对应的豆包电脑版" % cdp_url)
    if _doubao_process_running():
        port = _cdp_port(cdp_url)
        raise DoubaoClientUnavailable(
            "豆包电脑版正在运行但没有开启调试端口 %d；请完全退出豆包（含托盘）后重试，"
            "或手动以 --remote-debugging-port=%d 启动" % (port, port))
    exe = _find_doubao_exe(env)
    if not exe:
        raise DoubaoClientUnavailable(
            "未找到豆包电脑版可执行文件；请先安装官方豆包电脑版，"
            "或设置 DOUBAO_EXE 指定 Doubao.exe 路径")
    port = _cdp_port(cdp_url)
    _CLIENT_LAUNCH_AT = now
    _CLIENT_LAUNCH_ERROR = ""
    kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if IS_WINDOWS:
        flags = 0
        for name in ("CREATE_NEW_PROCESS_GROUP", "DETACHED_PROCESS"):
            flags |= int(getattr(subprocess, name, 0) or 0)
        if flags:
            kwargs["creationflags"] = flags
    try:
        subprocess.Popen([exe, "--remote-debugging-port=%d" % port], **kwargs)
    except OSError as exc:
        _CLIENT_LAUNCH_ERROR = "%s: %s" % (type(exc).__name__, exc)
        raise DoubaoClientUnavailable(
            "启动豆包电脑版失败：%s" % _short(str(exc), 160)) from exc
    deadline = time.monotonic() + CDP_READY_TIMEOUT
    while time.monotonic() < deadline:
        if _cdp_version(cdp_url, timeout=1.0):
            return
        time.sleep(0.5)
    _CLIENT_LAUNCH_ERROR = "调试端口 %d 在 %d 秒内未就绪" % (
        port, int(CDP_READY_TIMEOUT))
    raise DoubaoClientUnavailable(
        "已尝试启动豆包电脑版，但 %d 秒内没有开启调试端口 %d；"
        "请手动打开豆包客户端后重试" % (int(CDP_READY_TIMEOUT), port))


class _CDPConnection:
    """最小化的 CDP WebSocket 客户端（只依赖标准库）。"""

    def __init__(self, ws_url, timeout=15.0):
        parts = urllib.parse.urlsplit(ws_url)
        if parts.scheme != "ws" or not parts.hostname:
            raise ValueError("不支持的调试地址")
        host = parts.hostname
        port = parts.port or 80
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self._buf = bytearray()
        self._messages = []
        self._fragments = None
        self._next_id = 0
        self._closed = False
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            host_header = parts.netloc or ("%s:%d" % (host, port))
            request = (
                "GET %s HTTP/1.1\r\n"
                "Host: %s\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Key: %s\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ) % (path, host_header, key)
            self.sock.sendall(request.encode("ascii"))
            head = bytearray()
            while b"\r\n\r\n" not in head:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise ConnectionError("CDP WebSocket 握手断开")
                head.extend(chunk)
                if len(head) > 65536:
                    raise ConnectionError("CDP WebSocket 握手响应过长")
            raw_head, leftover = bytes(head).split(b"\r\n\r\n", 1)
            first = raw_head.split(b"\r\n", 1)[0]
            if b" 101 " not in first:
                raise ConnectionError("CDP WebSocket 握手失败")
            expected = base64.b64encode(hashlib.sha1(
                (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
            ).digest()).decode("ascii")
            accept = ""
            for line in raw_head.split(b"\r\n")[1:]:
                if line.lower().startswith(b"sec-websocket-accept:"):
                    accept = line.split(b":", 1)[1].decode(
                        "ascii", "replace").strip()
            if accept and accept != expected:
                raise ConnectionError("CDP WebSocket 校验失败")
            self._buf.extend(leftover)
            self._parse_frames()
        except BaseException:
            try:
                self.sock.close()
            except OSError:
                pass
            raise

    def _send_frame(self, opcode, payload):
        if self._closed:
            raise ConnectionError("CDP WebSocket 已关闭")
        data = bytes(payload)
        mask = os.urandom(4)
        header = bytearray([0x80 | (opcode & 0x0F)])
        length = len(data)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", length))
        header.extend(mask)
        masked = bytes(byte ^ mask[index % 4]
                       for index, byte in enumerate(data))
        self.sock.sendall(bytes(header) + masked)

    def _handle_frame(self, fin, opcode, payload):
        if opcode == 0x8:
            self._closed = True
            raise ConnectionError("CDP WebSocket 已关闭")
        if opcode == 0x9:
            try:
                self._send_frame(0xA, payload)
            except Exception:
                pass
            return
        if opcode == 0xA:
            return
        if opcode not in (0x0, 0x1, 0x2):
            return
        if opcode in (0x1, 0x2) and self._fragments is None:
            self._fragments = bytearray()
        if self._fragments is None:
            self._fragments = bytearray()
        self._fragments.extend(payload)
        if fin:
            text = bytes(self._fragments).decode("utf-8", "replace")
            self._fragments = None
            self._messages.append(text)

    def _parse_frames(self):
        while True:
            buf = self._buf
            if len(buf) < 2:
                return
            b0, b1 = buf[0], buf[1]
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            offset = 2
            if length == 126:
                if len(buf) < 4:
                    return
                length = struct.unpack(">H", bytes(buf[2:4]))[0]
                offset = 4
            elif length == 127:
                if len(buf) < 10:
                    return
                length = struct.unpack(">Q", bytes(buf[2:10]))[0]
                offset = 10
            if length > (16 << 20):
                self._closed = True
                raise ConnectionError("CDP 消息过大")
            mask = None
            if masked:
                if len(buf) < offset + 4:
                    return
                mask = bytes(buf[offset:offset + 4])
                offset += 4
            if len(buf) < offset + length:
                return
            payload = bytes(buf[offset:offset + length])
            del buf[:offset + length]
            if mask:
                payload = bytes(byte ^ mask[index % 4]
                                for index, byte in enumerate(payload))
            self._handle_frame(fin, opcode, payload)

    def _read_some(self, timeout):
        if self._closed:
            raise ConnectionError("CDP WebSocket 已关闭")
        self.sock.settimeout(max(0.01, timeout))
        try:
            chunk = self.sock.recv(65536)
        except socket.timeout:
            return False
        if not chunk:
            self._closed = True
            raise ConnectionError("CDP WebSocket 已断开")
        self._buf.extend(chunk)
        self._parse_frames()
        return True

    def _next_message(self, deadline):
        while True:
            if self._messages:
                return self._messages.pop(0)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("CDP 响应超时")
            if self._read_some(min(0.5, remaining)) and self._messages:
                return self._messages.pop(0)

    def call(self, method, params=None, timeout=15.0, handler=None):
        if self._closed:
            raise ConnectionError("CDP WebSocket 已关闭")
        self._next_id += 1
        mid = self._next_id
        message = {"id": mid, "method": method, "params": params or {}}
        payload = json.dumps(message, ensure_ascii=False).encode("utf-8")
        self._send_frame(0x1, payload)
        deadline = time.monotonic() + timeout
        while True:
            raw = self._next_message(deadline)
            try:
                obj = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            if obj.get("id") == mid:
                if obj.get("error") is not None:
                    error = obj.get("error")
                    if isinstance(error, dict):
                        detail = error.get("message") or json.dumps(
                            error, ensure_ascii=False)
                    else:
                        detail = str(error)
                    raise RuntimeError("%s: %s" % (method, _short(detail, 300)))
                return obj.get("result") or {}
            if obj.get("method") and handler is not None:
                try:
                    handler(obj)
                except Exception:
                    pass

    def evaluate(self, expression, await_promise=False, timeout=20.0,
                 handler=None):
        result = self.call("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": bool(await_promise),
        }, timeout=timeout, handler=handler)
        if result.get("exceptionDetails") is not None:
            details = result.get("exceptionDetails")
            text = ""
            if isinstance(details, dict):
                error = details.get("exception") or {}
                if isinstance(error, dict):
                    text = error.get("description") or error.get("value") or ""
                if not text:
                    text = details.get("text") or ""
            raise RuntimeError("页面脚本异常：%s" % _short(str(text), 200))
        return (result.get("result") or {}).get("value")

    def pump(self, duration, handler=None):
        deadline = time.monotonic() + max(0.0, float(duration or 0))
        while True:
            if self._messages:
                raw = self._messages.pop(0)
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("method") \
                        and handler is not None:
                    try:
                        handler(obj)
                    except Exception:
                        pass
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            if not self._read_some(min(0.25, remaining)):
                continue

    def close(self):
        if not self._closed:
            try:
                self._send_frame(0x8, b"")
            except Exception:
                pass
        self._closed = True
        try:
            self.sock.close()
        except OSError:
            pass


def _cdp_new_target(cdp_url, url="about:blank", timeout=8.0):
    encoded = urllib.parse.quote(url, safe=":/?&=%")
    last_error = None
    for method in ("PUT", "GET"):
        try:
            data = _cdp_http_json(
                cdp_url, "/json/new?" + encoded, method=method, timeout=timeout)
            if isinstance(data, dict) and data.get("id") \
                    and data.get("webSocketDebuggerUrl"):
                return data
        except Exception as exc:
            last_error = exc
    raise DoubaoClientUnavailable(
        "无法在豆包电脑版里打开活动页面（%s）" % type(last_error).__name__)


def _cdp_close_target(cdp_url, target_id):
    if not target_id:
        return
    try:
        url = cdp_url.rstrip("/") + "/json/close/" + urllib.parse.quote(
            str(target_id), safe="")
        with urllib.request.urlopen(url, timeout=5.0) as response:
            response.read(512)
    except Exception:
        pass


def _is_doubao_host(host):
    host = str(host or "").strip().lower().lstrip(".")
    return host == "doubao.com" or host.endswith(".doubao.com")


def _cookie_header_from_cdp(cookies, now=None):
    now = time.time() if now is None else now
    by_name = {}
    for item in cookies or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        value = item.get("value")
        domain = str(item.get("domain") or "")
        if not name or value is None or not _is_doubao_host(domain):
            continue
        expires = item.get("expires")
        if isinstance(expires, (int, float)) and expires > 0 \
                and expires <= now:
            continue
        text = str(value)
        if not text:
            continue
        previous = by_name.get(name)
        if previous is None or len(domain) > previous[0]:
            by_name[name] = (domain, text)
    if SESSION_COOKIE not in by_name:
        return ""
    return "; ".join("%s=%s" % (name, pair[1])
                     for name, pair in by_name.items())


def _cdp_cookies(cdp_url, timeout=4.0):
    version = _cdp_version(cdp_url, timeout=min(2.5, timeout))
    if not version:
        return []
    browser_ws = version.get("webSocketDebuggerUrl")
    if browser_ws:
        connection = None
        try:
            connection = _CDPConnection(browser_ws, timeout=timeout)
            result = connection.call("Storage.getCookies", {},
                                     timeout=timeout)
            cookies = result.get("cookies")
            if isinstance(cookies, list) and cookies:
                return cookies
        except Exception:
            pass
        finally:
            if connection is not None:
                connection.close()
    try:
        targets = _cdp_http_json(cdp_url, "/json/list", timeout=timeout)
    except Exception:
        return []
    if not isinstance(targets, list):
        return []
    pages = [item for item in targets
             if isinstance(item, dict) and item.get("type") == "page"
             and item.get("webSocketDebuggerUrl")]
    pages.sort(key=lambda item: 0
               if "doubao.com" in str(item.get("url") or "") else 1)
    for target in pages[:2]:
        connection = None
        try:
            connection = _CDPConnection(target["webSocketDebuggerUrl"],
                                        timeout=timeout)
            result = connection.call("Network.getAllCookies", {},
                                     timeout=timeout)
            cookies = result.get("cookies")
            if isinstance(cookies, list) and cookies:
                return cookies
        except Exception:
            continue
        finally:
            if connection is not None:
                connection.close()
    return []


def _client_cookie_for_accounts(env=None):
    env = os.environ if env is None else env
    cookies = _cdp_cookies(_cdp_url(env), timeout=4.0)
    cookie = _cookie_header_from_cdp(cookies)
    if not cookie:
        return ""
    _register_sensitive_cookie(cookie)
    return cookie


def _client_running_hint(env=None):
    env = os.environ if env is None else env
    cdp_url = _cdp_url(env)
    if _cdp_version(cdp_url, timeout=0.6):
        return ("豆包电脑版正在运行，但没有可用的 doubao.com 登录态；"
                "请先在客户端登录")
    if _doubao_process_running():
        port = _cdp_port(cdp_url)
        return ("豆包电脑版正在运行但没有开启调试端口 %d；请完全退出豆包"
                "（含托盘）后重试，或加 --remote-debugging-port=%d 启动"
                % (port, port))
    return ""


def _same_client_session(account_cookie, client_cookie):
    account_sid = _cookie_value(account_cookie, SESSION_COOKIE)
    client_sid = _cookie_value(client_cookie, SESSION_COOKIE)
    if account_sid and client_sid and account_sid == client_sid:
        return True
    account_tt = _cookie_value(account_cookie, "sid_tt")
    client_tt = _cookie_value(client_cookie, "sid_tt")
    account_uid = _cookie_value(account_cookie, "uid_tt")
    client_uid = _cookie_value(client_cookie, "uid_tt")
    return bool(account_tt and client_tt and account_tt == client_tt
                and account_uid and client_uid and account_uid == client_uid)


_BUTTON_LOCATE_JS = r"""
(() => {
  const textOf = (el) => ((el.innerText || el.textContent || '') + '').trim();
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0
      && r.top < innerHeight && r.left < innerWidth;
  };
  let items = Array.from(document.querySelectorAll('button, [role="button"], a'))
    .filter((el) => textOf(el) === '立即签到' && !el.disabled && visible(el));
  if (!items.length) {
    items = Array.from(document.querySelectorAll('div, span'))
      .filter((el) => el.children.length === 0 && textOf(el) === '立即签到'
        && visible(el));
  }
  if (!items.length) {
    return {
      found: false, href: location.href, ready: document.readyState,
      text: ((document.body && document.body.innerText) || '').slice(0, 200),
    };
  }
  items.sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return (ra.width * ra.height) - (rb.width * rb.height);
  });
  const el = items[0];
  el.scrollIntoView({block: 'center', inline: 'center'});
  const r = el.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const hit = document.elementFromPoint(x, y);
  return {
    found: true, x: x, y: y, width: r.width, height: r.height,
    vw: innerWidth, vh: innerHeight, tag: el.tagName,
    hit: !!(hit && (hit === el || el.contains(hit) || hit.contains(el))),
  };
})()
"""

_JS_CLICK_JS = r"""
(() => {
  const textOf = (el) => ((el.innerText || el.textContent || '') + '').trim();
  let items = Array.from(document.querySelectorAll('button, [role="button"], a'))
    .filter((el) => textOf(el) === '立即签到' && !el.disabled);
  if (!items.length) {
    items = Array.from(document.querySelectorAll('div, span'))
      .filter((el) => el.children.length === 0 && textOf(el) === '立即签到');
  }
  if (!items.length) return 'missing';
  items[0].click();
  return 'clicked';
})()
"""


def _page_fetch_detail(ws, handler, seed=None, timeout=10.0):
    url_path = DETAIL_PATH
    query = _page_query(seed)
    if query:
        url_path += "?" + query
    script = (
        "(async () => {"
        "try {"
        "const resp = await fetch(%s, {"
        "method: 'POST', credentials: 'include',"
        "headers: {'Content-Type': 'application/json',"
        "'Accept': 'application/json, text/plain, */*',"
        "'Agw-Js-Conv': 'str',"
        "'Referer': 'https://www.doubao.com/pc/agent-explore',"
        "'Origin': 'https://www.doubao.com'},"
        "body: JSON.stringify({campaign_group_code: %s, AgwCommonParam: {}})"
        "});"
        "const text = await resp.text();"
        "let body = null;"
        "try { body = JSON.parse(text); } catch (e) {}"
        "return JSON.stringify({http: resp.status, body: body,"
        "raw: body ? '' : text.slice(0, 200)});"
        "} catch (e) { return JSON.stringify({error: String((e && e.message) || e)}); }"
        "})()"
    ) % (json.dumps(url_path), json.dumps(CAMPAIGN_GROUP))
    raw = ws.evaluate(script, await_promise=True, timeout=timeout,
                      handler=handler)
    if isinstance(raw, dict):
        data = raw
    else:
        try:
            data = json.loads(str(raw or ""))
        except ValueError as exc:
            raise DoubaoError("豆包电脑版查询签到状态返回无法解析",
                              code="BAD_RESPONSE") from exc
    if not isinstance(data, dict):
        raise DoubaoError("豆包电脑版查询签到状态返回无法解析",
                          code="BAD_RESPONSE")
    if data.get("error"):
        raise DoubaoError("豆包电脑版页面查询失败：%s"
                          % _short(data.get("error"), 120),
                          code="CDP_PAGE_ERROR")
    body = data.get("body")
    if not isinstance(body, dict):
        raise DoubaoError("豆包电脑版查询签到状态返回异常（HTTP %s）"
                          % data.get("http"), code="BAD_RESPONSE")
    return body


def _page_fetch_detail_status(ws, handler, seed=None, timeout=10.0):
    return _status_from_detail(
        _page_fetch_detail(ws, handler, seed=seed, timeout=timeout))


def _wait_checked_in_status(ws, handler, cookie, seed, retry=True,
                            timeout=None):
    deadline = time.monotonic() + (
        CDP_CONFIRM_SECONDS if timeout is None else max(0.0, timeout))
    last_status, last_error = None, None
    while True:
        page_status, page_error = None, None
        try:
            page_status = _page_fetch_detail_status(
                ws, handler, seed=seed,
                timeout=max(2.0, min(8.0, deadline - time.monotonic())))
        except DoubaoAuthError as exc:
            page_error = exc
        except DoubaoError as exc:
            page_error = exc
        except Exception as exc:
            page_error = DoubaoError(
                "豆包电脑版复核签到状态失败：%s" % type(exc).__name__,
                code="CDP_ERROR")
        if page_status is not None:
            last_status, last_error = page_status, None
            if page_status.get("checkedIn"):
                return page_status, None
        else:
            last_error = page_error or last_error
            http_status = None
            try:
                http_status = doubao_status(cookie, seed, retry=retry)
            except DoubaoAuthError as exc:
                last_error = exc
            except DoubaoError as exc:
                last_error = exc
            if http_status is not None:
                last_status, last_error = http_status, None
                if http_status.get("checkedIn"):
                    return http_status, None
        if time.monotonic() >= deadline:
            return last_status, last_error
        try:
            ws.pump(min(0.5, max(0.0, deadline - time.monotonic())), handler)
        except Exception:
            pass


def _wait_page_ready(ws, handler, timeout):
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            info = ws.evaluate(
                "({ready: document.readyState, href: location.href,"
                " host: location.hostname})",
                timeout=max(2.0, min(8.0, deadline - time.monotonic())),
                handler=handler)
        except Exception:
            info = None
        if isinstance(info, dict) and info.get("ready") == "complete" \
                and "doubao.com" in str(info.get("host") or ""):
            return True
        if time.monotonic() >= deadline:
            return False
        try:
            ws.pump(min(0.5, max(0.0, deadline - time.monotonic())), handler)
        except Exception:
            return False


def _wait_checkin_button(ws, handler, timeout):
    deadline = time.monotonic() + max(0.0, timeout)
    last = None
    while True:
        try:
            info = ws.evaluate(
                _BUTTON_LOCATE_JS,
                timeout=max(2.0, min(8.0, deadline - time.monotonic())),
                handler=handler)
        except Exception:
            info = None
        if isinstance(info, dict):
            last = info
            if info.get("found") is True and info.get("x") is not None \
                    and info.get("y") is not None:
                return info
        if time.monotonic() >= deadline:
            return last
        try:
            ws.pump(min(0.5, max(0.0, deadline - time.monotonic())), handler)
        except Exception:
            return last


def _client_claim_on_page(ws, cookie, seed, status_before, retry=True):
    events = {
        "requests": {},
        "responses": {},
        "finished": set(),
        "failed": {},
        "bodies": {},
        "attempts": {},
    }

    def handle(ev):
        method = ev.get("method")
        params = ev.get("params") or {}
        if not isinstance(params, dict):
            return
        if method == "Network.requestWillBeSent":
            request = params.get("request") or {}
            url = str(request.get("url") or "")
            if CHECKIN_PATH in url:
                rid = params.get("requestId")
                events["requests"][rid] = {
                    "url": url,
                    "method": request.get("method"),
                }
        elif method == "Network.responseReceived":
            response = params.get("response") or {}
            url = str(response.get("url") or "")
            rid = params.get("requestId")
            if rid in events["requests"] or CHECKIN_PATH in url:
                events["responses"][rid] = {
                    "status": response.get("status"),
                    "url": url,
                }
        elif method == "Network.loadingFinished":
            rid = params.get("requestId")
            if rid in events["requests"] or rid in events["responses"]:
                events["finished"].add(rid)
        elif method == "Network.loadingFailed":
            rid = params.get("requestId")
            if rid in events["requests"]:
                events["failed"][rid] = str(
                    params.get("errorText") or "failed")

    def capture_body():
        for rid, payload in list(events["bodies"].items()):
            return payload
        for rid in list(events["responses"].keys()):
            if rid not in events["finished"]:
                continue
            if events["attempts"].get(rid, 0) >= 3:
                continue
            events["attempts"][rid] = events["attempts"].get(rid, 0) + 1
            try:
                result = ws.call("Network.getResponseBody",
                                 {"requestId": rid}, timeout=5.0,
                                 handler=handle)
            except Exception:
                continue
            raw = result.get("body") or ""
            if result.get("base64Encoded"):
                try:
                    raw = base64.b64decode(raw).decode("utf-8", "replace")
                except Exception:
                    raw = ""
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = {"__raw": _short(raw, 300)}
            events["bodies"][rid] = payload
            return payload
        return None

    try:
        ws.call("Network.enable", {}, timeout=10.0, handler=handle)
        ws.call("Page.enable", {}, timeout=10.0, handler=handle)
        ws.call("Runtime.enable", {}, timeout=10.0, handler=handle)
    except Exception as exc:
        raise DoubaoClientUnavailable(
            "无法初始化豆包电脑版调试页面：%s" % type(exc).__name__) from exc
    try:
        ws.call("Page.navigate", {"url": AGENT_EXPLORE_URL}, timeout=10.0,
                handler=handle)
    except Exception as exc:
        raise DoubaoError("打开豆包活动页失败：%s" % type(exc).__name__,
                          code="CDP_ERROR") from exc
    if not _wait_page_ready(ws, handle, CDP_PAGE_READY_TIMEOUT):
        raise DoubaoError("豆包电脑版活动页加载超时",
                          code="CLIENT_PAGE_TIMEOUT")
    try:
        cookie_result = ws.call("Network.getAllCookies", {}, timeout=10.0,
                                handler=handle)
    except Exception as exc:
        raise DoubaoClientUnavailable(
            "无法读取豆包电脑版登录态：%s" % type(exc).__name__) from exc
    client_cookie = _cookie_header_from_cdp(cookie_result.get("cookies") or [])
    if not client_cookie:
        raise DoubaoClientUnavailable(
            "豆包电脑版页面没有可用登录态；请先在客户端登录后再试")
    _register_sensitive_cookie(client_cookie)
    if not _same_client_session(cookie, client_cookie):
        raise DoubaoError(
            "豆包电脑版当前登录账号与待签到账号不一致；请在客户端切换到该账号，"
            "或改用与客户端一致的账号（同一客户端页面不能代签其它账号）",
            code="CLIENT_ACCOUNT_MISMATCH")

    info = _wait_checkin_button(ws, handle, CDP_BUTTON_WAIT_SECONDS)
    if not (isinstance(info, dict) and info.get("found") is True):
        last_status, last_error = None, None
        try:
            last_status = _page_fetch_detail_status(
                ws, handle, seed=seed, timeout=6.0)
        except DoubaoError as exc:
            last_error = exc
        if last_status is not None and last_status.get("checkedIn"):
            return {"state": "already", "status": last_status}
        if isinstance(last_error, DoubaoAuthError):
            raise last_error
        raise DoubaoError(
            "豆包电脑版页面没有出现「立即签到」按钮；"
            "请确认客户端已登录且活动页可正常打开",
            code="CLIENT_BUTTON_MISSING")

    x, y = float(info.get("x")), float(info.get("y"))
    js_clicked = False
    if info.get("hit") is False:
        try:
            ws.evaluate(_JS_CLICK_JS, timeout=5.0, handler=handle)
            js_clicked = True
        except Exception:
            pass
    else:
        try:
            ws.call("Input.dispatchMouseEvent", {
                "type": "mouseMoved", "x": x, "y": y, "button": "none",
            }, timeout=5.0, handler=handle)
            ws.call("Input.dispatchMouseEvent", {
                "type": "mousePressed", "x": x, "y": y,
                "button": "left", "clickCount": 1,
            }, timeout=5.0, handler=handle)
            ws.call("Input.dispatchMouseEvent", {
                "type": "mouseReleased", "x": x, "y": y,
                "button": "left", "clickCount": 1,
            }, timeout=5.0, handler=handle)
        except Exception:
            js_clicked = False
    clicked_at = time.monotonic()
    deadline = clicked_at + CDP_CONFIRM_SECONDS
    checkin_body = capture_body()
    while checkin_body is None and time.monotonic() < deadline:
        if events["failed"] and not events["responses"]:
            error = next(iter(events["failed"].values()))
            raise DoubaoError("豆包签到请求失败：%s" % _short(error, 120),
                              code="NETWORK")
        try:
            ws.pump(min(0.5, max(0.0, deadline - time.monotonic())), handle)
        except Exception:
            break
        checkin_body = capture_body()
        if checkin_body is None and not js_clicked \
                and not events["requests"] \
                and time.monotonic() - clicked_at >= CDP_JS_CLICK_FALLBACK_SECONDS:
            try:
                ws.evaluate(_JS_CLICK_JS, timeout=5.0, handler=handle)
            except Exception:
                pass
            js_clicked = True
    if checkin_body is None:
        checkin_body = capture_body()

    if checkin_body is not None:
        code = _business_code(checkin_body)
        if code is None:
            raise DoubaoError("豆包签到返回异常：缺少 code",
                              code="BAD_RESPONSE")
        if code == LOGIN_INVALID:
            raise DoubaoAuthError("豆包登录已过期（Cookie 失效）")
        if code != 0:
            raise DoubaoError("豆包签到失败：%s（code %s）" % (
                _short(checkin_body.get("msg") or checkin_body.get("message")
                       or "", 120), code))
        data = checkin_body.get("data") if isinstance(
            checkin_body.get("data"), dict) else {}
        response_checked = data.get("checked_in") is True
        response_idempotent = data.get("idempotent") is True
        response_credit = _number(data.get("reward_amount"))
        status_after, verify_error = _wait_checked_in_status(
            ws, handle, cookie, seed, retry=retry)
        if status_after is not None and status_after.get("checkedIn"):
            state = "already" if response_idempotent else "signed"
            if state == "already":
                return {"state": state, "status": status_after}
            credit = (response_credit or status_after.get("rewardAmount")
                      or status_before.get("rewardAmount") or 0)
            return {"state": state, "credit": credit, "status": status_after}
        if response_checked and (status_after is None
                                 or verify_error is not None):
            if response_idempotent:
                return {"state": "already", "status": status_after
                        or dict(status_before, checkedIn=True)}
            credit = response_credit or status_before.get("rewardAmount") or 0
            return {"state": "signed", "credit": credit,
                    "status": status_after or dict(status_before,
                                                   checkedIn=True)}
        if response_checked:
            raise DoubaoError(
                "豆包签到返回成功，但详情复核仍未显示今日已签到",
                code="CLAIM_NOT_CONFIRMED")
        raise DoubaoError("豆包签到返回异常：未确认今日已签到",
                          code="BAD_RESPONSE")

    status_after, verify_error = _wait_checked_in_status(
        ws, handle, cookie, seed, retry=retry,
        timeout=min(6.0, CDP_CONFIRM_SECONDS))
    if status_after is not None and status_after.get("checkedIn"):
        credit = (status_after.get("rewardAmount")
                  or status_before.get("rewardAmount") or 0)
        return {"state": "signed", "credit": credit, "status": status_after}
    if isinstance(verify_error, DoubaoAuthError):
        raise verify_error
    raise DoubaoError(
        "点击「立即签到」后没有捕获到签到响应，且详情未确认今日已签到",
        code="NO_CHECKIN_RESPONSE")


def _client_checkin(cookie, seed, status_before, retry=True):
    env = os.environ
    cdp_url = _cdp_url(env)
    _ensure_doubao_client(cdp_url=cdp_url, env=env)
    target = _cdp_new_target(cdp_url)
    target_id = target.get("id")
    ws = None
    try:
        try:
            ws = _CDPConnection(target["webSocketDebuggerUrl"], timeout=10.0)
        except Exception as exc:
            raise DoubaoClientUnavailable(
                "连接豆包电脑版调试页面失败：%s" % type(exc).__name__) from exc
        return _client_claim_on_page(ws, cookie, seed, status_before,
                                     retry=retry)
    except DoubaoError:
        raise
    except Exception as exc:
        raise DoubaoError(
            "豆包电脑版签到操作失败：%s" % _short(str(exc), 160),
            code="CDP_ERROR") from exc
    finally:
        if ws is not None:
            ws.close()
        if target_id:
            _cdp_close_target(cdp_url, target_id)


def _status_from_detail(body):
    code = _business_code(body)
    if code is None:
        raise DoubaoError("豆包任务面板返回异常：缺少 code", code="BAD_RESPONSE")
    if code == LOGIN_INVALID:
        raise DoubaoAuthError("豆包登录已过期（Cookie 失效）")
    if code != 0:
        raise DoubaoError("豆包任务面板返回异常：%s（code %s）" % (
            _short(body.get("msg") or body.get("message") or "", 120), code))
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    tasks = data.get("tasks") if isinstance(data.get("tasks"), list) else []
    task = next((item for item in tasks if isinstance(item, dict)
                 and (item.get("task_kind") == "daily_signin"
                      or item.get("campaign_code") == "daily_signin")), None)
    if task is None:
        kinds = []
        for item in tasks:
            if isinstance(item, dict):
                kind = item.get("task_kind") or item.get("campaign_code")
                if kind and str(kind) not in kinds:
                    kinds.append(str(kind))
        raise DoubaoNoTaskError("这个豆包账号没有「每日签到」任务",
                                {"kinds": kinds, "taskCount": len(tasks)})
    checkin = task.get("daily_checkin") if isinstance(
        task.get("daily_checkin"), dict) else {}
    reward = checkin.get("reward") if isinstance(
        checkin.get("reward"), dict) else {}
    progress = data.get("progress") if isinstance(data.get("progress"), dict) else {}
    return {
        "checkedIn": checkin.get("checked_in_today") is True,
        "continuousDays": _number(checkin.get("continuous_days")),
        "rewardAmount": _number(reward.get("reward_amount")),
        "totalAmount": _number(progress.get("total_amount")),
    }


def doubao_status(cookie, seed, retry=True, opener=None):
    """签到状态（detail 接口）。Cookie 过期抛 DoubaoAuthError；无任务抛 DoubaoNoTaskError。"""
    body = _post(api_url(DETAIL_URL, seed), cookie,
                 {"campaign_group_code": CAMPAIGN_GROUP}, retry=retry,
                 opener=opener)
    return _status_from_detail(body)


def _checkin_via_http(cookie, seed, status, retry=True, opener=None):
    """注入 opener 时保留的原 HTTP 领取路径（测试 / 自定义传输）。"""
    body = _post(api_url(CHECKIN_URL, seed), cookie,
                 {"scene": CAMPAIGN_GROUP}, retry=retry, opener=opener)
    code = _business_code(body)
    if code is None:
        raise DoubaoError("豆包签到返回异常：缺少 code", code="BAD_RESPONSE")
    if code == LOGIN_INVALID:
        raise DoubaoAuthError("豆包登录已过期（Cookie 失效）")
    if code != 0:
        raise DoubaoError("豆包签到失败：%s（code %s）" % (
            _short(body.get("msg") or body.get("message") or "", 120), code))
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    if data.get("idempotent") is True:
        return {"state": "already", "status": status}
    credit = _number(data.get("reward_amount")) or status.get("rewardAmount") or 0
    return {"state": "signed", "credit": credit, "status": status}


def doubao_checkin(cookie, seed, retry=True, opener=None):
    """签到：先看今天签没签；没签则通过官方豆包电脑版页面点击「立即签到」。"""
    status = doubao_status(cookie, seed, retry=retry, opener=opener)
    if status["checkedIn"]:
        return {"state": "already", "status": status}
    if opener is not None:
        return _checkin_via_http(cookie, seed, status, retry=retry,
                                 opener=opener)
    return _client_checkin(cookie, seed, status, retry=retry)


# ---------------------------------------------------------------- 流程

def _account_public(account, **extra):
    out = {"id": account.get("id"), "name": account.get("name")
           or account.get("id"), "source": account.get("source") or ""}
    out.update(extra)
    return out


def probe_account(account, retry=True):
    """查询一个账号的签到状态，返回公开摘要（不含 Cookie）。"""
    try:
        st = doubao_status(account["cookie"], account["seed"], retry=retry)
        return _account_public(
            account, ok=True, state="checked_in" if st["checkedIn"] else "claimable",
            checked_in=st["checkedIn"], continuous_days=st["continuousDays"],
            reward_amount=st["rewardAmount"], total_amount=st["totalAmount"])
    except DoubaoAuthError as exc:
        return _account_public(account, ok=False, state="auth_invalid",
                               error=str(exc), code=exc.code)
    except DoubaoNoTaskError as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        kinds = detail.get("kinds") or []
        return _account_public(
            account, ok=False, state="no_task", error=str(exc),
            code=exc.code, kinds=kinds, task_count=detail.get("taskCount") or 0)
    except DoubaoError as exc:
        return _account_public(account, ok=False, state="error",
                               error=str(exc), code=exc.code)


def run_status(accounts, retry=True):
    rows = [probe_account(account, retry=retry) for account in accounts]
    if not rows:
        return _result("NO_AUTH", "没有可用的豆包登录态"), 2
    reachable = [row for row in rows if row.get("ok")]
    no_task = [row for row in rows
               if not row.get("ok") and row.get("state") == "no_task"]
    auth_fail = [row for row in rows if row.get("state") == "auth_invalid"]
    failed = [row for row in rows if not row.get("ok")
              and row.get("state") not in ("no_task",)]
    parts = []
    for row in rows:
        if row.get("ok"):
            parts.append("%s：%s" % (
                row["name"], "今日已签到" if row.get("checked_in")
                else "今日可签到（+%d 额度）" % row.get("reward_amount", 0)))
        elif row.get("state") == "no_task":
            kinds = row.get("kinds") or []
            parts.append("%s：没有每日签到任务%s" % (
                row["name"], "（现有：%s）" % "/".join(kinds) if kinds else ""))
        else:
            parts.append("%s：%s" % (row["name"], row.get("error") or "查询失败"))
    report = "豆包：" + "；".join(parts)
    if reachable and not failed:
        result = "OK"
    elif not reachable and len(no_task) == len(rows):
        result = "OK"
    elif auth_fail and len(auth_fail) == len(rows):
        result = "AUTH_REJECTED"
    else:
        result = "ERROR"
    out = _result(
        result, report, accounts=len(rows), per_account=rows,
        logged_in=bool(reachable),
        no_task=not reachable and len(no_task) == len(rows),
        checked_in=bool(reachable) and all(row.get("checked_in") for row in reachable),
        time_zone=CHECKIN_TZ, day=_beijing_day_key())
    exit_code = 0 if result == "OK" else (2 if result == "NO_AUTH" else 1)
    return out, exit_code


def claim_once(accounts, dry_run=False, retry=True):
    if not accounts:
        return _result("NO_AUTH", "没有可用的豆包登录态；请先登录豆包电脑版或导入 Cookie",
                       day=_beijing_day_key(), time_zone=CHECKIN_TZ), 2
    day = _beijing_day_key()
    if dry_run:
        rows = [probe_account(account, retry=retry) for account in accounts]
        messages, ready, already = [], 0, 0
        for row in rows:
            if row.get("ok"):
                if row.get("checked_in"):
                    already += 1
                    messages.append("%s：今天已签" % row["name"])
                else:
                    ready += 1
                    messages.append("%s：可领 +%d 额度" % (
                        row["name"], row.get("reward_amount", 0)))
            elif row.get("state") == "no_task":
                kinds = row.get("kinds") or []
                messages.append("%s：没有每日签到任务%s" % (
                    row["name"], "（现有：%s）" % "/".join(kinds) if kinds else ""))
            else:
                messages.append("%s：%s" % (row["name"], row.get("error") or "查询失败"))
        out = _result(
            "DRY_RUN", "[dry-run] 豆包：%s" % "；".join(messages),
            points=0, day=day, time_zone=CHECKIN_TZ, accounts=len(accounts),
            per_account=rows, ready=ready, already=already)
        return out, 0

    signed = already = no_task = failed = 0
    points = 0
    messages, per_account = [], []
    for account in accounts:
        name = account.get("name") or account.get("id") or "豆包"
        try:
            result = doubao_checkin(account["cookie"], account["seed"],
                                    retry=retry)
            status = result.get("status") or {}
            if result["state"] == "signed":
                credit = _number(result.get("credit"))
                signed += 1
                points += credit
                message = "+%d 额度" % credit if credit else "签到成功"
                messages.append("%s：%s" % (name, message))
                per_account.append(_account_public(
                    account, ok=True, outcome="CLAIMED", points=credit,
                    message=message, continuous_days=status.get("continuousDays"),
                    total_amount=status.get("totalAmount")))
            else:
                already += 1
                message = "今天已签"
                messages.append("%s：%s" % (name, message))
                per_account.append(_account_public(
                    account, ok=True, outcome="ALREADY", points=0,
                    message=message, continuous_days=status.get("continuousDays"),
                    total_amount=status.get("totalAmount")))
        except DoubaoNoTaskError as exc:
            no_task += 1
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            kinds = detail.get("kinds") or []
            message = "%s%s" % (
                str(exc), "（这个账号现有任务：%s）" % "/".join(kinds)
                if kinds else "")
            messages.append("%s：%s" % (name, message))
            per_account.append(_account_public(
                account, ok=False, outcome="NO_TASK", points=0,
                message=message, kinds=kinds))
        except DoubaoAuthError as exc:
            failed += 1
            message = "失败（%s）" % exc
            messages.append("%s：%s" % (name, message))
            per_account.append(_account_public(
                account, ok=False, outcome="AUTH_REJECTED", points=0,
                message=message, error_code=exc.code))
        except DoubaoError as exc:
            failed += 1
            message = "失败（%s）" % _short(str(exc), 120)
            messages.append("%s：%s" % (name, message))
            per_account.append(_account_public(
                account, ok=False, outcome=str(exc.code or "FAILED"), points=0,
                message=message, error_code=exc.code))

    report = "豆包：%s" % "；".join(messages)
    extra = {
        "points": points, "day": day, "time_zone": CHECKIN_TZ,
        "accounts": len(accounts), "signed": signed, "already": already,
        "no_task": no_task, "failed": failed, "per_account": per_account,
    }
    if failed > 0:
        result = _result("ERROR", report, **extra)
        return result, 1
    if signed > 0:
        return _result("CLAIMED", report, **extra), 0
    if already > 0:
        return _result("ALREADY", report, quiet=True, **extra), 0
    if no_task > 0:
        return _result("NO_TASK", report, quiet=True, **extra), 0
    return _result("FAILED", report, **extra), 1


def run_doctor(profile=None):
    """离线检查本机账本 / 本机 Cookie 库能否读出登录态，不联网。"""
    try:
        accounts, errors = load_doubao_accounts(allow_local=True, profile=profile)
    except DoubaoError as exc:
        return _result("AUTH_ERROR", str(exc), code=exc.code)
    if not accounts:
        detail = "；".join(errors[:3]) if errors else (
            "没找到豆包电脑版 / Chrome / Edge / Brave 的登录 Cookie；"
            "可设置 DOUBAO_COOKIE 或在控制台「从本机导入」")
        return _result("NO_AUTH", detail, errors=errors)
    summaries = []
    for account in accounts:
        cookie = account.get("cookie") or ""
        summaries.append({
            "id": account.get("id"),
            "name": account.get("name") or account.get("id"),
            "source": account.get("source") or "",
            "has_session": bool(_cookie_value(cookie, SESSION_COOKIE)),
            "cookie_names": [part.split("=", 1)[0].strip()
                             for part in cookie.split(";") if "=" in part],
        })
    names = "、".join(item["name"] for item in summaries)
    return _result(
        "OK", "豆包登录态可读（%d 个账号：%s）" % (len(summaries), names),
        accounts=len(summaries), account_list=summaries,
        time_zone=CHECKIN_TZ, stored=bool(load_accounts(include_cookies=False)))


# ---------------------------------------------------------------- 输出

def _redact(payload):
    for secret in sorted(_sensitive_values, key=len, reverse=True):
        if secret and len(secret) >= 4:
            payload = payload.replace(secret, "[REDACTED]")
    return payload


def emit(out, action, quiet=False):
    payload = _redact(json.dumps(out, ensure_ascii=False, default=str))
    silent = str(action).startswith("silent")
    if not silent and sys.stdout is not None:
        try:
            print(payload)
            return
        except Exception:
            pass
    if quiet and not _env_flag("DOUBAO_SIGNIN_LOG_EMPTY"):
        return
    line = "[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), payload)
    default_log = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "doubao_signin.log")
    for path in (os.environ.get("DOUBAO_SIGNIN_LOG") or default_log, default_log):
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(line)
            return
        except Exception:
            continue
    try:
        print(payload)
    except Exception:
        pass


# ---------------------------------------------------------------- 空闲补跑

def _idle_skip(action):
    if idle_trigger is None or action not in IDLE_ACTIONS:
        return False
    try:
        if idle_trigger.should_skip("doubao"):
            idle_trigger.log("豆包空闲补跑：刚跑过（冷却中），跳过")
            return True
    except Exception:
        pass
    return False


def _record_idle(action, code):
    if idle_trigger is None or action not in RECORD_ACTIONS:
        return
    try:
        idle_trigger.record("doubao", code == 0)
    except Exception:
        pass


def _idle_skipped():
    try:
        return bool(idle_trigger and idle_trigger.skipped("doubao"))
    except Exception:
        return False


def _reshuffle_schedule():
    try:
        dashboard = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "dashboard")
        if os.path.isdir(dashboard) and dashboard not in sys.path:
            sys.path.insert(0, dashboard)
        import win_service
        win_service.apply_jitter_after_run("doubao")
    except Exception:
        pass


def _run_action(action, dry_run=False, once=False, profile=None):
    if action not in ("auto", "silent", "status", "doctor", "import-local"):
        out = _result("ERROR", "未知命令：%s（可用：auto / silent / status / "
                      "doctor / import-local）" % action)
        emit(out, action)
        return 2
    if action == "doctor":
        out = run_doctor(profile=profile)
        emit(out, action)
        if out.get("result") == "OK":
            return 0
        return 2 if out.get("result") in ("NO_AUTH", "NO_ACCOUNT") else 1
    if action == "import-local":
        result = import_local(profile=profile)
        if result["imported"] or result["updated"]:
            out = _result("OK", result["message"],
                          imported=result["imported"], updated=result["updated"],
                          errors=result["errors"], found=result["found"])
            exit_code = 0
        else:
            out = _result("NO_AUTH", result["message"],
                          imported=[], updated=[], errors=result["errors"],
                          found=result["found"])
            exit_code = 2
        emit(out, action)
        return exit_code

    try:
        accounts, errors = load_doubao_accounts(allow_local=True, profile=profile)
    except DoubaoError as exc:
        out = _result("AUTH_ERROR", str(exc), code=exc.code)
        emit(out, action)
        return 1
    if not accounts:
        reason = "；".join(errors[:3]) if errors else (
            "没有可用的豆包登录态；请先登录豆包电脑版或导入 Cookie")
        out = _result("NO_AUTH", reason, errors=errors or None)
        emit(out, action)
        return 2

    if action == "status":
        out, code = run_status(accounts, retry=not once)
        emit(out, action)
        return code

    out, code = claim_once(accounts, dry_run=dry_run, retry=not once)
    quiet = dry_run is False and out.get("result") in QUIET_RESULTS \
        and not out.get("needs_attention")
    emit(out, action, quiet=quiet)
    return code


def run(action, dry_run=False, once=False, profile=None):
    if _idle_skip(action):
        return 0
    try:
        code = _run_action(action, dry_run=dry_run, once=once, profile=profile)
    except BaseException:
        _record_idle(action, 1)
        raise
    if not dry_run:
        _record_idle(action, code)
    return code


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    dry_run = "--dry-run" in argv
    once = "--once" in argv
    profile = None
    cleaned = []
    bad = None
    index = 0
    while index < len(argv):
        item = argv[index]
        if item in ("--dry-run", "--once"):
            index += 1
            continue
        if item == "--profile":
            if index + 1 >= len(argv):
                bad = "--profile 缺少参数"
                break
            try:
                profile = _clean_profile(argv[index + 1])
            except SetupError as exc:
                bad = str(exc)
                break
            index += 2
            continue
        if item.startswith("-"):
            bad = "参数无效：%s" % item
            break
        cleaned.append(item)
        index += 1
    action = cleaned[0] if cleaned else "auto"
    if bad is None and len(cleaned) > 1:
        bad = "参数无效。可用选项为 --dry-run、--once、--profile <Default|Profile N>"
    if bad is not None:
        emit(_result("ERROR", bad), action)
        return 2
    try:
        code = run(action, dry_run=dry_run, once=once, profile=profile)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        emit({"result": "ERROR",
              "report": "脚本运行异常（%s: %s）" % (type(exc).__name__, exc),
              "needs_attention": True}, action)
        return 2
    if action == "silent" and not _idle_skipped():
        _reshuffle_schedule()
    return code


if __name__ == "__main__":
    sys.exit(main())
