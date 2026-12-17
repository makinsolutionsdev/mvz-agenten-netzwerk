"""Start: python -m src.dashboard.api  (uvicorn auf 0.0.0.0:8080, Einstellungen aus der Umgebung)."""

from __future__ import annotations

import uvicorn

from src.dashboard.api.app import create_app

HOST = "0.0.0.0"  # im Container; nach außen entscheidet Compose über den Port
PORT = 8080
# Offene SSE-Verbindungen enden nie von selbst. Ohne diese Frist wartet uvicorn beim Beenden auf sie
# (B16-3: Neustart dauerte 40 s). Nach der Frist bricht uvicorn die laufenden Anfragen ab.
SHUTDOWN_FRIST_S = 3


def run(host: str = HOST, port: int = PORT) -> None:
    uvicorn.run(
        create_app(), host=host, port=port, log_level="info", timeout_graceful_shutdown=SHUTDOWN_FRIST_S
    )


def main() -> None:
    run()


if __name__ == "__main__":
    main()
