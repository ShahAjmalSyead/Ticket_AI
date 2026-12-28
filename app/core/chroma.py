"""The connection to ChromaDB, the vector database. It is a folder on disk, set by CHROMA_PATH."""

import logging
import os
import threading
import time
from pathlib import Path

import chromadb
from chromadb.api import ClientAPI
from chromadb.config import Settings as ChromaSettings

from app.core.config import settings
from app.core.exceptions import VectorStoreError

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOCK_FILE = "in-use.lock"
LOCK_WAIT_SECONDS = 5.0  # after a reload the previous process may need a moment to stop


class ChromaFolder:
    """One persistent ChromaDB folder, opened on first use and locked for this process.

    ChromaDB keeps its search index in memory. A second process that writes to the same folder is not
    seen by the first one's searches, so only one process may use the folder at a time.
    """

    def __init__(self, path: str | Path, lock_wait_seconds: float = LOCK_WAIT_SECONDS):
        path = Path(path)
        self.path = path if path.is_absolute() else PROJECT_ROOT / path
        self.lock_wait_seconds = lock_wait_seconds
        self._client: ClientAPI | None = None
        self._lock_file = None
        self._opening = threading.Lock()

    def client(self) -> ClientAPI:
        with self._opening:  # requests run in several threads, and only the first may open the folder
            if self._client is None:
                try:
                    self.path.mkdir(parents=True, exist_ok=True)
                    self._lock()
                    self._client = chromadb.PersistentClient(
                        path=str(self.path), settings=ChromaSettings(anonymized_telemetry=False)
                    )
                except VectorStoreError:
                    raise
                except Exception as exc:
                    self._unlock()
                    logger.error("ChromaDB could not be opened: %s", type(exc).__name__)
                    raise VectorStoreError("The vector database could not be opened.") from exc
            return self._client

    def close(self) -> None:
        with self._opening:
            if self._client is not None:
                self._client.close()
                self._client = None
            self._unlock()

    def _lock(self) -> None:
        file = open(self.path / LOCK_FILE, "a+b")
        deadline = time.monotonic() + self.lock_wait_seconds
        while True:
            try:
                _lock_file(file)
                self._lock_file = file
                return
            except OSError:
                if time.monotonic() >= deadline:
                    file.close()
                    raise VectorStoreError(
                        "Another program is using the vector database. Stop the app or the script that is running."
                    ) from None
                time.sleep(0.2)

    def _unlock(self) -> None:
        if self._lock_file is not None:
            self._lock_file.close()  # the system releases the lock, also when the process crashes
            self._lock_file = None


if os.name == "nt":
    import msvcrt

    def _lock_file(file) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)

else:
    import fcntl

    def _lock_file(file) -> None:
        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


chroma = ChromaFolder(settings.chroma_path)
