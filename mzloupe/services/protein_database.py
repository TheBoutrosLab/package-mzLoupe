"""Prepare FASTA offsets and searchable metadata without storing sequence bodies."""

from collections.abc import Callable
from pathlib import Path
import sqlite3
from typing import Any

from pyfaidx import Faidx, FastaIndexingError

from mzloupe.readers.protein_fasta import ProteinFasta
from mzloupe.readers.protein_index import ProteinFastaIndex
from mzloupe.services.psm_proteins import PsmProteinIndex
from mzloupe.services.protein_progress import ProteinDatabaseProgress
from mzloupe.storage.catalog import ProjectCatalog


class ProteinDatabase:
    """Resolve exact FASTA identifiers and unambiguous compact UniProt accessions."""

    def __init__(self, catalog: ProjectCatalog) -> None:
        """Keep accession metadata in SQLite and the faidx index beside the catalog."""
        self.catalog = catalog
        self.index = Path(catalog.path).parent / ProteinFasta.index_name

    def replace(
        self, path: str | None, progress: Callable[[str, float], None] | None = None
    ) -> None:
        """Prepare an index and import metadata, retaining at most one protein body.

        Only preparation builds indexes. Duplicate identifiers and inconsistent FASTA
        wrapping are rejected, since either would make random access ambiguous. Work
        stays in a staged revision; a failed import leaves the active revision intact.
        """
        if path and Path(path).suffix.lower() in {".gz", ".bgz", ".bz2", ".zip"}:
            raise ValueError("Use an uncompressed protein FASTA")
        report = ProteinDatabaseProgress(Path(path).stat().st_size if path else 0, progress)
        pending = self.index.with_suffix(".fai.pending")
        pending.unlink(missing_ok=True)
        try:
            with self.catalog.connect() as connection:
                connection.execute("DELETE FROM proteins")
                if path:
                    report.scan(0, 0)
                    with ProteinFastaIndex(
                        path,
                        str(pending),
                        progress=report.scan if progress is not None else None,
                    ) as reader:
                        self.import_metadata(connection, reader, report)
                    report.saving()
            if path:
                pending.replace(self.index)
                report.complete()
            else:
                self.index.unlink(missing_ok=True)
        except (FastaIndexingError, ValueError) as error:
            raise ValueError(f"Cannot index protein FASTA: {error}") from error
        finally:
            pending.unlink(missing_ok=True)

    def import_metadata(
        self, connection: sqlite3.Connection, reader: Faidx, report: ProteinDatabaseProgress
    ) -> None:
        """Validate indexed entries with batched progress and retain only lookup metadata."""
        total = len(reader.index)
        report.validate(0, 0, total)
        for number, (accession, record) in enumerate(reader.index.items(), start=1):
            sequence = str(reader.fetch(accession, 1, record.rlen)).rstrip("*")
            self.validate_sequence(accession, sequence)
            header = reader.get_long_name(accession).split(maxsplit=1)
            description = header[1] if len(header) == 2 else ""
            connection.execute(
                "INSERT INTO proteins VALUES (?,?,?)",
                (accession, description, len(sequence)),
            )
            connection.executemany(
                "INSERT OR IGNORE INTO protein_aliases VALUES (?,?)",
                [(alias, accession) for alias in (accession, PsmProteinIndex.compact(accession))],
            )
            report.validate(record.bend, number, total)

    @staticmethod
    def validate_sequence(accession: str, sequence: str) -> None:
        """Accept amino-acid letters and internal stops; omit terminal stop markers."""
        if (
            not accession
            or not sequence
            or not sequence.isascii()
            or not sequence.replace("*", "").isalpha()
        ):
            raise ValueError("Protein FASTA contains an empty identifier or invalid sequence")

    def resolve(self, accession: str) -> list[dict[str, Any]]:
        """Prefer an exact identifier; otherwise retain every matching alias candidate."""
        exact = self.catalog.rows("SELECT * FROM proteins WHERE accession=?", (accession,))
        if exact:
            return exact
        return self.catalog.rows(
            "SELECT p.* FROM proteins p JOIN protein_aliases a ON a.accession=p.accession "
            "WHERE a.alias=? ORDER BY p.accession",
            (PsmProteinIndex.compact(accession),),
        )

    def aliases(self, accession: str) -> list[str]:
        """Return lookup labels that resolve to one selected FASTA entry."""
        rows = self.catalog.rows(
            "SELECT alias FROM protein_aliases WHERE accession=? ORDER BY alias", (accession,)
        )
        return [row["alias"] for row in rows]
