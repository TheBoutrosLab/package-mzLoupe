import { useEffect, useState } from "react";
import type { ProteinChoices, ProteinCoverageData, Psm } from "./api";
import { useApiRequest } from "./useApiRequest";

/** Load preferred coverage with protein choices; fetch alternatives only when selected. */
export function useProteinCoverage(
  base: string,
  candidate: Psm | undefined,
  grouping: string
) {
  const context = `${base}:${candidate?.id}:${grouping}`;
  const [choices, setChoices] = useState<{ context: string; value: ProteinChoices }>();
  const [choice, setChoice] = useState<{ context: string; accession: string }>();
  const [loaded, setLoaded] = useState<{
    context: string;
    accession: string;
    value: ProteinCoverageData;
  }>();
  const listRequest = useApiRequest();
  const coverageRequest = useApiRequest();
  const proteins = choices?.context === context ? choices.value : undefined;
  const accession =
    choice?.context === context ? choice.accession : proteins?.preferred_accession || "";
  const selected = proteins?.proteins.find((protein) => protein.accession === accession);
  const preferred = accession === proteins?.preferred_accession;
  const coverage = preferred
    ? (proteins?.coverage ?? undefined)
    : loaded?.context === context && loaded.accession === accession
      ? loaded.value
      : undefined;

  useEffect(() => {
    setChoices(undefined);
    if (!candidate) return;
    const parameters = new URLSearchParams({ grouping });
    void listRequest.run<ProteinChoices>({
      url: `${base}/psms/${candidate.id}/proteins?${parameters}`,
      onSuccess: (value) => setChoices({ context, value })
    });
    return listRequest.cancel;
  }, [base, candidate?.id, grouping, listRequest.run, listRequest.cancel]);

  useEffect(() => {
    setLoaded(undefined);
    coverageRequest.cancel();
    // The initial response already contains preferred coverage or its read error.
    // Returning to that protein reuses the response rather than fetching it again.
    if (
      preferred ||
      !candidate ||
      !accession ||
      !proteins?.has_database ||
      selected?.status !== "ready"
    )
      return;
    const parameters = new URLSearchParams({ accession });
    void coverageRequest.run<ProteinCoverageData>({
      url: `${base}/psms/${candidate.id}/coverage?${parameters}`,
      onSuccess: (value) => setLoaded({ context, accession, value })
    });
    return coverageRequest.cancel;
  }, [
    context,
    accession,
    preferred,
    selected?.status,
    proteins?.has_database,
    coverageRequest.run,
    coverageRequest.cancel
  ]);

  return {
    proteins,
    accession,
    selected,
    coverage,
    choose: (accession: string) => setChoice({ context, accession }),
    loading: listRequest.loading || coverageRequest.loading,
    error:
      listRequest.error ||
      (preferred ? proteins?.coverage_error || "" : coverageRequest.error)
  };
}
