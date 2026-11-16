
"""Unit tests for local-file tools."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests._platform import ensure_winreg_stub
ensure_winreg_stub()

from jarvis.tools import files, get_tool


class OpenFileTests(unittest.TestCase):
    def test_existing_file_uses_windows_default_handler(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "notes.txt"
            target.write_text("hello", encoding="utf-8")

            with patch.object(os, "startfile", create=True) as startfile:
                result = files._open_file(str(target))

            self.assertIn("Opened file with its default application", result)
            startfile.assert_called_once_with(str(target.resolve()))

    def test_missing_file_is_rejected(self):
        result = files._open_file("/path/that/does/not/exist.txt")
        self.assertIn("File not found", result)

    def test_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            result = files._open_file(temp)

        self.assertIn("not a regular file", result)

    def test_unc_and_device_paths_are_rejected(self):
        self.assertIn(
            "network and device paths",
            files._open_file(r"\\server\share\file.txt")
        )
        self.assertIn(
            "network and device paths",
            files._open_file(r"\\?\C:\secret.txt")
        )

    def test_empty_path_is_rejected(self):
        self.assertIn("path is required", files._open_file(""))

    def test_tool_is_marked_confirm(self):
        self.assertEqual(get_tool("open_file").risk, "confirm")

    def test_unsupported_platform_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "notes.txt"
            target.write_text("hello", encoding="utf-8")

            with patch.object(os, "startfile", None, create=True):
                result = files._open_file(str(target))

        self.assertIn("only supported on Windows", result)

    def test_default_handler_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "notes.txt"
            target.write_text("hello", encoding="utf-8")

            with patch.object(
                os, "startfile",
                side_effect=OSError("association missing"),
                create=True
            ):
                result = files._open_file(str(target))

        self.assertIn("association missing", result)


if __name__ == "__main__":
    unittest.main()
