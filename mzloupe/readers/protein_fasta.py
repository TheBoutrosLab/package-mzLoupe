"""Read individual protein sequences through a prepared, read-only FASTA index."""

from pathlib import Path

from pyfaidx import Faidx, FetchError

from mzloupe.services.project_cache import ProjectCache


class ProteinFasta:
    """Own one lazy pyfaidx reader for an active project revision.

    The runtime serializes requests with metadata_lock and closes this reader before
    replacing or removing its revision. Sequence bodies remain in the original FASTA;
    only index records are retained in memory between requests.
    """

    index_name = "proteins.fai"

    def __init__(self, signature: list[str | int], workspace: Path) -> None:
        """Remember the prepared source fingerprint without opening its sequence data."""
        self.signature = signature
        self.path = str(signature[0])
        self.index = workspace / self.index_name
        try:
            self.index_signature = ProjectCache.signature(str(self.index))
        except OSError as error:
            raise ValueError("Protein FASTA index is missing. Open the project again.") from error
        self.reader: Faidx | None = None

    def validate(self) -> None:
        """Reject changed or missing source/index files instead of rebuilding on a request."""
        try:
            valid = (
                ProjectCache.signature(self.path) == self.signature
                and ProjectCache.signature(str(self.index)) == self.index_signature
            )
        except OSError:
            valid = False
        if not valid:
            self.close()
            raise ValueError(
                "Protein FASTA or its index changed. Open the project again to prepare it."
            )

    def sequence(self, accession: str, length: int) -> str:
        """Fetch one protein using pyfaidx's one-based, inclusive coordinates."""
        self.validate()
        try:
            if self.reader is None:
                self.reader = Faidx(
                    self.path,
                    indexname=str(self.index),
                    as_raw=True,
                    strict_bounds=True,
                    sequence_always_upper=True,
                    build_index=False,
                    rebuild=False,
                )
            sequence = str(self.reader.fetch(accession, 1, length))
        except (OSError, KeyError, FetchError, ValueError) as error:
            self.close()
            raise ValueError(
                "Cannot read the protein FASTA index. Open the project again."
            ) from error
        self.validate()  # Also catch an input changed while its sequence was being read.
        if len(sequence) != length:
            raise ValueError("Protein FASTA length differs from its prepared metadata")
        return sequence

    def close(self) -> None:
        """Release the open source handle before its project revision is discarded."""
        if self.reader is not None:
            self.reader.close()
            self.reader = None
