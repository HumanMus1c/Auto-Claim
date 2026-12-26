"""让原生图标跟随 Windows 亮/暗主题。

Windows 不会替桌面程序自动反色：透明底的黑色线条图标放在深色标题栏、
深色任务栏或深色通知区域里几乎看不见。pywebview 也只在 ``start(icon=...)``
时设置一次窗口图标，系统主题切换后不会重新加载。

本模块只依赖 ctypes，做三件事：

  1. 按当前主题选择 ``icon_light.ico`` / ``icon_dark.ico``，通过
     ``WM_SETICON`` 同时更新标题栏图标和任务栏图标；
  2. 创建通知区域（托盘）图标，主题变化时用 ``NIM_MODIFY`` 换图；
  3. 后台线程轮询 ``AppsUseLightTheme``，主题一变就同步，窗口关闭时
     删除托盘图标并释放 HICON。

图标属于“锦上添花”，任何一步失败都只返回 False / 跳过，不抛到调用方，
避免因为图标问题把整个控制台拖垮。
"""

from __future__ import annotations

import base64
import ctypes
import os
import struct
import threading
import zlib
from ctypes import wintypes

_IS_WINDOWS = os.name == "nt"

# ---------------------------------------------------------------- Win32 常量

WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_CANCELMODE = 0x001F
WM_COMMAND = 0x0111
WM_SETICON = 0x0080
WM_APP = 0x8000

WM_TRAY = WM_APP + 1
WM_ICON_THEME = WM_APP + 2
# 托盘菜单里的「退出」用自定义命令通知主程序真正结束；关闭窗口只隐藏。
TRAY_CMD_QUIT = 0x0201

ICON_SMALL = 0
ICON_BIG = 1
ICON_SMALL2 = 2

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040

SM_CXICON = 11
SM_CYICON = 12
SM_CXSMICON = 49
SM_CYSMICON = 50

SW_RESTORE = 9
SW_HIDE = 0
SW_SHOW = 5

SMTO_ABORTIFHUNG = 0x0002

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

# 托盘窗口必须能接收消息，否则 Shell_NotifyIcon 不会把鼠标点击转发给
# 回调窗口（只有我们自己 PostMessage 的事件才会到达）。
WS_POPUP = 0x80000000
# 右键菜单期间这个窗口要短暂「可见」才能当菜单 owner，但不能出现在
# 任务栏 / Alt+Tab：WS_EX_TOOLWINDOW 是标准做法。
WS_EX_TOOLWINDOW = 0x00000080

WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

TRAY_CMD_SHOW = 1

ERROR_CLASS_ALREADY_EXISTS = 1410

# 运行期图标文件名：浅色主题用深色线条，深色主题用浅色线条。
ICON_LIGHT = "icon_light.ico"
ICON_DARK = "icon_dark.ico"
ICON_FALLBACK = "icon.ico"

TRAY_TOOLTIP = "Auto-Claim 控制台"


if _IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _WNDPROC = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t,
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    )

    class _WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", _WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HANDLE),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", _GUID),
            ("hBalloonIcon", wintypes.HICON),
        ]

    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HANDLE

    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int

    _user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _user32.LoadImageW.restype = wintypes.HANDLE
    _user32.DestroyIcon.argtypes = [wintypes.HICON]
    _user32.DestroyIcon.restype = wintypes.BOOL

    _user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    _user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    # TrackPopupMenu 要求 owner 已可见：必须用同步 ShowWindow 确保在下一条
    # SetForegroundWindow/TrackPopupMenu 之前窗口真的已可见（Async 会排队，
    # 立刻检查 IsWindowVisible 仍是 False）。
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindowAsync.restype = wintypes.BOOL
    _user32.MoveWindow.argtypes = [
        wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.BOOL
    ]
    _user32.MoveWindow.restype = wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    ]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.PostQuitMessage.restype = None
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.DefWindowProcW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    ]
    _user32.DefWindowProcW.restype = ctypes.c_ssize_t

    _user32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
    _user32.RegisterClassW.restype = wintypes.ATOM
    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        ctypes.c_void_p,
    ]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    _user32.RegisterWindowMessageW.restype = wintypes.UINT

    _user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT
    ]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.TranslateMessage.restype = wintypes.BOOL
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.restype = ctypes.c_ssize_t

    _user32.CreatePopupMenu.argtypes = []
    _user32.CreatePopupMenu.restype = wintypes.HMENU
    _user32.AppendMenuW.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR
    ]
    _user32.AppendMenuW.restype = wintypes.BOOL
    _user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        ctypes.c_void_p,
    ]
    _user32.TrackPopupMenu.restype = ctypes.c_int
    _user32.DestroyMenu.argtypes = [wintypes.HMENU]
    _user32.DestroyMenu.restype = wintypes.BOOL
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL

    _shell32.Shell_NotifyIconW.argtypes = [
        wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)
    ]
    _shell32.Shell_NotifyIconW.restype = wintypes.BOOL


# ---------------------------------------------------------------- 菜单主题
#
# Win32 的 CreatePopupMenu 弹出菜单默认按旧式浅色绘制，不会自动跟随系统
# 深/浅色。必须让进程声明应用模式（uxtheme 未导出序号 135
# SetPreferredAppMode），菜单才会按深/浅色绘制；序号 136 FlushMenuThemes
# 让菜单在主题切换后立即重绘。两者都是未公开 API，找不到就安全跳过。
# 这里显式按 win_theme 探测到的系统主题强制深色/浅色，而不是依赖应用清单
# 或 ShouldAppsUseDarkMode（后者在某些进程里恒为 False，不可靠）。

_APPMODE_FORCEDARK = 2
_APPMODE_FORCELIGHT = 3
_theme_funcs = None       # (set_preferred_app_mode, flush_menu_themes) 或 None


def _theme_api():
    """惰性解析未导出 API；结果进程内只解析一次。"""
    global _theme_funcs
    if _theme_funcs is not None:
        return _theme_funcs
    funcs = (None, None)
    if _IS_WINDOWS:
        try:
            uxtheme = ctypes.WinDLL("uxtheme", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            kernel32.GetProcAddress.restype = ctypes.c_void_p

            def by_ordinal(ordinal, argtypes, restype):
                addr = kernel32.GetProcAddress(uxtheme._handle,
                                               ctypes.c_char_p(ordinal))
                if not addr:
                    return None
                return ctypes.WINFUNCTYPE(restype, *argtypes)(addr)

            set_mode = by_ordinal(135, (ctypes.c_int,), ctypes.c_int)
            flush = by_ordinal(136, (), None)
            funcs = (set_mode, flush)
        except Exception:
            funcs = (None, None)
    _theme_funcs = funcs
    return _theme_funcs


def apply_menu_theme(dark):
    """按系统主题强制菜单深/浅色并刷新；失败静默忽略。"""
    set_mode, flush = _theme_api()
    if set_mode is None:
        return False
    try:
        set_mode(_APPMODE_FORCEDARK if dark else _APPMODE_FORCELIGHT)
        if flush is not None:
            flush()
        return True
    except Exception:
        return False


def sync_menu_theme():
    """读取当前系统主题并同步菜单；读不到时按浅色保持可用。"""
    dark = current_dark()
    return apply_menu_theme(bool(dark))


def flush_menu_themes():
    """仅强制菜单重绘；找不到 API 时静默忽略。"""
    _set, flush = _theme_api()
    if flush is None:
        return False
    try:
        flush()
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- 图标选择


def icon_path(assets, dark):
    """返回当前主题应使用的 ICO 路径；缺文件时退回通用 icon.ico。"""
    name = ICON_DARK if dark else ICON_LIGHT
    path = os.path.join(assets, name)
    if os.path.isfile(path):
        return path
    path = os.path.join(assets, ICON_FALLBACK)
    return path if os.path.isfile(path) else None


def current_dark():
    """读取当前 Windows 应用主题；失败返回 None，让调用方保持现状。"""
    if not _IS_WINDOWS:
        return None
    try:
        import win_theme
        return bool(win_theme.is_dark())
    except Exception:
        return None


def load_icon(path, small=True):
    """从 ICO 加载 HICON；失败返回 None。调用方负责 DestroyIcon。"""
    if not _IS_WINDOWS or not path:
        return None
    try:
        if small:
            cx = _user32.GetSystemMetrics(SM_CXSMICON) or 16
            cy = _user32.GetSystemMetrics(SM_CYSMICON) or 16
        else:
            cx = _user32.GetSystemMetrics(SM_CXICON) or 32
            cy = _user32.GetSystemMetrics(SM_CYICON) or 32
        handle = _user32.LoadImageW(
            None, path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
        if not handle:
            handle = _user32.LoadImageW(
                None, path, IMAGE_ICON, 0, 0,
                LR_LOADFROMFILE | LR_DEFAULTSIZE)
        return handle or None
    except Exception:
        return None


# ---------------------------------------------------------------- 可执行文件图标提取
#
# 侧边栏要展示各平台桌面端主程序的图标，但打包环境不能依赖 Pillow / pefile，
# 也不适合为了取 28px 图标去读 200MB 的 exe 全文。这里只用标准库按需 seek：
# 解析 DOS/PE 头与节表，遍历 `.rsrc` 里的 RT_GROUP_ICON(14) / RT_ICON(3)，
# PNG 直出，32bpp DIB 用 zlib 编成 PNG。

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_RT_ICON = 3
_RT_GROUP_ICON = 14
_ICON_CACHE = {}
_ICON_CACHE_LOCK = threading.Lock()


def _read_exact(fh, offset, size, file_size):
    if offset < 0 or size < 0 or offset + size > file_size:
        raise ValueError("PE 数据越界")
    fh.seek(offset)
    data = fh.read(size)
    if len(data) != size:
        raise ValueError("PE 数据不完整")
    return data


def _rva_to_offset(rva, sections, file_size):
    for vaddr, span, rawptr, rawsize in sections:
        delta = rva - vaddr
        if delta < 0 or delta >= span:
            continue
        if rawsize and delta >= rawsize:
            continue
        offset = rawptr + delta
        if 0 <= offset < file_size:
            return offset
    return None


def _pe_layout(fh, file_size):
    if file_size < 64:
        return None
    dos = _read_exact(fh, 0, 64, file_size)
    if dos[:2] != b"MZ":
        return None
    pe_off = struct.unpack_from("<I", dos, 0x3C)[0]
    if pe_off <= 0 or pe_off + 24 > file_size:
        return None
    head = _read_exact(fh, pe_off, 24, file_size)
    if head[:4] != b"PE\x00\x00":
        return None
    num_sections = struct.unpack_from("<H", head, 6)[0]
    opt_size = struct.unpack_from("<H", head, 20)[0]
    if num_sections <= 0 or num_sections > 256 or opt_size < 2:
        return None
    opt = _read_exact(fh, pe_off + 24, opt_size, file_size)
    magic = struct.unpack_from("<H", opt, 0)[0]
    if magic == 0x10B:
        dd_off, count_off = 96, 92
    elif magic == 0x20B:
        dd_off, count_off = 112, 108
    else:
        return None
    if opt_size < max(count_off + 4, dd_off + 3 * 8):
        return None
    num_dirs = struct.unpack_from("<I", opt, count_off)[0]
    if num_dirs < 3:
        return None
    res_rva, res_size = struct.unpack_from("<II", opt, dd_off + 2 * 8)
    if not res_rva or not res_size:
        return None
    sec_off = pe_off + 24 + opt_size
    raw = _read_exact(fh, sec_off, num_sections * 40, file_size)
    sections = []
    for index in range(num_sections):
        _name, vsize, vaddr, rawsize, rawptr = struct.unpack_from(
            "<8sIIII", raw, index * 40)
        sections.append((vaddr, max(vsize, rawsize), rawptr, rawsize))
    return sections, res_rva


def _resource_entries(fh, base_rva, rel, sections, file_size):
    offset = _rva_to_offset(base_rva + rel, sections, file_size)
    if offset is None:
        raise ValueError("资源目录越界")
    header = _read_exact(fh, offset, 16, file_size)
    named, ids = struct.unpack_from("<HH", header, 12)
    total = named + ids
    if total > 8192:
        raise ValueError("资源目录过大")
    raw = _read_exact(fh, offset + 16, total * 8, file_size)
    entries = []
    for index in range(total):
        ident, target = struct.unpack_from("<II", raw, index * 8)
        if ident & 0x80000000:
            continue                    # 具名资源不是 exe 主图标的常见形态
        entries.append((ident, bool(target & 0x80000000),
                        target & 0x7FFFFFFF))
    return entries


def _load_icon_resources(fh, base_rva, sections, file_size):
    result = {_RT_ICON: {}, _RT_GROUP_ICON: {}}
    for type_id, is_dir, rel in _resource_entries(
            fh, base_rva, 0, sections, file_size):
        if not is_dir or type_id not in result:
            continue
        for name_id, is_subdir, rel_name in _resource_entries(
                fh, base_rva, rel, sections, file_size):
            if not is_subdir:
                continue
            langs = {}
            for lang_id, is_leaf, rel_lang in _resource_entries(
                    fh, base_rva, rel_name, sections, file_size):
                if is_leaf:
                    continue
                entry_off = _rva_to_offset(
                    base_rva + rel_lang, sections, file_size)
                if entry_off is None:
                    continue
                entry = _read_exact(fh, entry_off, 16, file_size)
                data_rva, size = struct.unpack_from("<II", entry, 0)
                if data_rva and size:
                    langs[lang_id] = (data_rva, size)
            if langs:
                result[type_id][name_id] = langs
    return result


def _read_resource_data(fh, entry, sections, file_size, limit):
    data_rva, size = entry
    if size <= 0 or size > limit:
        return None
    offset = _rva_to_offset(data_rva, sections, file_size)
    if offset is None:
        return None
    return _read_exact(fh, offset, size, file_size)


def _png_chunk(tag, payload):
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def _encode_png(width, height, rows):
    raw = b"".join(b"\x00" + bytes(row) for row in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (_PNG_SIGNATURE + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", zlib.compress(raw, 9))
            + _png_chunk(b"IEND", b""))


def _dib_to_png(data):
    """把图标资源里的 BITMAPINFOHEADER + BGRA/调色板像素转成 PNG。"""
    if not data or len(data) < 40:
        return None
    header_size, width, raw_height = struct.unpack_from("<Iii", data, 0)
    planes, bit_count = struct.unpack_from("<HH", data, 12)
    compression = struct.unpack_from("<I", data, 16)[0]
    if header_size < 40 or header_size > len(data) or width == 0:
        return None
    if raw_height == 0 or compression != 0:
        return None
    if bit_count not in (1, 4, 8, 24, 32):
        return None
    width = abs(width)
    if raw_height < 0:
        height = abs(raw_height)
        top_down = True
    else:
        height = raw_height // 2       # 图标 DIB 高度包含 XOR + AND 两份
        top_down = False
    if width <= 0 or height <= 0 or width > 1024 or height > 1024:
        return None

    palette_count = 0
    if bit_count <= 8:
        used = struct.unpack_from("<I", data, 32)[0]
        palette_count = used or (1 << bit_count)
        if palette_count > 256:
            return None
    palette_offset = header_size
    palette_size = palette_count * 4
    row_stride = ((width * bit_count + 31) // 32) * 4
    xor_size = row_stride * height
    xor_offset = header_size + palette_size
    if xor_offset + xor_size > len(data):
        return None

    mask_stride = ((width + 31) // 32) * 4
    mask_offset = xor_offset + xor_size
    has_mask = mask_offset + mask_stride * height <= len(data)
    rows = [bytearray(width * 4) for _ in range(height)]
    any_alpha = False
    for y in range(height):
        src_row = y if top_down else height - 1 - y
        row_base = xor_offset + src_row * row_stride
        out = rows[y]
        for x in range(width):
            if bit_count == 32:
                pos = row_base + x * 4
                b, g, r, a = data[pos:pos + 4]
                if a:
                    any_alpha = True
            elif bit_count == 24:
                pos = row_base + x * 3
                b, g, r = data[pos:pos + 3]
                a = 255
            else:
                if bit_count == 8:
                    index = data[row_base + x]
                elif bit_count == 4:
                    byte = data[row_base + (x >> 1)]
                    index = (byte >> (4 if (x & 1) == 0 else 0)) & 0x0F
                else:
                    byte = data[row_base + (x >> 3)]
                    index = (byte >> (7 - (x & 7))) & 1
                if index >= palette_count:
                    return None
                p = palette_offset + index * 4
                b, g, r = data[p:p + 3]
                a = 255
            pos = x * 4
            out[pos:pos + 4] = bytes((r, g, b, a))

    if has_mask and (bit_count != 32 or not any_alpha):
        for y in range(height):
            src_row = y if top_down else height - 1 - y
            mask_row = mask_offset + src_row * mask_stride
            out = rows[y]
            for x in range(width):
                transparent = (data[mask_row + (x >> 3)]
                               >> (7 - (x & 7))) & 1
                out[x * 4 + 3] = 0 if transparent else 255
    return _encode_png(width, height, rows)


def _icon_blob_to_png(blob):
    if blob.startswith(_PNG_SIGNATURE):
        if len(blob) >= 24 and blob[12:16] == b"IHDR":
            return blob
        return None
    return _dib_to_png(blob)


def _extract_exe_icon_png(path, target):
    file_size = os.path.getsize(path)
    if file_size < 64:
        return None
    with open(path, "rb") as fh:
        layout = _pe_layout(fh, file_size)
        if not layout:
            return None
        sections, res_rva = layout
        resources = _load_icon_resources(fh, res_rva, sections, file_size)
        groups = resources[_RT_GROUP_ICON]
        icons = resources[_RT_ICON]
        if not groups or not icons:
            return None
        candidates = []
        group_order = 0
        for group_id in sorted(groups):
            for lang_id in sorted(groups[group_id]):
                raw = _read_resource_data(
                    fh, groups[group_id][lang_id], sections, file_size, 65536)
                if not raw or len(raw) < 6:
                    continue
                _reserved, rtype, count = struct.unpack_from("<HHH", raw, 0)
                if rtype != 1 or count <= 0 or count > 256:
                    continue
                if len(raw) < 6 + count * 14:
                    continue
                for index in range(count):
                    w, h, _colors, _res, _planes, bits, _nbytes, icon_id = \
                        struct.unpack_from("<BBBBHHIH", raw, 6 + index * 14)
                    icon_langs = icons.get(icon_id)
                    if not icon_langs:
                        continue
                    data_info = icon_langs.get(lang_id)
                    if data_info is None:
                        data_info = next(iter(icon_langs.values()))
                    size = max(w or 256, h or 256)
                    rank = (0 if size >= target else 1, abs(size - target),
                            -bits, group_order, index)
                    candidates.append((rank, data_info))
                group_order += 1
        candidates.sort(key=lambda item: item[0])
        seen = set()
        for _rank, data_info in candidates:
            if data_info in seen:
                continue
            seen.add(data_info)
            blob = _read_resource_data(
                fh, data_info, sections, file_size, 32 * 1024 * 1024)
            if not blob:
                continue
            png = _icon_blob_to_png(blob)
            if png:
                return png
    return None


def exe_icon_png(path, target=64):
    """提取 exe 主图标并转为 PNG 字节；文件无效/无图标时静默返回 None。"""
    if not path:
        return None
    try:
        full = os.path.abspath(path)
        stat = os.stat(full)
        target = int(target)
        key = (full, stat.st_mtime_ns, stat.st_size, target)
    except Exception:
        return None
    with _ICON_CACHE_LOCK:
        if key in _ICON_CACHE:
            return _ICON_CACHE[key]
    try:
        png = _extract_exe_icon_png(full, target)
    except Exception:
        png = None
    with _ICON_CACHE_LOCK:
        if len(_ICON_CACHE) >= 128:
            _ICON_CACHE.pop(next(iter(_ICON_CACHE)))
        _ICON_CACHE[key] = png
    return png


def exe_icon_data_url(path, target=64):
    """提取 exe 图标并编码为可直接塞进 <img src> 的 PNG data URL。"""
    png = exe_icon_png(path, target=target)
    if not png:
        return None
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def _destroy_icon(handle):
    if handle and _IS_WINDOWS:
        try:
            _user32.DestroyIcon(handle)
        except Exception:
            pass


def _is_window(hwnd):
    if not _IS_WINDOWS or not hwnd:
        return False
    try:
        return bool(_user32.IsWindow(hwnd))
    except Exception:
        return False


class _IconSet:
    """一个主题对应的小/大两枚 HICON，在同一窗口上重复使用。"""

    def __init__(self, path):
        self.path = path
        self.small = load_icon(path, small=True)
        self.big = load_icon(path, small=False) or self.small

    def apply(self, hwnd):
        if not _IS_WINDOWS or not hwnd:
            return False
        # 只设 SMALL / BIG。实测在这台 Win11 上再设 ICON_SMALL2 会把 BIG
        # 槽覆盖成小图标（Alt+Tab 变成 16px），任务栏本身读 SMALL/BIG 已足够。
        ok = False
        for kind, handle in (
            (ICON_SMALL, self.small),
            (ICON_BIG, self.big),
        ):
            if not handle:
                continue
            result = ctypes.c_size_t()
            try:
                sent = _user32.SendMessageTimeoutW(
                    hwnd, WM_SETICON, kind, handle,
                    SMTO_ABORTIFHUNG, 1000, ctypes.byref(result))
            except Exception:
                sent = 0
            ok = bool(sent) or ok
        return ok

    def close(self):
        _destroy_icon(self.small)
        if self.big != self.small:
            _destroy_icon(self.big)
        self.small = self.big = None


class IconManager:
    """把窗口图标、任务栏图标和托盘图标绑定到系统主题。"""

    def __init__(self, hwnd, assets, dark=False, interval=2.0,
                 tray=True, on_theme=None, tray_on_activate=None,
                 tray_on_quit=None):
        self.hwnd = int(hwnd or 0)
        self.assets = assets
        self.interval = max(0.5, float(interval))
        self._dark = bool(dark)
        self._tray_enabled = bool(tray) and _IS_WINDOWS
        self._on_theme = on_theme
        self._tray_on_activate = tray_on_activate
        self._tray_on_quit = tray_on_quit
        self._tray = None
        self._icons = {}
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if not _IS_WINDOWS or not self.hwnd:
            return False
        self._apply(self._dark)
        if self._tray_enabled:
            path = icon_path(self.assets, self._dark)
            if path:
                self._tray = TrayIcon(self.hwnd, path, TRAY_TOOLTIP,
                                      on_activate=self._tray_on_activate,
                                      on_quit=self._tray_on_quit)
                self._tray.start()
        self._thread = threading.Thread(
            target=self._watch, name="wb-native-icons", daemon=True)
        self._thread.start()
        return True

    def _apply(self, dark):
        path = icon_path(self.assets, dark)
        if not path:
            return False
        icons = self._icons.get(path)
        if icons is None:
            icons = _IconSet(path)
            self._icons[path] = icons
        return icons.apply(self.hwnd)

    def _watch(self):
        while not self._stop.wait(self.interval):
            if not _is_window(self.hwnd):
                return
            dark = current_dark()
            if dark is None or dark == self._dark:
                continue
            self._dark = dark
            self._apply(dark)
            # 系统主题变了：按新主题强制重绘弹出菜单。
            apply_menu_theme(dark)
            if self._tray is not None:
                path = icon_path(self.assets, dark)
                if path:
                    self._tray.set_icon(path)
            if self._on_theme is not None:
                try:
                    self._on_theme(dark)
                except Exception:
                    pass

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        if self._tray is not None:
            self._tray.stop()
            self._tray = None
        for icons in self._icons.values():
            icons.close()
        self._icons.clear()


class TrayIcon:
    """通知区域图标。

    隐藏窗口必须在独立线程里跑消息循环；Shell_NotifyIcon 的回调、右键
    菜单和 TaskbarCreated 都在这条线程上处理。所有公开方法都可以从其他
    线程调用，内部通过 PostMessage 切回托盘线程。
    """

    def __init__(self, main_hwnd, icon_path_value, tooltip=TRAY_TOOLTIP,
                 on_activate=None, on_quit=None):
        self._main_hwnd = int(main_hwnd or 0)
        self._on_activate = on_activate
        self._on_quit = on_quit
        self._icon_path = icon_path_value
        self._tooltip = (tooltip or TRAY_TOOLTIP)[:127]
        self._hwnd = None
        self._hicon = None
        self._thread = None
        self._ready = threading.Event()
        self._done = threading.Event()
        self._failed = False
        self._taskbar_created = 0
        self._wndproc = None
        self._lock = threading.Lock()
        self._class_name = "WorkBuddyTray.%d" % os.getpid()

    # ---------- 对外接口 ----------

    def start(self):
        if not _IS_WINDOWS:
            return False
        # 进程级声明：让系统右键菜单跟随系统深/浅色（找不到 API 会静默跳过）。
        sync_menu_theme()
        self._thread = threading.Thread(
            target=self._run, name="wb-tray-icon", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return not self._failed

    def set_icon(self, path):
        """切换图标；不要求托盘线程已经建好窗口。"""
        with self._lock:
            self._icon_path = path
        hwnd = self._hwnd
        if hwnd:
            try:
                _user32.PostMessageW(hwnd, WM_ICON_THEME, 0, 0)
            except Exception:
                pass

    def stop(self):
        hwnd = self._hwnd
        if hwnd:
            try:
                # 右键菜单可能正阻塞托盘线程，先取消菜单再关窗口。
                _user32.PostMessageW(hwnd, WM_CANCELMODE, 0, 0)
                _user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._done.wait(timeout=1.0)
            self._thread.join(timeout=1.0)
        self._thread = None

    # ---------- 托盘线程 ----------

    def _run(self):
        try:
            if not self._create_window():
                self._failed = True
                return
            self._taskbar_created = _user32.RegisterWindowMessageW(
                "TaskbarCreated")
            self._add_icon()
            self._ready.set()

            msg = wintypes.MSG()
            while True:
                ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            self._failed = True
        finally:
            self._ready.set()
            self._remove_icon()
            self._done.set()

    def _create_window(self):
        self._wndproc = _WNDPROC(self._wnd_proc)
        wc = _WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self._wndproc
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = _kernel32.GetModuleHandleW(None)
        wc.hIcon = None
        wc.hCursor = None
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = self._class_name

        atom = _user32.RegisterClassW(ctypes.byref(wc))
        if not atom and ctypes.get_last_error() != ERROR_CLASS_ALREADY_EXISTS:
            return False

        hwnd = _user32.CreateWindowExW(
            WS_EX_TOOLWINDOW, self._class_name, "WorkBuddyTray", WS_POPUP,
            0, 0, 0, 0, None, None, wc.hInstance, None)
        if not hwnd:
            return False
        self._hwnd = int(hwnd)
        return True

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAY:
                event = int(lparam) & 0xFFFF
                if event in (WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self._activate()
                    return 0
                if event == WM_RBUTTONUP:
                    self._show_menu()
                    return 0
            elif msg == WM_ICON_THEME:
                self._reload_icon()
                return 0
            elif msg == WM_COMMAND:
                command = int(wparam) & 0xFFFF
                if command == TRAY_CMD_SHOW:
                    self._activate()
                elif command == TRAY_CMD_QUIT:
                    self._exit()
                return 0
            elif msg == WM_CLOSE:
                _user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                self._remove_icon()
                _user32.PostQuitMessage(0)
                return 0
            elif self._taskbar_created and msg == self._taskbar_created:
                self._add_icon()
                return 0
        except Exception:
            pass
        return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ---------- 菜单与动作 ----------

    def _show_menu(self):
        # 系统主题可能在菜单创建后才变化，显示前按当前主题强制一次。
        sync_menu_theme()
        menu = _user32.CreatePopupMenu()
        if not menu:
            return
        try:
            _user32.AppendMenuW(menu, MF_STRING, TRAY_CMD_SHOW,
                                "打开控制台")
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(menu, MF_STRING, TRAY_CMD_QUIT, "退出")

            point = wintypes.POINT()
            _user32.GetCursorPos(ctypes.byref(point))
            # 菜单 owner 始终是托盘消息窗口，与控制台窗口是否可见无关。
            # 它属于当前托盘线程，TrackPopupMenu 的模态消息循环才能正常跑；
            # 用其他线程的控制台窗口作 owner 会在窗口可见时静默弹不出菜单。
            # 同时把它显示成屏幕外的 1x1 窗口：Windows 只认「可见」owner，
            # 点击菜单外区域才会把焦点还给它并自动收起菜单；1x1 在屏幕外，
            # 用户完全看不到，菜单结束后立刻藏回去。
            owner = self._hwnd
            if not _is_window(owner):
                return
            _user32.MoveWindow(owner, -100, -100, 1, 1, False)
            _user32.ShowWindow(owner, SW_SHOW)
            _user32.SetForegroundWindow(owner)
            command = _user32.TrackPopupMenu(
                menu,
                TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
                point.x, point.y, 0, owner, None)
            _user32.PostMessageW(owner, WM_NULL, 0, 0)
            _user32.ShowWindow(owner, SW_HIDE)
            if command == TRAY_CMD_SHOW:
                self._activate()
            elif command == TRAY_CMD_QUIT:
                self._exit()
        finally:
            _user32.DestroyMenu(menu)

    def _activate(self):
        # 托盘通知来自本模块自己的后台线程：on_activate 里只用线程安全的
        # Win32 ShowWindow，不跨线程调用 pywebview 的 window.show()。
        if self._on_activate is not None:
            try:
                self._on_activate()
                return
            except Exception:
                pass
        hwnd = self._main_hwnd
        if not _is_window(hwnd):
            return
        _user32.ShowWindowAsync(hwnd, SW_RESTORE)
        _user32.SetForegroundWindow(hwnd)

    def _exit(self):
        """退出整个控制台：主程序收到后放行 closing 事件并结束进程。"""
        if self._on_quit is not None:
            try:
                self._on_quit()
                return
            except Exception:
                pass
        hwnd = self._main_hwnd
        if _is_window(hwnd):
            _user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

    # ---------- 图标增删改 ----------

    def _current_icon(self):
        with self._lock:
            path = self._icon_path
        return load_icon(path, small=True)

    def _base_data(self):
        data = _NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        data.hWnd = self._hwnd
        data.uID = 1
        return data

    def _add_icon(self):
        if not self._hwnd:
            return False
        self._remove_icon()
        icon = self._current_icon()
        if not icon:
            return False
        data = self._base_data()
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = WM_TRAY
        data.hIcon = icon
        data.szTip = self._tooltip
        if _shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)):
            self._hicon = icon
            return True
        _destroy_icon(icon)
        return False

    def _reload_icon(self):
        if not self._hwnd:
            return False
        icon = self._current_icon()
        if not icon:
            return False
        if not self._hicon:
            _destroy_icon(icon)
            return self._add_icon()

        data = self._base_data()
        data.uFlags = NIF_ICON
        data.hIcon = icon
        if _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(data)):
            old = self._hicon
            self._hicon = icon
            _destroy_icon(old)
            return True
        _destroy_icon(icon)
        return False

    def _remove_icon(self):
        if self._hwnd:
            data = self._base_data()
            try:
                _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))
            except Exception:
                pass
        if self._hicon:
            _destroy_icon(self._hicon)
            self._hicon = None
