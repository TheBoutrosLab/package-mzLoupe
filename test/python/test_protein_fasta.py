"""Verify indexed sequence retrieval, immutable artifacts, and reader lifecycle."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from mzloupe.app import create_app
from mzloupe.readers.protein_fasta import ProteinFasta
from mzloupe.services.project_cache import ProjectCache
from mzloupe.services.protein_database import ProteinDatabase
from mzloupe.storage.catalog import ProjectCatalog
from test.python.protein_coverage_fixtures import PROTEIN_A, write_protein_project
from test.python.psm_fixtures import wait_for_project
from test.python.test_protein_coverage import CoverageSession, coverage_session


def coverage_url(base: str, psm: dict) -> str:
    """Address the selected PSM's sequence endpoint."""
    return base + f'/psms/{psm["id"]}/coverage'


def test_sequences_remain_in_fasta_and_reader_is_reused(coverage_session: CoverageSession) -> None:
    """Choices fetch only the preferred sequence and subsequent requests reuse its handle."""
    client, base, psm, manifest = coverage_session
    runtime = client.app.state.runtime
    _, catalog, workspace = runtime.active
    columns = {row["name"] for row in catalog.rows("PRAGMA table_info(proteins)")}
    assert columns == {"accession", "description", "length"}
    outputs = json.loads((workspace.parent / "current.json").read_text())["outputs"]
    assert "proteins.fai" in outputs
    assert not list(manifest.parent.glob("*.fai"))
    assert not list(manifest.parent.glob("*.gzi"))
    assert client.get(base + f'/psms/{psm["id"]}/proteins').status_code == 200
    fasta = runtime.proteins.coverage.fasta
    assert fasta.reader is not None
    preferred_reader = fasta.reader
    for accession in ["P001", "P002", "P001"]:
        response = client.get(coverage_url(base, psm), params={"accession": accession})
        assert response.status_code == 200, response.text
        if accession == "P001":
            assert response.json()["sequence"] == PROTEIN_A
        if accession == "P002":
            assert fasta.reader is reader
        reader = fasta.reader
    assert reader is preferred_reader and not reader.file.closed
    runtime.close_project(runtime.active[0].id)
    assert reader.file.closed
    assert runtime.proteins.coverage is None


def test_unchanged_index_is_reused_and_reader_replaced(
    coverage_session: CoverageSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A staged acquisition-mode edit carries the index forward and closes the old handle."""
    client, base, psm, _ = coverage_session
    runtime = client.app.state.runtime
    assert client.get(coverage_url(base, psm), params={"accession": "P001"}).status_code == 200
    reader = runtime.proteins.coverage.fasta.reader
    index = runtime.proteins.coverage.fasta.index
    configuration = client.get("/api/configuration").json()
    configuration["acquisitions"][0]["mode"] = "DIA"

    def reject_reindex(*_args, **_kwargs) -> None:
        """An unchanged FASTA must not be rebuilt when another input changes."""
        pytest.fail("Unchanged FASTA was reindexed")

    monkeypatch.setattr(ProteinDatabase, "replace", reject_reindex)
    assert client.post("/api/open-configuration", json=configuration).status_code == 202
    wait_for_project(client)
    assert reader.file.closed
    assert runtime.proteins.coverage is None
    updated = "/api/projects/" + client.get("/api/status").json()["token"]
    assert updated != base
    new_index = runtime.active[2] / "proteins.fai"
    assert new_index != index
    assert new_index.read_bytes() == index.read_bytes()
    assert client.get(coverage_url(updated, psm), params={"accession": "P001"}).status_code == 200
    assert runtime.proteins.coverage.fasta.reader is not reader


@pytest.mark.parametrize("opened", [False, True])
def test_changed_source_rejects_stale_index(
    coverage_session: CoverageSession, opened: bool
) -> None:
    """Check the preparation fingerprint even before the reader's first request."""
    client, base, psm, _ = coverage_session
    runtime = client.app.state.runtime
    if opened:
        assert client.get(coverage_url(base, psm), params={"accession": "P001"}).status_code == 200
        reader = runtime.proteins.coverage.fasta.reader
    path = Path(runtime.active[0].protein_fasta)
    path.write_text(path.read_text() + ">new\nMPEPTIDE\n")
    response = client.get(coverage_url(base, psm), params={"accession": "P001"})
    assert response.status_code == 400
    assert "Open the project again" in response.json()["detail"]
    if opened:
        assert reader.file.closed
    assert runtime.proteins.coverage.fasta.reader is None


def test_deleted_index_is_not_rebuilt_on_request(coverage_session: CoverageSession) -> None:
    """Requests must never write replacement artifacts or use a detached stale index."""
    client, base, psm, _ = coverage_session
    runtime = client.app.state.runtime
    assert client.get(coverage_url(base, psm), params={"accession": "P001"}).status_code == 200
    reader = runtime.proteins.coverage.fasta.reader
    index = runtime.proteins.coverage.fasta.index
    index.unlink()
    response = client.get(coverage_url(base, psm), params={"accession": "P001"})
    assert response.status_code == 400
    assert reader.file.closed
    assert not index.exists()
    project = runtime.active[0]
    cache = runtime.caches[project.id]
    assert cache.current() is None


def test_shutdown_closes_sequence_reader(tmp_path: Path) -> None:
    """The app must release FASTA descriptors before pruning revisions at shutdown."""
    manifest = write_protein_project(tmp_path / "data")
    with TestClient(create_app(tmp_path / "cache", manifest)) as client:
        wait_for_project(client)
        runtime = client.app.state.runtime
        with runtime.metadata_lock:
            _, catalog, workspace = runtime.snapshot(runtime.token)
            service = runtime.proteins.service(catalog, workspace)
            service.fasta.sequence("sp|P001|ALPHA", len(PROTEIN_A))
            reader = service.fasta.reader
        assert not reader.file.closed
    assert reader.file.closed


def test_wrapped_crlf_fasta_and_terminal_stops(tmp_path: Path) -> None:
    """Offsets must handle CRLF, lowercase letters, and shorter final lines correctly."""
    source = tmp_path / "read_only_source"
    source.mkdir()
    path = source / "proteins.faa"
    path.write_bytes(b">sp|P1|ONE example description\r\nmpep\r\ntide\r\nk*\r\n>P2\r\nABC\r\n")
    workspace = tmp_path / "revision"
    workspace.mkdir()
    catalog = ProjectCatalog(workspace / "catalog.sqlite")
    catalog.create()
    source.chmod(0o555)
    path.chmod(0o444)
    try:
        database = ProteinDatabase(catalog)
        database.replace(str(path))
        assert database.resolve("P1")[0]["length"] == 9
        assert database.resolve("P1")[0]["description"] == "example description"
        fasta = ProteinFasta(ProjectCache.signature(str(path)), workspace)
        try:
            assert fasta.sequence("sp|P1|ONE", 9) == "MPEPTIDEK"
            assert fasta.sequence("P2", 3) == "ABC"
        finally:
            fasta.close()
        assert sorted(item.name for item in source.iterdir()) == ["proteins.faa"]
        assert sorted(item.name for item in workspace.iterdir()) == [
            "catalog.sqlite",
            "proteins.fai",
        ]
    finally:
        source.chmod(0o755)
        path.chmod(0o644)


@pytest.mark.parametrize(
    "contents",
    [
        ">same\nPEPTIDE\n>same\nPEPTIDE\n",
        ">bad\nPEPT\nID\nABCDE\n",
        ">bad\nPEP TIDE\n",
        ">bad\n1234\n",
        "",
    ],
)
def test_invalid_fasta_never_publishes_an_index(tmp_path: Path, contents: str) -> None:
    """Reject duplicate names, invalid residues, empty data, and inconsistent wrapping."""
    catalog = ProjectCatalog(tmp_path / "catalog.sqlite")
    catalog.create()
    path = tmp_path / "database.fa"
    path.write_text(contents)
    with pytest.raises(ValueError, match="FASTA"):
        ProteinDatabase(catalog).replace(str(path))
    assert not (tmp_path / "proteins.fai").exists()
    assert not (tmp_path / "proteins.fai.pending").exists()
    assert catalog.rows("SELECT * FROM proteins") == []
