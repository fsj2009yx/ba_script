import unittest
from unittest.mock import patch

from core.window import Window, WindowError


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("core.window.ctypes"))
        gui = self.enterContext(patch("core.window.win32gui"))
        process = self.enterContext(patch("core.window.win32process"))
        process.GetWindowThreadProcessId.return_value = (1, 42)
        self.captions = {1: "Blue Archive", 2: "Game CN", 3: "Game CN - 帮助", 4: "Game CN"}

        def enumerate_windows(callback, data):
            for handle in self.captions:
                callback(handle, data)

        gui.EnumWindows.side_effect = enumerate_windows
        gui.GetWindowText.side_effect = self.captions.__getitem__
        gui.IsWindowVisible.side_effect = lambda handle: handle != 4

    def test_custom_titles_replace_defaults_and_require_a_full_match(self):
        self.assertEqual(Window(window_names=("其他", "GAME cn")).handle, 2)
        with self.assertRaisesRegex(WindowError, "找到 0 个"):
            Window(window_names=("Game",))

    def test_override_prefers_exact_then_unique_partial_match(self):
        names = ("Blue Archive",)
        self.assertEqual(Window("game cn", window_names=names).handle, 2)
        self.assertEqual(Window("帮助", window_names=names).handle, 3)

    def test_multiple_matches_stop_selection(self):
        with self.assertRaisesRegex(WindowError, "找到 2 个"):
            Window(window_names=("Blue Archive", "Game CN"))
        with self.assertRaisesRegex(WindowError, "找到 2 个"):
            Window("game")
