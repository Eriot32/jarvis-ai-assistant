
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

    def test_tool_is_registered(self):
        self.assertIsNotNone(get_tool("open_file"))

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


class FilesystemReliabilityTests(unittest.TestCase):
    """Deterministic unit tests for encoding, atomic writes, safe edit_file, and scan_files exclusions."""

    def test_encodings_and_binary_rejection(self):
        import tempfile
        from jarvis.tools.files import _read_file, _edit_file
        with tempfile.TemporaryDirectory() as tmp:
            p_bom = os.path.join(tmp, 'bom.txt')
            with open(p_bom, 'w', encoding='utf-8-sig') as f:
                f.write('hello bom')
            self.assertEqual(_read_file(p_bom), 'hello bom')

            p_u16 = os.path.join(tmp, 'u16.txt')
            with open(p_u16, 'w', encoding='utf-16') as f:
                f.write('hello u16')
            self.assertEqual(_read_file(p_u16), 'hello u16')

            p_1252 = os.path.join(tmp, 'cp1252.txt')
            with open(p_1252, 'wb') as f:
                f.write('café — 1252'.encode('cp1252'))
            self.assertEqual(_read_file(p_1252), 'café — 1252')

            p_bin = os.path.join(tmp, 'bin.dat')
            with open(p_bin, 'wb') as f:
                f.write(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
            self.assertIn('Unsupported binary file', _read_file(p_bin))

    def test_edit_file_first_occurrence_replace_all_and_conflict(self):
        import tempfile
        from jarvis.tools.files import _edit_file, _read_file
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, 'sample.txt')
            with open(p, 'w', encoding='utf-8', newline='\n') as f:
                f.write('foo\nfoo\nfoo\n')

            out1 = _edit_file(p, 'foo', 'bar')
            self.assertIn('1 replacement(s)', out1)
            self.assertEqual(_read_file(p), 'bar\nfoo\nfoo\n')

            out_conflict = _edit_file(p, 'foo', 'baz', expected_original='stale')
            self.assertIn('expected_original mismatch', out_conflict)

            out_all = _edit_file(p, 'foo', 'baz', replace_all=True)
            self.assertIn('2 replacement(s)', out_all)
            self.assertEqual(_read_file(p), 'bar\nbaz\nbaz\n')

    def test_scan_files_excludes_cache_directories(self):
        import tempfile
        from jarvis.tools.files import _scan_files
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'node_modules', 'pkg'))
            os.makedirs(os.path.join(tmp, '.pytest_cache'))
            os.makedirs(os.path.join(tmp, 'src'))
            with open(os.path.join(tmp, 'node_modules', 'pkg', 'a.py'), 'w') as f:
                f.write('x')
            with open(os.path.join(tmp, '.pytest_cache', 'b.py'), 'w') as f:
                f.write('x')
            with open(os.path.join(tmp, 'src', 'real.py'), 'w') as f:
                f.write('x')

            out = _scan_files(directory=tmp, extension='.py')
            self.assertIn('real.py', out)
            self.assertNotIn('node_modules', out)
            self.assertNotIn('.pytest_cache', out)
