"""MiniMax Code 每日签到领取积分。

协议与凭据格式参考 AICivilization/dsh-checkin-all（MIT）：
  GET  <matrix>/minimax-cloud/api/v1/signin/status?timezone_id=Asia/Shanghai
  POST <matrix>/minimax-cloud/api/v1/signin/claim?timezone_id=Asia/Shanghai
  GET  <matrix>/minimax-cloud/api/v1/credit/details?page=1&page_size=100

登录态优先读取 MiniMax Code 桌面端的 OAuth 凭据：
  ~/.minimax/auth/<buildEnv>/<region>/mcode-public/auth.json
access token 快过期时用 refresh token 续期并原子写回
（refresh token 是一次性的，不回写会把桌面端登录态顶掉），同时同步
auth-state.json 的 generation / expiresAtMs。写回与客户端共用 auth.lock 锁。

没有 OAuth 凭据时兼容旧版本机登录态：
  %APPDATA%\\MiniMax\\minimax-agent-cn-config.json 里的 tokens.accessToken
  以及 Local Storage/leveldb 中未过期的明文 JWT。

2026-12-17 起网关按 User-Agent 把脚本的 claim 降级成「合成成功响应」：
HTTP 200、claim_result 正常，但积分不进账本。因此每次领取后都要用
credit/details 账本复核今天（北京时间）是否真的有入账；读不到账本不判失败，
明确读到没有入账则判失败，交给下一次运行补领。

本脚本只使用 Python 标准库，不会打印/记录任何令牌原文。

用法：
  python minimax_signin.py auto       # 签到，输出一行 JSON
  python minimax_signin.py silent     # 计划任务用，结果写 minimax_signin.log
  python minimax_signin.py status     # 只查签到面板与账本，不领取
  python minimax_signin.py doctor     # 离线检查登录态，不联网
  python minimax_signin.py login      # 设备码 OAuth 登录并写回桌面端凭据
  python minimax_signin.py auto --dry-run   # 只看状态，不领取
  python minimax_signin.py auto --once      # 网络失败不做重试
  python minimax_signin.py auto --no-refresh  # 不刷新 token，到期也照用

退出码：0 已领/今日已领/查询成功；1 失败；2 没有登录态或参数错误。
"""

import base64
import hashlib
import json
import os
import platform
import random
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import client_launcher
except Exception:  # 单独拷走 minimax_signin.py 时仍可运行
    client_launcher = None

try:
    import idle_trigger
except Exception:
    # 计划任务可能直接跑 pythonw minimax_signin.py，此时 dashboard/ 不在 sys.path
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

CLIENT_ID = "mcode-public"
OAUTH_SCOPES = ["agent.default"]
OAUTH_SCOPE = " ".join(OAUTH_SCOPES)
OAUTH_AUDIENCE = "agent-backend"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"

CHECKIN_TZ = "Asia/Shanghai"
TZ_CN = timezone(timedelta(hours=8))

MATRIX_ORIGINS = {
    "cn": {
        "prod": "https://code.minimax.cn",
        "staging": "https://matrix-pre.xaminim.com",
        "test": "https://matrix-test.xaminim.com",
    },
    "en": {
        "prod": "https://code.minimax.io",
        "staging": "https://matrix-overseas-pre.xaminim.com",
        "test": "https://matrix-overseas-test.xaminim.com",
    },
}

ACCOUNT_ORIGINS = {
    "cn": {
        "prod": "https://account.minimax.cn",
        "staging": "https://account-pre.xaminim.com",
        "test": "https://account-test.xaminim.com",
    },
    "en": {
        "prod": "https://account.minimax.io",
        "staging": "https://account-overseas-pre.xaminim.com",
        "test": "https://account-overseas-test.xaminim.com",
    },
}

# 旧版 JWT 登录态走 agent.minimaxi.com。
LEGACY_ORIGIN = "https://agent.minimaxi.com"

# 客户端里硬编码的签名盐（网页 bundle 的 axios 拦截器）。
SIGN_SALT = "I*7Cf%WZ#S&%1RlZJ&C2"
DESKTOP_USER_AGENT = (
    "MiniMaxAgent Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.7778.280 "
    "Safari/537.36"
)
DESKTOP_VERSION = "3.1.30"
DESKTOP_APP_ID = "3001"
DESKTOP_BIZ_ID = "3"
DESKTOP_VERSION_CODE = "22201"
REQUEST_TIMEOUT = 20
RETRY_DELAYS = (3, 8, 20)
# 计划任务 ExecutionTimeLimit 是 PT5M；留 60s 给解释器启动和收尾。
BUDGET_SECONDS = 240.0

# 账本里 credit_type=2 是每日签到发放（1 是其它赠额，不算签到）。
SIGNIN_CREDIT_TYPE = 2
CREDIT_POLL_ATTEMPTS = 6
CREDIT_POLL_INTERVAL = 1.5

# access token 快过期（留 5 分钟余量）就刷新并写回。
MIN_VALIDITY_MS = 5 * 60_000

# 与 MiniMax Code 客户端 proper-lockfile 互斥的锁参数。
LOCK_STALE_MS = 30_000
LOCK_WAIT_MS = 15_000
LOCK_HEARTBEAT_SECONDS = 10.0
FILE_SCHEMA_VERSION = 1
STATE_SCHEMA_VERSION = 2

FAILURE_RESULTS = (
    "ERROR", "NETWORK", "TIMEOUT", "NO_AUTH", "AUTH_ERROR",
    "AUTH_REJECTED", "FORBIDDEN", "FAILED",
)

_is_windows = sys.platform == "win32" or os.name == "nt"
_started_at = time.monotonic()
_sensitive_values = set()


# ---------------------------------------------------------------- 异常

class MinimaxError(Exception):
    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code
        self.detail = detail


class AuthError(MinimaxError):
    """本地登录态不可用或续期被拒绝。"""


class NoAuthError(AuthError):
    def __init__(self, message="这台机器上没有可用的 MiniMax Code 登录状态"):
        super().__init__("NO_AUTH", message)


class CredentialError(AuthError):
    pass


class ApiError(MinimaxError):
    """签到接口没有给出可确认的结果。"""


# ---------------------------------------------------------------- 基础工具

def _env_flag(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _remaining():
    return BUDGET_SECONDS - (time.monotonic() - _started_at)


def _now_ms():
    return int(time.time() * 1000)


def _beijing_day_key(ms=None):
    """按北京时间（UTC+8）算日期 YYYY-MM-DD。"""
    if not ms:
        return datetime.now(TZ_CN).strftime("%Y-%m-%d")
    return datetime.fromtimestamp(float(ms) / 1000.0, TZ_CN).strftime("%Y-%m-%d")


def _fmt_ms(ms):
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(float(ms) / 1000.0, TZ_CN).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def _short(value, limit=200):
    text = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, default=str)
    text = " ".join(str(text).split())
    return text[:limit] + ("…" if len(text) > limit else "")


def _b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _md5_hex(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _encode_uri_component(text):
    """与 JavaScript encodeURIComponent 一致。"""
    safe = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
               "0123456789-_.!~*'()")
    out = []
    for byte in str(text).encode("utf-8"):
        char = chr(byte)
        out.append(char if char in safe else "%%%02X" % byte)
    return "".join(out)


def matrix_origin(build_env, region):
    table = MATRIX_ORIGINS.get(region) or MATRIX_ORIGINS["en"]
    return table.get(build_env) or table["prod"]


def account_origin(build_env, region):
    table = ACCOUNT_ORIGINS.get(region) or ACCOUNT_ORIGINS["en"]
    return table.get(build_env) or table["prod"]


# ---------------------------------------------------------------- 路径

def _home():
    return os.path.expanduser("~")


def _auth_home_for(data_dir):
    return os.path.abspath(os.path.join(os.path.abspath(data_dir), "auth"))


def _namespace_from_data_dir(data_dir, build_env, region):
    data_dir = os.path.abspath(data_dir)
    auth_home = _auth_home_for(data_dir)
    home = os.path.join(auth_home, build_env, region, CLIENT_ID)
    return {
        "dataDir": data_dir,
        "buildEnv": build_env,
        "region": region,
        "authHome": auth_home,
        "home": home,
        "credentialPath": os.path.join(home, "auth.json"),
        "statePath": os.path.join(home, "auth-state.json"),
        "lockPath": os.path.join(home, "auth.lock"),
    }


def minimax_data_dir():
    """MiniMax Code 的数据目录：~/.minimax 优先，老版本 ~/.mavis 兜底。"""
    override = (os.environ.get("MINIMAX_DATA_DIR")
                or os.environ.get("MINIMAX_CODE_DATA_DIR")
                or "").strip()
    if override:
        return os.path.abspath(os.path.expanduser(override))
    home = _home()
    for name in (".minimax", ".mavis"):
        candidate = os.path.join(home, name)
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(home, ".minimax")


def candidate_data_dirs():
    """本机可能存在的数据目录（含 ~/.minimax-* 多开配置档）。"""
    override = (os.environ.get("MINIMAX_DATA_DIR")
                or os.environ.get("MINIMAX_CODE_DATA_DIR")
                or "").strip()
    if override:
        return [os.path.abspath(os.path.expanduser(override))]
    home = _home()
    roots = []
    for name in (".minimax", ".mavis"):
        path = os.path.join(home, name)
        if os.path.isdir(path) and os.path.abspath(path) not in roots:
            roots.append(os.path.abspath(path))
    try:
        names = sorted(os.listdir(home))
    except OSError:
        names = []
    for name in names:
        if name.startswith(".minimax-"):
            path = os.path.join(home, name)
            if os.path.isdir(path) and os.path.abspath(path) not in roots:
                roots.append(os.path.abspath(path))
    if not roots:
        roots.append(os.path.abspath(os.path.join(home, ".minimax")))
    return roots


def namespace_paths(build_env, region, data_dir=None):
    """一个命名空间（buildEnv + region）下的所有路径。"""
    data_dir = data_dir or minimax_data_dir()
    return _namespace_from_data_dir(data_dir, build_env, region)


def _namespace_from_auth_file(override):
    """MINIMAX_AUTH_FILE 直接指向 auth.json 时反推命名空间。"""
    path = os.path.abspath(os.path.expanduser(override))
    parts = Path(path).parts
    build_env, region = "prod", "en"
    data_dir = minimax_data_dir()
    home = os.path.dirname(path)
    for index in range(len(parts) - 2, 0, -1):
        if parts[index] == "auth":
            build_env, region = parts[index + 1], parts[index + 2]
            data_dir = os.path.join(*parts[:index]) or os.path.dirname(path)
            home = os.path.dirname(path)
            break
    ns = _namespace_from_data_dir(data_dir, build_env, region)
    if home != ns["home"]:
        ns = {
            "dataDir": data_dir,
            "buildEnv": build_env,
            "region": region,
            "authHome": _auth_home_for(data_dir),
            "home": home,
            "credentialPath": path,
            "statePath": os.path.join(home, "auth-state.json"),
            "lockPath": os.path.join(home, "auth.lock"),
        }
    return ns


def _credential_files():
    """返回本机所有含 auth.json / auth-state.json 的命名空间。"""
    override = os.environ.get("MINIMAX_AUTH_FILE")
    if override:
        ns = _namespace_from_auth_file(override)
        return [ns] if os.path.exists(ns["credentialPath"]) or os.path.exists(
            ns["statePath"]) else []
    found = []
    for data_dir in candidate_data_dirs():
        auth = _auth_home_for(data_dir)
        try:
            envs = sorted(os.listdir(auth))
        except OSError:
            continue
        for build_env in envs:
            if not re.match(r"^[a-z]+$", build_env, re.I):
                continue
            try:
                regions = sorted(os.listdir(os.path.join(auth, build_env)))
            except OSError:
                continue
            for region in regions:
                if region not in ("cn", "en"):
                    continue
                ns = _namespace_from_data_dir(data_dir, build_env, region)
                if os.path.exists(ns["credentialPath"]) or os.path.exists(
                        ns["statePath"]):
                    found.append(ns)
    return found


def active_namespace():
    """找本机已登录的命名空间；多个配置档取最近改过的那个。"""
    override = os.environ.get("MINIMAX_AUTH_FILE")
    if override:
        return _namespace_from_auth_file(override)
    found = _credential_files()
    if not found:
        # 没找到已登录的：默认按 prod/en 处理（App 装完就是这个），登录时也写这里
        ns = namespace_paths("prod", "en")
        ns["loggedIn"] = False
        return ns
    best = found[0]
    best_time = -1.0
    for ns in found:
        for key in ("credentialPath", "statePath"):
            try:
                mtime = os.path.getmtime(ns[key])
            except OSError:
                continue
            if mtime > best_time:
                best_time = mtime
                best = ns
    best = dict(best)
    best["loggedIn"] = True
    return best


# ---------------------------------------------------------------- 凭据读写

def read_json_file(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise CredentialError("AUTH_STORE_CORRUPT",
                               "登录凭据文件读不出来：%s" % path) from exc


def credential_account(auth_home):
    """凭据记录里的 account：base64url(sha256("<authHome>\\0mcode-public"))。"""
    raw = ("%s\0%s" % (os.path.abspath(auth_home), CLIENT_ID)).encode("utf-8")
    return _b64url(hashlib.sha256(raw).digest())


def credential_key(build_env, region, auth_home):
    return "com.minimax.mcode.oauth.%s.%s\0%s" % (
        build_env, region, credential_account(auth_home))


def pick_record(records, build_env, region, auth_home):
    """在 records 里挑出这个命名空间的那条。

    正常情况下 key 精确匹配；把凭据拷到别的机器（authHome 路径不同）后
    算出来的 key 对不上，此时按 service 前缀找，多个候选取 generation 最大。
    """
    if not isinstance(records, dict):
        return None
    exact = credential_key(build_env, region, auth_home)
    raw = records.get(exact)
    if isinstance(raw, dict):
        return {"key": exact, "raw": raw, "matched": "exact"}
    service = "com.minimax.mcode.oauth.%s.%s\0" % (build_env, region)
    candidates = []
    for key, value in records.items():
        if not isinstance(key, str) or not key.startswith(service):
            continue
        if not isinstance(value, dict):
            continue
        if not isinstance(value.get("accessToken"), str) or not value.get("accessToken"):
            continue
        try:
            generation = int(value.get("generation") or 0)
        except (TypeError, ValueError):
            generation = 0
        candidates.append((generation, key, value))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, key, value = candidates[0]
    return {"key": key, "raw": value, "matched": "prefix"}


def read_credential(ns):
    """读一个命名空间的凭据；没有登录返回 None。"""
    payload = read_json_file(ns["credentialPath"])
    if not isinstance(payload, dict):
        return None
    picked = pick_record(payload.get("records"), ns["buildEnv"], ns["region"],
                         ns["authHome"])
    if not picked:
        return None
    raw = picked["raw"]
    token = raw.get("accessToken")
    if not isinstance(token, str) or not token:
        return None

    def as_int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    scopes = raw.get("scopes")
    return {
        "accessToken": token,
        "refreshToken": raw.get("refreshToken") if isinstance(
            raw.get("refreshToken"), str) else "",
        "expiresAtMs": as_int(raw.get("expiresAtMs")),
        "generation": as_int(raw.get("generation")),
        "loginEpoch": raw.get("loginEpoch") if isinstance(
            raw.get("loginEpoch"), str) else "",
        "scopes": list(scopes) if isinstance(scopes, list) and scopes
        else list(OAUTH_SCOPES),
        "audience": raw.get("audience") or OAUTH_AUDIENCE,
        "tokenType": raw.get("tokenType") or "Bearer",
        "clientId": raw.get("clientId") or CLIENT_ID,
        "key": picked["key"],
        "matched": picked["matched"],
    }


def read_state(ns):
    try:
        state = read_json_file(ns["statePath"])
    except CredentialError:
        return None
    return state if isinstance(state, dict) else None


def _write_private_file(path, text):
    """原子写入并收紧权限（Windows 上 chmod 只是尽力而为）。"""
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


def _write_credential_unlocked(ns, credential):
    """在持锁状态下写回 auth.json 与 auth-state.json。"""
    payload = read_json_file(ns["credentialPath"])
    if not isinstance(payload, dict):
        payload = {}
    if payload.get("schemaVersion") != FILE_SCHEMA_VERSION or not isinstance(
            payload.get("records"), dict):
        payload = {
            "schemaVersion": FILE_SCHEMA_VERSION,
            "records": payload.get("records") if isinstance(
                payload.get("records"), dict) else {},
        }
    existing = pick_record(payload["records"], ns["buildEnv"], ns["region"],
                           ns["authHome"])
    key = existing["key"] if existing else credential_key(
        ns["buildEnv"], ns["region"], ns["authHome"])
    scopes = credential.get("scopes") or OAUTH_SCOPES
    record = {
        "schemaVersion": 1,
        "accessToken": credential["accessToken"],
        "refreshToken": credential.get("refreshToken") or "",
        "tokenType": "Bearer",
        "clientId": CLIENT_ID,
        "scopes": list(scopes),
        "audience": OAUTH_AUDIENCE,
        "expiresAtMs": int(credential.get("expiresAtMs") or 0),
        "generation": int(credential.get("generation") or 0),
    }
    if credential.get("loginEpoch"):
        record["loginEpoch"] = credential["loginEpoch"]
    payload["records"][key] = record
    _write_private_file(ns["credentialPath"],
                        json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    state = read_state(ns) or {}
    login_epoch = credential.get("loginEpoch") or (
        state.get("loginEpoch") if isinstance(state.get("loginEpoch"), str) else "")
    next_state = {
        "schemaVersion": STATE_SCHEMA_VERSION,
        "status": "authenticated",
        "storeKind": "file",
        "clientId": CLIENT_ID,
        "scopes": list(OAUTH_SCOPES),
        "audience": OAUTH_AUDIENCE,
        "buildEnv": ns["buildEnv"],
        "region": ns["region"],
        "generation": int(credential.get("generation") or 0),
    }
    if credential.get("expiresAtMs"):
        next_state["expiresAtMs"] = int(credential["expiresAtMs"])
    if login_epoch:
        next_state["loginEpoch"] = login_epoch
    _write_private_file(ns["statePath"],
                        json.dumps(next_state, ensure_ascii=False, indent=2) + "\n")
    return next_state


# ---------------------------------------------------------------- 跨进程锁

def _remove_tree(path):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.remove(path)
    except OSError:
        pass


def with_auth_lock(lock_path, fn):
    """与客户端 proper-lockfile 互斥：锁就是 <auth.lock>.lock 这个目录。"""
    # 延迟导入，方便测试替换时间函数
    lock_dir = "%s.lock" % lock_path
    folder = os.path.dirname(lock_path) or "."
    os.makedirs(folder, mode=0o700, exist_ok=True)
    try:
        os.close(os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600))
    except OSError:
        pass

    deadline = time.monotonic() + LOCK_WAIT_MS / 1000.0
    held = False
    while not held:
        try:
            os.mkdir(lock_dir, 0o700)
            held = True
            break
        except FileExistsError:
            # 锁的主人崩了：proper-lockfile 用 mtime 判过期
            try:
                age_ms = (time.time() - os.path.getmtime(lock_dir)) * 1000.0
            except OSError:
                continue
            if age_ms > LOCK_STALE_MS:
                _remove_tree(lock_dir)
                continue
            if time.monotonic() > deadline:
                raise CredentialError(
                    "AUTH_LOCK_TIMEOUT",
                    "MiniMax Code 的登录凭据正被占用（auth.lock），稍后再试")
            time.sleep(0.06 + random.random() * 0.12)
        except OSError as exc:
            raise CredentialError("AUTH_LOCK_FAILED",
                                  "无法创建凭据锁：%s" % exc) from exc

    stop = threading.Event()

    def heartbeat():
        while not stop.wait(LOCK_HEARTBEAT_SECONDS):
            try:
                os.utime(lock_dir, None)
            except OSError:
                pass

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        return fn()
    finally:
        stop.set()
        thread.join(timeout=1.0)
        _remove_tree(lock_dir)


# ---------------------------------------------------------------- OAuth

def post_form(url, fields, headers=None, timeout=REQUEST_TIMEOUT):
    """POST application/x-www-form-urlencoded，返回 {ok,status,body,text}。"""
    body = urllib.parse.urlencode(fields).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    request.add_header("Accept", "application/json")
    request.add_header("User-Agent", "MiniMaxCode")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", "replace")
        except OSError:
            raw = ""
        status = exc.code
    except (urllib.error.URLError, OSError) as exc:
        raise ApiError("NETWORK", "请求 MiniMax 账号服务失败（%s）"
                       % type(exc).__name__) from exc
    try:
        parsed = json.loads(raw) if raw else None
    except ValueError:
        parsed = None
    return {
        "ok": 200 <= status < 300,
        "status": status,
        "body": parsed if isinstance(parsed, dict) else None,
        "text": raw,
    }


def _grant_from(body, previous_refresh_token, now_ms=None):
    if not isinstance(body, dict):
        body = {}
    access_token = body.get("access_token")
    refresh_token = body.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        refresh_token = previous_refresh_token
    try:
        expires_in = float(body.get("expires_in") or 0)
    except (TypeError, ValueError):
        expires_in = 0.0
    if expires_in <= 0:
        # 服务端偶尔省略 expires_in：与旧脚本一致按默认 1 小时处理。
        expires_in = 3600.0
    if not isinstance(access_token, str) or not access_token or not refresh_token:
        raise CredentialError("OAUTH_BAD_GRANT", "OAuth 返回的 token 不完整")
    if now_ms is None:
        now_ms = _now_ms()
    raw_scope = body.get("scope")
    scopes = [item for item in str(raw_scope or "").split() if item]
    return {
        "accessToken": access_token,
        "refreshToken": refresh_token,
        "expiresAtMs": int(now_ms + expires_in * 1000),
        "scopes": scopes or list(OAUTH_SCOPES),
    }


def refresh_credential(ns, credential, now_ms=None, timeout=REQUEST_TIMEOUT):
    """用 refresh token 换一个新的 access token（RT 是一次性的，换完必须写回）。"""
    refresh_token = credential.get("refreshToken")
    if not refresh_token:
        raise CredentialError("AUTH_NO_REFRESH_TOKEN", "登录凭据里没有 refresh token")
    url = "%s/oauth2/token" % account_origin(ns["buildEnv"], ns["region"])
    result = post_form(url, {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": CLIENT_ID,
        "scope": OAUTH_SCOPE,
        "audience": OAUTH_AUDIENCE,
    }, timeout=timeout)
    if not result["ok"]:
        body = result["body"] or {}
        code = body.get("error") or ("HTTP_%s" % result["status"])
        if code == "invalid_grant":
            raise CredentialError(
                "AUTH_INVALID_GRANT",
                "refresh token 已经失效，需要重新登录 MiniMax Code")
        raise CredentialError("OAUTH_REFRESH_FAILED",
                              "刷新登录状态失败（%s）" % code)
    return _grant_from(result["body"] or {}, refresh_token, now_ms=now_ms)


def start_device_login(ns, now_ms=None, timeout=REQUEST_TIMEOUT):
    """设备码登录（PKCE S256），返回设备码与等待授权的 poll()。"""
    verifier = _b64url(os.urandom(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    url = "%s/oauth2/device/code" % account_origin(ns["buildEnv"], ns["region"])
    result = post_form(url, {
        "client_id": CLIENT_ID,
        "scope": OAUTH_SCOPE,
        "audience": OAUTH_AUDIENCE,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }, timeout=timeout)
    body = result["body"]
    if not result["ok"] or not body:
        raise CredentialError("OAUTH_DEVICE_START_FAILED",
                              "申请登录码失败（HTTP %s）" % result["status"])
    device_code = body.get("device_code")
    user_code = body.get("user_code")
    if not isinstance(device_code, str) or not device_code \
            or not isinstance(user_code, str) or not user_code:
        raise CredentialError("OAUTH_DEVICE_START_FAILED", "OAuth 没有返回设备码")
    try:
        expires_in = float(body.get("expires_in") or 300)
    except (TypeError, ValueError):
        expires_in = 300.0
    try:
        interval = float(body.get("interval") or 3)
    except (TypeError, ValueError):
        interval = 3.0
    token_url = "%s/oauth2/token" % account_origin(ns["buildEnv"], ns["region"])
    state = {"interval": interval}

    def poll(timeout_ms=300_000, on_tick=None):
        deadline_ms = _now_ms() + min(float(timeout_ms), expires_in * 1000.0)
        interval_ms = max(1.0, state["interval"]) * 1000.0
        while _now_ms() < deadline_ms:
            if _remaining() <= 0:
                raise LoginTimeoutError("登录等待超时")
            time.sleep(interval_ms / 1000.0)
            res = post_form(token_url, {
                "grant_type": DEVICE_GRANT,
                "device_code": device_code,
                "client_id": CLIENT_ID,
                "code_verifier": verifier,
            }, timeout=timeout)
            body = res["body"] or {}
            error = body.get("error") or body.get("status")
            if res["ok"] and not error and body.get("access_token"):
                grant = _grant_from(body, "", now_ms=now_ms)
                grant["loginEpoch"] = str(uuid.uuid4())
                return grant
            if error in ("authorization_pending", "pending"):
                pass
            elif error in ("slow_down",):
                interval_ms += 5000
                state["interval"] = interval_ms / 1000.0
            elif error in ("access_denied", "denied"):
                raise CredentialError("OAUTH_DENIED", "授权被拒绝")
            elif error in ("expired_token", "expired"):
                raise CredentialError("OAUTH_EXPIRED", "登录码已过期，重新申请一个")
            else:
                if res["ok"] and body.get("access_token"):
                    grant = _grant_from(body, "", now_ms=now_ms)
                    grant["loginEpoch"] = str(uuid.uuid4())
                    return grant
                if res["status"] >= 500:
                    pass  # 服务端临时抖动，继续等
                elif error:
                    raise CredentialError("OAUTH_DEVICE_FAILED",
                                          "设备码授权失败（%s）" % error)
                else:
                    raise CredentialError("OAUTH_DEVICE_FAILED",
                                          "设备码授权没有成功")
            if on_tick:
                try:
                    on_tick({"userCode": user_code,
                             "secondsLeft": max(0, int((deadline_ms - _now_ms()) / 1000))})
                except Exception:
                    pass
        raise CredentialError("OAUTH_EXPIRED", "登录码已过期，重新申请一个")

    return {
        "deviceCode": device_code,
        "userCode": user_code,
        "verificationUri": body.get("verification_uri") or (
            "%s/oauth-authorize" % account_origin(ns["buildEnv"], ns["region"])),
        "verificationUriComplete": body.get("verification_uri_complete")
        or body.get("verification_uri") or "",
        "expiresInSec": int(expires_in),
        "intervalSec": int(interval),
        "poll": poll,
    }


class LoginTimeoutError(MinimaxError):
    def __init__(self, message):
        super().__init__("TIMEOUT", message)


def save_credential(ns, grant, bump_generation=True, now_ms=None):
    """把新凭据写回去（代次 +1，登录纪元保留）。"""
    def apply():
        current = read_credential(ns)
        state = read_state(ns) or {}
        try:
            state_generation = int(state.get("generation") or 0)
        except (TypeError, ValueError):
            state_generation = 0
        base_generation = max(
            int((current or {}).get("generation") or 0), state_generation)
        generation = base_generation + 1 if bump_generation else base_generation
        login_epoch = (grant.get("loginEpoch")
                       or (current or {}).get("loginEpoch")
                       or (state.get("loginEpoch") if isinstance(
                           state.get("loginEpoch"), str) else "") or "")
        credential = {
            "accessToken": grant["accessToken"],
            "refreshToken": grant.get("refreshToken") or (
                current or {}).get("refreshToken") or "",
            "expiresAtMs": int(grant.get("expiresAtMs") or 0),
            "scopes": grant.get("scopes") or list(OAUTH_SCOPES),
            "generation": generation,
            "loginEpoch": login_epoch,
        }
        _write_credential_unlocked(ns, credential)
        return credential

    return with_auth_lock(ns["lockPath"], apply)


def ms_until_expiry(credential, now_ms=None):
    if not credential:
        return 0
    now_ms = _now_ms() if now_ms is None else now_ms
    expires = credential.get("expiresAtMs")
    return (int(expires) if expires else 0) - now_ms


def usable_credential(ns, min_validity_ms=MIN_VALIDITY_MS, force=False,
                      read_only=False, now_ms=None, allow_refresh=True):
    """拿一个可用的 access token。

    快过期（默认留 5 分钟余量）就刷新并写回；刷新失败且还没真的过期就继续用旧的
    （refresh 失效 invalid_grant 除外）。只读模式下不碰 refresh token。
    返回 {credential, refreshed, warning}。
    """
    now_ms = _now_ms() if now_ms is None else now_ms
    current = read_credential(ns)
    if not current:
        raise NoAuthError("这台机器上还没有 MiniMax Code 的登录状态")
    remaining = ms_until_expiry(current, now_ms)
    if not force and remaining > min_validity_ms:
        return {"credential": current, "refreshed": False}
    if read_only or not allow_refresh:
        if remaining > 0:
            return {"credential": current, "refreshed": False,
                    "warning": "凭据即将过期（只读模式不刷新）"}
        raise CredentialError(
            "AUTH_READONLY_EXPIRED",
            "凭据已过期，且当前是只读模式（不会去刷新它）。"
            "请从登录过的那台机器重新同步 auth.json")

    def refresh_locked():
        fresh = read_credential(ns)
        if fresh and ms_until_expiry(fresh, now_ms) > min_validity_ms \
                and fresh["accessToken"] != current["accessToken"]:
            return {"credential": fresh, "refreshed": False}
        base = fresh or current
        try:
            grant = refresh_credential(ns, base, now_ms=now_ms)
            credential = {
                "accessToken": grant["accessToken"],
                "refreshToken": grant.get("refreshToken") or base.get(
                    "refreshToken") or "",
                "expiresAtMs": int(grant.get("expiresAtMs") or 0),
                "scopes": grant.get("scopes") or base.get("scopes")
                or list(OAUTH_SCOPES),
                "generation": int(base.get("generation") or 0) + 1,
                "loginEpoch": base.get("loginEpoch") or "",
            }
            _write_credential_unlocked(ns, credential)
            return {"credential": credential, "refreshed": True}
        except MinimaxError as exc:
            # 还没真过期就先用着：一次网络抖动不该让人重新登录
            if ms_until_expiry(base, now_ms) > 0 \
                    and exc.code != "AUTH_INVALID_GRANT":
                return {"credential": base, "refreshed": False,
                        "warning": str(exc)}
            raise

    return with_auth_lock(ns["lockPath"], refresh_locked)


# ---------------------------------------------------------------- 旧版本地凭据

_LEGACY_JWT_RE = re.compile(rb"eyJ[A-Za-z0-9_\-\.]{80,}")


def _decode_jwt_payload(token):
    try:
        parts = str(token).split(".")
        if len(parts) < 2:
            return None
        seg = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(seg.encode("ascii")))
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def _jwt_exp_ms(token):
    payload = _decode_jwt_payload(token)
    if not payload:
        return 0
    exp = payload.get("exp")
    if isinstance(exp, (int, float)):
        return int(exp * 1000)
    return 0


def _legacy_config_paths():
    override = os.environ.get("MINIMAX_LEGACY_CONFIG")
    if override:
        return [os.path.abspath(os.path.expanduser(override))]
    appdata = os.environ.get("APPDATA") or os.path.join(
        _home(), "AppData", "Roaming")
    return [os.path.join(appdata, "MiniMax", "minimax-agent-cn-config.json")]


def read_legacy_config(now_ms=None):
    now_ms = _now_ms() if now_ms is None else now_ms
    for path in _legacy_config_paths():
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        tokens = data.get("tokens")
        if not isinstance(tokens, dict):
            continue
        token = tokens.get("accessToken")
        if not isinstance(token, str) or not token.strip():
            continue
        token = token.strip()
        exp_ms = _jwt_exp_ms(token)
        if exp_ms and exp_ms <= now_ms:
            continue
        user = data.get("user") if isinstance(data.get("user"), dict) else {}
        uid = user.get("realUserID") or user.get("userID") or ""
        return {
            "token": token,
            "uid": str(uid),
            "source": "legacy-config",
            "path": path,
            "legacy": True,
            "expiresAtMs": exp_ms,
        }
    return None


def _legacy_leveldb_dirs():
    home = _home()
    appdata = os.environ.get("APPDATA") or os.path.join(
        home, "AppData", "Roaming")
    dirs = []
    override = (os.environ.get("MINIMAX_LEGACY_LEVELDB")
                or os.environ.get("MINIMAX_LS_LEVELDB"))
    if override:
        dirs.append(os.path.abspath(os.path.expanduser(override)))
    for base in (os.path.join(appdata, "MiniMax"),
                 os.path.join(home, "Library", "Application Support", "MiniMax"),
                 os.path.join(home, ".config", "MiniMax")):
        dirs.append(os.path.join(base, "Local Storage", "leveldb"))
    out, seen = [], set()
    for path in dirs:
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


_DESKTOP_CONFIG_SUFFIX = {
    "prod": "", "staging": "-staging", "test": "-test", "dev": "-dev",
}
_UNIQUE_USER_ID_RE = re.compile(
    rb"UNIQUE_USER_ID.{0,24}?"
    rb"([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})",
    re.S)
_REAL_USER_ID_RE = re.compile(rb'realUserID[^0-9]{0,12}([0-9]{6,})')
_TAB_DEVICE_ID = ""


def _desktop_config_paths(ns=None):
    override = os.environ.get("MINIMAX_DESKTOP_CONFIG")
    if override:
        return [os.path.abspath(os.path.expanduser(override))]
    ns = ns or {}
    build_env = ns.get("buildEnv") or "prod"
    region = ns.get("region") or "cn"
    suffix = _DESKTOP_CONFIG_SUFFIX.get(build_env, "")
    name = ("minimax-agent-cn-config" if region == "cn"
            else "minimax-agent-config") + suffix + ".json"
    roots = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(os.path.join(appdata, "MiniMax"))
    home = _home()
    roots.extend([
        os.path.join(home, "Library", "Application Support", "MiniMax"),
        os.path.join(home, ".config", "MiniMax"),
    ])
    out, seen = [], set()
    for root in roots:
        path = os.path.join(root, name)
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def _read_desktop_config_ids(ns=None):
    """只从桌面端配置文件读取账号/设备标识，不读取或返回 token。"""
    for path in _desktop_config_paths(ns):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        found = {}
        for key in ("sharedUser", "user"):
            block = data.get(key)
            if not isinstance(block, dict):
                continue
            if not found.get("realUserID"):
                value = block.get("realUserID") or block.get("userID")
                if value:
                    found["realUserID"] = str(value)
            if not found.get("userID") and block.get("userID"):
                found["userID"] = str(block["userID"])
            if not found.get("deviceID") and block.get("deviceID"):
                found["deviceID"] = str(block["deviceID"])
        if found:
            return found
    return {}


def _scan_desktop_leveldb_ids():
    """从 Local Storage LevelDB 读取 UNIQUE_USER_ID 等公开标识。"""
    found = {}
    for root in _legacy_leveldb_dirs():
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            path = os.path.join(root, name)
            if not os.path.isfile(path):
                continue
            try:
                if os.path.getsize(path) > 32 * 1024 * 1024:
                    continue
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError:
                continue
            if not found.get("uniqueUserID"):
                match = _UNIQUE_USER_ID_RE.search(data)
                if match:
                    found["uniqueUserID"] = match.group(1).decode(
                        "ascii", "ignore")
            if not found.get("realUserID"):
                match = _REAL_USER_ID_RE.search(data)
                if match:
                    found["realUserID"] = match.group(1).decode(
                        "ascii", "ignore")
            if found.get("uniqueUserID") and found.get("realUserID"):
                return found
    return found


def _tab_device_id():
    global _TAB_DEVICE_ID
    override = (os.environ.get("MINIMAX_TAB_DEVICE_ID") or "").strip()
    if override:
        return override
    if not _TAB_DEVICE_ID:
        _TAB_DEVICE_ID = str(random.randint(10_000_000, 99_999_999))
    return _TAB_DEVICE_ID


def desktop_identity(ns=None, uid="", region=""):
    """桌面端请求公参里的身份字段（均非令牌）。"""
    region = region or (ns or {}).get("region") or "cn"
    config = _read_desktop_config_ids(ns)
    local = _scan_desktop_leveldb_ids()
    user_id = (str(uid or "").strip()
               or (os.environ.get("MINIMAX_UID") or "").strip()
               or config.get("realUserID") or local.get("realUserID") or "0")
    unique_id = (os.environ.get("MINIMAX_UNIQUE_USER_ID")
                 or local.get("uniqueUserID") or "").strip()
    system = platform.system()
    os_name = {"Windows": "Windows", "Darwin": "macOS",
               "Linux": "Linux"}.get(system, "Windows")
    browser_platform = {"Windows": "Win32", "Darwin": "MacIntel",
                        "Linux": "Linux x86_64"}.get(system, "Win32")
    return {
        "user_id": user_id,
        "uuid": unique_id,
        "device_id": _tab_device_id(),
        "os_name": os_name,
        "browser_name": "Chrome",
        "device_memory": "8",
        "cpu_core_num": str(os.cpu_count() or 16),
        "browser_language": "zh-CN" if region == "cn" else "en-US",
        "browser_platform": browser_platform,
        "screen_width": "1920",
        "screen_height": "1080",
    }


def desktop_query_params(now_ms, identity=None, region="cn"):
    """按正宗桌面端 mC() 的顺序生成公开查询参数。"""
    identity = identity or desktop_identity(region=region)
    language = "zh" if region == "cn" else "en"
    offset = time.localtime().tm_gmtoff
    if offset is None:
        offset = -time.timezone
    return [
        ("device_platform", "web"),
        ("biz_id", DESKTOP_BIZ_ID),
        ("app_id", DESKTOP_APP_ID),
        ("version_code", DESKTOP_VERSION_CODE),
        ("unix", str(int(now_ms))),
        ("timezone_offset", str(int(identity.get("timezone_offset", offset)))),
        ("is_desktop", "1"),
        ("desktop_version", DESKTOP_VERSION),
        ("sys_language", language),
        ("lang", language),
        ("uuid", str(identity.get("uuid") or "")),
        ("device_id", str(identity.get("device_id") or _tab_device_id())),
        ("os_name", str(identity.get("os_name") or "Windows")),
        ("browser_name", str(identity.get("browser_name") or "Chrome")),
        ("device_memory", str(identity.get("device_memory") or "8")),
        ("cpu_core_num", str(identity.get("cpu_core_num")
                            or os.cpu_count() or 16)),
        ("browser_language", str(identity.get("browser_language")
                                 or ("zh-CN" if region == "cn" else "en-US"))),
        ("browser_platform", str(identity.get("browser_platform") or "Win32")),
        ("user_id", str(identity.get("user_id") or "0")),
        ("screen_width", str(identity.get("screen_width") or "1920")),
        ("screen_height", str(identity.get("screen_height") or "1080")),
        ("client", "desktop"),
    ]


def apply_desktop_params(url, now_ms, identity=None, region="cn"):
    """把桌面端公参追加到已有 query 后面（同名公参先移除再刷新）。"""
    parts = urllib.parse.urlsplit(url)
    params = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    fresh = desktop_query_params(now_ms, identity=identity, region=region)
    names = {key for key, _ in fresh}
    query = urllib.parse.urlencode(
        [(key, value) for key, value in params if key not in names] + fresh,
        quote_via=urllib.parse.quote_plus)
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def extract_token_from_leveldb(now_ms=None):
    now_ms = _now_ms() if now_ms is None else now_ms
    best = None
    for root in _legacy_leveldb_dirs():
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            path = os.path.join(root, name)
            if not os.path.isfile(path):
                continue
            try:
                if os.path.getsize(path) > 32 * 1024 * 1024:
                    continue
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError:
                continue
            for match in _LEGACY_JWT_RE.finditer(data):
                token = match.group(0).decode("ascii", "ignore")
                payload = _decode_jwt_payload(token)
                if not payload or "exp" not in payload or "user" not in payload:
                    continue
                exp_ms = _jwt_exp_ms(token)
                if not exp_ms or exp_ms <= now_ms:
                    continue
                if best is None or exp_ms > best["expiresAtMs"]:
                    user = payload.get("user")
                    uid = ""
                    if isinstance(user, dict):
                        uid = str(user.get("id") or user.get("user_id") or "")
                    elif user is not None:
                        uid = str(user)
                    best = {
                        "token": token,
                        "uid": uid,
                        "source": "legacy-leveldb",
                        "path": path,
                        "legacy": True,
                        "expiresAtMs": exp_ms,
                    }
    return best


def load_legacy_token(now_ms=None):
    return read_legacy_config(now_ms=now_ms) or extract_token_from_leveldb(
        now_ms=now_ms)


# ---------------------------------------------------------------- 接口

def _reason(text, status):
    raw = " ".join(str(text or "").split())
    if not raw:
        return ("（服务端拒绝这个 token，且没给原因）" if status == 401
                else "（服务端没给原因）")
    message = raw
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            message = (parsed.get("error")
                       or (parsed.get("base_resp") or {}).get("status_msg")
                       or parsed.get("message") or raw)
    except ValueError:
        pass
    return "（服务端：%s）" % str(message)[:120]


def sign_request(timestamp=None, body=""):
    """按客户端算法给一次请求签名，返回 x-timestamp / x-signature。"""
    if timestamp is None:
        timestamp = int(time.time())
    timestamp = int(timestamp)
    signature = _md5_hex("%d%s%s" % (timestamp, SIGN_SALT, body or ""))
    return {"x-timestamp": str(timestamp), "x-signature": signature}


def _yy_signature(path_query, method, body, now_ms):
    """签名：md5(encodeURIComponent(路径?query) + "_" + body或"{}" + md5(ms) + "ooui")。"""
    payload = (body or "{}") if str(method).upper() == "POST" else "{}"
    return _md5_hex("%s_%s%s%s" % (
        _encode_uri_component(path_query), payload, _md5_hex(str(now_ms)), "ooui"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁止 urllib 自动跟跳转：跨源 307 会按规范剥掉 Authorization。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)


def _api_origin(ns, legacy=False):
    if legacy:
        return (os.environ.get("MINIMAX_LEGACY_ORIGIN") or LEGACY_ORIGIN).rstrip("/")
    return matrix_origin(ns["buildEnv"], ns["region"])


def fetch_keeping_auth(url, method="GET", token="", body=None, legacy=False,
                       timeout=REQUEST_TIMEOUT, max_hops=3, uid="", ns=None):
    """带 Authorization 手动跟随 301/302/303/307/308，并在每一跳重算签名。"""
    target = url
    method = method.upper()
    body_text = body if method == "POST" else None
    opener = urllib.request.build_opener(_NoRedirect())
    region = (ns or {}).get("region") or "cn"
    identity = None
    if not legacy:
        identity = desktop_identity(ns, uid=uid, region=region)
    for _hop in range(max_hops + 1):
        if legacy:
            now_ms = _now_ms()
        else:
            # 客户端用 Date.parse(new Date().toString())，毫秒固定为 0。
            now_ms = (_now_ms() // 1000) * 1000
        timestamp = now_ms // 1000
        if legacy:
            headers = {
                "accept": "application/json",
                "user-agent": DESKTOP_USER_AGENT,
                "x-mavis-desktop-channel": "desktop",
                "authorization": "Bearer %s" % token,
            }
            if method == "POST":
                headers["content-type"] = "application/json"
            headers.update(sign_request(timestamp, body_text or ""))
            split = urllib.parse.urlsplit(target)
            path_query = split.path + (
                "?" + split.query if split.query else "")
            headers["yy"] = _yy_signature(
                path_query, method, body_text, now_ms)
            headers["origin"] = "https://agent.minimaxi.com"
            headers["referer"] = "https://agent.minimaxi.com/"
            headers["token"] = token
            if uid:
                headers["x-user-id"] = uid
        else:
            target = apply_desktop_params(
                target, now_ms, identity=identity, region=region)
            split = urllib.parse.urlsplit(target)
            origin = "%s://%s" % (split.scheme, split.netloc)
            path_query = split.path + ("?" + split.query if split.query else "")
            headers = {
                "accept": "application/json, text/plain, */*",
                "user-agent": DESKTOP_USER_AGENT,
                "authorization": "Bearer %s" % token,
                "origin": origin,
                "referer": origin + "/",
                "accept-language": ("zh-CN" if region == "cn" else "en-US"),
            }
            if method == "POST":
                headers["content-type"] = "application/json"
            headers.update(sign_request(timestamp, body_text or ""))
            headers["yy"] = _yy_signature(
                path_query, method, body_text, now_ms)
        request = urllib.request.Request(
            target,
            data=body_text.encode("utf-8") if method == "POST" and body_text is not None else None,
            method=method,
            headers=headers,
        )
        try:
            with opener.open(request, timeout=timeout) as response:
                status = response.status
                raw = response.read(4 << 20).decode("utf-8", "replace")
                response_headers = response.headers
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                raw = exc.read().decode("utf-8", "replace")
            except OSError:
                raw = ""
            response_headers = exc.headers
        except (urllib.error.URLError, OSError) as exc:
            raise ApiError("NETWORK", "网络请求失败：%s" % type(exc).__name__) from exc
        if status in (301, 302, 303, 307, 308):
            location = response_headers.get("location") if response_headers else None
            if not location:
                return status, None, raw
            target = urllib.parse.urljoin(target, location)
            if status == 303 and method == "POST":
                method = "GET"
                body_text = None
            continue
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = None
        return status, parsed if isinstance(parsed, dict) else None, raw
    raise ApiError("REDIRECT_LOOP", "签到接口反复跳转（%s → %s）" % (url, target))


def _parse_payload(ns, token, status, payload, raw, legacy=False, uid=""):
    if status == 401:
        raise ApiError("AUTH_REJECTED", "登录态被服务端拒绝（HTTP 401），"
                       "请打开 MiniMax Code 桌面端重新登录",
                       {"http": status})
    if status == 403:
        raise ApiError("FORBIDDEN", "请求被服务端拒绝（HTTP 403）"
                       + _reason(raw, status), {"http": status})
    if not (200 <= status < 300):
        raise ApiError("HTTP_ERROR",
                       "签到接口返回 HTTP %s%s" % (status, _reason(raw, status)),
                       {"http": status, "text": raw[:300]})
    if payload is None:
        raise ApiError("BAD_RESPONSE", "签到接口返回的不是 JSON",
                       {"text": raw[:300]})
    return payload


def _call_api(ns, token, url, method="GET", body=None, legacy=False,
              timeout=REQUEST_TIMEOUT, uid=""):
    status, payload, raw = fetch_keeping_auth(
        url, method=method, token=token, body=body, legacy=legacy,
        timeout=timeout, uid=uid, ns=ns)
    return _parse_payload(ns, token, status, payload, raw, legacy=legacy, uid=uid)


def _api_retry(ns, token, url, method="GET", body=None, legacy=False,
               retry=True, uid=""):
    attempt = 0
    while True:
        try:
            return _call_api(ns, token, url, method=method, body=body,
                             legacy=legacy, uid=uid)
        except ApiError as exc:
            code = (exc.detail or {}).get("http") if isinstance(exc.detail, dict) else None
            retryable = exc.code == "NETWORK" or code == 429 or (
                isinstance(code, int) and 500 <= code < 600)
            if not retryable or not retry or attempt >= len(RETRY_DELAYS):
                raise
            delay = RETRY_DELAYS[attempt]
            if _remaining() <= delay + REQUEST_TIMEOUT:
                raise
            time.sleep(delay)
            attempt += 1


def normalize_panel(panel):
    """一周签到表校验 + 归一化。status: 1 未到 2 可领 3 已领 4 不可用。"""
    days_raw = panel.get("days") if isinstance(panel, dict) else None
    if not isinstance(days_raw, list):
        days_raw = []
    days = []
    for day in days_raw:
        if not isinstance(day, dict):
            continue

        def num(value):
            try:
                return int(float(value or 0))
            except (TypeError, ValueError):
                return 0

        days.append({
            "dayNo": num(day.get("day_no")),
            "points": num(day.get("points")),
            "bonusPoints": num(day.get("bonus_points")),
            "status": num(day.get("status")) or 4,
            "isToday": bool(day.get("is_today")),
        })
    days.sort(key=lambda item: item["dayNo"])
    today = next((day for day in days if day["isToday"]), None)
    try:
        scene = int(float((panel or {}).get("scene") or 0))
    except (TypeError, ValueError):
        scene = 0
    return {
        "scene": scene,
        "days": days,
        "today": today,
        "claimable": any(day["status"] == 2 for day in days),
        "claimedDays": sum(1 for day in days if day["status"] == 3),
        "totalPoints": sum(day["points"] + day["bonusPoints"]
                           for day in days if day["status"] == 3),
    }


def describe_panel(panel):
    if not panel or not panel.get("days"):
        return "签到表读不出来"
    today = panel.get("today")
    if not today:
        return "签到表里没有今天"
    if today["status"] == 3:
        return "今天（第 %d 天）已经签过了，+%d 分" % (
            today["dayNo"], today["points"] + today["bonusPoints"])
    if today["status"] == 2:
        return "今天（第 %d 天）可以领 %d 分" % (
            today["dayNo"], today["points"] + today["bonusPoints"])
    return "今天（第 %d 天）现在不可领（status=%d）" % (
        today["dayNo"], today["status"])


def status_url(origin, time_zone=None):
    url = "%s/minimax-cloud/api/v1/signin/status" % origin
    if time_zone:
        url += "?timezone_id=%s" % urllib.parse.quote(time_zone, safe="")
    return url


def claim_url(origin, time_zone=None):
    url = "%s/minimax-cloud/api/v1/signin/claim" % origin
    if time_zone:
        url += "?timezone_id=%s" % urllib.parse.quote(time_zone, safe="")
    return url


def credits_url(origin, page=1, page_size=100):
    return "%s/minimax-cloud/api/v1/credit/details?page=%d&page_size=%d" % (
        origin, int(page), int(page_size))


def fetch_panel(ns, token, time_zone=CHECKIN_TZ, legacy=False, retry=True,
                origin=None, uid=""):
    origin = (origin or _api_origin(ns, legacy=legacy)).rstrip("/")
    payload = _api_retry(
        ns, token, status_url(origin, time_zone if legacy else None), "GET",
        legacy=legacy, retry=retry, uid=uid)
    base = payload.get("base_resp") or {}
    code = base.get("status_code")
    if isinstance(code, (int, float)) and int(code) != 0:
        raise ApiError("API_ERROR",
                       base.get("status_msg") or "签到接口报错（%s）" % int(code),
                       {"statusCode": int(code), "base": base})
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ApiError("BAD_RESPONSE", "签到接口没有返回 data")
    return {"panel": normalize_panel(data), "timeZone": time_zone,
            "origin": origin}


def claim(ns, token, time_zone=CHECKIN_TZ, legacy=False, retry=True,
          origin=None, uid=""):
    origin = (origin or _api_origin(ns, legacy=legacy)).rstrip("/")
    payload = _api_retry(
        ns, token, claim_url(origin, time_zone if legacy else None), "POST",
        body="{}", legacy=legacy, retry=retry, uid=uid)
    base = payload.get("base_resp") or {}
    code = base.get("status_code")
    if isinstance(code, (int, float)) and int(code) != 0:
        raise ApiError("API_ERROR",
                       base.get("status_msg") or "签到接口报错（%s）" % int(code),
                       {"statusCode": int(code), "base": base})
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ApiError("BAD_RESPONSE", "签到接口没有返回 data")

    def num(value):
        try:
            return int(float(value or 0))
        except (TypeError, ValueError):
            return 0

    result = num(data.get("claim_result"))
    return {
        "claimResult": result,
        "claimed": result == 1,
        "alreadyClaimed": result == 2,
        "claimId": data.get("claim_id") if isinstance(
            data.get("claim_id"), str) else "",
        "dayNo": num(data.get("day_no")),
        "points": num(data.get("points")),
        "expireAtMs": num(data.get("expire_at_ms")),
        "panel": normalize_panel(data.get("panel"))
        if isinstance(data.get("panel"), dict) else None,
        "timeZone": time_zone,
    }


def fetch_credits(ns, token, legacy=False, retry=True, origin=None,
                  page_size=100, max_pages=10, uid=""):
    """读服务端积分账本。响应直接是 {details, total_count, base_resp}，没有 data 包层。"""
    origin = (origin or _api_origin(ns, legacy=legacy)).rstrip("/")

    def number(value):
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    entries = []
    total_count = 0
    for page in range(1, max_pages + 1):
        payload = _api_retry(ns, token, credits_url(origin, page, page_size),
                             "GET", legacy=legacy, retry=retry, uid=uid)
        base = payload.get("base_resp") or {}
        code = base.get("status_code")
        if isinstance(code, (int, float)) and int(code) != 0:
            raise ApiError("CREDITS_ERROR",
                           base.get("status_msg") or "读积分明细被拒绝",
                           {"statusCode": int(code), "base": base})
        if isinstance(payload.get("details"), list):
            raw_list = payload["details"]
        elif isinstance(payload.get("data"), dict) and isinstance(
                payload["data"].get("details"), list):
            raw_list = payload["data"]["details"]
        else:
            raw_list = []
        page_total = payload.get("total_count")
        try:
            if page_total is not None and int(page_total) > 0:
                total_count = int(page_total)
        except (TypeError, ValueError):
            pass
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            entries.append({
                "creditType": int(number(item.get("credit_type"))),
                "granted": number(item.get("granted_amount")),
                "remaining": number(item.get("remaining_amount")),
                "consumed": number(item.get("consumed_amount")),
                "grantedAtMs": int(number(item.get("granted_at_ms"))),
                "expireAtMs": int(number(item.get("expire_at_ms"))),
            })
        if not raw_list or len(raw_list) < page_size:
            break
        if total_count > 0 and len(entries) >= total_count:
            break
    return {
        "entries": entries,
        "totalCount": total_count or len(entries),
        "remaining": sum(entry["remaining"] for entry in entries),
        "granted": sum(entry["granted"] for entry in entries),
    }


def count_credited_today(entries, day_key=None):
    """账本里某一天入账了几笔签到积分（按北京时间算天）。"""
    day_key = day_key or _beijing_day_key()
    return sum(
        1 for entry in (entries or [])
        if entry.get("creditType") == SIGNIN_CREDIT_TYPE
        and entry.get("granted", 0) > 0
        and entry.get("grantedAtMs", 0) > 0
        and _beijing_day_key(entry["grantedAtMs"]) == day_key
    )


def credited_today_count(ns, token, legacy=False, origin=None, retry=True,
                         uid="", day_key=None):
    """服务端账本里今天已入账的签到笔数；读不到返回 None（不猜）。"""
    try:
        credits = fetch_credits(ns, token, legacy=legacy, origin=origin,
                                retry=retry, uid=uid)
        return count_credited_today(credits["entries"], day_key=day_key)
    except Exception:
        return None


def wait_for_credit(ns, token, before, legacy=False, origin=None, uid="",
                    poll_attempts=CREDIT_POLL_ATTEMPTS,
                    poll_interval=CREDIT_POLL_INTERVAL, day_key=None,
                    sleep=time.sleep):
    """领完等账本多出入账（服务端可能延迟几秒）；返回 True/False/None。"""
    if before is None:
        return None
    if before > 0:
        return True
    for index in range(poll_attempts):
        if index > 0:
            sleep(poll_interval)
        after = credited_today_count(ns, token, legacy=legacy, origin=origin,
                                     uid=uid, day_key=day_key)
        if after is None:
            return None
        if after > before:
            return True
    return False


# ---------------------------------------------------------------- 本地结果封装

def _result(name, report, **extra):
    out = {"result": name, "report": report,
           "needs_attention": name in FAILURE_RESULTS}
    out.update(extra)
    return out


class Client:
    """一次登录态解析结果：命名空间 + token + 旧版模式。"""

    def __init__(self, ns, token, legacy=False, uid="", source="client",
                 credential=None, refreshed=False, warning=None,
                 expires_at_ms=0):
        self.ns = ns
        self.token = token
        self.legacy = legacy
        self.uid = uid
        self.source = source
        self.credential = credential
        self.refreshed = refreshed
        self.warning = warning
        self.expires_at_ms = expires_at_ms
        self.origin = _api_origin(ns, legacy=legacy)

    def panel(self, retry=True, time_zone=CHECKIN_TZ):
        return fetch_panel(self.ns, self.token, time_zone=time_zone,
                           legacy=self.legacy, retry=retry, uid=self.uid)

    def claim(self, retry=True, time_zone=CHECKIN_TZ):
        return claim(self.ns, self.token, time_zone=time_zone,
                     legacy=self.legacy, retry=retry, uid=self.uid)

    def credits(self, retry=True):
        return fetch_credits(self.ns, self.token, legacy=self.legacy,
                             retry=retry, uid=self.uid)

    def credited_today(self, retry=True, day_key=None):
        return credited_today_count(self.ns, self.token, legacy=self.legacy,
                                    retry=retry, uid=self.uid, day_key=day_key)

    def wait_credit(self, before, sleep=time.sleep, day_key=None):
        return wait_for_credit(self.ns, self.token, before,
                               legacy=self.legacy, uid=self.uid,
                               day_key=day_key, sleep=sleep)


def resolve_token(read_only=False, force_refresh=False, allow_refresh=True,
                  now_ms=None):
    """按优先级拿登录态：环境变量 → OAuth auth.json → 旧版本地凭据。"""
    now_ms = _now_ms() if now_ms is None else now_ms
    env_token = (os.environ.get("MINIMAX_TOKEN") or "").strip()
    if env_token:
        _sensitive_values.add(env_token)
        region = (os.environ.get("MINIMAX_REGION") or "cn").strip().lower()
        if region not in ("cn", "en"):
            region = "cn"
        build_env = (os.environ.get("MINIMAX_BUILD_ENV") or "prod").strip() or "prod"
        ns = namespace_paths(build_env, region)
        token = env_token
        legacy = not token.startswith("mmoat_")
        if legacy:
            # 旧 JWT 可能带 exp，过期时直接报告，不猜测
            exp = _jwt_exp_ms(token)
            if exp and exp <= now_ms:
                raise NoAuthError("环境变量 MINIMAX_TOKEN 已过期，请更新")
        return Client(ns, token, legacy=legacy, uid=os.environ.get(
            "MINIMAX_UID", ""), source="env", expires_at_ms=_jwt_exp_ms(token))

    ns = active_namespace()
    current = None
    corrupt = None
    try:
        current = read_credential(ns)
    except CredentialError as exc:
        corrupt = exc
    if current and current.get("accessToken"):
        usable = usable_credential(
            ns, force=force_refresh, read_only=read_only, now_ms=now_ms,
            allow_refresh=allow_refresh)
        credential = usable["credential"]
        _sensitive_values.add(credential["accessToken"])
        if credential.get("refreshToken"):
            _sensitive_values.add(credential["refreshToken"])
        return Client(
            ns, credential["accessToken"], legacy=False, source="client",
            credential=credential, refreshed=usable.get("refreshed", False),
            warning=usable.get("warning"),
            expires_at_ms=credential.get("expiresAtMs") or 0)

    legacy = load_legacy_token(now_ms=now_ms)
    if legacy:
        _sensitive_values.add(legacy["token"])
        return Client(ns, legacy["token"], legacy=True, uid=legacy.get("uid", ""),
                      source=legacy.get("source") or "legacy",
                      expires_at_ms=legacy.get("expiresAtMs") or 0)
    if corrupt is not None:
        raise corrupt
    raise NoAuthError("这台机器上还没有 MiniMax Code 的登录状态（未找到 %s）"
                      % ns["credentialPath"])


# ---------------------------------------------------------------- 流程

def run_status(client, retry=True):
    fetched = client.panel(retry=retry)
    panel = fetched["panel"]
    credits = None
    try:
        info = client.credits(retry=retry)
        credits = {
            "remaining": info["remaining"],
            "granted": info["granted"],
            "count": len(info["entries"]),
            "todayCount": count_credited_today(info["entries"]),
        }
    except Exception:
        credits = None
    out = _result(
        "OK", describe_panel(panel), time_zone=CHECKIN_TZ,
        day=_beijing_day_key(), panel=panel, timeZone=CHECKIN_TZ,
        source=client.source, legacy=client.legacy,
        credits=credits, region=client.ns.get("region"),
        build_env=client.ns.get("buildEnv"),
    )
    if credits is not None:
        out["description"] = describe_panel(panel)
        out["accountCredits"] = credits["remaining"]
        out["creditEntries"] = credits["count"]
    return out


def claim_once(client, dry_run=False, retry=True, sleep=time.sleep,
               day_key=None):
    """查询面板 → 必要时领取 → 用账本复核今日入账。"""
    day_key = day_key or _beijing_day_key()
    fetched = client.panel(retry=retry)
    panel = fetched["panel"]
    today = panel.get("today")

    def day_no_of(claimed=None):
        value = 0
        if claimed:
            value = int(claimed.get("dayNo") or 0)
        if not value and isinstance(today, dict):
            value = int(today.get("dayNo") or 0)
        return value

    def already_result(extra=None):
        result = _result(
            "ALREADY", "今天已经签过了（第 %d 天）" % day_no_of(),
            points=0, day_no=day_no_of(), consecutive_days=day_no_of(),
            day=day_key, panel=panel, time_zone=CHECKIN_TZ,
            timeZone=CHECKIN_TZ, source=client.source)
        if extra:
            result.update(extra)
        return result

    if dry_run:
        claimable = bool(panel.get("claimable"))
        report = describe_panel(panel)
        if claimable:
            report = "[dry-run] 今日可领取：%s" % report
        else:
            report = "[dry-run] %s" % report
        return _result("DRY_RUN", report, day=day_key, panel=panel,
                       time_zone=CHECKIN_TZ, timeZone=CHECKIN_TZ,
                       claimable=claimable, source=client.source,
                       next_step="运行 auto 会尝试领取")

    credited_before = client.credited_today(retry=retry, day_key=day_key)

    # 账本已经确认今天入账：不用再打 claim（面板偶尔滞后，仍显示可领/已领）
    if credited_before is not None and credited_before > 0:
        return already_result({"ledger_verified": True})

    # 面板显示今天已领，但账本读得到且今天没有入账：可能之前被网关降级过，补领
    if not panel.get("claimable") and isinstance(today, dict) \
            and today.get("status") == 3:
        if credited_before is None:
            # 账本读不到，只能信面板
            return already_result({"panel_only": True})

    try:
        claimed = client.claim(retry=retry)
    except ApiError as exc:
        return _result(
            "ERROR" if exc.code not in ("AUTH_REJECTED", "FORBIDDEN", "NETWORK")
            else exc.code,
            "领取失败：%s" % exc, day=day_key, panel=panel,
            time_zone=CHECKIN_TZ, timeZone=CHECKIN_TZ, source=client.source,
            http=(exc.detail or {}).get("http") if isinstance(exc.detail, dict) else None)

    credited_after = client.wait_credit(credited_before, sleep=sleep,
                                        day_key=day_key)
    unverified = credited_after is None
    if credited_after is False:
        message = (
            "签到接口说领到了，但服务端账本没有今天的入账（请求可能被网关降级），"
            "这次不算签到成功" if claimed.get("claimed") else
            "服务端账本没有今天的签到入账（请求可能被网关降级），这次不算签到成功")
        return _result(
            "FAILED", message, points=0, day_no=day_no_of(claimed),
            consecutive_days=day_no_of(claimed), day=day_key,
            panel=claimed.get("panel") or panel,
            claim_id=claimed.get("claimId") or "",
            claim_result=claimed.get("claimResult"),
            time_zone=CHECKIN_TZ, timeZone=CHECKIN_TZ, source=client.source,
            ledger_verified=False)

    succeeded = credited_after is True or bool(claimed.get("claimed"))
    already = (not succeeded) and bool(claimed.get("alreadyClaimed"))
    if credited_after is True:
        fallback_points = 0
        if isinstance(today, dict):
            fallback_points = int(today.get("points", 0)) + int(
                today.get("bonusPoints", 0))
        points = int(claimed.get("points") or 0) or fallback_points
    else:
        points = int(claimed.get("points") or 0)
    if succeeded:
        message = "签到成功：第 %d 天，+%d 分" % (day_no_of(claimed), points)
        if unverified:
            message += "（账本读不到，未能复核）"
        result = _result(
            "CLAIMED", message, points=points, day_no=day_no_of(claimed),
            consecutive_days=day_no_of(claimed), day=day_key,
            panel=claimed.get("panel") or panel,
            claim_id=claimed.get("claimId") or "", claim_result=claimed.get(
                "claimResult"),
            ledger_verified=credited_after is True,
            time_zone=CHECKIN_TZ, timeZone=CHECKIN_TZ, source=client.source)
    elif already:
        result = _result(
            "ALREADY", "今天已经签过了（第 %d 天）" % day_no_of(claimed),
            points=0, day_no=day_no_of(claimed),
            consecutive_days=day_no_of(claimed), day=day_key,
            panel=claimed.get("panel") or panel,
            claim_id=claimed.get("claimId") or "", claim_result=claimed.get(
                "claimResult"),
            time_zone=CHECKIN_TZ, timeZone=CHECKIN_TZ, source=client.source)
    else:
        result = _result(
            "ERROR", "签到接口返回了未知结果（claim_result=%s）"
            % claimed.get("claimResult"),
            points=0, day_no=day_no_of(claimed),
            panel=claimed.get("panel") or panel,
            claim_id=claimed.get("claimId") or "", claim_result=claimed.get(
                "claimResult"),
            time_zone=CHECKIN_TZ, timeZone=CHECKIN_TZ, source=client.source)
    return result


def run_doctor(now_ms=None):
    """离线检查登录态与凭据位置，不联网、不刷新 token。"""
    now_ms = _now_ms() if now_ms is None else now_ms
    out = {"version": VERSION, "platform": sys.platform,
           "needs_attention": False, "time_zone": CHECKIN_TZ}
    env_token = (os.environ.get("MINIMAX_TOKEN") or "").strip()
    if env_token:
        _sensitive_values.add(env_token)
        out.update(_result("OK", "使用环境变量 MINIMAX_TOKEN（无法离线校验有效性）"))
        out["token_source"] = "env"
        return out

    cred_files = _credential_files()
    ns = active_namespace()
    current = None
    error = None
    try:
        current = read_credential(ns)
    except CredentialError as exc:
        error = exc
    if current and current.get("accessToken"):
        _sensitive_values.add(current["accessToken"])
        if current.get("refreshToken"):
            _sensitive_values.add(current["refreshToken"])
        expires = current.get("expiresAtMs") or 0
        out.update({
            "token_source": "client",
            "credential_path": ns["credentialPath"],
            "build_env": ns["buildEnv"],
            "region": ns["region"],
            "generation": current.get("generation"),
            "matched": current.get("matched"),
            "credential_format": "oauth",
            "expires_at_ms": expires,
            "token_expires_at": _fmt_ms(expires) or None,
            "has_refresh_token": bool(current.get("refreshToken")),
            "looked_in": [item["credentialPath"] for item in cred_files],
        })
        if expires and expires <= now_ms:
            out.update(_result(
                "AUTH_REJECTED",
                "登录态已于 %s 过期，请打开 MiniMax Code 桌面端重新登录"
                % _fmt_ms(expires)))
            return out
        report = "登录态可读"
        if expires:
            report += "，有效期至 %s" % _fmt_ms(expires)
        if current.get("matched") == "prefix":
            report += "（凭据路径与当前机器不同，按前缀匹配）"
        out.update(_result("OK", report))
        return out

    legacy = load_legacy_token(now_ms=now_ms)
    if legacy:
        _sensitive_values.add(legacy["token"])
        out.update({
            "token_source": legacy.get("source"),
            "credential_path": legacy.get("path"),
            "credential_format": "legacy-jwt",
            "region": "cn",
            "user_id": legacy.get("uid") or "",
            "token_expires_at": _fmt_ms(legacy.get("expiresAtMs")) or None,
            "looked_in": [item["credentialPath"] for item in cred_files],
        })
        out.update(_result("OK", "使用旧版 MiniMax 登录态（%s）"
                           % (legacy.get("source") or "legacy")))
        return out

    looked_in = [item["credentialPath"] for item in cred_files]
    if error is not None:
        out.update(_result("AUTH_ERROR", str(error), looked_in=looked_in))
        return out
    out.update(_result(
        "NO_AUTH",
        "没找到 MiniMax Code 登录态（%s）" % ns["credentialPath"],
        looked_in=looked_in))
    return out


# ---------------------------------------------------------------- 输出

def _redact(payload):
    for secret in sorted(_sensitive_values, key=len, reverse=True):
        if secret:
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
    if quiet and not _env_flag("MINIMAX_SIGNIN_LOG_EMPTY"):
        return
    line = "[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), payload)
    default_log = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "minimax_signin.log")
    for path in (os.environ.get("MINIMAX_SIGNIN_LOG") or default_log, default_log):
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
        if idle_trigger.should_skip("minimax"):
            idle_trigger.log("MiniMax 空闲补跑：刚跑过（冷却中），跳过")
            return True
    except Exception:
        pass
    return False


def _record_idle(action, code):
    if idle_trigger is None or action not in RECORD_ACTIONS:
        return
    try:
        idle_trigger.record("minimax", code == 0)
    except Exception:
        pass


def _idle_skipped():
    try:
        return bool(idle_trigger and idle_trigger.skipped("minimax"))
    except Exception:
        return False


def _reshuffle_schedule():
    """计划任务跑完后换一组触发时刻。"""
    try:
        dashboard = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "dashboard")
        if os.path.isdir(dashboard) and dashboard not in sys.path:
            sys.path.insert(0, dashboard)
        import win_service
        win_service.apply_jitter_after_run("minimax")
    except Exception:
        pass


def run(action, dry_run=False, once=False, read_only=None, allow_refresh=True):
    """公开入口：空闲补跑去重 + 记录结果。"""
    if _idle_skip(action):
        return 0
    if read_only is None:
        read_only = _env_flag("MINIMAX_READONLY")
    try:
        code = _run_action(action, dry_run=dry_run, once=once,
                           read_only=read_only, allow_refresh=allow_refresh)
    except BaseException:
        _record_idle(action, 1)
        raise
    if not dry_run:
        _record_idle(action, code)
    return code


def _auth_failure(exc, action):
    if isinstance(exc, NoAuthError):
        out = _result("NO_AUTH", str(exc))
        emit(out, action)
        return 2
    if isinstance(exc, ApiError):
        out = _result(exc.code if exc.code in FAILURE_RESULTS else "ERROR",
                      str(exc), detail=exc.detail)
    else:
        out = _result("AUTH_ERROR", str(exc), code=getattr(exc, "code", None))
    emit(out, action)
    return 2 if getattr(exc, "code", "") in (
        "AUTH_READONLY_EXPIRED", "AUTH_REQUIRED") else 1


def _do_login(now_ms=None):
    ns = active_namespace()
    device = start_device_login(ns)
    try:
        sys.stderr.write(
            "请在浏览器打开 %s 完成 MiniMax 授权，验证码：%s\n"
            % (device["verificationUriComplete"] or device["verificationUri"],
               device["userCode"]))
        sys.stderr.flush()
    except Exception:
        pass
    try:
        webbrowser.open(device["verificationUriComplete"]
                        or device["verificationUri"])
    except Exception:
        pass
    grant = device["poll"](
        timeout_ms=int(device["expiresInSec"] * 1000),
        on_tick=lambda info: sys.stderr.write(
            "等待授权…还有 %s 秒（验证码 %s）\n"
            % (info["secondsLeft"], info["userCode"])))
    credential = save_credential(ns, grant, now_ms=now_ms)
    _sensitive_values.add(credential["accessToken"])
    if credential.get("refreshToken"):
        _sensitive_values.add(credential["refreshToken"])
    return _result(
        "OK", "MiniMax Code 登录成功，凭据已写回客户端",
        credential_path=ns["credentialPath"], build_env=ns["buildEnv"],
        region=ns["region"], generation=credential.get("generation"),
        expires_at_ms=credential.get("expiresAtMs"))


def _run_action(action, dry_run=False, once=False, read_only=False,
                allow_refresh=True):
    if action not in ("auto", "silent", "status", "doctor", "login"):
        out = _result("ERROR", "未知命令：%s（可用：auto / silent / status / "
                      "doctor / login）" % action)
        emit(out, action)
        return 2

    if action == "doctor":
        out = run_doctor()
        emit(out, action)
        if out.get("result") == "OK":
            return 0
        return 2 if out.get("result") == "NO_AUTH" else 1

    if action == "login":
        try:
            out = _do_login()
        except MinimaxError as exc:
            return _auth_failure(exc, action)
        emit(out, action)
        return 0

    try:
        client = resolve_token(read_only=read_only, allow_refresh=allow_refresh)
    except AuthError as exc:
        return _auth_failure(exc, action)
    except ApiError as exc:
        out = _result(exc.code if exc.code in FAILURE_RESULTS else "ERROR",
                      str(exc))
        emit(out, action)
        return 1

    if client.warning:
        try:
            sys.stderr.write("MiniMax 登录续期警告：%s\n" % client.warning)
        except Exception:
            pass

    if action == "status":
        try:
            out = run_status(client, retry=not once)
            out["token_source"] = client.source
            if client.expires_at_ms:
                out["token_expires_at"] = _fmt_ms(client.expires_at_ms)
            emit(out, action)
            return 0
        except MinimaxError as exc:
            return _auth_failure(exc, action)

    try:
        out = claim_once(client, dry_run=dry_run, retry=not once)
    except MinimaxError as exc:
        return _auth_failure(exc, action)
    out["token_source"] = client.source
    if client.refreshed:
        out["token_refreshed"] = True
    if client.expires_at_ms:
        out["token_expires_at"] = _fmt_ms(client.expires_at_ms)
    quiet = out.get("result") == "ALREADY" and not out.get("needs_attention")
    emit(out, action, quiet=quiet)
    return 0 if out.get("result") in ("CLAIMED", "ALREADY", "DRY_RUN") else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    dry_run = "--dry-run" in argv
    once = "--once" in argv
    no_refresh = "--no-refresh" in argv
    readonly = "--readonly" in argv
    region = None
    cleaned = []
    i = 0
    bad = None
    while i < len(argv):
        item = argv[i]
        if item in ("--dry-run", "--once", "--no-refresh", "--readonly"):
            i += 1
            continue
        if item == "--region":
            if i + 1 >= len(argv):
                bad = "--region 缺少参数"
                break
            region = argv[i + 1].strip().lower()
            if region not in ("cn", "en"):
                bad = "--region 只能是 cn 或 en"
                break
            i += 2
            continue
        if item.startswith("-"):
            bad = "参数无效：%s" % item
            break
        cleaned.append(item)
        i += 1
    action = cleaned[0] if cleaned else "auto"
    if bad is None and len(cleaned) > 1:
        bad = "参数无效。可用选项为 --dry-run、--once、--no-refresh、--readonly、--region"
    if bad is not None:
        emit(_result("ERROR", bad), action)
        return 2
    if region:
        # 仅作为环境提示，解析凭据时由 MINIMAX_REGION 生效
        os.environ["MINIMAX_REGION"] = region
    try:
        code = run(action, dry_run=dry_run, once=once, read_only=readonly,
                   allow_refresh=not no_refresh)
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
