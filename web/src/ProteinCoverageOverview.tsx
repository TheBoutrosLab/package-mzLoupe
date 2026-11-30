import { useId, useMemo } from "react";
import { useElementSize } from "@mantine/hooks";
import type { ProteinCoverageData } from "./api";
import { ProteinSequence } from "./ProteinSequence";

interface Props {
  coverage: ProteinCoverageData;
  position: number;
  onNavigate: (position: number) => void;
}

/** Draw a pixel-sized SVG ruler; navigation never changes the selected PSM. */
export function ProteinCoverageOverview({ coverage, position, onNavigate }: Props) {
  const { ref, width } = useElementSize<HTMLDivElement>();
  const identifier = useId();
  const segments = useMemo(() => ProteinSequence.segments(coverage), [coverage]);
  const ticks = ProteinSequence.ticks(coverage.length, width - 12);
  const trackWidth = Math.max(1, width - 12);
  const scale = (offset: number) => 6 + (trackWidth * offset) / coverage.length;

  return (
    <div
      className="coverage-overview"
      ref={ref}
    >
      <h3>Full protein</h3>
      <svg
        className="coverage-map"
        role="slider"
        tabIndex={0}
        aria-label="Protein sequence position"
        aria-describedby={identifier}
        aria-valuemin={1}
        aria-valuemax={coverage.length}
        aria-valuenow={position}
        aria-valuetext={`Residue ${position} of ${coverage.length}`}
        onClick={(event) => {
          const bounds = event.currentTarget.getBoundingClientRect();
          const fraction = (event.clientX - bounds.left - 6) / trackWidth;
          onNavigate(
            Math.max(
              1,
              Math.min(coverage.length, Math.floor(fraction * coverage.length) + 1)
            )
          );
        }}
        onKeyDown={(event) => {
          const step = event.shiftKey ? 10 : 1;
          const destinations: Record<string, number> = {
            ArrowLeft: position - step,
            ArrowRight: position + step,
            Home: 1,
            End: coverage.length
          };
          if (!(event.key in destinations)) return;
          event.preventDefault();
          onNavigate(Math.max(1, Math.min(coverage.length, destinations[event.key])));
        }}
      >
        <title>Coverage along {coverage.accession}</title>
        <desc id={identifier}>
          Covered regions are teal; the selected peptide is orange. Click to locate a
          residue in the sequence. Use arrow keys to move, Shift for ten residues, and
          Home or End for the first or last residue.
        </desc>
        <rect
          className="coverage-map-track"
          x={6}
          y={22}
          width={trackWidth}
          height={14}
          rx={3}
        />
        {segments.map((segment) => (
          <rect
            key={segment.start}
            className={`coverage-map-segment${segment.selected ? " is-selected" : ""}`}
            x={scale(segment.start - 1)}
            y={22}
            width={(trackWidth * (segment.stop - segment.start + 1)) / coverage.length}
            height={14}
            rx={2}
          >
            <title>{ProteinSequence.description(segment)}</title>
          </rect>
        ))}
        {coverage.intervals
          .filter((interval) => interval.selected)
          .map((interval) => (
            <path
              key={`${interval.start}:${interval.stop}`}
              className="coverage-map-peptide-marker"
              d={`M ${scale((interval.start + interval.stop - 1) / 2) - 4} 10 h 8 l -4 6 Z`}
            />
          ))}
        <line
          className="coverage-map-position"
          x1={scale(position - 0.5)}
          x2={scale(position - 0.5)}
          y1={19}
          y2={39}
        />
        {ticks.map((tick) => (
          <g key={tick}>
            <line
              x1={scale(tick === coverage.length ? coverage.length : tick - 1)}
              x2={scale(tick === coverage.length ? coverage.length : tick - 1)}
              y1={44}
              y2={49}
              stroke="currentColor"
            />
            <text
              x={scale(tick === coverage.length ? coverage.length : tick - 1)}
              y={66}
              textAnchor={
                tick === 1 ? "start" : tick === coverage.length ? "end" : "middle"
              }
            >
              {tick.toLocaleString()}
            </text>
          </g>
        ))}
      </svg>
      <div className="coverage-legend">
        <span>
          <i
            className="coverage-swatch"
            aria-hidden="true"
          />
          Covered
        </span>
        <span>
          <i
            className="coverage-swatch is-selected"
            aria-hidden="true"
          />
          Selected peptide
        </span>
      </div>
    </div>
  );
}
