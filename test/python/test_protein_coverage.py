"""Check FASTA indexing, exact coverage coordinates, source scope, and cache reuse."""

from collections.abc import Iterator
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from mzloupe.app import create_app
from mzloupe.models import ProjectInput
from mzloupe.readers.idxml import IdXMLReader
from mzloupe.readers.protein_fasta import ProteinFasta
from mzloupe.services.project_cache import ProjectCache
from mzloupe.services.peptide_positions import PeptidePositions
from mzloupe.services.preparation import ProjectPreparer
from mzloupe.services.protein_database import ProteinDatabase
from mzloupe.services.protein_coverage import ProteinCoverage
from mzloupe.storage.catalog import ProjectCatalog
from test.python.protein_coverage_fixtures import PROTEIN_A, write_protein_project
from test.python.psm_fixtures import wait_for_project

CoverageSession = tuple[TestClient, str, dict, Path]


@pytest.fixture
def coverage_session(tmp_path: Path) -> Iterator[CoverageSession]:
    """Prepare a real mzML/idXML/FASTA project without creating a listening server."""
    manifest = write_protein_project(tmp_path / "data")
    with TestClient(create_app(tmp_path / "cache", manifest)) as client:
        wait_for_project(client)
        base = "/api/projects/" + client.get("/api/status").json()["token"]
        spectrum = client.get(base + "/sources/fraction_01/spectra/79").json()
        psm = next(row for row in spectrum["candidates"] if row["layer"] == "Validated")
        yield client, base, psm, manifest


def test_shared_protein_choices_and_sample_coverage(coverage_session: CoverageSession) -> None:
    """Use all fractions, validate known positions, and count overlapping residues once."""
    client, base, psm, _ = coverage_session
    choices = client.get(base + f'/psms/{psm["id"]}/proteins').json()
    assert [protein["accession"] for protein in choices["proteins"]] == ["P001", "P002"]
    assert choices["preferred_accession"] == "P001"
    assert all(protein["status"] == "ready" for protein in choices["proteins"])
    first = client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"})
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["sequence"] == PROTEIN_A
    assert result["fractions"] == 2
    assert result["covered_residues"] == 11
    assert result["coverage_percent"] == 55
    assert result["unambiguous_percent"] == 55
    assert result["warnings"]["unmatched"] == 0
    assert result["intervals"] == [
        {
            "start": 2,
            "stop": 8,
            "peptide": "PEPTIDE",
            "selected": True,
            "ambiguous": False,
            "origin": "idXML",
            "psms": 10,
        },
        {
            "start": 10,
            "stop": 12,
            "peptide": "AAA",
            "selected": False,
            "ambiguous": False,
            "origin": "idXML",
            "psms": 1,
        },
        {
            "start": 9,
            "stop": 12,
            "peptide": "KAAA",
            "selected": False,
            "ambiguous": False,
            "origin": "idXML",
            "psms": 1,
        },
    ]
    second = client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P002"}).json()
    assert [(item["start"], item["stop"]) for item in second["intervals"]] == [(3, 9), (12, 18)]
    assert all(item["ambiguous"] and item["selected"] for item in second["intervals"])
    assert second["warnings"]["ambiguous"] == 1
    assert second["unambiguous_percent"] == 0
    assert (
        client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P003"}).status_code
        == 400
    )


def test_coverage_respects_sample_and_layer(coverage_session: CoverageSession) -> None:
    """Exclude another sample and identification layer, independent of table pagination."""
    client, base, psm, _ = coverage_session
    catalog = client.app.state.runtime.active[1]
    with catalog.connect() as connection:
        for sample, layer in [("Other sample", "Validated"), ("Synthetic sample", "Other layer")]:
            inserted = connection.execute(
                "INSERT INTO psms(sample,layer,peptide,protein_accessions) VALUES (?,?,?,?)",
                (sample, layer, "DEK", '["P001"]'),
            )
            connection.execute(
                "INSERT INTO peptide_evidence VALUES (?,?,?,?,?)",
                (inserted.lastrowid, "P001", "P001", 17, 20),
            )
    result = client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"}).json()
    assert result["covered_residues"] == 11
    assert {item["peptide"] for item in result["intervals"]} == {"PEPTIDE", "AAA", "KAAA"}


def test_fasta_replacement_reuses_raw_and_identifications(
    coverage_session: CoverageSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FASTA edits must refresh sequence metadata without re-reading scientific sources."""
    client, _, psm, manifest = coverage_session
    configuration = client.get("/api/configuration").json()
    replacement = manifest.parent / "replacement.fa"
    replacement.write_text(
        ">P001 replacement description\nMPEPTIDEKAAAPEPTIDEKQQ\n>P002 other\nPEPTIDE\n"
    )
    configuration["protein_fasta"] = str(replacement)

    def reject_sources(*_args, **_kwargs) -> None:
        """Reused raw files and identification sources must not be opened."""
        pytest.fail("FASTA edit reread mzML or idXML")

    monkeypatch.setattr(ProjectPreparer, "acquisition", reject_sources)
    monkeypatch.setattr(IdXMLReader, "records", reject_sources)
    assert client.post("/api/open-configuration", json=configuration).status_code == 202
    wait_for_project(client)
    base = "/api/projects/" + client.get("/api/status").json()["token"]
    result = client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"}).json()
    assert result["description"] == "replacement description"
    assert result["length"] == 22
    assert (
        client.app.state.runtime.active[1].rows("SELECT count(*) AS n FROM peptide_evidence")[0][
            "n"
        ]
        > 0
    )


def test_missing_database_and_missing_identifiers(coverage_session: CoverageSession) -> None:
    """Keep raw exploration available and report sequence lookup failures explicitly."""
    client, base, psm, _ = coverage_session
    configuration = client.get("/api/configuration").json()
    configuration["protein_fasta"] = None
    assert client.post("/api/open-configuration", json=configuration).status_code == 202
    wait_for_project(client)
    base = "/api/projects/" + client.get("/api/status").json()["token"]
    choices = client.get(base + f'/psms/{psm["id"]}/proteins').json()
    assert not choices["has_database"]
    assert choices["coverage"] is None and choices["coverage_error"] == ""
    assert (
        client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"}).status_code
        == 400
    )


def test_native_positions_and_ambiguous_fallback() -> None:
    """Prefer sequence-consistent native coordinates and retain all repeat placements."""
    assert PeptidePositions.resolve(PROTEIN_A, "PEPTIDE", {(1, 8)})["positions"] == [(1, 8)]
    inferred = PeptidePositions.resolve(PROTEIN_A, "PEPTIDE", {(None, None)})
    assert inferred["positions"] == [(1, 8), (12, 19)]
    assert inferred["ambiguous"] and inferred["origin"] == "sequence"
    invalid = PeptidePositions.resolve(PROTEIN_A, "PEPTIDE", {(0, 7)})
    assert invalid["invalid_reported"] and invalid["ambiguous"]
    assert PeptidePositions.occurrences("AAAA", "AAA") == [(0, 3), (1, 4)]
    assert PeptidePositions.occurrences("AAAA", "") == []


def test_fasta_aliases_and_conflicting_identifiers(tmp_path: Path) -> None:
    """Never collapse decoys or choose an arbitrary ambiguous compact accession."""
    catalog = ProjectCatalog(tmp_path / "catalog.sqlite")
    catalog.create()
    database = ProteinDatabase(catalog)
    path = tmp_path / "proteins.fa"
    path.write_text(
        ">sp|P1|ONE first\nMPEPTIDE\n>tr|P1|TWO second\nMOTHER\n>DECOY_sp|P1|ONE decoy\nEDITPEPM\n"
    )
    database.replace(str(path))
    assert len(database.resolve("P1")) == 2
    assert database.resolve("sp|P1|ONE")[0]["length"] == 8
    reader = ProteinFasta(ProjectCache.signature(str(path)), tmp_path)
    try:
        assert reader.sequence("sp|P1|ONE", 8) == "MPEPTIDE"
        assert reader.sequence("DECOY_sp|P1|ONE", 8) == "EDITPEPM"
    finally:
        reader.close()
    path.write_text(">same\nMPEPTIDE\n>same\nOTHER\n")
    with pytest.raises(ValueError, match="Duplicate"):
        database.replace(str(path))
    assert len(database.resolve("P1")) == 2  # Failed transaction keeps its previous index.
    path.write_text("")
    with pytest.raises((ValueError, RuntimeError), match="FASTA"):
        database.replace(str(path))


def test_fasta_path_validation_and_resolution(tmp_path: Path) -> None:
    """Resolve a manifest-relative FASTA and attach path errors to the project field."""
    configuration = ProjectInput(name="Protein test", protein_fasta="missing.fasta")
    configuration.resolve_paths(tmp_path, validate_files=False)
    assert configuration.protein_fasta == str(tmp_path / "missing.fasta")
    assert configuration.file_issues()[0]["field"] == "protein_fasta"


def test_selected_psm_uses_its_own_reported_position(coverage_session: CoverageSession) -> None:
    """Do not highlight another PSM's occurrence merely because its peptide is identical."""
    client, base, psm, _ = coverage_session
    with client.app.state.runtime.active[1].connect() as connection:
        connection.execute(
            "UPDATE peptide_evidence SET start=12,stop=19 WHERE accession='P001' "
            "AND psm_id IN (SELECT id FROM psms WHERE source='fraction_02' AND peptide='PEPTIDE')"
        )
    result = client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"}).json()
    marked = [item for item in result["intervals"] if item["selected"]]
    assert [(item["start"], item["stop"]) for item in marked] == [(2, 8)]
    assert any(item["start"] == 13 and not item["selected"] for item in result["intervals"])


def test_group_representative_only_selects_actual_peptide_mappings(
    coverage_session: CoverageSession,
) -> None:
    """A protein group's other members must not become shared-peptide sequence tabs."""
    client, base, psm, _ = coverage_session

    class Grouping:
        """Supply inference assignments independently of search peptide evidence."""

        representative = "P002"

        def enrich(self, rows: list[dict]) -> None:
            """Annotate a single assigned group with a deliberately unmapped member."""
            for row in rows:
                row["protein_groupings"] = [
                    {
                        "name": "Grouping",
                        "status": "assigned",
                        "groups": [{"members": [self.representative, "P003", "P001"]}],
                    }
                ]

        def summaries(self) -> list[dict]:
            """This fixture needs no project overview summaries."""
            return []

    grouping = Grouping()
    client.app.state.runtime.active[1].groupings = grouping
    result = client.get(
        base + f'/psms/{psm["id"]}/proteins', params={"grouping": "Grouping"}
    ).json()
    assert result["preferred_accession"] == "P002"
    assert result["coverage"]["accession"] == "P002"
    assert result["coverage"]["length"] == 18
    assert result["coverage_error"] == ""
    assert [protein["accession"] for protein in result["proteins"]] == ["P001", "P002"]
    grouping.representative = "P003"
    result = client.get(
        base + f'/psms/{psm["id"]}/proteins', params={"grouping": "Grouping"}
    ).json()
    assert result["preferred_accession"] == "P001"
    assert result["representatives"] == ["P003"]


def test_changed_fasta_content_invalidates_only_sequence_metadata(
    coverage_session: CoverageSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An in-place database update must not reuse a stale index or reread mzML/idXML."""
    client, base, psm, manifest = coverage_session
    configuration = client.get("/api/configuration").json()
    path = Path(configuration["protein_fasta"])
    path.write_text(path.read_text().replace("Protein alpha", "Updated protein alpha"))

    def reject_sources(*_args, **_kwargs) -> None:
        """Only the changed FASTA may be read during this update."""
        pytest.fail("Database change reread unchanged sources")

    monkeypatch.setattr(ProjectPreparer, "acquisition", reject_sources)
    monkeypatch.setattr(IdXMLReader, "records", reject_sources)
    assert client.post("/api/open-configuration", json=configuration).status_code == 202
    wait_for_project(client)
    updated = "/api/projects/" + client.get("/api/status").json()["token"]
    assert updated != base
    assert Path(configuration["protein_fasta"]).parent == manifest.parent
    result = client.get(
        updated + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"}
    ).json()
    assert result["description"] == "Updated protein alpha"


def test_missing_and_ambiguous_database_accessions(coverage_session: CoverageSession) -> None:
    """Keep missing sequences and ambiguous aliases visible without choosing an entry."""
    client, base, psm, manifest = coverage_session
    catalog = client.app.state.runtime.active[1]
    with catalog.connect() as connection:
        connection.execute("DELETE FROM proteins WHERE accession='sp|P002|BETA'")
    result = client.get(base + f'/psms/{psm["id"]}/proteins').json()
    assert result["proteins"][1]["status"] == "missing"
    ambiguous = manifest.parent / "ambiguous.fa"
    ambiguous.write_text(">sp|P001|ONE\nMPEPTIDE\n>tr|P001|TWO\nOTHERPEPTIDE\n")
    configuration = client.get("/api/configuration").json()
    configuration["protein_fasta"] = str(ambiguous)
    assert client.post("/api/open-configuration", json=configuration).status_code == 202
    wait_for_project(client)
    base = "/api/projects/" + client.get("/api/status").json()["token"]
    result = client.get(base + f'/psms/{psm["id"]}/proteins').json()
    assert result["proteins"][0]["status"] == "ambiguous"
    assert len(result["proteins"][0]["candidates"]) == 2
    assert result["coverage"] is None and result["coverage_error"] == ""
    assert (
        client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"}).status_code
        == 400
    )


def test_failed_fasta_update_preserves_previous_coverage(coverage_session: CoverageSession) -> None:
    """Failed native FASTA parsing must not replace the previously prepared project."""
    client, base, psm, manifest = coverage_session
    broken = manifest.parent / "broken.fasta"
    broken.write_text(">duplicate\nMPEPTIDE\n>duplicate\nOTHER\n")
    configuration = client.get("/api/configuration").json()
    configuration["protein_fasta"] = str(broken)
    assert client.post("/api/open-configuration", json=configuration).status_code == 202
    client.app.state.runtime.executor.submit(lambda: None).result(timeout=10)
    assert client.get("/api/status").json()["state"] == "error"
    result = client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"})
    assert result.status_code == 200
    assert result.json()["sequence"] == PROTEIN_A


def test_choices_include_preferred_coverage_with_one_psm_lookup(
    coverage_session: CoverageSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The initial response loads the PSM once and reads only its preferred protein."""
    client, base, psm, _ = coverage_session
    loaded, fetched = [], []
    original_psm = ProteinCoverage.psm
    original_sequence = ProteinFasta.sequence

    def load(service: ProteinCoverage, identifier: int) -> dict:
        """Count selected-PSM lookups independently of cohort coverage queries."""
        loaded.append(identifier)
        return original_psm(service, identifier)

    def fetch(reader: ProteinFasta, accession: str, length: int) -> str:
        """Record which full FASTA identifiers are actually fetched."""
        fetched.append(accession)
        return original_sequence(reader, accession, length)

    monkeypatch.setattr(ProteinCoverage, "psm", load)
    monkeypatch.setattr(ProteinFasta, "sequence", fetch)
    response = client.get(base + f'/psms/{psm["id"]}/proteins')
    assert response.status_code == 200
    choices = response.json()
    assert loaded == [psm["id"]]
    assert fetched == ["sp|P001|ALPHA"]
    assert choices["coverage_error"] == ""
    assert choices["coverage"]["accession"] == choices["preferred_accession"] == "P001"
    standalone = client.get(base + f'/psms/{psm["id"]}/coverage', params={"accession": "P001"})
    assert choices["coverage"] == standalone.json()


def test_choices_preserve_mappings_when_preferred_sequence_read_fails(
    coverage_session: CoverageSession,
) -> None:
    """A stale FASTA returns a coverage error alongside usable protein-choice metadata."""
    client, base, psm, _ = coverage_session
    path = Path(client.app.state.runtime.active[0].protein_fasta)
    path.write_text(path.read_text() + ">changed\nMPEPTIDE\n")
    response = client.get(base + f'/psms/{psm["id"]}/proteins')
    assert response.status_code == 200
    choices = response.json()
    assert [protein["accession"] for protein in choices["proteins"]] == ["P001", "P002"]
    assert choices["coverage"] is None
    assert "Open the project again" in choices["coverage_error"]


def test_choices_skip_sequence_reads_when_no_mapping_is_available(
    coverage_session: CoverageSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing identifiers keep their explicit UI states without a fallback sequence fetch."""
    client, base, psm, _ = coverage_session
    catalog = client.app.state.runtime.active[1]
    with catalog.connect() as connection:
        connection.execute("DELETE FROM proteins")

    def reject_fetch(*_args, **_kwargs) -> None:
        """There is no resolved protein to fetch in this prepared metadata fixture."""
        pytest.fail("Missing protein mapping triggered a FASTA read")

    monkeypatch.setattr(ProteinFasta, "sequence", reject_fetch)
    response = client.get(base + f'/psms/{psm["id"]}/proteins')
    assert response.status_code == 200
    assert response.json()["coverage"] is None
    assert response.json()["coverage_error"] == ""
    assert all(protein["status"] == "missing" for protein in response.json()["proteins"])
