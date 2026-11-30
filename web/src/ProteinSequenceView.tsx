import { useEffect, useMemo } from "react";
import { useElementSize } from "@mantine/hooks";
import type { ProteinCoverageData } from "./api";
import { ProteinSequence } from "./ProteinSequence";

interface Props {
  coverage: ProteinCoverageData;
  navigation?: { position: number };
}

/** Render selectable sequence text in groups of ten, with local overview navigation. */
export function ProteinSequenceView({ coverage, navigation }: Props) {
  const { ref, width } = useElementSize<HTMLDivElement>();
  const columns = Math.max(10, Math.min(60, Math.floor((width - 42) / 89) * 10));
  const rows = useMemo(
    () => ProteinSequence.rows(coverage, columns),
    [coverage, columns]
  );

  useEffect(() => {
    if (!navigation || !ref.current) return;
    const container = ref.current;
    const row = container.querySelector<HTMLElement>('[data-focused="true"]');
    const panel = container.closest<HTMLElement>(".protein-coverage");
    if (!row || !panel) return;
    const heading = panel.querySelector<HTMLElement>(".panel-title");
    const top = row.getBoundingClientRect().top - panel.getBoundingClientRect().top;
    const bottom = row.getBoundingClientRect().bottom - panel.getBoundingClientRect().top;
    const headerHeight = heading?.offsetHeight ?? 0;
    // Scroll this panel only, keeping the PSM table and plots in their current positions.
    if (top < headerHeight || bottom > panel.clientHeight) {
      panel.scrollTo({
        top: panel.scrollTop + top - headerHeight - 12,
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "auto"
          : "smooth"
      });
    }
  }, [navigation, columns, ref]);

  return (
    <div
      className="protein-sequence"
      ref={ref}
      aria-label={`Sequence of ${coverage.accession}`}
    >
      {rows.map((row) => (
        <div
          className="protein-sequence-row"
          key={row.start}
          data-start={row.start}
          data-stop={row.stop}
          data-focused={
            navigation &&
            navigation.position >= row.start &&
            navigation.position <= row.stop
              ? true
              : undefined
          }
        >
          <span className="residue-number">{row.start}</span>
          <code>
            {ProteinSequence.groups(row).map((group) => (
              <span
                className="residue-group"
                key={group[0].start}
              >
                {group.map((run) => (
                  <span
                    key={run.start}
                    data-start={run.start}
                    data-stop={run.stop}
                    className={ProteinSequence.className(run)}
                    title={ProteinSequence.description(run)}
                  >
                    {run.text}
                  </span>
                ))}
              </span>
            ))}
          </code>
        </div>
      ))}
    </div>
  );
}
