import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { test, expect } from "../support/test";

const FILE = fileURLToPath(new URL("../fixtures/change_report.synthetic.json", import.meta.url));
/** Written by tools/change_report.py on two SYNTHETIC rooms that do not fit each other. */
const REFUSED = fileURLToPath(new URL("../fixtures/change_tool_refused.synthetic.json", import.meta.url));
const upload = (page: Page, name: string, text: string) =>
  page.getByLabel(/Choose (a change report|another file)/).setInputFiles({ name, mimeType: "application/json", buffer: Buffer.from(text) });
const camera = (page: Page) => page.locator(".viewport").getAttribute("data-camera");
const panel = (page: Page) => page.getByRole("region", { name: "What changed" });

async function open(page: Page) {
  await page.goto("/");
  await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
  await page.keyboard.press("d");
  await expect(panel(page)).toBeVisible();
}

test.describe("change view", () => {
  test("draws a local file, labels every change and flies to the one selected", async ({ page, errors }) => {
    const sent: string[] = [];
    await page.goto("/");
    await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
    await page.getByRole("button", { name: "Compare two scans" }).click();
    await expect(panel(page)).toContainText("Nothing is uploaded");
    page.on("request", (request) => {
      if (request.method() !== "GET" || request.postData()) sent.push(`${request.method()} ${request.url()}`);
    });
    await page.getByLabel("Choose a change report").setInputFiles(FILE);
    await expect(panel(page)).toContainText("18.4 % of the earlier surface was not seen");
    // Signs and words, not colour alone, in the scene and in the list.
    for (const text of ["+ Appeared 1", "− Disappeared 1", "→ Moved 1"])
      await expect(page.locator(".scene-label", { hasText: text })).toBeVisible();
    await expect(panel(page).getByRole("listitem")).toHaveCount(3);
    await page.waitForTimeout(1500);
    const before = await camera(page);
    const moved = panel(page).getByRole("button", { name: /Moved 1/ });
    await moved.click();
    await expect(moved).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".scene-label.chosen")).toHaveText("→ Moved 1");
    await expect.poll(() => camera(page)).not.toBe(before);
    expect(sent).toEqual([]);
    expect(errors).toEqual([]);
  });

  test("refuses a bad file with the reason and keeps the earlier one", async ({ page }) => {
    await open(page);
    await upload(page, "broken.json", "{");
    const alert = panel(page).getByRole("alert");
    await expect(alert).toContainText("broken.json: The file is not valid JSON.");
    await expect(page.locator(".scene-label")).toHaveCount(0);
    await upload(page, "good.json", readFileSync(FILE, "utf8"));
    await expect(alert).toHaveCount(0);
    await upload(page, "percent.json", readFileSync(FILE, "utf8").replace("0.184", "18.4"));
    await expect(alert).toContainText('"unseen_share" must be a number from 0 to 1');
    await expect(alert).toContainText("The earlier file is still shown.");
    await expect(page.locator(".scene-label")).toHaveCount(3);
    await expect(panel(page)).toContainText("18.4 %");
  });

  test("shows why two scans could not be compared, and never that nothing changed", async ({ page }) => {
    await open(page);
    await page.getByLabel("Choose a change report").setInputFiles(REFUSED);
    const alert = panel(page).getByRole("alert");
    await expect(alert).toContainText("These two scans could not be compared.");
    await expect(alert).toContainText("another pose 6.80 m away");
    await expect(panel(page)).not.toContainText("No change found");
    await expect(page.locator(".scene-label, .change-list")).toHaveCount(0);
  });

  test("treats text in the file and its name as text", async ({ page }) => {
    await open(page);
    const report = { ...JSON.parse(readFileSync(FILE, "utf8")), note: "<img src=x onerror=\"document.title='run'\">" };
    await upload(page, "<b>name</b>.json", JSON.stringify(report));
    await expect(panel(page)).toContainText("<img src=x onerror=");
    await expect(panel(page)).toContainText("<b>name</b>.json");
    await expect(panel(page).locator("img, .change-name b")).toHaveCount(0);
    await expect(page).not.toHaveTitle("run");
  });

  test("works from the keyboard and leaves the studio as it was", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
    const layers = page.locator(".layer-row input:checked");
    const before = await layers.count();
    await page.keyboard.press("d");
    await expect(page.locator("#change-title")).toBeFocused();
    await page.getByLabel("Choose a change report").setInputFiles(FILE);
    await expect(layers).toHaveCount(1);
    await panel(page).getByRole("button", { name: /Show all/ }).focus();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(page.locator(".scene-label.chosen")).toHaveText("+ Appeared 1");
    await page.keyboard.press("Escape");
    await expect(panel(page)).toHaveCount(0);
    await expect(page.locator(".scene-label")).toHaveCount(0);
    await expect(layers).toHaveCount(before);
    await expect(page.getByRole("button", { name: "Compare two scans" })).toBeFocused();
  });

  test("Esc closes the panel while its file button has the focus", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
    await page.keyboard.press("d");
    await page.getByLabel("Choose a change report").focus();
    await page.keyboard.press("Escape");
    await expect(panel(page)).toHaveCount(0);
  });

  test("has no serious axe violations, empty, loaded or refused", async ({ page }) => {
    const serious = async () =>
      (await new AxeBuilder({ page }).include(".spatial-main").analyze()).violations
        .filter((v) => v.impact === "serious" || v.impact === "critical")
        .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
    await open(page);
    expect(await serious()).toEqual([]);
    await page.getByLabel("Choose a change report").setInputFiles(FILE);
    await panel(page).getByRole("button", { name: /Moved 1/ }).click();
    expect(await serious()).toEqual([]);
    await upload(page, "broken.json", "{");
    await expect(panel(page).getByRole("alert")).toBeVisible();
    expect(await serious()).toEqual([]);
  });

  test.describe("on a phone", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    test("opens from the menu, and list and boxes share the screen", async ({ page }) => {
      await page.goto("/");
      await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
      await page.getByRole("button", { name: "Toggle layer dock" }).tap();
      await page.getByRole("button", { name: "Compare two scans" }).tap();
      await expect(page.locator(".layer-dock.open")).toHaveCount(0);
      await page.getByLabel("Choose a change report").setInputFiles(FILE);
      await panel(page).getByRole("button", { name: /Disappeared 1/ }).tap();
      const chosen = page.locator(".scene-label.chosen");
      await expect(chosen).toHaveText("− Disappeared 1");
      await page.waitForTimeout(1200);
      const box = (await panel(page).boundingBox())!,
        mark = (await chosen.boundingBox())!;
      expect(mark.y + mark.height).toBeLessThanOrEqual(box.y);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
      // The unseen share stays in sight however far the list is scrolled.
      await panel(page).evaluate((e) => e.scrollTo(0, e.scrollHeight));
      await expect(page.locator(".change-unseen")).toBeInViewport();
      await page.getByRole("button", { name: "Close the change view" }).tap();
      await expect(panel(page)).toHaveCount(0);
      await expect(page.getByRole("button", { name: "Toggle layer dock" })).toBeFocused();
    });
  });
});
