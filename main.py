"""Entry point of NYXPULL.

    python main.py            new interface (HTML, pywebview)
    python main.py --legacy   the classic CustomTkinter interface
"""

import sys

# Oldest Python version the application supports. Checked before anything
# else is imported, so an old interpreter gets a clear message instead of an
# import or syntax error from a dependency.
MIN_PYTHON = (3, 12)


def _check_python_version() -> None:
    """Exits with a readable message when Python is older than MIN_PYTHON."""
    if sys.version_info >= MIN_PYTHON:
        return
    required = ".".join(str(part) for part in MIN_PYTHON)
    current = ".".join(str(part) for part in sys.version_info[:3])
    message = (
        f"This application needs Python {required} or newer (found {current}).\n"
        "Download the latest version from https://www.python.org/downloads/"
    )
    print(message, file=sys.stderr)
    # Started without a console (e.g. pythonw.exe or a double-click), the
    # message above is invisible, so it is shown in a window as well.
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("Python version", message)
        root.destroy()
    except Exception:
        pass
    sys.exit(1)


_check_python_version()

import logging  # noqa: E402
import platform  # noqa: E402
import threading  # noqa: E402
from logging.handlers import TimedRotatingFileHandler  # noqa: E402

from core.config import LOG_DIR  # noqa: E402

logger = logging.getLogger(__name__)

# Format of every log line: time [LEVEL] module: message
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
# Log files rotate at midnight; this many daily files are kept, older ones are deleted.
LOG_BACKUP_DAYS = 14


class _StreamToLogger:
    """Redirects everything written to stdout/stderr into logging, line by line.

    This way the print() calls that still exist in other modules (ui.py,
    sound_notifier.py, etc.) and Tkinter callback errors (which print a
    traceback to stderr) also end up in the log files. Once all print() calls
    have been converted to a logger, this class can be removed.

    print() may send the text and the line ending in separate write() calls,
    so text is buffered until a complete line is available. Several threads
    can write at the same time, so access is guarded by a lock (RLock).
    """

    def __init__(self, target_logger: logging.Logger, level: int) -> None:
        self._logger = target_logger
        self._level = level
        self._buffer = ""
        self._lock = threading.RLock()

    def write(self, data: str) -> int:
        if not data:
            return 0
        with self._lock:
            self._buffer += data
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                line = line.rstrip("\r")
                if line.strip():
                    self._logger.log(self._level, line)
        return len(data)

    def flush(self) -> None:
        pass  # Some libraries call flush(); there is nothing to do.

    def isatty(self) -> bool:
        return False


def _log_uncaught(exc_type, exc_value, exc_tb) -> None:
    """Logs uncaught exceptions of the main thread as CRITICAL."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    logger.critical("Uncaught exception", exc_info=(exc_type, exc_value, exc_tb))


def _log_uncaught_in_thread(args: threading.ExceptHookArgs) -> None:
    """Logs uncaught exceptions in background threads (download workers, etc.)."""
    if args.exc_type is SystemExit:
        return
    thread_name = args.thread.name if args.thread else "?"
    logger.critical(
        "Uncaught exception in thread (%s)",
        thread_name,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )


def _setup_logging() -> None:
    """Sets up logging.

    logs/app.log   -> INFO and above: startup, download events, warnings, errors
    logs/error.log -> ERROR and above only (including tracebacks)

    If the log files can't be opened (permission problem, etc.), output goes
    to the console only; logging must never prevent the app from starting.
    """
    # If logging itself fails (e.g. disk full), Python tries to report it on
    # stderr. Since stderr is redirected into the logger below, this is turned
    # off to avoid an infinite loop.
    logging.raiseExceptions = False

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter(LOG_FORMAT)

    # Console output (to watch the log in a terminal during development). In a
    # windowless (--noconsole) .exe, sys.__stdout__ is None, so it is skipped.
    # Note: sys.__stdout__ is used, NOT sys.stdout; sys.stdout is redirected
    # to the logger below, and using it here would cause an infinite loop.
    if sys.__stdout__ is not None:
        console_handler = logging.StreamHandler(sys.__stdout__)
        console_handler.setFormatter(formatter)
        root.addHandler(console_handler)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)

        app_handler = TimedRotatingFileHandler(
            LOG_DIR / "app.log", when="midnight", backupCount=LOG_BACKUP_DAYS, encoding="utf-8"
        )
        app_handler.setFormatter(formatter)
        root.addHandler(app_handler)

        error_handler = TimedRotatingFileHandler(
            LOG_DIR / "error.log", when="midnight", backupCount=LOG_BACKUP_DAYS, encoding="utf-8"
        )
        error_handler.setLevel(logging.ERROR)
        error_handler.setFormatter(formatter)
        root.addHandler(error_handler)
    except OSError as exc:
        logger.warning("Could not create log files (harmless, logging to console only): %r", exc)

    # Also log print() and stderr output (see _StreamToLogger).
    sys.stdout = _StreamToLogger(logging.getLogger("stdout"), logging.INFO)
    sys.stderr = _StreamToLogger(logging.getLogger("stderr"), logging.ERROR)

    # Log uncaught exceptions (main thread and background threads).
    sys.excepthook = _log_uncaught
    threading.excepthook = _log_uncaught_in_thread


def main() -> None:
    """Starts the application."""
    _setup_logging()
    logger.info("Application started (Python %s, %s)", platform.python_version(), platform.platform())
    # Imported only now, after logging is set up, so messages logged while the
    # UI modules are being imported (e.g. "tkinterdnd2 not installed") aren't lost.
    if "--legacy" not in sys.argv[1:]:
        try:
            import webview  # noqa: F401
        except Exception as exc:  # pywebview missing or broken
            logger.error("New interface unavailable (pywebview: %r); opening the classic one", exc)
        else:
            from desktop.app import run_app

            run_app()
            logger.info("Application closed")
            return

    from legacy.ui import run_app as run_legacy_app

    run_legacy_app()
    logger.info("Application closed")


if __name__ == "__main__":
    main()
