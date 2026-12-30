"""Entry point: ``audio-translator`` (web app) or ``audio-translator session --config …``."""

import contextlib
import logging
import os
import sys

from audio_translator.cli import main as cli_main


def _exit(code: int) -> None:
    """End the process with ``code``.

    Once LiveKit's native library (``livekit.rtc``) is loaded, the normal interpreter
    shutdown can abort with a Rust panic (exit 134) while the library cleans up in its
    ``atexit`` hook and its worker threads still call back into Python. All our work is done
    at this point (report printed, Records written, connections closed), so after flushing
    output and logs the process ends right away without that cleanup.
    """
    if "livekit.rtc" not in sys.modules:
        sys.exit(code)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):  # a closed pipe must not change the exit code
            stream.flush()
    logging.shutdown()
    os._exit(code)


def main() -> None:
    _exit(cli_main())


if __name__ == "__main__":
    main()
