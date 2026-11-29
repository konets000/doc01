from __future__ import annotations

import socket
import struct
from dataclasses import dataclass
from pathlib import Path

from autotrade.config import Settings


@dataclass(frozen=True)
class ScanResult:
    outcome: str
    scanner_name: str
    scanner_version: str | None = None
    detail: str | None = None


class ClamAVScanner:
    """Minimal clamd INSTREAM client. A missing/unreachable scanner fails closed."""

    def __init__(self, host: str, port: int, timeout_seconds: float) -> None:
        self.host = host
        self.port = port
        self.timeout_seconds = timeout_seconds

    def scan(self, path: Path) -> ScanResult:
        try:
            with socket.create_connection(
                (self.host, self.port),
                timeout=self.timeout_seconds,
            ) as connection:
                connection.settimeout(self.timeout_seconds)
                connection.sendall(b"zINSTREAM\\0")
                with path.open("rb") as source:
                    while chunk := source.read(64 * 1024):
                        connection.sendall(struct.pack("!I", len(chunk)))
                        connection.sendall(chunk)
                connection.sendall(struct.pack("!I", 0))
                response = self._read_response(connection)
        except OSError as exc:
            return ScanResult(
                outcome="inconclusive",
                scanner_name="clamav",
                detail=f"Scanner unavailable: {type(exc).__name__}",
            )

        decoded = response.decode("utf-8", errors="replace").strip()
        if decoded.endswith(" OK"):
            return ScanResult(
                outcome="clean",
                scanner_name="clamav",
                detail="The malware scanner reported the object clean.",
            )
        if decoded.endswith(" FOUND"):
            return ScanResult(
                outcome="infected",
                scanner_name="clamav",
                detail=decoded[-300:],
            )
        return ScanResult(
            outcome="inconclusive",
            scanner_name="clamav",
            detail=decoded[-300:] or "Scanner returned an empty response.",
        )

    @staticmethod
    def _read_response(connection: socket.socket) -> bytes:
        response = bytearray()
        while len(response) < 4096:
            chunk = connection.recv(1024)
            if not chunk:
                break
            response.extend(chunk)
            if b"\\0" in chunk:
                break
        return bytes(response).split(b"\\0", 1)[0]


def scan_evidence_file(path: Path, settings: Settings) -> ScanResult | None:
    if settings.evidence_scan_mode == "disabled":
        return None
    scanner = ClamAVScanner(
        host=settings.clamav_host,
        port=settings.clamav_port,
        timeout_seconds=settings.clamav_timeout_seconds,
    )
    return scanner.scan(path)
