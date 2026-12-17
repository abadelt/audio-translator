"""Entry point: ``audio-translator`` (web app) or ``audio-translator session --config …``."""

import sys

from audio_translator.cli import main as cli_main


def main() -> None:
    sys.exit(cli_main())


if __name__ == "__main__":
    main()
