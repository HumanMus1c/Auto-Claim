"""win_icon 的回归测试。

不创建真实托盘图标（会闪现在用户的通知区域），只验证：

  - 三套 ICO 都存在，且包含 16 / 256 两种尺寸
  - 主题到文件名的选择、缺文件时的兜底
  - HICON 能真正加载并释放
  - 空句柄/非法窗口不会抛异常

窗口图标写入、托盘增删和主题轮询由实机验证；这些路径依赖真实的
Win32 消息循环，放进单元测试会干扰桌面。
"""

import os
import sys
import tempfile
import unittest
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
