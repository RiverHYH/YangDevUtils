import atexit
import os
import sys
import threading
import time
from datetime import datetime, timezone
import traceback


class Logger:
    
    LOG_DIR = "logs"# Set Default Directory
    REPORT_DIR = "reports" #Set Default Directory

    # Standard severity ordering
    LEVELS = {
        "DEBUG": 10,
        "INFO": 20,
        "WARNING": 30,
        "ERROR": 40,
        "CRITICAL": 50,
    }
    ENV_KEY = "LOG_LEVEL"
    CUSTOM_LEVEL_VALUE = 20  # Unknown tags, such as YOLO, count as INFO
    _env_file = ".env"
    _min_level = None

    # 5-second aggregation buffer states
    _buffer = {}          # Operational logs schema: {(level, message): count}
    _report_buffer = []   # Reports schema: [(timestamp, report_dir, message)]
    
    _lock = threading.Lock()
    _flush_interval = 5.0
    _worker_started = False

    @classmethod
    def configure(cls, log_dir=None, report_dir=None, log_level=None, env_file=None):
        """
        Overrides the default output directories, level threshold and .env path.
        Args:
            log_dir (str, optional): Directory for operational logs. Unchanged when None.
            report_dir (str, optional): Directory for evaluation reports. Unchanged when None.
            log_level (str, optional): Explicit minimum level. Overrides LOG_LEVEL from the environment and .env.
            env_file (str, optional): Path to the .env file. Relative paths resolve from the working directory.
        """
        if log_dir is not None:
            cls.LOG_DIR = log_dir
        if report_dir is not None:
            cls.REPORT_DIR = report_dir
        if env_file is not None:
            cls._env_file = env_file
        if log_level is not None:
            parsed = cls._parse_level(log_level)
            if parsed is None:
                cls._warn(
                    f"Invalid log_level={log_level!r}; ignored. "
                    f"Valid values: {', '.join(cls.LEVELS)}"
                )
            else:
                cls._min_level = parsed

    @classmethod
    def _level_value(cls, level):
        """
        Returns the numeric severity of a level name.
        """
        return cls.LEVELS.get(str(level).upper(), cls.CUSTOM_LEVEL_VALUE)

    @classmethod
    def _parse_level(cls, raw):
        """
        Validates a configured level name, returning its severity or None.
        """
        if raw is None:
            return None
        name = raw.strip().strip("'\"").strip().upper()
        return cls.LEVELS.get(name)

    @classmethod
    def _read_env_level(cls):
        """
        Resolves LOG_LEVEL from the process environment or a .env file.
        The .env file is parsed as plain KEY=VALUE lines, so no third-party
        dependency is introduced. Environment variables take precedence.
        """
        raw = os.environ.get(cls.ENV_KEY)

        if raw is None:
            env_path = (
                cls._env_file
                if os.path.isabs(cls._env_file)
                else os.path.join(os.getcwd(), cls._env_file)
            )
            if os.path.isfile(env_path):
                try:
                    with open(env_path, "r", encoding="utf-8") as handle:
                        for line in handle:
                            line = line.strip()
                            if not line or line.startswith("#") or "=" not in line:
                                continue
                            key, value = line.split("=", 1)
                            if key.strip().upper() == cls.ENV_KEY:
                                raw = value.strip()
                                if " #" in raw:
                                    raw = raw.split(" #", 1)[0].strip()
                                break
                except OSError as exc:
                    cls._warn(f"Could not read {env_path}: {exc}")

        parsed = cls._parse_level(raw)
        if raw is not None and parsed is None:
            cls._warn(
                f"Invalid {cls.ENV_KEY}={raw!r}; logging all levels. "
                f"Valid values: {', '.join(cls.LEVELS)}"
            )
        return parsed

    @classmethod
    def _threshold(cls):
        """
        Returns the cached minimum severity, resolving it once on first use.
        """
        if cls._min_level is None:
            with cls._lock:
                if cls._min_level is None:
                    resolved = cls._read_env_level()
                    cls._min_level = 0 if resolved is None else resolved
        return cls._min_level

    @classmethod
    def _start_worker(cls):
        if cls._worker_started:
            return

        cls._worker_started = True

        # Guarantee a final flush on orderly interpreter shutdown, so entries
        # buffered after the last window frame are never lost
        atexit.register(cls.flush)

        def worker():
            while True:
                # Sleep for the designated window block before flushing cached lines
                time.sleep(cls._flush_interval)
                cls.flush()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

    @classmethod
    def _get_log_path(cls):
        """
        Returns the log file path for writing log messages.
        """
        os.makedirs(cls.LOG_DIR, exist_ok=True)
        utc_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return os.path.join(cls.LOG_DIR, f"{utc_date}.log")

    @classmethod
    def _get_report_path(cls, report_dir=None):
        target_dir = report_dir if report_dir else cls.REPORT_DIR
        os.makedirs(target_dir, exist_ok=True)
        utc_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return os.path.join(target_dir, f"{utc_date}_report.log")

    @classmethod
    def _write(cls, level: str, message: str):
        # Suppress entries before they enter the aggregation buffer, so
        # discarded levels neither start the worker nor inflate counts
        if cls._level_value(level) < cls._threshold():
            return None

        cls._start_worker()

        # Deduplicate and count occurrences across the current 5-second window frame
        with cls._lock:
            key = (level, message)
            if key not in cls._buffer:
                cls._buffer[key] = 0
            cls._buffer[key] += 1
            
        return cls._get_log_path()

    @classmethod
    def report(cls, message: str, report_dir = None):
        """
        Asynchronously buffers and writes evaluation reports to designated directory.
        Args:
            message (str): Report content.
            report_dir (str, optional): Target directory for the report. Defaults to None (uses default report directory).
        """
        cls._start_worker()
        target_dir = report_dir if report_dir else cls.REPORT_DIR
        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")#Messages are reorded in Exact Time under UTC

        with cls._lock:
            cls._report_buffer.append((timestamp, target_dir, message))

        return cls._get_report_path(target_dir)

    @staticmethod
    def _warn(message):
        """
        Writes a warning to the real stderr, which survives stdout hooking.
        """
        try:
            sys.__stderr__.write(f"[WARN] {message}\n")
        except Exception:
            pass

    @classmethod
    def flush(cls):
        """
        Gathers all compiled logs and reports from memory buffers and 
        commits them cleanly to physical storage files.
        """
        with cls._lock:
            if not cls._buffer and not cls._report_buffer:
                return
            
            # Deep-copy and release memory buffers immediately
            active_snapshots = cls._buffer
            active_reports = cls._report_buffer
            cls._buffer = {}
            cls._report_buffer = []

        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")

        # ---------------------------------------------------------
        # 1. Flush Operational Logs
        # ---------------------------------------------------------
        if active_snapshots:
            log_path = cls._get_log_path()
            entries = []
            for (level, message), count in active_snapshots.items():
                if count > 1:
                    entry = f"[{timestamp}] [{level}] {message}*{count}\n"
                else:
                    entry = f"[{timestamp}] [{level}] {message}\n"
                entries.append(entry)

            try:
                with open(log_path, "a", encoding="utf-8") as f:
                    f.writelines(entries)
            except Exception as exc:
                cls._warn(f"Failed to write to {log_path}: {exc}")

        # ---------------------------------------------------------
        # 2. Flush Evaluation Reports (Grouped by target directory)
        # ---------------------------------------------------------
        if active_reports:
            reports_by_dir = {}
            for ts, r_dir, msg in active_reports:
                if r_dir not in reports_by_dir:
                    reports_by_dir[r_dir] = []
                
                report_entry = f"[{ts}] [REPORT]\n{msg}\n\n"
                reports_by_dir[r_dir].append(report_entry)

            for r_dir, entries in reports_by_dir.items():
                report_path = cls._get_report_path(r_dir)
                try:
                    with open(report_path, "a", encoding="utf-8") as f:
                        f.writelines(entries)
                except Exception as exc:
                    cls._warn(f"Failed to write to {report_path}: {exc}")

    @classmethod
    def info(cls, message: str):
        """
        Tag Log Message as INFO
        """
        return cls._write("INFO", message)

    @classmethod
    def debug(cls, message: str):
        """
        Tag Log Message as DEBUG
        """
        return cls._write("DEBUG", message)

    @classmethod
    def warning(cls, message: str):
        """
        Tag Log Message as WARNING
        """
        return cls._write("WARNING", message)

    @classmethod
    def error(cls, message: str):
        """
        Tag Log Message as ERROR
        """
        return cls._write("ERROR", message)
    
    @classmethod
    def critical(cls, message: str):
        """
        Tag Log Message as CRITICAL
        """
        return cls._write("CRITICAL", message)

    @classmethod
    def hook_interruption(cls):
        """
        Hooks the KeyboardInterrupt exception to flush logs and reports on process exit.
        """
        def handle_exception(exc_type, exc_value, exc_traceback):
            if issubclass(exc_type, KeyboardInterrupt):
                cls._write("ERROR", "KeyboardInterrupt detected — process aborted by user")
            else:
                fmt_traceback = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
                cls.critical(f"Unhandled Exception:\n{fmt_traceback}")

            # Force an immediate flush of operational logs AND pending reports on process exit
            cls.flush() 
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
        
        sys.excepthook = handle_exception

    @classmethod
    def hook_stdout(cls, level="YOLO", suppress_progress=True):
        """
        Hooks the standard output and error streams and forwards them to the log.
        Args:
            level (str, optional): Tag applied to captured lines. Defaults to "YOLO" for backward compatibility.
            suppress_progress (bool, optional): Drop progress-bar style output. Defaults to True.
        """
        cls._start_worker()

        class StreamHook:
            def write(self, text):
                if "\r" in text:
                    return
                
                cleaned_text = text.strip()
                if not cleaned_text:
                    return

                if suppress_progress and "%" in cleaned_text and ("|" in cleaned_text or "it/s" in cleaned_text or "fps" in cleaned_text):
                    return

                cls._write(level, cleaned_text)

            def flush(self):
                pass
                
        sys.stdout = StreamHook()
        sys.stderr = StreamHook()