"""Describe byte-based progress across protein indexing and metadata validation."""

from collections.abc import Callable


class ProteinDatabaseProgress:
    """Keep per-phase counters separate from the project's overall progress range."""

    entry_interval = 5_000
    byte_interval = 8 * 1024 * 1024

    def __init__(self, size: int, progress: Callable[[str, float], None] | None) -> None:
        """Record the source size and optional recipient without retaining sequence data."""
        self.size = size
        self.progress = progress
        self.reported_bytes = 0

    def scan(self, processed: int, entries: int) -> None:
        """Report the initial pyfaidx scan in the first half of protein preparation."""
        self.report("Indexing protein FASTA", processed, f"{entries:,} entries read", 0, 0.5)

    def validate(self, processed: int, entries: int, total: int) -> None:
        """Report completed records by their end offsets, not backward header seeks."""
        if (
            entries == 0
            or entries == total
            or entries % self.entry_interval == 0
            or processed - self.reported_bytes >= self.byte_interval
        ):
            self.report(
                "Validating protein database",
                processed,
                f"{entries:,}/{total:,} proteins",
                0.5,
                0.49,
            )
            self.reported_bytes = processed

    def report(self, phase: str, processed: int, count: str, start: float, span: float) -> None:
        """Clamp byte fractions, including a final record without a trailing newline."""
        if self.progress is None:
            return
        processed = min(self.size, max(0, processed))
        fraction = processed / self.size if self.size else 0
        size = f"{processed / 1024**2:,.1f}/{self.size / 1024**2:,.1f} MiB"
        self.progress(f"{phase}: {count} · {size} ({fraction:.0%})", start + span * fraction)

    def saving(self) -> None:
        """Keep transaction commit visible without declaring successful indexing early."""
        if self.progress is not None:
            self.progress("Saving protein database metadata", 0.99)

    def complete(self) -> None:
        """Finish only after the transaction commits and the staged index is in place."""
        if self.progress is not None:
            self.progress("Protein database indexed", 1)
