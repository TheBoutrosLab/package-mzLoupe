import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import { ApiSession } from "../fixtures/ApiSession.mjs";
import { BrowserArtifacts } from "../browser-artifacts.mjs";

const require = createRequire(new URL("../../../web/package.json", import.meta.url));
const { chromium, expect } = require("@playwright/test");

test("Project FASTA drives shared-protein coverage beside a scrollable PSM table", async () => {
  const api = new ApiSession("coverage_browser_api.py");
  let browser;
  let release;
  let unblock;
  let releaseChoices;
  let unblockChoices;
  try {
    await api.ready;
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1800, height: 1200 } });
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
      if (releaseChoices) {
        const pending = releaseChoices;
        releaseChoices = undefined;
        await pending;
      }
      await route.fulfill({ status: response.status, json: response.body });
    });
    await page.route("**/coverage?*", async (route) => {
      const url = new URL(route.request().url());
      const response = await api.request({
        method: "GET",
        url: url.pathname + url.search
      });
      if (release) {
        const pending = release;
        release = undefined;
        await pending;
      }
      await route.fulfill({ status: response.status, json: response.body });
    });
    await page.goto("https://mzloupe.test");
    const panel = page.getByRole("region", {
      name: "Protein sequence coverage",
      exact: true
    });
    const countChoices = () => requests.filter((url) => url.endsWith("/proteins")).length;
    const countCoverage = () =>
      requests.filter((url) => url.endsWith("/coverage")).length;
    const initialChoices = countChoices();
    const initialCoverage = countCoverage();
    await page.getByRole("cell", { name: "scan=80", exact: true }).first().click();
    await expect(panel.getByRole("tab", { name: "P001", exact: true })).toBeVisible();
    await expect(panel.getByLabel("55.0% coverage", { exact: true })).toBeVisible();
    await expect(
      panel.locator(".protein-sequence .residue-selected").filter({ hasText: "PEPTIDE" })
    ).toHaveCount(1);
    await expect(panel.getByText(/all 2 fractions/)).toBeVisible();
    assert.equal(countChoices() - initialChoices, 1);
    assert.equal(countCoverage(), initialCoverage);
    const before = requests.filter((url) =>
      /\/spectra\/|\/xic$|\/annotations$/.test(url)
    ).length;
    await panel.getByRole("tab", { name: "P002", exact: true }).click();
    await expect(panel.getByLabel("77.8% coverage", { exact: true })).toBeVisible();
    assert.equal(countCoverage() - initialCoverage, 1);
    await expect(panel.locator(".protein-sequence .residue-selected")).toHaveCount(2);
    await expect(panel.locator(".coverage-notes")).not.toHaveAttribute("open", "");
    await panel.locator(".coverage-notes summary").click();
    await expect(panel.getByText(/multiple possible positions/)).toBeVisible();
    assert.equal(
      requests.filter((url) => /\/spectra\/|\/xic$|\/annotations$/.test(url)).length,
      before
    );

    const table = page.locator(".psm-datatable");
    const scroll = table.locator(".mantine-ScrollArea-viewport");
    assert.ok(await scroll.evaluate((node) => node.scrollWidth > node.clientWidth));
    await scroll.evaluate((node) => {
      node.scrollLeft = 100;
    });
    const left = await scroll.evaluate((node) => node.scrollLeft);
    await panel.getByRole("tab", { name: "P001", exact: true }).click();
    await expect(panel.getByLabel("55.0% coverage", { exact: true })).toBeVisible();
    assert.equal(await scroll.evaluate((node) => node.scrollLeft), left);
    assert.equal(countCoverage() - initialCoverage, 1);
    const divider = page.getByRole("separator", {
      name: "Resize PSM table and protein coverage"
    });
    await divider.focus();
    await divider.press("ArrowLeft");
    await expect(divider).toHaveAttribute("aria-valuenow", "60");
    await panel.screenshot({
      path: BrowserArtifacts.path("mzloupe-protein-coverage.png")
    });
    await page
      .locator(".evidence-workspace")
      .screenshot({ path: BrowserArtifacts.path("mzloupe-coverage-workspace.png") });

    await page.getByRole("textbox", { name: "PSM scope", exact: true }).click();
    await page.getByRole("option", { name: "All sample fractions", exact: true }).click();
    await expect(page.getByRole("cell", { name: "KAAA", exact: true })).toBeVisible();

    // Protein replies for an older PSM must not overwrite the newly selected peptide.
    const beforeDelayedCoverage = countCoverage();
    release = new Promise((resolve) => {
      unblock = resolve;
    });
    await panel.getByRole("tab", { name: "P002", exact: true }).click();
    await expect
      .poll(() => requests.filter((url) => url.endsWith("/coverage")).length)
      .toBeGreaterThan(beforeDelayedCoverage);
    await page.getByRole("cell", { name: "KAAA", exact: true }).click();
    await expect(panel.getByRole("tab", { name: "P002", exact: true })).toHaveCount(0);
    await expect
      .poll(async () =>
        (
          await panel.locator(".protein-sequence .residue-selected").allTextContents()
        ).join("")
      )
      .toBe("KAAA");
    unblock();
    await expect
      .poll(async () =>
        (
          await panel.locator(".protein-sequence .residue-selected").allTextContents()
        ).join("")
      )
      .toBe("KAAA");

    await page.getByRole("cell", { name: "scan=84", exact: true }).first().click();
    const mappedProtein = panel.getByRole("textbox", {
      name: "Mapped protein",
      exact: true
    });
    await expect(mappedProtein).toBeVisible();
    await mappedProtein.click();
    await mappedProtein.fill("P005");
    await page.getByRole("option", { name: "P005", exact: true }).click();
    await expect(panel.locator(".coverage-summary strong[title]")).toHaveText("P005");

    // Delayed bundled choices/coverage must also lose to a newer PSM selection.
    releaseChoices = new Promise((resolve) => {
      unblockChoices = resolve;
    });
    const beforeDelayedChoices = countChoices();
    await page.getByRole("cell", { name: "scan=76", exact: true }).first().click();
    await expect.poll(countChoices).toBeGreaterThan(beforeDelayedChoices);
    await page.getByRole("cell", { name: "KAAA", exact: true }).click();
    await expect
      .poll(async () =>
        (
          await panel.locator(".protein-sequence .residue-selected").allTextContents()
        ).join("")
      )
      .toBe("KAAA");
    unblockChoices();
    await expect(panel.getByRole("tab", { name: "P002", exact: true })).toHaveCount(0);
    await expect
      .poll(async () =>
        (
          await panel.locator(".protein-sequence .residue-selected").allTextContents()
        ).join("")
      )
      .toBe("KAAA");

    await page.getByRole("button", { name: "Project setup", exact: true }).click();
    const input = page.getByRole("textbox", {
      name: "Protein database FASTA",
      exact: true
    });
    await expect(input).toHaveValue(/database\.fasta$/);
    const original = await input.inputValue();
    await input.fill("/missing/database.fasta");
    await expect(
      page.getByText("File does not exist: /missing/database.fasta", { exact: true })
    ).toBeVisible();
    await page
      .getByRole("region", { name: "Protein sequence coverage", exact: true })
      .count();
    assert.deepEqual(errors, []);
  } catch (error) {
    await BrowserArtifacts.captureFailure(browser, "protein-coverage");
    throw error;
  } finally {
    unblock?.();
    unblockChoices?.();
    await browser?.close();
    await api.close();
  }
});

test("bundled coverage errors keep protein choices available without a second request", async () => {
  const api = new ApiSession("coverage_browser_api.py");
  let browser;
  try {
    await api.ready;
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1800, height: 1200 } });
    const requests = [];
    const errors = [];
    page.on("request", (request) => requests.push(new URL(request.url()).pathname));
    page.on("pageerror", (error) => errors.push(error.message));
    await api.route(page);
    await page.route("**/proteins?*", async (route) => {
      const url = new URL(route.request().url());
      const response = await api.request({
        method: "GET",
        url: url.pathname + url.search
      });
      response.body.coverage = null;
      response.body.coverage_error =
        "Protein FASTA read failed for the preferred protein";
      await route.fulfill({ status: response.status, json: response.body });
    });
    await page.goto("https://mzloupe.test");
    await page.getByRole("cell", { name: "scan=80", exact: true }).first().click();
    const panel = page.getByRole("region", {
      name: "Protein sequence coverage",
      exact: true
    });
    const message = panel.getByRole("alert");
    await expect(message).toContainText("Protein FASTA read failed");
    await expect(panel.getByRole("tab", { name: "P002", exact: true })).toBeVisible();
    assert.equal(requests.filter((url) => url.endsWith("/coverage")).length, 0);
    await panel.getByRole("tab", { name: "P002", exact: true }).click();
    await expect(panel.getByLabel("77.8% coverage", { exact: true })).toBeVisible();
    await expect(message).toHaveCount(0);
    assert.equal(requests.filter((url) => url.endsWith("/coverage")).length, 1);
    await panel.getByRole("tab", { name: "P001", exact: true }).click();
    await expect(message).toContainText("Protein FASTA read failed");
    assert.equal(requests.filter((url) => url.endsWith("/coverage")).length, 1);
    assert.deepEqual(errors, []);
  } catch (error) {
    await BrowserArtifacts.captureFailure(browser, "protein-coverage-error");
    throw error;
  } finally {
    await browser?.close();
    await api.close();
  }
});
