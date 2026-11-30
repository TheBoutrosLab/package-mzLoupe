"""Add bounded progress reporting to pyfaidx's native index-building pass."""

from collections.abc import Callable
from io import BufferedReader, FileIO

from pyfaidx import Faidx


class ProteinIndexStream(BufferedReader):
    """Count actual source bytes without changing the lines consumed by pyfaidx."""

    entry_interval = 5_000
    byte_interval = 8 * 1024 * 1024

    def __init__(self, path: str, progress: Callable[[int, int], None]) -> None:
        """Open a read-only scan with batched byte and FASTA-header counters."""
        super().__init__(FileIO(path, "r"))
        self.progress = progress
        self.processed = 0
        self.entries = 0
        self.reported_bytes = 0

    def __next__(self) -> bytes:
        """Yield the original binary line and report every batch or eight MiB."""
        line = super().__next__()
        self.processed += len(line)
        header = line.startswith(b">")
        self.entries += int(header)
        entries_due = header and self.entries % self.entry_interval == 0
        bytes_due = self.processed - self.reported_bytes >= self.byte_interval
        if entries_due or bytes_due:
            self.progress(self.processed, self.entries)
            self.reported_bytes = self.processed
        return line


class ProteinFastaIndex(Faidx):
    """Retain pyfaidx parsing and validation while observing its source scan."""

    def __init__(
        self, path: str, index: str, progress: Callable[[int, int], None] | None = None
    ) -> None:
        """Build the staged index with an optional source-byte progress callback."""
        self.scan_progress = progress
        super().__init__(
            path,
            indexname=index,
            as_raw=True,
            strict_bounds=True,
            sequence_always_upper=True,
            duplicate_action="stop",
        )

    def build_index(self) -> None:
        """Instrument only index creation; leave normal indexed fetches unchanged.

        The temporary stream implements the standard binary-file interface. pyfaidx
        still builds and validates the index through its public build_index method.
        Restore its original file handle on every exit, including parsing failures.
        """
        if self.scan_progress is None:
            super().build_index()
            return
        original = self.file
        try:
            with ProteinIndexStream(self.filename, self.scan_progress) as stream:
                self.file = stream
                super().build_index()
                self.scan_progress(stream.processed, stream.entries)
        finally:
            self.file = original
