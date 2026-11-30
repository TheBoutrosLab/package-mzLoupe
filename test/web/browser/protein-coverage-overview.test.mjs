import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import { ApiSession } from "../fixtures/ApiSession.mjs";
import { BrowserArtifacts } from "../browser-artifacts.mjs";

const require = createRequire(new URL("../../../web/package.json", import.meta.url));
const { chromium, expect } = require("@playwright/test");

/** Supply long illustrative coverage to exercise navigation and responsive sequence rows. */
function longCoverage(data) {
  const letters = "ACDEFGHIKLMNPQRSTVWY";
  const sequence = Array.from(
    { length: 1200 },
    (_, index) => letters[(index * 7 + Math.floor(index / 11)) % letters.length]
  );
  sequence.splice(126, 7, ..."PEPTIDE");
  const intervals = [
    [15, 36],
    [48, 65],
    [86, 108],
    [127, 133],
    [155, 174],
    [196, 221],
    [245, 265],
    [280, 303],
    [380, 402],
    [447, 468],
    [554, 580],
    [683, 706],
    [779, 802],
    [861, 884],
    [973, 996],
    [1110, 1140]
  ].map(([start, stop]) => ({
    start,
    stop,
    peptide: sequence.slice(start - 1, stop).join(""),
    selected: start === 127,
    ambiguous: false,
    origin: "idXML",
    psms: 2
  }));
  const residues = intervals.reduce(
    (sum, interval) => sum + interval.stop - interval.start + 1,
    0
  );
  return {
    ...data,
    sequence: sequence.join(""),
    length: sequence.length,
    description: "Illustrative long-protein coverage",
    intervals,
    covered_residues: residues,
    coverage_percent: (100 * residues) / sequence.length,
    unambiguous_percent: (100 * residues) / sequence.length,
    warnings: { ambiguous: 0, invalid_reported: 0, unmatched: 0, inferred: 0 }
  };
}

test("SVG protein overview navigates locally and keeps PSM selection and measured data intact", async () => {
  const api = new ApiSession("coverage_browser_api.py");
  let browser;
  try {
    await api.ready;
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({
      viewport: { width: 1800, height: 1200 },
      reducedMotion: "reduce"
    });
    const errors = [];
    const requests = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => requests.push(new URL(request.url()).pathname));
    await api.route(page);
    await page.route("**/proteins?*", async (route) => {
      const url = new URL(route.request().url());
      const response = await api.request({
        method: "GET",
        url: url.pathname + url.search
      });
      if (response.body.coverage)
        response.body.coverage = longCoverage(response.body.coverage);
      await route.fulfill({ status: response.status, json: response.body });
    });
    await page.route("**/coverage?*", async (route) => {
      const url = new URL(route.request().url());
      const response = await api.request({
        method: "GET",
        url: url.pathname + url.search
      });
      await route.fulfill({ status: response.status, json: longCoverage(response.body) });
    });
    await page.goto("https://mzloupe.test");
    await page.getByRole("cell", { name: "scan=80", exact: true }).first().click();
    const panel = page.getByRole("region", {
      name: "Protein sequence coverage",
      exact: true
    });
    const ruler = panel.getByRole("slider", { name: "Protein sequence position" });
    await expect(ruler).toHaveAttribute("aria-valuemax", "1200");
    await expect(ruler).toHaveAttribute("aria-valuenow", "127");
    const selectedText = async () =>
      (await panel.locator(".protein-sequence .residue-selected").allTextContents()).join(
        ""
      );
    await expect.poll(selectedText).toBe("PEPTIDE");
    assert.equal(await panel.locator(".coverage-map-segment.is-selected").count(), 1);
    const selectedRow = await page.locator(".psm-datatable tr.selected").innerText();
    const before = requests.filter((url) =>
      /\/spectra\/|\/xic$|\/annotations$|\/coverage$/.test(url)
    ).length;
    await panel.scrollIntoViewIfNeeded();
    const pageScroll = await page.evaluate(() => window.scrollY);
    await ruler.focus();
    await ruler.press("End");
    await expect(ruler).toHaveAttribute("aria-valuenow", "1200");
    const focused = panel.locator('[data-focused="true"]');
    await expect(focused).toHaveAttribute("data-stop", "1200");
    await expect.poll(() => panel.evaluate((node) => node.scrollTop)).toBeGreaterThan(0);
    assert.equal(await page.evaluate(() => window.scrollY), pageScroll);
    assert.equal(await selectedText(), "PEPTIDE");
    assert.equal(
      await page.locator(".psm-datatable tr.selected").innerText(),
      selectedRow
    );
    await ruler.press("Shift+ArrowLeft");
    await expect(ruler).toHaveAttribute("aria-valuenow", "1190");
    await ruler.press("Home");
    await expect(ruler).toHaveAttribute("aria-valuenow", "1");
    await ruler.press("ArrowLeft");
    await expect(ruler).toHaveAttribute("aria-valuenow", "1");

    // Pointer navigation uses the displayed SVG width, including after resizing.
    await panel.evaluate((node) => {
      node.scrollTop = 0;
    });
    const bounds = await ruler.boundingBox();
    await ruler.click({ position: { x: bounds.width - 7, y: 30 } });
    await expect
      .poll(async () => Number(await ruler.getAttribute("aria-valuenow")))
      .toBeGreaterThan(1190);
    await panel.getByRole("button", { name: "Show peptide", exact: true }).click();
    await expect(ruler).toHaveAttribute("aria-valuenow", "127");
    assert.equal(await selectedText(), "PEPTIDE");
    assert.equal(
      requests.filter((url) => /\/spectra\/|\/xic$|\/annotations$|\/coverage$/.test(url))
        .length,
      before
    );

    // A narrower viewport reflows groups without losing sequence text or shrinking labels.
    await page.setViewportSize({ width: 640, height: 1100 });
    await panel.evaluate((node) => {
      node.scrollTop = 0;
    });
    await expect
      .poll(async () =>
        Number(
          await panel.locator(".protein-sequence-row").first().getAttribute("data-stop")
        )
      )
      .toBeLessThan(60);
    const fit = await panel.evaluate((node) => ({
      width: node.clientWidth,
      content: node.scrollWidth
    }));
    assert.ok(fit.content <= fit.width + 1, JSON.stringify(fit));
    const sequence = (
      await panel.locator(".protein-sequence-row code").allTextContents()
    ).join("");
    assert.equal(sequence.length, 1200);
    assert.equal(sequence.slice(126, 133), "PEPTIDE");
    assert.equal(await ruler.locator("text").last().textContent(), "1,200");
    assert.equal(
      await ruler.evaluate((node) => getComputedStyle(node.querySelector("text")).fill),
      "rgb(0, 0, 0)"
    );
    await panel.screenshot({
      path: BrowserArtifacts.path("mzloupe-protein-coverage-overview.png")
    });
    const colors = await panel.evaluate((node) => ({
      segment: getComputedStyle(node.querySelector(".coverage-map-segment.is-selected"))
        .fill,
      swatch: getComputedStyle(node.querySelector(".coverage-swatch.is-selected"))
        .backgroundColor
    }));
    assert.equal(colors.segment, colors.swatch);
    await panel.getByRole("tab", { name: "P002", exact: true }).click();
    await expect(ruler).toHaveAttribute("aria-valuenow", "127");
    await expect(panel.locator('[data-focused="true"]')).toHaveCount(0);
    assert.deepEqual(errors, []);
  } catch (error) {
    await BrowserArtifacts.captureFailure(browser, "protein-overview");
    throw error;
  } finally {
    await browser?.close();
    await api.close();
  }
});
