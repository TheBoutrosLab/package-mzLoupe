"""Query reported peptide coverage without reading mzML or reloading a FASTA."""

from pathlib import Path
from typing import Any

from mzloupe.readers.protein_fasta import ProteinFasta
from mzloupe.services.peptide_positions import PeptidePositions
from mzloupe.services.protein_database import ProteinDatabase
from mzloupe.services.project_cache import ProjectCache
from mzloupe.services.psm_proteins import PsmProteinIndex
from mzloupe.storage.catalog import ProjectCatalog


class ProteinCoverage:
    """Keep protein selection, source resolution, and coverage aggregation together."""

    def __init__(self, catalog: ProjectCatalog, fasta: ProteinFasta | None) -> None:
        """Use one prepared catalog and explicit project FASTA availability."""
        self.catalog = catalog
        self.database = ProteinDatabase(catalog)
        self.fasta = fasta
        self.has_database = fasta is not None

    def psm(self, identifier: int) -> dict[str, Any]:
        """Load even unresolved PSM metadata; protein coverage does not require a scan."""
        rows = self.catalog.psm_rows("SELECT * FROM psms WHERE id=?", (identifier,))
        if not rows:
            raise ValueError("Unknown PSM")
        return rows[0]

    def choices(self, identifier: int, grouping: str = "") -> dict[str, Any]:
        """Return peptide mappings and preferred coverage using one loaded PSM."""
        psm = self.psm(identifier)
        annotation = next(
            (item for item in psm.get("protein_groupings", []) if item["name"] == grouping), None
        )
        representatives = (
            [group["members"][0] for group in annotation["groups"]] if annotation else []
        )
        proteins = [self.summary(accession) for accession in psm["protein_accessions"]]
        leading = {PsmProteinIndex.compact(accession) for accession in representatives}
        for protein in proteins:
            protein["representative"] = PsmProteinIndex.compact(protein["accession"]) in leading
        preferred = next(
            (
                protein
                for protein in proteins
                if protein["representative"] and protein["status"] == "ready"
            ),
            None,
        )
        preferred = preferred or next(
            (protein for protein in proteins if protein["status"] == "ready"), None
        )
        coverage = None
        coverage_error = ""
        if preferred is not None:
            try:
                coverage = self.for_protein(psm, preferred)
            except ValueError as error:
                # Keep the protein selector available when sequence retrieval fails.
                coverage_error = str(error)
        return {
            "psm_id": identifier,
            "sample": psm["sample"],
            "layer": psm["layer"],
            "peptide": psm["peptide"],
            "has_database": self.has_database,
            "representatives": representatives,
            "preferred_accession": (
                preferred["accession"]
                if preferred
                else (proteins[0]["accession"] if proteins else None)
            ),
            "proteins": proteins,
            "coverage": coverage,
            "coverage_error": coverage_error,
        }

    def summary(self, accession: str) -> dict[str, Any]:
        """Resolve metadata explicitly, retaining missing or ambiguous FASTA identifiers."""
        records = self.database.resolve(accession) if self.has_database else []
        protein = records[0] if len(records) == 1 else None
        return {
            "accession": accession,
            "status": "ready" if protein else ("ambiguous" if records else "missing"),
            "identifier": protein["accession"] if protein else None,
            "description": protein["description"] if protein else "",
            "length": protein["length"] if protein else None,
            "candidates": [record["accession"] for record in records] if len(records) > 1 else [],
        }

    def peptides(self, psm: dict[str, Any], identifier: str) -> dict[str, dict]:
        """Collect all PSM evidence for this sample/layer and this exact database entry."""
        aliases = self.database.aliases(identifier)
        keys = sorted({PsmProteinIndex.compact(alias) for alias in aliases})
        placeholders = ",".join("?" for _ in keys)
        rows = self.catalog.rows(
            "SELECT p.id,p.peptide,e.accession,e.start,e.stop FROM peptide_evidence e "
            "JOIN psms p ON p.id=e.psm_id "
            f"WHERE e.lookup_accession IN ({placeholders}) AND p.sample=? AND p.layer=?",
            (*keys, psm["sample"], psm["layer"]),
        )
        resolved: dict[str, bool] = {}
        peptides: dict[str, dict] = {}
        for row in rows:
            accession = row["accession"]
            if accession not in resolved:
                matches = self.database.resolve(accession)
                resolved[accession] = len(matches) == 1 and matches[0]["accession"] == identifier
            if not resolved[accession]:
                continue
            item = peptides.setdefault(
                row["peptide"], {"evidence": set(), "psms": set(), "selected_evidence": set()}
            )
            item["evidence"].add((row["start"], row["stop"]))
            item["psms"].add(row["id"])
            if row["id"] == psm["id"]:
                item["selected_evidence"].add((row["start"], row["stop"]))
        return peptides

    def coverage(self, identifier: int, accession: str) -> dict[str, Any]:
        """Fetch another mapped protein after the initial preferred coverage response."""
        return self.for_protein(self.psm(identifier), self.summary(accession))

    def for_protein(self, psm: dict[str, Any], protein: dict[str, Any]) -> dict[str, Any]:
        """Build coverage from an already loaded PSM and resolved protein summary."""
        if self.fasta is None:
            raise ValueError("Add a protein database FASTA in project setup")
        accession = protein["accession"]
        if accession not in psm["protein_accessions"]:
            raise ValueError("The selected peptide has no reported mapping to this protein")
        if protein["status"] != "ready":
            raise ValueError("Protein identifier is missing or ambiguous in the project FASTA")
        sequence = self.fasta.sequence(protein["identifier"], protein["length"])
        peptides = self.peptides(psm, protein["identifier"])
        selection = PeptidePositions.resolve(
            sequence, psm["peptide"], peptides[psm["peptide"]]["selected_evidence"]
        )
        aggregation = self.aggregate(
            sequence, peptides, psm["peptide"], set(selection["positions"])
        )
        fractions = self.catalog.rows(
            "SELECT count(*) AS n FROM acquisitions WHERE sample=?", (psm["sample"],)
        )[0]["n"]
        return {
            **aggregation,
            "psm_id": psm["id"],
            "accession": accession,
            "identifier": protein["identifier"],
            "description": protein["description"],
            "sequence": sequence,
            "sample": psm["sample"],
            "layer": psm["layer"],
            "fractions": fractions,
            "peptide": psm["peptide"],
        }

    @staticmethod
    def aggregate(
        sequence: str, peptides: dict[str, dict], selected: str, selected_positions: set[tuple]
    ) -> dict[str, Any]:
        """Count residue unions once and expose ambiguous or inconsistent placements.

        Coordinates returned to the browser are one-based and inclusive. Coverage
        includes possible placements, with an additional unambiguous percentage.
        """
        covered, confirmed = bytearray(len(sequence)), bytearray(len(sequence))
        intervals = []
        warnings = {"unmatched": 0, "ambiguous": 0, "invalid_reported": 0, "inferred": 0}
        for peptide, evidence in peptides.items():
            match = PeptidePositions.resolve(sequence, peptide, evidence["evidence"])
            warnings["unmatched"] += int(not match["positions"])
            warnings["ambiguous"] += int(match["ambiguous"])
            warnings["invalid_reported"] += int(match["invalid_reported"])
            warnings["inferred"] += int(match["origin"] == "sequence" and bool(match["positions"]))
            for start, stop in match["positions"]:
                covered[start:stop] = b"\x01" * (stop - start)
                if not match["ambiguous"]:
                    confirmed[start:stop] = b"\x01" * (stop - start)
                intervals.append(
                    {
                        "start": start + 1,
                        "stop": stop,
                        "peptide": peptide,
                        "selected": peptide == selected and (start, stop) in selected_positions,
                        "ambiguous": match["ambiguous"],
                        "origin": match["origin"],
                        "psms": len(evidence["psms"]),
                    }
                )
        return {
            "length": len(sequence),
            "covered_residues": sum(covered),
            "coverage_percent": 100 * sum(covered) / len(sequence),
            "unambiguous_percent": 100 * sum(confirmed) / len(sequence),
            "intervals": intervals,
            "warnings": warnings,
        }


class ProteinCoverageSession:
    """Own coverage services and sequence handles for one active project revision."""

    def __init__(self) -> None:
        """Start without opening a source or reading an index."""
        self.coverage: ProteinCoverage | None = None

    def service(self, catalog: ProjectCatalog, workspace: Path) -> ProteinCoverage:
        """Reuse one service while the caller holds the runtime's metadata lock."""
        if self.coverage is None or self.coverage.catalog is not catalog:
            self.close()
            signature = ProjectCache.description(workspace).get("protein_fasta")
            fasta = ProteinFasta(signature, workspace) if signature else None
            self.coverage = ProteinCoverage(catalog, fasta)
        return self.coverage

    def close(self) -> None:
        """Close the source handle before its revision is replaced or collected."""
        if self.coverage is not None and self.coverage.fasta is not None:
            self.coverage.fasta.close()
        self.coverage = None
