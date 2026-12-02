
"""Unit tests for application resolution and YouTube search tools."""
import unittest
from unittest.mock import patch

from tests._platform import ensure_winreg_stub
ensure_winreg_stub()

from s1lf1 import app_index
from s1lf1.tools import apps, get_tool


class AppCatalogResolverTests(unittest.TestCase):
    def test_partial_match_uses_word_boundaries_not_substrings(self):
        catalog = {"rome": "rome.exe", "google chrome": "google-chrome.exe"}
        self.assertEqual(apps._catalog_candidates("chrome", catalog), [
            ("google chrome", "google-chrome.exe"),
        ])

    def test_exact_name_is_excluded_from_partial_candidates(self):
        catalog = {"chrome": "chrome.exe", "google chrome": "google-chrome.exe"}
        self.assertEqual(apps._catalog_candidates("chrome", catalog), [
            ("google chrome", "google-chrome.exe"),
        ])

    def test_closest_partial_match_wins_before_looser_match(self):
        catalog = {
            "visual studio code insiders": "insiders.exe",
            "visual studio code": "code.exe",
            "studio": "studio.exe",
        }
        matches = apps._catalog_candidates("visual studio", catalog)
        self.assertEqual(matches[0], ("visual studio code", "code.exe"))

    def test_result_is_independent_of_catalog_insertion_order(self):
        first = {"chrome beta": "b.exe", "google chrome": "g.exe"}
        second = {"google chrome": "g.exe", "chrome beta": "b.exe"}
        self.assertEqual(
            apps._catalog_candidates("chrome", first),
            apps._catalog_candidates("chrome", second),
        )

    def test_empty_query_has_no_candidates(self):
        self.assertEqual(apps._catalog_candidates("  ", {"chrome": "x"}), [])

    def test_launcher_does_not_choose_substring_only_catalog_key(self):
        catalog = {"rome": "wrong.exe", "google chrome": "right.exe"}
        with patch.object(apps, "_bring_app_to_front", return_value=False), \
             patch.object(apps, "_claim_app_launch", return_value=True), \
             patch.object(apps, "_get_app_catalogs", return_value=(catalog, {})), \
             patch.object(apps.os.path, "exists", side_effect=lambda value: value == "right.exe"), \
             patch.object(apps.os, "startfile", create=True) as startfile, \
             patch.object(apps.threading, "Thread"):
            result = apps._open_application("chrome")

        self.assertIn("Google Chrome", result)
        startfile.assert_called_once_with("right.exe")

    def test_start_menu_shortcut_does_not_substitute_notepad_plus_plus(self):
        with patch.object(apps, "_bring_app_to_front", return_value=False), \
             patch.object(apps, "_claim_app_launch", return_value=True), \
             patch.object(apps, "_get_app_catalogs", return_value=({}, {})), \
             patch.object(apps.os.path, "exists", return_value=True), \
             patch.object(apps.os, "walk", return_value=[(r"C:\Start", [], ["Notepad++.lnk"])]), \
             patch.object(apps.os, "startfile", create=True) as startfile, \
             patch.object(apps.threading, "Thread"), \
             patch.object(apps.winreg, "OpenKey", side_effect=OSError), \
             patch.object(apps.app_index, "get_system_map", return_value={"notepad": "notepad.exe"}):
            result = apps._open_application("notepad")

        startfile.assert_called_once_with("notepad.exe")
        self.assertIn("opened notepad", result.lower())


class AppNameMatchingTests(unittest.TestCase):
    def test_symbol_suffix_is_a_different_app(self):
        self.assertFalse(app_index.name_matches("notepad", "notepad++"))
        self.assertFalse(app_index.name_matches("notepad", "Notepad++"))

    def test_whole_name_and_vendor_prefix_still_match(self):
        self.assertTrue(app_index.name_matches("notepad", "Notepad"))
        self.assertTrue(app_index.name_matches("chrome", "google chrome"))

    def test_foreground_exe_does_not_look_like_the_shorter_name(self):
        exe = r"C:\Program Files\Notepad++\notepad++.exe"
        self.assertFalse(app_index.looks_like(exe, "notepad"))
        self.assertTrue(app_index.looks_like(exe, "notepad++"))


class YouTubeSearchTests(unittest.TestCase):
    def test_search_opens_encoded_results_url(self):
        with patch.object(apps.webbrowser, "open", return_value=True) as open_browser:
            result = apps._play_youtube("Daft Punk - One More Time")

        self.assertIn("YouTube search opened", result)
        url = open_browser.call_args.args[0]
        self.assertIn("search_query=Daft+Punk+-+One+More+Time", url)
        self.assertIn("Select a result to play it", result)

    def test_empty_query_does_not_open_browser(self):
        with patch.object(apps.webbrowser, "open") as open_browser:
            result = apps._play_youtube("  ")

        self.assertIn("provide something", result)
        open_browser.assert_not_called()

    def test_browser_failure_is_reported(self):
        with patch.object(apps.webbrowser, "open", return_value=False):
            result = apps._play_youtube("lofi")

        self.assertIn("couldn't open", result)

    def test_browser_exception_is_reported(self):
        with patch.object(apps.webbrowser, "open", side_effect=RuntimeError("browser error")):
            result = apps._play_youtube("lofi")

        self.assertIn("browser error", result)

    def test_dedicated_tool_is_registered(self):
        self.assertIsNotNone(get_tool("play_youtube"))

    def test_description_does_not_promise_playback(self):
        description = get_tool("play_youtube").schema['function']['description']

        self.assertIn('open the search results', description)
        self.assertNotIn('play a song or video', description)


class CloseApplicationSafetyTests(unittest.TestCase):
    def test_close_application_uses_exact_stem_and_protects_system_processes(self):
        terminated = []

        class FakeProc:
            def __init__(self, pid, name):
                self.info = {"pid": pid, "name": name}

            def terminate(self):
                terminated.append(self.info["name"])

        procs = [
            FakeProc(1, "svchost.exe"),
            FakeProc(2, "chromedriver.exe"),
            FakeProc(3, "chrome.exe"),
        ]
        with patch.object(apps.psutil, "process_iter", return_value=procs), \
             patch.object(apps.psutil, "wait_procs", return_value=([], [])):
            r_sub = apps._close_application("host")
            r_sys = apps._close_application("svchost")
            r_ok = apps._close_application("chrome")

        self.assertIn("No running processes", r_sub)
        self.assertIn("protected", r_sys.lower())
        self.assertEqual(terminated, ["chrome.exe"])
        self.assertIn("chrome.exe", r_ok)


if __name__ == "__main__":
    unittest.main()
