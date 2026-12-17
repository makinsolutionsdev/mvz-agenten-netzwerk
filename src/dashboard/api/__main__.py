"""Start: python -m src.dashboard.api  (uvicorn auf 0.0.0.0:8080, Einstellungen aus der Umgebung)."""

from __future__ import annotations

import uvicorn

from src.dashboard.api.app import create_app

HOST = "0.0.0.0"  # im Container; nach außen entscheidet Compose über den Port
PORT = 8080


def main() -> None:
    uvicorn.run(create_app(), host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
