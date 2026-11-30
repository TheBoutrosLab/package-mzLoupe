import { useRef, useState } from "react";
import type { ReactNode } from "react";

/** Keep peptide evidence and protein context side by side with an accessible divider. */
export function EvidenceWorkspace({
  psms,
  coverage
}: {
  psms: ReactNode;
  coverage: ReactNode;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(65);
  return (
    <div
      className="evidence-workspace"
      ref={container}
      style={{
        gridTemplateColumns: `minmax(0, ${width}fr) 10px minmax(380px, ${100 - width}fr)`
      }}
    >
      <div className="psm-browser">{psms}</div>
      <div
        className="evidence-divider"
        role="separator"
        aria-label="Resize PSM table and protein coverage"
        aria-orientation="vertical"
        aria-valuemin={45}
        aria-valuemax={75}
        aria-valuenow={width}
        tabIndex={0}
        onPointerDown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
        onPointerMove={(event) => {
          if (
            !event.currentTarget.hasPointerCapture(event.pointerId) ||
            !container.current
          )
            return;
          const bounds = container.current.getBoundingClientRect();
          setWidth(
            Math.max(
              45,
              Math.min(75, (100 * (event.clientX - bounds.left)) / bounds.width)
            )
          );
        }}
        onPointerUp={(event) =>
          event.currentTarget.releasePointerCapture(event.pointerId)
        }
        onKeyDown={(event) => {
          if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
          event.preventDefault();
          setWidth((value) =>
            Math.max(45, Math.min(75, value + (event.key === "ArrowRight" ? 5 : -5)))
          );
        }}
      />
      {coverage}
    </div>
  );
}
