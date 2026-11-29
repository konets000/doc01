from __future__ import annotations

import os
import re
from pathlib import Path
from typing import BinaryIO, Protocol
from uuid import uuid4


_OBJECT_KEY_PATTERN = re.compile(r"^[a-f0-9]{32}$")


class EvidenceStorage(Protocol):
    """Storage contract; object keys are opaque identifiers, never user paths."""

    def new_object_key(self) -> str: ...

    def quarantine_path(self, object_key: str) -> Path: ...

    def object_path(self, object_key: str) -> Path: ...

    def create_quarantine_file(self, object_key: str) -> BinaryIO: ...

    def promote(self, object_key: str) -> Path: ...

    def resolve_available(self, object_key: str) -> Path: ...

    def delete(self, object_key: str) -> None: ...


class LocalEvidenceStorage:
    """Private local filesystem adapter with separate quarantine and object namespaces."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.quarantine_dir = self.root / "quarantine"
        self.objects_dir = self.root / "objects"
        self.quarantine_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.objects_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.root, 0o700)
            os.chmod(self.quarantine_dir, 0o700)
            os.chmod(self.objects_dir, 0o700)
        except OSError:
            # Permissions may be controlled by the container volume owner.
            pass

    @staticmethod
    def new_object_key() -> str:
        return uuid4().hex

    @staticmethod
    def _validate_key(object_key: str) -> None:
        if not _OBJECT_KEY_PATTERN.fullmatch(object_key):
            raise ValueError("Invalid evidence object key.")

    def quarantine_path(self, object_key: str) -> Path:
        self._validate_key(object_key)
        return self.quarantine_dir / f"{object_key}.blob"

    def object_path(self, object_key: str) -> Path:
        self._validate_key(object_key)
        return self.objects_dir / f"{object_key}.blob"

    def create_quarantine_file(self, object_key: str) -> BinaryIO:
        path = self.quarantine_path(object_key)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        return os.fdopen(descriptor, "wb")

    def promote(self, object_key: str) -> Path:
        source = self.quarantine_path(object_key)
        destination = self.object_path(object_key)
        if not source.is_file():
            raise FileNotFoundError("Quarantined evidence object does not exist.")
        if destination.exists():
            raise FileExistsError("Evidence object already exists.")
        os.replace(source, destination)
        try:
            os.chmod(destination, 0o600)
        except OSError:
            pass
        return destination

    def resolve_available(self, object_key: str) -> Path:
        path = self.object_path(object_key)
        if not path.is_file():
            raise FileNotFoundError("Evidence object is unavailable in private storage.")
        return path

    def delete(self, object_key: str) -> None:
        for path in (self.quarantine_path(object_key), self.object_path(object_key)):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def detect_evidence_media_type(prefix: bytes) -> str:
    if prefix.startswith(b"%PDF-"):
        return "application/pdf"
    if prefix.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if prefix.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("Unsupported evidence format. Upload a PDF, JPEG, PNG or WebP file.")


def sanitize_original_filename(filename: str | None) -> str:
    supplied = (filename or "evidence").replace("\\", "/").split("/")[-1]
    cleaned = "".join(
        character for character in supplied
        if character.isprintable() and character not in {'"', "'", ";", "\\", "/"}
    ).strip()
    if not cleaned:
        cleaned = "evidence"
    return cleaned[:180]
