import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


from collections.abc import Callable, Iterator

import pytest
from livekit_server import LiveKitServer, find_binary


@pytest.fixture
def livekit_factory(tmp_path: Path) -> Iterator[Callable[..., LiveKitServer]]:
    """Start real LiveKit servers (PROJ-4); skipped without the binary."""
    binary = find_binary()
    if binary is None:
        pytest.skip(
            "LiveKit server binary missing: run scripts/fetch-livekit-server.sh "
            "(or set LIVEKIT_SERVER_BIN)"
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
