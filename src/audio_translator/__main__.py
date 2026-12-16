"""Run the application: ``python -m audio_translator`` (listens on $PORT, default 8000)."""

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "audio_translator.app:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
    )


if __name__ == "__main__":
    main()
