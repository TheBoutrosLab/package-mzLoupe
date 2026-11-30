import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(new URL("../../../web/package.json", import.meta.url));
const ts = require("typescript");
const source = await readFile(
  new URL("../../../web/src/ProteinSequence.ts", import.meta.url),
  "utf8"
);
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 }
}).outputText;
const { ProteinSequence } = await import(
  "data:text/javascript;base64," + Buffer.from(compiled).toString("base64")
);

test("protein row wrapping preserves sequence, numbering, and peptide highlights", () => {
  const data = {
    sequence: "MPEPTIDEKAAA",
    length: 12,
    intervals: [
      { start: 2, stop: 8, selected: true, ambiguous: false },
      { start: 8, stop: 12, selected: false, ambiguous: false }
    ]
  };
  const rows = ProteinSequence.rows(data, 5);
  assert.deepEqual(
    rows.map((row) => [row.start, row.stop]),
    [
      [1, 5],
      [6, 10],
      [11, 12]
    ]
  );
  const runs = rows.flatMap((row) => row.runs);
  assert.equal(runs.map((run) => run.text).join(""), data.sequence);
  assert.equal(
    runs
      .filter((run) => run.selected)
      .map((run) => run.text)
      .join(""),
    "PEPTIDE"
  );
  assert.equal(
    runs
      .filter((run) => run.covered)
      .map((run) => run.text)
      .join(""),
    "PEPTIDEKAAA"
  );
});

test("ambiguous residue styling is preserved under the selected peptide", () => {
  const data = {
    sequence: "AAAA",
    length: 4,
    intervals: [
      { start: 1, stop: 3, selected: true, ambiguous: true },
      { start: 2, stop: 4, selected: false, ambiguous: true }
    ]
  };
  const rows = ProteinSequence.rows(data);
  assert.equal(rows[0].runs.map((run) => run.text).join(""), "AAAA");
  assert.equal(
    ProteinSequence.className(rows[0].runs[0]),
    "residue-selected residue-ambiguous"
  );
  assert.match(ProteinSequence.description(rows[0].runs[0]), /ambiguous placement/);
});

test("sequence groups preserve residues and selection across a ten-residue boundary", () => {
  const data = {
    sequence: "ACDEFGHIKLMNPQRSTVWYACD",
    length: 23,
    intervals: [{ start: 9, stop: 13, selected: true, ambiguous: false }]
  };
  const rows = ProteinSequence.rows(data, 20);
  const groups = rows.flatMap((row) => ProteinSequence.groups(row));
  assert.deepEqual(
    groups.map((group) => group.map((run) => run.text).join("")),
    ["ACDEFGHIKL", "MNPQRSTVWY", "ACD"]
  );
  assert.equal(
    groups
      .flat()
      .filter((run) => run.selected)
      .map((run) => run.text)
      .join(""),
    "KLMNP"
  );
  assert.equal(
    groups
      .flat()
      .map((run) => run.text)
      .join(""),
    data.sequence
  );
});

test("overview segments merge overlapping evidence and retain terminal residues and uncertainty", () => {
  const data = {
    sequence: "A".repeat(25),
    length: 25,
    intervals: [
      { start: 1, stop: 8, selected: false, ambiguous: false },
      { start: 5, stop: 10, selected: false, ambiguous: false },
      { start: 9, stop: 12, selected: true, ambiguous: true },
      { start: 25, stop: 25, selected: false, ambiguous: false }
    ]
  };
  const segments = ProteinSequence.segments(data);
  assert.deepEqual(
    segments.map(({ start, stop, selected, ambiguous }) => ({
      start,
      stop,
      selected,
      ambiguous
    })),
    [
      { start: 1, stop: 8, selected: false, ambiguous: false },
      { start: 9, stop: 12, selected: true, ambiguous: true },
      { start: 25, stop: 25, selected: false, ambiguous: false }
    ]
  );
  assert.deepEqual(ProteinSequence.segments({ ...data, intervals: [] }), []);
});

test("protein rulers keep integer endpoints and avoid crowded intermediate labels", () => {
  assert.deepEqual(ProteinSequence.ticks(1, 350), [1]);
  assert.deepEqual(ProteinSequence.ticks(2, 350), [1, 2]);
  for (const length of [20, 320, 34350]) {
    for (const width of [180, 320, 700]) {
      const ticks = ProteinSequence.ticks(length, width);
      assert.equal(ticks[0], 1);
      assert.equal(ticks.at(-1), length);
      assert.equal(new Set(ticks).size, ticks.length);
      assert.ok(ticks.every(Number.isInteger));
      for (let index = 1; index < ticks.length; index++)
        assert.ok(((ticks[index] - ticks[index - 1]) / length) * width >= 48);
    }
  }
});
