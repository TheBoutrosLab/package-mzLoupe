import { Alert, Loader, Select, Tabs } from "@mantine/core";
import type { Psm } from "./api";
import { ProteinLabels } from "./ProteinAccessions";
import { ProteinCoverageDetails } from "./ProteinCoverageDetails";
import { useProteinCoverage } from "./useProteinCoverage";

interface Props {
  base: string;
  candidate?: Psm;
  grouping: string;
}

/** Show the selected peptide in its reported protein contexts, beside the PSM list. */
export function ProteinCoveragePanel({ base, candidate, grouping }: Props) {
  const view = useProteinCoverage(base, candidate, grouping);
  const { proteins, selected, coverage, accession } = view;
  return (
    <section
      className="panel protein-coverage"
      aria-label="Protein sequence coverage"
    >
      <div className="panel-title">
        <h2>Protein sequence coverage</h2>
        {view.loading && <Loader size="xs" />}
      </div>
      {!candidate && (
        <div className="empty small">
          Select a PSM to inspect its protein sequence coverage.
        </div>
      )}
      {view.error && <Alert color="red">{view.error}</Alert>}
      {proteins && !proteins.has_database && (
        <div className="empty small">
          Add a protein database FASTA in Project setup, then Save and explore.
        </div>
      )}
      {proteins?.has_database && proteins.proteins.length === 0 && (
        <div className="empty small">
          No protein mappings were reported for this peptide.
        </div>
      )}
      {proteins?.has_database && proteins.proteins.length > 0 && (
        <>
          {proteins.proteins.length <= 4 ? (
            <Tabs
              value={accession}
              onChange={(value) => value && view.choose(value)}
            >
              <Tabs.List aria-label="Mapped proteins">
                {proteins.proteins.map((protein) => (
                  <Tabs.Tab
                    key={protein.accession}
                    value={protein.accession}
                    title={protein.accession}
                  >
                    {ProteinLabels.compact(protein.accession)}
                    {protein.representative ? " ★" : ""}
                  </Tabs.Tab>
                ))}
              </Tabs.List>
            </Tabs>
          ) : (
            <Select
              className="protein-chooser"
              label="Mapped protein"
              searchable
              value={accession}
              data={proteins.proteins.map((protein) => ({
                value: protein.accession,
                label:
                  ProteinLabels.compact(protein.accession) +
                  (protein.representative ? " · representative" : "")
              }))}
              onChange={(value) => value && view.choose(value)}
            />
          )}
          {proteins.representatives.length > 0 && !selected?.representative && (
            <p className="caption">
              Group representative:{" "}
              {proteins.representatives.map(ProteinLabels.compact).join("; ")}. Displaying
              a mapped member.
            </p>
          )}
          {selected?.status === "missing" && (
            <Alert color="yellow">
              Protein {accession} was not found in the project FASTA.
            </Alert>
          )}
          {selected?.status === "ambiguous" && (
            <Alert color="yellow">
              Protein {accession} matches several FASTA entries:{" "}
              {selected.candidates.join("; ")}. Use consistent full identifiers to
              disambiguate.
            </Alert>
          )}
        </>
      )}
      {coverage && (
        <ProteinCoverageDetails
          key={`${coverage.psm_id}:${coverage.identifier}`}
          coverage={coverage}
        />
      )}
    </section>
  );
}
