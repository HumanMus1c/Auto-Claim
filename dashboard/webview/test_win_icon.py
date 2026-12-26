"""win_icon 的回归测试。

不创建真实托盘图标（会闪现在用户的通知区域），只验证：

  - 三套 ICO 都存在，且包含 16 / 256 两种尺寸
  - 主题到文件名的选择、缺文件时的兜底
  - HICON 能真正加载并释放
  - 空句柄/非法窗口不会抛异常

窗口图标写入、托盘增删和主题轮询由实机验证；这些路径依赖真实的
Win32 消息循环，放进单元测试会干扰桌面。
"""

import base64
import os
import struct
import sys
import tempfile
import time
import unittest
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DASHBOARD = os.path.dirname(HERE)
ASSETS = os.path.join(HERE, "assets")
sys.path.insert(0, DASHBOARD)

import win_icon  # noqa: E402

try:
    import win_theme  # noqa: E402
except Exception:                   # 非 Windows 环境下 winreg 不存在
    win_theme = None


@unittest.skipUnless(os.name == "nt", "仅 Windows 可测")
class IconFilesTest(unittest.TestCase):

    def test_variants_contain_required_sizes(self):
        try:
            from PIL import Image
        except Exception:               # 没装 Pillow 时只做存在性检查
            Image = None

        for name in ("icon.ico", "icon_light.ico", "icon_dark.ico"):
            path = os.path.join(ASSETS, name)
            self.assertTrue(os.path.isfile(path), "%s 不存在" % name)
            self.assertGreater(os.path.getsize(path), 1024)

            if Image is None:
                continue
            with Image.open(path) as image:
                sizes = image.info.get("sizes") or set()
            self.assertIn((16, 16), sizes, "%s 缺 16px" % name)
            self.assertIn((256, 256), sizes, "%s 缺 256px" % name)

    def test_icon_path_prefers_theme_variant(self):
        self.assertTrue(win_icon.icon_path(ASSETS, False)
                        .endswith("icon_light.ico"))
        self.assertTrue(win_icon.icon_path(ASSETS, True)
                        .endswith("icon_dark.ico"))

    def test_icon_path_falls_back_to_static_icon(self):
        with tempfile.TemporaryDirectory(prefix="wb_icon_test_") as tmp:
            fallback = os.path.join(tmp, "icon.ico")
            with open(fallback, "wb") as fh:
                fh.write(b"ico")
            self.assertEqual(win_icon.icon_path(tmp, False), fallback)
            self.assertEqual(win_icon.icon_path(tmp, True), fallback)

    def test_icon_path_missing_returns_none(self):
        with tempfile.TemporaryDirectory(prefix="wb_icon_test_") as tmp:
            self.assertIsNone(win_icon.icon_path(tmp, False))


@unittest.skipUnless(os.name == "nt", "仅 Windows 可测")
class LoadIconTest(unittest.TestCase):

    def test_load_and_destroy(self):
        path = win_icon.icon_path(ASSETS, True)
        self.assertTrue(path)
        handle = win_icon.load_icon(path, small=True)
        self.assertTrue(handle, "HICON 加载失败")
        win_icon._destroy_icon(handle)

    def test_missing_file_is_safe(self):
        self.assertIsNone(win_icon.load_icon(
            os.path.join(ASSETS, "__no_such_icon__.ico")))

    def test_iconset_without_window_is_safe(self):
        icons = win_icon._IconSet(win_icon.icon_path(ASSETS, False))
        self.assertFalse(icons.apply(None))
        icons.close()
        icons.close()                   # 重复释放不应抛异常


@unittest.skipUnless(os.name == "nt", "仅 Windows 可测")
class TrayRestoreTest(unittest.TestCase):
    """托盘点击必须能把隐藏的控制台窗口恢复出来。"""

    def test_left_click_dispatches_to_on_activate(self):
        calls = []
        tray = win_icon.TrayIcon(0, None,
                                 on_activate=lambda: calls.append("activate"))
        # WM_TRAY + 左键：_wnd_proc 必须调用 on_activate（绑定在托盘线程，
        # 由它调用线程安全的 ShowWindow 恢复窗口）。
        tray._wnd_proc(1, win_icon.WM_TRAY, 1, win_icon.WM_LBUTTONUP)
        self.assertEqual(calls, ["activate"])

    def test_double_click_dispatches_to_on_activate(self):
        calls = []
        tray = win_icon.TrayIcon(0, None,
                                 on_activate=lambda: calls.append("activate"))
        tray._wnd_proc(1, win_icon.WM_TRAY, 1, win_icon.WM_LBUTTONDBLCLK)
        self.assertEqual(calls, ["activate"])

    def test_right_click_does_not_activate(self):
        calls = []
        tray = win_icon.TrayIcon(0, None,
                                 on_activate=lambda: calls.append("activate"))
        # 右键走菜单，不能当作恢复窗口；用 patch 避免真的创建弹出菜单。
        with mock.patch.object(tray, "_show_menu") as show_menu:
            tray._wnd_proc(1, win_icon.WM_TRAY, 1, win_icon.WM_RBUTTONUP)
        self.assertEqual(calls, [])
        show_menu.assert_called_once_with()

    def test_quit_command_is_distinct_from_show(self):
        self.assertNotEqual(win_icon.TRAY_CMD_SHOW, win_icon.TRAY_CMD_QUIT)

    def test_theme_apis_are_best_effort(self):
        """未导出 API 缺失时不能抛异常，托盘仍要照常工作。"""
        with mock.patch.object(win_icon, "_theme_api",
                               return_value=(None, None)):
            self.assertFalse(win_icon.apply_menu_theme(True))
            self.assertFalse(win_icon.flush_menu_themes())

        boom = mock.Mock(side_effect=OSError("no api"))
        with mock.patch.object(win_icon, "_theme_api",
                               return_value=(boom, boom)):
            self.assertFalse(win_icon.apply_menu_theme(True))
            self.assertFalse(win_icon.flush_menu_themes())

    def test_menu_theme_uses_system_dark_light(self):
        set_mode = mock.Mock()
        flush = mock.Mock()
        with mock.patch.object(win_icon, "_theme_api",
                               return_value=(set_mode, flush)):
            win_icon.apply_menu_theme(True)
            self.assertEqual(set_mode.call_args.args[0],
                             win_icon._APPMODE_FORCEDARK)
            win_icon.apply_menu_theme(False)
            self.assertEqual(set_mode.call_args.args[0],
                             win_icon._APPMODE_FORCELIGHT)
        self.assertEqual(flush.call_count, 2)

    def test_menu_theme_is_synced_before_popup(self):
        tray = win_icon.TrayIcon(0, None)
        tray._hwnd = 4242
        fake = mock.Mock()
        fake.CreatePopupMenu.return_value = 1
        fake.GetCursorPos.return_value = True
        fake.TrackPopupMenu.return_value = 0
        with mock.patch.object(win_icon, "_user32", fake), \
                mock.patch.object(win_icon, "_is_window", return_value=False), \
                mock.patch.object(win_icon, "sync_menu_theme") as sync:
            tray._show_menu()
        sync.assert_called_once_with()

    def test_tray_start_enables_menu_themes(self):
        with mock.patch.object(win_icon, "sync_menu_theme") as sync, \
                mock.patch.object(win_icon.TrayIcon, "_run"):
            tray = win_icon.TrayIcon(0, None)
            tray.start()
        sync.assert_called_once_with()

    def test_tray_window_is_tool_window_not_taskbar_window(self):
        """托盘消息窗口不能出现在任务栏 / Alt+Tab。

        右键菜单期间它要短暂可见当 owner；没有 WS_EX_TOOLWINDOW 时
        每次弹菜单都会在任务栏生成一个独立窗口。
        """
        tray = win_icon.TrayIcon(0, None)
        fake = mock.Mock()
        fake.CreateWindowExW.return_value = 1234
        with mock.patch.object(win_icon, "_user32", fake):
            self.assertTrue(tray._create_window())
        ex_style = fake.CreateWindowExW.call_args.args[0]
        self.assertTrue(ex_style & win_icon.WS_EX_TOOLWINDOW)
        self.assertEqual(tray._hwnd, 1234)

    def test_popup_menu_owner_matches_foreground_and_is_visible(self):
        """右键菜单的 owner 必须与置前窗口一致且可见，且始终是托盘窗口。

        否则点菜单外区域时 Windows 无法把焦点还给 owner，菜单不会自动收起。
        用主窗口当 owner 会在控制台窗口可见时弹不出菜单（跨线程 owner）。
        """
        tray = win_icon.TrayIcon(0, None)
        tray._hwnd = 4242

        fake = mock.Mock()
        fake.CreatePopupMenu.return_value = 1
        fake.IsWindowVisible.return_value = True   # 主窗口可见：仍应用托盘窗口
        fake.GetCursorPos.return_value = True
        fake.TrackPopupMenu.return_value = 0
        with mock.patch.object(win_icon, "_user32", fake), \
                mock.patch.object(win_icon, "_is_window", return_value=True):
            tray._show_menu()

        foreground = fake.SetForegroundWindow.call_args.args[0]
        popup_owner = fake.TrackPopupMenu.call_args.args[5]
        null_target = fake.PostMessageW.call_args.args[0]
        self.assertEqual(foreground, 4242)
        self.assertEqual(popup_owner, foreground)
        self.assertEqual(null_target, foreground)
        # 托盘消息窗口先显示为可见 owner，结束后隐藏
        shown = [c.args[1] for c in fake.ShowWindow.call_args_list]
        self.assertIn(win_icon.SW_SHOW, shown)
        self.assertIn(win_icon.SW_HIDE, shown)


def _decode_png_rgba(png):
    """解析测试用 PNG（8 位 RGBA、filter 0），返回 (width, height, rows)。"""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    width = height = None
    idat = bytearray()
    while pos < len(png):
        length = struct.unpack_from(">I", png, pos)[0]
        tag = png[pos + 4:pos + 8]
        payload = png[pos + 8:pos + 8 + length]
        crc = struct.unpack_from(">I", png, pos + 8 + length)[0]
        assert crc == (zlib.crc32(tag + payload) & 0xFFFFFFFF)
        if tag == b"IHDR":
            width, height, depth, color, _c, _f, _i = struct.unpack(
                ">IIBBBBB", payload)
            assert depth == 8 and color == 6
        elif tag == b"IDAT":
            idat.extend(payload)
        pos += 12 + length
        if tag == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = width * 4 + 1
    rows = []
    for y in range(height):
        line = raw[y * stride:(y + 1) * stride]
        assert line[0] == 0
        rows.append(bytes(line[1:]))
    return width, height, rows


def _make_png(width, height, rgba):
    pixel = bytes(rgba)
    return win_icon._encode_png(width, height, [pixel * width] * height)


def _make_dib(width, height, bit_count, xor_bytes, palette=b"",
              mask=b"", top_down=False, used=0):
    raw_height = -height if top_down else height * 2
    header = struct.pack("<IiiHHIIiiII", 40, width, raw_height, 1, bit_count,
                         0, 0, 0, 0, used, 0)
    return header + palette + xor_bytes + mask


def _build_icon_pe(path, icons, group_icons=None):
    """生成带 RT_GROUP_ICON / RT_ICON 的最小 PE32。

    icons: [(icon_id, blob, width, height, bits), ...]
    group_icons: 组图标里按顺序列出的 icon_id，默认全部。
    """
    if group_icons is None:
        group_icons = [item[0] for item in icons]
    by_id = {item[0]: item for item in icons}
    sec = bytearray()

    def put(data):
        while len(sec) % 4:
            sec.append(0)
        offset = len(sec)
        sec.extend(data)
        return offset

    def put_zeros(size):
        return put(b"\x00" * size)

    def write_dir(offset, entries):
        sec[offset:offset + 16] = struct.pack(
            "<IIHHHH", 0, 0, 0, 0, 0, len(entries))
        for index, (ident, target, is_dir) in enumerate(entries):
            packed = target | (0x80000000 if is_dir else 0)
            struct.pack_into("<II", sec, offset + 16 + index * 8,
                             ident, packed)

    root_off = put_zeros(16 + 2 * 8)
    group_dir_off = put_zeros(16 + 8)
    icon_dir_off = put_zeros(16 + len(icons) * 8)
    group_name_off = put_zeros(16 + 8)
    icon_name_offs = {item[0]: put_zeros(16 + 8) for item in icons}
    group_entry_off = put_zeros(16)
    icon_entry_offs = {item[0]: put_zeros(16) for item in icons}

    entries = []
    for icon_id in group_icons:
        _id, blob, width, height, bits = by_id[icon_id]
        entries.append(struct.pack(
            "<BBBBHHIH", width if width < 256 else 0,
            height if height < 256 else 0, 0, 0, 1, bits, len(blob), icon_id))
    group_blob = struct.pack("<HHH", 0, 1, len(group_icons)) + b"".join(entries)
    group_data_off = put(group_blob)
    icon_data_offs = {item[0]: put(item[1]) for item in icons}

    write_dir(root_off, [(14, group_dir_off, True),
                         (3, icon_dir_off, True)])
    write_dir(group_dir_off, [(1, group_name_off, True)])
    write_dir(icon_dir_off,
              [(item[0], icon_name_offs[item[0]], True) for item in icons])
    write_dir(group_name_off, [(1033, group_entry_off, False)])
    for item in icons:
        icon_id = item[0]
        write_dir(icon_name_offs[icon_id],
                  [(1033, icon_entry_offs[icon_id], False)])
        struct.pack_into("<IIII", sec, icon_entry_offs[icon_id],
                         0x1000 + icon_data_offs[icon_id], len(item[1]), 0, 0)
    struct.pack_into("<IIII", sec, group_entry_off,
                     0x1000 + group_data_off, len(group_blob), 0, 0)

    pe_off = 0x80
    raw_size = (len(sec) + 0x1FF) & ~0x1FF
    dos = bytearray(64)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, pe_off)
    coff = struct.pack("<4sHHIIIHH", b"PE\x00\x00", 0x14C, 1, 0, 0, 0,
                       224, 0x0102)
    opt = bytearray(224)
    struct.pack_into("<H", opt, 0, 0x10B)
    struct.pack_into("<I", opt, 92, 16)
    struct.pack_into("<II", opt, 96 + 2 * 8, 0x1000, len(sec))
    sec_hdr = struct.pack("<8sIIIIIIHHI", b".rsrc\x00\x00\x00", len(sec),
                          0x1000, raw_size, 0x200, 0, 0, 0, 0, 0x40000040)
    header = bytearray(0x200)
    header[0:64] = dos
    header[pe_off:pe_off + 24] = coff
    header[pe_off + 24:pe_off + 24 + 224] = opt
    sec_off = pe_off + 24 + 224
    header[sec_off:sec_off + 40] = sec_hdr
    with open(path, "wb") as fh:
        fh.write(bytes(header))
        fh.write(bytes(sec).ljust(raw_size, b"\x00"))


class ExeIconExtractionTest(unittest.TestCase):
    """exe 主图标提取：纯标准库解析 PE 资源并编码 PNG。"""

    def setUp(self):
        win_icon._ICON_CACHE.clear()

    def tearDown(self):
        win_icon._ICON_CACHE.clear()

    def test_encode_png_roundtrip(self):
        rows = [bytes((255, 0, 0, 255, 0, 255, 0, 128)),
                bytes((0, 0, 255, 255, 255, 255, 255, 0))]
        png = win_icon._encode_png(2, 2, rows)
        self.assertTrue(png.startswith(win_icon._PNG_SIGNATURE))
        self.assertTrue(png.endswith(b"IEND" + struct.pack(
            ">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)))
        width, height, decoded = _decode_png_rgba(png)
        self.assertEqual((width, height), (2, 2))
        self.assertEqual(decoded, rows)

    def test_dib_to_png_32bpp_alpha_bottom_up(self):
        # 文件中先存底行，再存顶行；每像素 BGRA。
        xor_rows = (
            bytes((255, 0, 0, 255, 0, 0, 0, 0))        # 底行：蓝、透明
            + bytes((0, 0, 255, 255, 0, 255, 0, 200))  # 顶行：红、绿
        )
        dib = _make_dib(2, 2, 32, xor_rows)
        png = win_icon._dib_to_png(dib)
        self.assertIsNotNone(png)
        width, height, rows = _decode_png_rgba(png)
        self.assertEqual((width, height), (2, 2))
        self.assertEqual(rows[0], bytes((255, 0, 0, 255, 0, 255, 0, 200)))
        self.assertEqual(rows[1], bytes((0, 0, 255, 255, 0, 0, 0, 0)))

    def test_dib_to_png_top_down_24bpp_and_mask(self):
        # 24bpp 每行按 4 字节对齐（2 像素 = 8 字节），top-down 行序不倒置。
        xor_bytes = (
            bytes((0, 0, 255, 0, 255, 0, 0, 0))    # 顶行：红、绿
            + bytes((255, 0, 0, 255, 255, 255, 0, 0))  # 底行：蓝、白
        )
        # 掩码每行 4 字节：顶行 x0 透明；底行 x1 透明。
        mask = bytes((0x80, 0, 0, 0, 0x40, 0, 0, 0))
        dib = _make_dib(2, 2, 24, xor_bytes, mask=mask, top_down=True)
        png = win_icon._dib_to_png(dib)
        self.assertIsNotNone(png)
        width, height, rows = _decode_png_rgba(png)
        self.assertEqual((width, height), (2, 2))
        self.assertEqual(rows[0], bytes((255, 0, 0, 0, 0, 255, 0, 255)))
        self.assertEqual(rows[1], bytes((0, 0, 255, 255, 255, 255, 255, 0)))

    def test_dib_to_png_32bpp_uses_mask_when_alpha_all_zero(self):
        xor_bytes = bytes(16)  # 两个像素的 alpha 都是 0
        mask = bytes((0x80, 0, 0, 0, 0x40, 0, 0, 0))
        dib = _make_dib(2, 2, 32, xor_bytes, mask=mask)
        png = win_icon._dib_to_png(dib)
        self.assertIsNotNone(png)
        _width, _height, rows = _decode_png_rgba(png)
        # 掩码与 XOR 一样底行在前：文件第 2 行对应输出顶行。
        self.assertEqual([rows[0][3], rows[0][7]], [255, 0])
        self.assertEqual([rows[1][3], rows[1][7]], [0, 255])

    def test_dib_to_png_8bpp_palette(self):
        # 调色板：0 -> 红，1 -> 蓝（BGRA）。
        palette = bytes((0, 0, 255, 0, 255, 0, 0, 0))
        # 每行 2 像素，行步长 4：顶行 [0,1]，底行 [1,0]（文件里底行在前）。
        xor_bytes = bytes((1, 0, 0, 0, 0, 1, 0, 0))
        dib = _make_dib(2, 2, 8, xor_bytes, palette=palette, used=2)
        png = win_icon._dib_to_png(dib)
        self.assertIsNotNone(png)
        _width, _height, rows = _decode_png_rgba(png)
        self.assertEqual(rows[0], bytes((255, 0, 0, 255, 0, 0, 255, 255)))
        self.assertEqual(rows[1], bytes((0, 0, 255, 255, 255, 0, 0, 255)))

    def test_dib_to_png_rejects_invalid(self):
        self.assertIsNone(win_icon._dib_to_png(b""))
        self.assertIsNone(win_icon._dib_to_png(b"\x00" * 10))
        bad_compression = bytearray(_make_dib(1, 1, 32, bytes(4)))
        struct.pack_into("<I", bad_compression, 16, 3)
        self.assertIsNone(win_icon._dib_to_png(bytes(bad_compression)))
        bad_bits = bytearray(_make_dib(1, 1, 32, bytes(4)))
        struct.pack_into("<H", bad_bits, 14, 16)
        self.assertIsNone(win_icon._dib_to_png(bytes(bad_bits)))
        self.assertIsNone(win_icon._dib_to_png(_make_dib(2, 2, 8, b"\x00",
                                                        palette=b"\x00" * 8,
                                                        used=2)))
        bad_index = _make_dib(1, 1, 8, bytes((5, 0, 0, 0)),
                              palette=bytes(8), used=2)
        self.assertIsNone(win_icon._dib_to_png(bad_index))

    def test_icon_blob_to_png_passthrough_and_dib(self):
        png = _make_png(2, 2, (9, 8, 7, 255))
        self.assertEqual(win_icon._icon_blob_to_png(png), png)
        self.assertIsNone(win_icon._icon_blob_to_png(
            win_icon._PNG_SIGNATURE + b"\x00" * 16))
        dib = _make_dib(1, 1, 32, bytes((1, 2, 3, 255)))
        self.assertEqual(win_icon._icon_blob_to_png(dib),
                         win_icon._dib_to_png(dib))

    def test_pe_extracts_png_icon_and_ranks_size(self):
        png16 = _make_png(16, 16, (16, 0, 0, 255))
        png64 = _make_png(64, 64, (64, 0, 0, 255))
        with tempfile.TemporaryDirectory(prefix="wb_icon_test_") as tmp:
            path = os.path.join(tmp, "app.exe")
            _build_icon_pe(path, [
                (1, png16, 16, 16, 32),
                (2, png64, 64, 64, 32),
            ])
            self.assertEqual(win_icon.exe_icon_png(path, target=64), png64)
            self.assertEqual(win_icon.exe_icon_png(path, target=16), png16)
            self.assertEqual(win_icon.exe_icon_png(path, target=32), png64)

    def test_pe_extracts_embedded_dib_icon(self):
        dib = _make_dib(2, 2, 32,
                        bytes((255, 0, 0, 255, 0, 255, 0, 255,
                               0, 0, 255, 255, 255, 255, 255, 255)))
        with tempfile.TemporaryDirectory(prefix="wb_icon_test_") as tmp:
            path = os.path.join(tmp, "dib.exe")
            _build_icon_pe(path, [(7, dib, 64, 64, 32)])
            png = win_icon.exe_icon_png(path, target=64)
            self.assertEqual(png, win_icon._dib_to_png(dib))
            width, height, _rows = _decode_png_rgba(png)
            self.assertEqual((width, height), (2, 2))

    def test_pe_falls_back_when_preferred_candidate_invalid(self):
        png16 = _make_png(4, 4, (1, 2, 3, 255))
        with tempfile.TemporaryDirectory(prefix="wb_icon_test_") as tmp:
            path = os.path.join(tmp, "broken.exe")
            _build_icon_pe(path, [
                (1, b"not-an-icon", 64, 64, 32),
                (2, png16, 16, 16, 32),
            ])
            self.assertEqual(win_icon.exe_icon_png(path, target=64), png16)

    def test_invalid_and_missing_exe_return_none(self):
        self.assertIsNone(win_icon.exe_icon_png(None))
        self.assertIsNone(win_icon.exe_icon_png(""))
        self.assertIsNone(win_icon.exe_icon_png(
            os.path.join(ASSETS, "__no_such_program__.exe")))
        with tempfile.TemporaryDirectory(prefix="wb_icon_test_") as tmp:
            self.assertIsNone(win_icon.exe_icon_png(tmp))
            for name, payload in (
                ("short.exe", b"MZ"),
                ("not-pe.exe", b"MZ" + b"\x00" * 120),
                ("bad-sig.exe", b"MZ" + b"\x00" * 58 + b"\x40\x00\x00\x00"
                 + b"XX\x00\x00" + b"\x00" * 200),
            ):
                path = os.path.join(tmp, name)
                with open(path, "wb") as fh:
                    fh.write(payload)
                self.assertIsNone(win_icon.exe_icon_png(path), name)
            # 结构完整但资源目录里没有图标的 PE 也应静默返回 None。
            pe_without_icons = bytearray(0x200)
            pe_without_icons[0:2] = b"MZ"
            struct.pack_into("<I", pe_without_icons, 0x3C, 0x80)
            struct.pack_into("<4sHHIIIHH", pe_without_icons, 0x80,
                             b"PE\x00\x00", 0x14C, 1, 0, 0, 0, 224, 0x102)
            struct.pack_into("<H", pe_without_icons, 0x80 + 24, 0x10B)
            struct.pack_into("<I", pe_without_icons, 0x80 + 24 + 92, 16)
            path = os.path.join(tmp, "no-icons.exe")
            with open(path, "wb") as fh:
                fh.write(bytes(pe_without_icons))
            self.assertIsNone(win_icon.exe_icon_png(path))

    def test_exe_icon_data_url_and_cache(self):
        png = _make_png(8, 8, (10, 20, 30, 255))
        with tempfile.TemporaryDirectory(prefix="wb_icon_test_") as tmp:
            path = os.path.join(tmp, "cached.exe")
            _build_icon_pe(path, [(1, png, 8, 8, 32)])
            with mock.patch.object(
                    win_icon, "_extract_exe_icon_png",
                    wraps=win_icon._extract_exe_icon_png) as spy:
                first = win_icon.exe_icon_png(path)
                second = win_icon.exe_icon_png(path)
                self.assertEqual(spy.call_count, 1)
                self.assertEqual(first, png)
                self.assertEqual(second, png)
                # 文件 mtime 变化后缓存键失效，应重新解析。
                changed = time.time_ns() + 2 * 10 ** 9
                os.utime(path, ns=(changed, changed))
                self.assertEqual(win_icon.exe_icon_png(path), png)
                self.assertEqual(spy.call_count, 2)

            url = win_icon.exe_icon_data_url(path)
            self.assertTrue(url.startswith("data:image/png;base64,"))
            self.assertEqual(
                base64.b64decode(url.split(",", 1)[1]), png)
            self.assertIsNone(win_icon.exe_icon_data_url(
                os.path.join(tmp, "__missing__.exe")))


class ManagerLifecycleTest(unittest.TestCase):

    def test_invalid_window_is_noop(self):
        manager = win_icon.IconManager(0, ASSETS, tray=False)
        self.assertFalse(manager.start())
        manager.stop()

    def test_without_windows_module_still_works(self):
        # 非 Windows 平台也应能 import 并安全地走空实现
        if os.name == "nt" and win_theme is not None:
            self.assertIsInstance(win_theme.is_dark(), bool)
        else:
            self.assertIsNone(win_icon.load_icon("x.ico"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
