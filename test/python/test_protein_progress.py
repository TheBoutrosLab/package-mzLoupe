"""Check visible, byte-based FASTA progress without weakening atomic preparation."""

from pathlib import Path

import pytest

from mzloupe.models import ProjectInput
from mzloupe.readers.protein_index import ProteinIndexStream
from mzloupe.services.preparation import ProjectPreparer
from mzloupe.services.protein_database import ProteinDatabase
from mzloupe.services.protein_progress import ProteinDatabaseProgress
from mzloupe.storage.catalog import ProjectCatalog
from test.python.protein_coverage_fixtures import write_protein_project


def write_many_proteins(path: Path, *, invalid: bool = False) -> None:
    """Make the last entry disproportionately large, with UTF-8 headers and CRLF."""
    with path.open("wb") as stream:
        for index in range(5_000):
            stream.write(f">P{index} protéin\r\nMPEP\r\n".encode())
        stream.write(b">last\r\n" + (b"1234" if invalid else b"A" * 30_000))


def test_progress_uses_bytes_for_both_passes_and_finishes_after_commit(tmp_path: Path) -> None:
    """Entry counts alone must not treat a large final protein as already processed."""
    path = tmp_path / "proteins.fasta"
    write_many_proteins(path)
    catalog = ProjectCatalog(tmp_path / "catalog.sqlite")
    catalog.create()
    database = ProteinDatabase(catalog)
    messages = []

    def progress(message: str, fraction: float) -> None:
        """Observe batch visibility and verify that completion means published artifacts."""
        messages.append((message, fraction))
        if "5,000/5,001 proteins" in message:
            # A separate connection sees no partially imported metadata.
            assert catalog.rows("SELECT count(*) AS n FROM proteins")[0]["n"] == 0
        if message == "Protein database indexed":
            assert database.index.is_file()
            assert catalog.rows("SELECT count(*) AS n FROM proteins")[0]["n"] == 5_001

    database.replace(str(path), progress=progress)
    fractions = [fraction for _, fraction in messages]
    assert fractions == sorted(fractions)
    assert fractions[0] == 0 and fractions[-1] == 1
    assert len(messages) == 8  # Initial, batched, final, commit, and completion states.
    scan = next(item for item in messages if "5,000 entries read" in item[0])
    validation = next(item for item in messages if "5,000/5,001 proteins" in item[0])
    source = path.read_bytes()
    scan_offset = source.index(b"MPEP", source.index(b">P4999 "))
    validation_offset = source.index(b">last")
    assert scan[1] == pytest.approx(0.5 * scan_offset / len(source))
    assert validation[1] == pytest.approx(0.5 + 0.49 * validation_offset / len(source))
    assert validation[1] < 0.95
    assert "MiB" in validation[0]
    assert messages[-2] == ("Saving protein database metadata", 0.99)
    # The missing final newline must not let a pyfaidx end offset exceed 100%.
    assert all(0 <= fraction <= 1 for fraction in fractions)


def test_byte_batches_report_progress_before_thousands_of_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A long single protein still advances during the native index-building scan."""
    monkeypatch.setattr(ProteinIndexStream, "byte_interval", 256)
    monkeypatch.setattr(ProteinDatabaseProgress, "byte_interval", 256)
    path = tmp_path / "large-protein.fasta"
    path.write_bytes(b">single\n" + (b"A" * 64 + b"\n") * 24)
    catalog = ProjectCatalog(tmp_path / "catalog.sqlite")
    catalog.create()
    messages = []
    ProteinDatabase(catalog).replace(
        str(path), progress=lambda text, value: messages.append((text, value))
    )
    scans = [value for text, value in messages if text.startswith("Indexing protein FASTA")]
    assert len(scans) > 3
    assert all(0 <= value <= 0.5 for value in scans)
    assert scans == sorted(scans)
    assert messages[-1] == ("Protein database indexed", 1)


def test_failed_validation_never_reports_success_or_replaces_active_index(tmp_path: Path) -> None:
    """Progress updates must retain the existing all-or-nothing catalog transaction."""
    path = tmp_path / "original.fasta"
    path.write_text(">original\nMPEPTIDE\n")
    catalog = ProjectCatalog(tmp_path / "catalog.sqlite")
    catalog.create()
    database = ProteinDatabase(catalog)
    database.replace(str(path))
    original_index = database.index.read_bytes()
    broken = tmp_path / "broken.fasta"
    write_many_proteins(broken, invalid=True)
    messages = []
    with pytest.raises(ValueError, match="invalid sequence"):
        database.replace(str(broken), progress=lambda text, value: messages.append((text, value)))
    assert any("5,000/5,001 proteins" in text for text, _ in messages)
    assert all(value < 1 for _, value in messages)
    assert not any(text == "Protein database indexed" for text, _ in messages)
    assert database.index.read_bytes() == original_index
    assert catalog.rows("SELECT accession FROM proteins") == [{"accession": "original"}]
    assert not (tmp_path / "proteins.fai.pending").exists()


def test_preparer_maps_protein_progress_below_project_completion(tmp_path: Path) -> None:
    """The production callback must expose both FASTA phases without marking ready."""
    manifest = write_protein_project(tmp_path / "data")
    workspace = tmp_path / "revision"
    workspace.mkdir()
    messages = []
    ProjectPreparer(workspace).prepare(
        ProjectInput.load(manifest),
        progress=lambda text, value: messages.append((text, value)),
    )
    protein = [(text, value) for text, value in messages if value >= 0.96]
    assert protein[0][0].startswith("Indexing protein FASTA")
    assert any(text.startswith("Validating protein database") for text, _ in protein)
    assert all(0.96 <= value <= 0.99 for _, value in protein)
    assert protein[-1] == ("Protein database indexed", 0.99)
