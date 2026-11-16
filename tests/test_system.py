"""Unit tests for system and screenshot tools."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests._platform import ensure_winreg_stub
ensure_winreg_stub()

from jarvis.tools import system


class ScreenshotTests(unittest.TestCase):
    def test_screenshot_creates_parent_directory_and_saves_png(self):
        class FakeScreenshot:
            def save(self, path):
                self.saved_path = path
                Path(path).write_bytes(b"fake-png")

        fake = FakeScreenshot()

        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "nested" / "capture.png"

            with patch("PIL.ImageGrab.grab", return_value=fake):
                result = system._take_screenshot(str(target))

            self.assertIn("Screenshot captured and saved", result)
            self.assertTrue(target.is_file())
            self.assertEqual(fake.saved_path, str(target))

    def test_capture_failure_is_reported(self):
        with patch(
            "PIL.ImageGrab.grab",
            side_effect=RuntimeError("desktop unavailable")
        ):
            result = system._take_screenshot("capture.png")

        self.assertIn("Screenshot error: desktop unavailable", result)

    def test_missing_extension_defaults_to_png(self):
        class FakeScreenshot:
            def save(self, path):
                Path(path).write_bytes(b"fake-png")

        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "capture"

            with patch("PIL.ImageGrab.grab", return_value=FakeScreenshot()):
                result = system._take_screenshot(str(target))

            self.assertIn("Screenshot captured and saved", result)
            self.assertTrue(Path(str(target) + ".png").is_file())


if __name__ == "__main__":
    unittest.main()
