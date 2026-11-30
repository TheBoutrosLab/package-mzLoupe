import { useState } from "react";
import { Alert, Button } from "@mantine/core";
import type { ProteinCoverageData } from "./api";
import { ProteinCoverageOverview } from "./ProteinCoverageOverview";
import { ProteinSequenceView } from "./ProteinSequenceView";

/** Keep the active protein's identity, overview navigation, and residue detail together. */
export function ProteinCoverageDetails({ coverage }: { coverage: ProteinCoverageData }) {
  const [navigation, setNavigation] = useState<{ position: number }>();
  const selected = coverage.intervals.filter((interval) => interval.selected);
  const positions = selected
    .map((interval) => `${interval.start}–${interval.stop}`)
    .join("; ");
  const warnings = coverage.warnings;
  const hasNotes =
    warnings.ambiguous > 0 || warnings.invalid_reported > 0 || warnings.unmatched > 0;

  return (
    <div className="coverage-content">
      <div className="coverage-summary">
        <div className="coverage-identity">
          <div>
            <strong title={coverage.identifier}>{coverage.accession}</strong>
            {coverage.description && <p>{coverage.description}</p>}
            <span className="coverage-length">
              {coverage.length.toLocaleString()} residues
            </span>
          </div>
          <div
            className="coverage-metric"
            aria-label={`${coverage.coverage_percent.toFixed(1)}% coverage`}
          >
            <strong>{coverage.coverage_percent.toFixed(1)}%</strong>
            <span>sequence coverage</span>
          </div>
        </div>
        <p
          className="coverage-scope"
          title="Coverage includes all reported candidates in this sample and identification layer, across all fractions."
        >
          {coverage.sample} · {coverage.layer} · all {coverage.fractions} fractions
        </p>
      </div>
      <ProteinCoverageOverview
        coverage={coverage}
        position={navigation?.position ?? selected[0]?.start ?? 1}
        onNavigate={(position) => setNavigation({ position })}
      />
      <div className="coverage-selection">
        <div>
          <span className="coverage-section-label">Selected peptide</span>
          <code>{coverage.peptide}</code>
          {selected.length > 0 && (
            <span
              className="coverage-placement"
              title={positions}
            >
              {selected.length === 1
                ? `Residues ${positions}`
                : `${selected.length} possible positions`}
            </span>
          )}
        </div>
        {selected.length > 0 && (
          <Button
            variant="subtle"
            size="compact-xs"
            onClick={() => setNavigation({ position: selected[0].start })}
          >
            Show peptide
          </Button>
        )}
      </div>
      {hasNotes && (
        <details className="coverage-notes">
          <summary>
            Evidence notes
            {warnings.ambiguous > 0 && (
              <span>
                {warnings.ambiguous} ambiguous peptide
                {warnings.ambiguous === 1 ? "" : "s"}
              </span>
            )}
            {warnings.invalid_reported > 0 && (
              <span>
                {warnings.invalid_reported} inconsistent position
                {warnings.invalid_reported === 1 ? "" : "s"}
              </span>
            )}
            {warnings.unmatched > 0 && (
              <span>
                {warnings.unmatched} unmatched peptide
                {warnings.unmatched === 1 ? "" : "s"}
              </span>
            )}
          </summary>
          {warnings.ambiguous > 0 && (
            <p>
              {warnings.ambiguous} peptides have multiple possible positions;{" "}
              {coverage.unambiguous_percent.toFixed(1)}% coverage is unambiguous. Dashed
              marks indicate possible placements.
            </p>
          )}
          {warnings.invalid_reported > 0 && (
            <p>
              {warnings.invalid_reported} peptides have reported positions inconsistent
              with this FASTA; sequence matching was used where possible.
            </p>
          )}
          {warnings.unmatched > 0 && (
            <p>
              {warnings.unmatched} mapped peptides could not be located in this sequence.
            </p>
          )}
        </details>
      )}
      {selected.length === 0 && (
        <Alert color="yellow">
          The selected peptide could not be located in this protein sequence.
        </Alert>
      )}
      <div className="coverage-sequence-heading">
        <h3>Sequence</h3>
        <span>
          {coverage.covered_residues.toLocaleString()} of{" "}
          {coverage.length.toLocaleString()} residues covered
        </span>
      </div>
      <ProteinSequenceView
        coverage={coverage}
        navigation={navigation}
      />
    </div>
  );
}
