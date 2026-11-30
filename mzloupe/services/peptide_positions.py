"""Resolve peptide positions against the project's explicit protein sequence."""

from typing import Any


class PeptidePositions:
    """Validate reported positions and retain every possible sequence match when unknown."""

    @staticmethod
    def occurrences(sequence: str, peptide: str) -> list[tuple[int, int]]:
        """Find exact, overlapping occurrences using unmodified peptide residues."""
        if not peptide:
            return []
        positions = []
        offset = sequence.find(peptide)
        while offset >= 0:
            positions.append((offset, offset + len(peptide)))
            offset = sequence.find(peptide, offset + 1)
        return positions

    @classmethod
    def resolve(cls, sequence: str, peptide: str, evidence: set[tuple]) -> dict[str, Any]:
        """Prefer valid idXML coordinates and flag mismatches before sequence fallback."""
        reported = {
            (start, stop) for start, stop in evidence if start is not None and stop is not None
        }
        valid = {
            (start, stop)
            for start, stop in reported
            if 0 <= start < stop <= len(sequence) and sequence[start:stop] == peptide
        }
        complete = bool(valid) and len(valid) == len(evidence)
        positions = sorted(valid) if complete else cls.occurrences(sequence, peptide)
        return {
            "positions": positions,
            "origin": "idXML" if complete else "sequence",
            "ambiguous": len(positions) > 1,
            "invalid_reported": bool(reported - valid),
        }
