import sys
import os
import logging
from pathlib import Path

# make `passport` importable when running from generate-db/ (no install step)
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.server import app  # noqa: E402


def _host() -> str:
    return os.environ.get("PASSPORT_HOST", "127.0.0.1")


def _port() -> int:
    return int(os.environ.get("PASSPORT_PORT", os.environ.get("PORT", "8000")))


def main() -> None:
    import uvicorn
    # generate-db/.env (git-ignored): pre-configured Spur endpoint + model; the teammate
    # pastes their key there. Real env vars still win over the file.
    try:
        from dotenv import load_dotenv
    except ImportError:
        pass
    else:
        load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    uvicorn.run("app.server:app", host=_host(), port=_port(), reload=False)


if __name__ == "__main__":
    main()


__all__ = ["app", "main"]
