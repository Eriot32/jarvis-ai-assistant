import subprocess
import sys
import unittest

from s1lf1.process_utils import hidden_process_kwargs


@unittest.skipUnless(sys.platform == 'win32', 'Windows console flags')
class HiddenProcessKwargsTests(unittest.TestCase):
    def test_hides_the_child_console_window(self):
        kwargs = hidden_process_kwargs()

        self.assertTrue(kwargs['creationflags'] & subprocess.CREATE_NO_WINDOW)
        self.assertTrue(kwargs['startupinfo'].dwFlags & subprocess.STARTF_USESHOWWINDOW)
        self.assertEqual(kwargs['startupinfo'].wShowWindow, subprocess.SW_HIDE)
