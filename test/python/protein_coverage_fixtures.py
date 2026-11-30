"""Build synthetic shared-peptide evidence and its explicit protein search database."""

from pathlib import Path

import pyopenms as oms

from mzloupe.demo import DemoProject
from mzloupe.models import ProjectInput

PROTEIN_A = "MPEPTIDEKAAAPEPTIDEK"
PROTEIN_B = "QQPEPTIDEQQPEPTIDE"


def mapping(
    accession: str, start: int | None = None, stop: int | None = None
) -> oms.PeptideEvidence:
    """Create native zero-based inclusive peptide evidence when positions are supplied."""
    evidence = oms.PeptideEvidence()
    evidence.setProteinAccession(accession)
    if start is not None:
        evidence.setStart(start)
    if stop is not None:
        evidence.setEnd(stop)
    return evidence


def write_protein_project(directory: Path, extra_proteins: bool = False) -> Path:
    """Associate two shared proteins and overlapping peptides across two fractions."""
    manifest = DemoProject().write(directory)
    fasta = directory / "database.fasta"
    fasta.write_text(
        f">sp|P001|ALPHA Protein alpha\n{PROTEIN_A}\n"
        f">sp|P002|BETA Protein beta\n{PROTEIN_B}\n"
        ">P003 Group member without reported peptide evidence\nMOTHERPEPTIDE\n"
    )
    if extra_proteins:
        with fasta.open("a") as stream:
            for accession in ["P004", "P005", "P006"]:
                stream.write(f">{accession} Shared family member\nMPEPTIDEQQ\n")
    project = ProjectInput.load(manifest)
    project.protein_fasta = str(fasta)
    for layer in project.samples[0].identifications:
        proteins, peptides = oms.IdXMLFile().load(layer.path)
        for index, protein in enumerate(proteins):
            hits = []
            for accession in [
                "P001",
                "P002",
                *(["P004", "P005", "P006"] if extra_proteins else []),
            ]:
                hit = oms.ProteinHit()
                hit.setAccession(accession)
                hits.append(hit)
            protein.setHits(hits)
            proteins[index] = protein
        for index, peptide in enumerate(peptides):
            hits = peptide.getHits()
            for hit in hits:
                evidence = [mapping("P001", 1, 7), mapping("P002")]
                if extra_proteins and peptide.getSpectrumReference() == "scan=84":
                    evidence.extend(mapping(accession) for accession in ["P004", "P005", "P006"])
                hit.setPeptideEvidences(evidence)
            peptide.setHits(hits)
            peptides[index] = peptide
        if layer.name == "Validated":
            for sequence, start, stop in [("AAA", 9, 11), ("KAAA", 8, 11)]:
                peptide = DemoProject().identification(87, 1, "Validated")
                peptide.setIdentifier(proteins[0].getIdentifier())
                hit = peptide.getHits()[0]
                hit.setSequence(oms.AASequence.fromString(sequence))
                hit.setPeptideEvidences([mapping("P001", start, stop)])
                peptide.setHits([hit])
                peptides.append(peptide)
        oms.IdXMLFile().store(layer.path, proteins, oms.PeptideIdentificationList(peptides))
    manifest.write_text(project.model_dump_json(indent=2))
    return manifest
