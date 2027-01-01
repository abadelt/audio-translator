import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


import shutil
import subprocess
from collections.abc import Callable, Iterator

import pytest
from livekit_server import LiveKitServer, find_binary

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"


@pytest.fixture(scope="session")
def frontend_built() -> Path:
    """Build the Listener page once if it is missing (fresh checkout, PROJ-4).

    `frontend/dist` is not in git, and the check `test` runs before `build`.
    Tests that start delivery need the built page because the preflight checks for it.
    """
    dist = FRONTEND_DIR / "dist"
    if not (dist / "index.html").is_file():
        npm = shutil.which("npm")
        if npm is None:
            pytest.fail("npm not found: cannot build the Listener page for the tests")
        if not (FRONTEND_DIR / "node_modules").is_dir():
            subprocess.run([npm, "--prefix", str(FRONTEND_DIR), "ci"], check=True)
        subprocess.run([npm, "--prefix", str(FRONTEND_DIR), "run", "build"], check=True)
    assert (dist / "index.html").is_file(), "Listener page build did not produce index.html"
    return dist


@pytest.fixture
def livekit_factory(tmp_path: Path) -> Iterator[Callable[..., LiveKitServer]]:
    """Start real LiveKit servers (PROJ-4); skipped without the binary."""
    binary = find_binary()
    if binary is None:
        pytest.skip(
            "LiveKit server binary missing: run scripts/fetch-livekit-server.sh "
            "(macOS: brew install livekit; or set LIVEKIT_SERVER_BIN)"
        )
    servers: list[LiveKitServer] = []

    def make(*, dev_keys: bool = True, start: bool = True) -> LiveKitServer:
        server = LiveKitServer(binary, tmp_path, dev_keys=dev_keys)
        servers.append(server)
        if start:
            server.start()
        return server

    yield make
    for server in servers:
        server.stop()


@pytest.fixture
def livekit(livekit_factory: Callable[..., LiveKitServer]) -> LiveKitServer:
    return livekit_factory()


@pytest.fixture
async def mistral_sim(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """The simulated Mistral service in this event loop (PROJ-6, AK-38), key and address set."""
    from audio_translator.mistral_sim import SIM_KEY, MistralSim

    sim = MistralSim(
        tracks=[("en", REPO_ROOT / "samples/mistral-en/speech-en.wav",
                 REPO_ROOT / "samples/mistral-en/script.yaml")],
        wordlist=REPO_ROOT / "samples/wordlist-de-en.yaml",
    )  # fmt: skip
    url = await sim.start()
    monkeypatch.setenv("AT_MISTRAL_ENDPOINT", url)
    monkeypatch.setenv("MISTRAL_API_KEY", SIM_KEY)
    yield sim
    await sim.stop()
