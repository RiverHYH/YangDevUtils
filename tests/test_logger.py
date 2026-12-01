"""
Standard-library-only tests for the packaged logger module.

The module is loaded in isolation from its file so that the package's
plotting dependencies are not required.
"""
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = (
    Path(__file__).resolve().parents[1] / "src" / "YangDevUtils" / "logger.py"
)


def _load_logger():
    """Load logger.py in isolation, avoiding the package __init__."""
    spec = importlib.util.spec_from_file_location(
        "YangDevUtils_logger_isolated", MODULE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Logger


class LoggerTestCase(unittest.TestCase):
    """Isolates each test in a temporary working directory."""

    def setUp(self):
        self.logger_cls = _load_logger()
        self.tmp = tempfile.mkdtemp()
        self._saved_cwd = os.getcwd()
        self._saved_env = os.environ.pop("LOG_LEVEL", None)
        os.chdir(self.tmp)
        self.log_dir = os.path.join(self.tmp, "logs")
        self.report_dir = os.path.join(self.tmp, "reports")
        self.logger_cls.configure(
            log_dir=self.log_dir, report_dir=self.report_dir
        )

    def tearDown(self):
        os.chdir(self._saved_cwd)
        os.environ.pop("LOG_LEVEL", None)
        if self._saved_env is not None:
            os.environ["LOG_LEVEL"] = self._saved_env

    def _write_env(self, value):
        """Writes a .env file and forces threshold re-resolution."""
        with open(os.path.join(self.tmp, ".env"), "w", encoding="utf-8") as handle:
            handle.write("# test configuration\n")
            handle.write(f"LOG_LEVEL={value}\n")
        self.logger_cls._min_level = None

    def _single_file(self, directory, pattern):
        matches = sorted(Path(directory).glob(pattern))
        self.assertEqual(len(matches), 1, f"expected one file in {directory}")
        return matches[0].read_text(encoding="utf-8")

    def _log_files(self):
        return sorted(Path(self.log_dir).glob("*.log"))


class LoggerTests(LoggerTestCase):
    def test_configure_uses_directories(self):
        self.logger_cls.info("hello")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertIn("[INFO] hello", content)

    def test_deduplication_counts_repeats(self):
        self.logger_cls.info("repeat")
        self.logger_cls.info("repeat")
        self.logger_cls.error("boom")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertIn("[INFO] repeat*2", content)
        self.assertIn("[ERROR] boom", content)

    def test_report_uses_report_directory(self):
        self.logger_cls.report("evaluation summary")
        self.logger_cls.flush()
        content = self._single_file(self.report_dir, "*_report.log")
        self.assertIn("[REPORT]", content)
        self.assertIn("evaluation summary", content)

    def test_hook_stdout_custom_level(self):
        saved_out, saved_err = sys.stdout, sys.stderr
        try:
            self.logger_cls.hook_stdout(level="APP", suppress_progress=False)
            print("captured line")
        finally:
            sys.stdout, sys.stderr = saved_out, saved_err
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertIn("[APP] captured line", content)

    def test_hook_stdout_suppresses_progress(self):
        saved_out, saved_err = sys.stdout, sys.stderr
        try:
            self.logger_cls.hook_stdout(level="APP", suppress_progress=True)
            print("50%|#####   | 10/20 [00:01<00:01, 10.00it/s]")
            print("kept line")
        finally:
            sys.stdout, sys.stderr = saved_out, saved_err
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertNotIn("it/s", content)
        self.assertIn("[APP] kept line", content)


class LevelFilterTests(LoggerTestCase):
    def test_env_file_filters_lower_levels(self):
        self._write_env("INFO")
        self.logger_cls.debug("hidden debug")
        self.logger_cls.info("visible info")
        self.logger_cls.error("visible error")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertNotIn("hidden debug", content)
        self.assertIn("visible info", content)
        self.assertIn("visible error", content)

    def test_error_threshold_keeps_only_error_and_above(self):
        self._write_env("ERROR")
        self.logger_cls.debug("dropped debug")
        self.logger_cls.info("dropped info")
        self.logger_cls.error("kept error")
        self.logger_cls.critical("kept critical")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertNotIn("dropped debug", content)
        self.assertNotIn("dropped info", content)
        self.assertIn("kept error", content)
        self.assertIn("kept critical", content)

    def test_environment_variable_overrides_env_file(self):
        self._write_env("DEBUG")
        os.environ["LOG_LEVEL"] = "ERROR"
        self.logger_cls._min_level = None
        self.logger_cls.info("dropped info")
        self.logger_cls.error("kept error")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertNotIn("dropped info", content)
        self.assertIn("kept error", content)

    def test_configure_overrides_environment(self):
        os.environ["LOG_LEVEL"] = "DEBUG"
        self.logger_cls.configure(log_level="ERROR")
        self.logger_cls.info("dropped info")
        self.logger_cls.error("kept error")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertNotIn("dropped info", content)
        self.assertIn("kept error", content)

    def test_invalid_env_value_logs_everything(self):
        self._write_env("VERBOSE")
        self.logger_cls.debug("kept debug")
        self.logger_cls.info("kept info")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertIn("kept debug", content)
        self.assertIn("kept info", content)

    def test_quoted_env_value_is_accepted(self):
        self._write_env('"INFO"')
        self.logger_cls.debug("hidden debug")
        self.logger_cls.info("visible info")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertNotIn("hidden debug", content)
        self.assertIn("visible info", content)

    def test_custom_level_counts_as_info(self):
        self._write_env("INFO")
        self.logger_cls._write("YOLO", "custom tag kept")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertIn("custom tag kept", content)

    def test_custom_level_dropped_by_higher_threshold(self):
        self._write_env("ERROR")
        self.logger_cls._write("YOLO", "custom tag dropped")
        self.logger_cls.flush()
        self.assertEqual(self._log_files(), [])

    def test_warning_between_info_and_error(self):
        self._write_env("WARNING")
        self.logger_cls.debug("dropped debug")
        self.logger_cls.info("dropped info")
        self.logger_cls.warning("kept warning")
        self.logger_cls.error("kept error")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertNotIn("dropped debug", content)
        self.assertNotIn("dropped info", content)
        self.assertIn("[WARNING] kept warning", content)
        self.assertIn("kept error", content)

    def test_warning_recorded_at_info_threshold(self):
        self._write_env("INFO")
        self.logger_cls.warning("kept warning")
        self.logger_cls.flush()
        content = self._single_file(self.log_dir, "*.log")
        self.assertIn("[WARNING] kept warning", content)

    def test_report_is_not_level_filtered(self):
        self._write_env("CRITICAL")
        self.logger_cls.report("must survive")
        self.logger_cls.flush()
        content = self._single_file(self.report_dir, "*_report.log")
        self.assertIn("must survive", content)


if __name__ == "__main__":
    unittest.main()
