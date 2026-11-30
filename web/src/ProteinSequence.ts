import type { ProteinCoverageData } from "./api";

interface SequenceRun {
  start: number;
  stop: number;
  text: string;
  covered: boolean;
  selected: boolean;
  ambiguous: boolean;
}

interface SequenceRow {
  start: number;
  stop: number;
  runs: SequenceRun[];
}

/** Keep coverage geometry and numbered residue layouts independent of their rendering. */
export class ProteinSequence {
  static readonly covered = 1;
  static readonly selected = 2;
  static readonly ambiguous = 4;

  /** Combine overlapping evidence without double-counting residues or losing ambiguity. */
  static flags(data: ProteinCoverageData): Uint8Array {
    const flags = new Uint8Array(data.length);
    for (const interval of data.intervals) {
      const value =
        this.covered |
        (interval.selected ? this.selected : 0) |
        (interval.ambiguous ? this.ambiguous : 0);
      for (let index = interval.start - 1; index < interval.stop; index++)
        flags[index] |= value;
    }
    return flags;
  }

  /** Partition a zero-based slice, optionally ending runs at visual group boundaries. */
  static runs(
    data: ProteinCoverageData,
    flags: Uint8Array,
    start: number,
    stop: number,
    groupWidth = Infinity
  ): SequenceRun[] {
    const runs = [];
    let offset = start;
    while (offset < stop) {
      let end = offset + 1;
      while (
        end < stop &&
        flags[end] === flags[offset] &&
        (end - start) % groupWidth !== 0
      )
        end++;
      runs.push({
        start: offset + 1,
        stop: end,
        text: data.sequence.slice(offset, end),
        covered: Boolean(flags[offset] & this.covered),
        selected: Boolean(flags[offset] & this.selected),
        ambiguous: Boolean(flags[offset] & this.ambiguous)
      });
      offset = end;
    }
    return runs;
  }

  /** Make compact overview segments, retaining selected and ambiguous subregions. */
  static segments(data: ProteinCoverageData): SequenceRun[] {
    return this.runs(data, this.flags(data), 0, data.length).filter((run) => run.covered);
  }

  /** Wrap the sequence while keeping runs inside groups of ten for visual scanning. */
  static rows(data: ProteinCoverageData, width = 40): SequenceRow[] {
    const flags = this.flags(data);
    const rows = [];
    for (let start = 0; start < data.length; start += width) {
      const stop = Math.min(data.length, start + width);
      rows.push({
        start: start + 1,
        stop,
        runs: this.runs(data, flags, start, stop, 10)
      });
    }
    return rows;
  }

  /** Preserve contiguous text when copying; spacing is provided between visual groups. */
  static groups(row: SequenceRow): SequenceRun[][] {
    const groups: SequenceRun[][] = [];
    for (const run of row.runs) {
      const index = Math.floor((run.start - row.start) / 10);
      (groups[index] ??= []).push(run);
    }
    return groups;
  }

  /** Space integer ruler labels according to available pixels, including both ends. */
  static ticks(length: number, width: number): number[] {
    if (length <= 1) return [1];
    const divisions = Math.max(1, Math.floor(width / 90));
    const rough = length / divisions;
    const magnitude = 10 ** Math.floor(Math.log10(rough));
    const step =
      ([1, 2, 5, 10].find((multiple) => multiple * magnitude >= rough) ?? 10) * magnitude;
    const ticks = [1];
    for (let value = step; value < length; value += step) {
      if (
        value > 1 &&
        ((value - 1) / length) * width >= 48 &&
        ((length - value) / length) * width >= 48
      )
        ticks.push(value);
    }
    return [...ticks, length];
  }

  /** Keep residue styling separate from sequence and overview rendering. */
  static className(run: SequenceRun): string {
    const coverage = run.selected
      ? "residue-selected"
      : run.covered
        ? "residue-covered"
        : "";
    return [coverage, run.ambiguous ? "residue-ambiguous" : ""].filter(Boolean).join(" ");
  }

  /** Describe residue positions and uncertainty on hover. */
  static description(run: SequenceRun): string {
    const state = run.selected
      ? "selected peptide"
      : run.covered
        ? "covered"
        : "not covered";
    return `${run.start}–${run.stop} · ${state}${run.ambiguous ? " · ambiguous placement" : ""}`;
  }
}
