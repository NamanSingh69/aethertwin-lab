import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { STEPS } from "../../src/tour/content";
import { test, expect } from "../support/test";

test.use({ mockOptions: { labReplay: true } });

const start = (page: Page) => page.getByRole("button", { name: "Take the guided tour" });
const card = (page: Page) => page.getByRole("region", { name: /.+/ }).and(page.locator(".tour-card"));
const heading = (page: Page) => page.locator(".tour-card h2");
const camera = (page: Page) => page.locator(".viewport").getAttribute("data-camera");
const label = (page: Page) => page.locator(".scene-label").first();
const serious = async (page: Page, scope: string) =>
  (await new AxeBuilder({ page }).include(scope).analyze()).violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);

async function open(page: Page) {
  await page.goto("/");
  await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
  await expect(start(page)).toBeVisible();
}

test.describe("guided tour", () => {
  test("never starts by itself, and its code loads only when asked for", async ({ page }) => {
    const scripts: string[] = [];
    page.on("request", (request) => scripts.push(new URL(request.url()).pathname));
    await open(page);
    await page.waitForTimeout(1500);
    await expect(page.locator(".tour-card")).toHaveCount(0);
    expect(scripts.filter((path) => /Tour|ChangePanel|annotations/.test(path))).toEqual([]);
    await start(page).click();
    await expect(card(page)).toBeVisible();
    expect(scripts.some((path) => /Tour/.test(path))).toBe(true);
  });

  test("gives the camera back when the change view takes over", async ({ page }) => {
    const isometric = "11.0 -13.0 12.6"; // the preset chosen in the studio, on the mock map
    await open(page);
    await page.keyboard.press("g");
    await expect(card(page)).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await expect(heading(page)).toHaveText(STEPS[1]!.title);
    await expect.poll(() => camera(page)).not.toMatch(/^11\.0 -13\.0/); // the start and the preset
    await page.keyboard.press("d");
    await expect(page.locator("#change-title")).toBeFocused();
    await expect.poll(() => camera(page), { timeout: 15_000 }).toBe(isometric);
    await page.waitForTimeout(1500);
    expect(await camera(page)).toBe(isometric);
  });

  test("a label drawn anew for a sweep is in place at once, without a blink", async ({ page }) => {
    await open(page);
    await page.keyboard.press("g");
    await expect(card(page)).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await expect(heading(page)).toHaveText(STEPS[1]!.title);
    await expect(label(page)).toBeVisible();
    await page.evaluate(() => {
      const seen: string[] = ((window as unknown as { seen: string[] }).seen = []);
      new MutationObserver((records) => {
        for (const node of records.flatMap((record) => [...record.addedNodes]))
          if (node instanceof HTMLElement && node.matches(".scene-labels")) seen.push(getComputedStyle(node.firstElementChild!).visibility);
      }).observe(document.querySelector(".scene-labels")!.parentElement!, { childList: true });
    });
    const seen = () => page.evaluate(() => (window as unknown as { seen: string[] }).seen);
    await expect.poll(async () => (await seen()).length).toBeGreaterThanOrEqual(3);
    expect(new Set(await seen())).toEqual(new Set(["visible"]));
  });

  test("walks all five steps with the mouse, moves the camera and points at the scene", async ({ page, errors }) => {
    await open(page);
    const layers = page.locator(".layer-row input:checked");
    const before = await layers.count();
    await start(page).click();
    const marks = ["The cart", "Laser", "Scanned from here", "Worked-out position", "The only place the laser stood"];
    let view = await camera(page);
    for (const [i, step] of STEPS.entries()) {
      await expect(heading(page)).toHaveText(step.title);
      await expect(card(page)).toContainText(`step ${i + 1} of 5`);
      await expect(card(page).locator("code").first()).toBeVisible();
      await expect(label(page)).toHaveText(marks[i]!);
      await expect(label(page)).toBeVisible();
      await expect(layers).toHaveCount(step.layers.length);
      await expect.poll(() => camera(page)).not.toBe(view);
      view = await camera(page);
      if (i === 1) await expect(page.getByRole("button", { name: "Back" })).toBeEnabled();
      await page.getByRole("button", { name: i === 4 ? "Finish" : "Next" }).click();
    }
    await expect(page.locator(".tour-card, .scene-label")).toHaveCount(0);
    await expect(layers).toHaveCount(before);
    await expect(start(page)).toBeFocused();
    expect(errors).toEqual([]);
  });

  test("works from the keyboard alone: start, next, back, leave", async ({ page, service }) => {
    await open(page);
    await page.keyboard.press("g");
    await expect(heading(page)).toBeFocused();
    await page.keyboard.press("ArrowRight");
    await expect(heading(page)).toHaveText(STEPS[1]!.title);
    await page.keyboard.press("ArrowLeft");
    await expect(heading(page)).toHaveText(STEPS[0]!.title);
    await page.keyboard.press("ArrowLeft");
    await expect(heading(page)).toHaveText(STEPS[0]!.title);
    // Through the buttons: leave lies before the heading, next after it; stepping back to the start keeps
    // the focus on a live control.
    await page.keyboard.press("Shift+Tab");
    await expect(page.getByRole("button", { name: "Leave the tour" })).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Next" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(heading(page)).toHaveText(STEPS[1]!.title);
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Enter");
    await expect(heading(page)).toHaveText(STEPS[0]!.title);
    await expect(page.getByRole("button", { name: "Next" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(page.locator(".tour-card")).toHaveCount(0);
    await expect(start(page)).toBeFocused();
    // A shared service is never paused by a visitor's tour.
    expect(service.commands).toEqual([]);
  });

  test("has no serious axe violations on any step", async ({ page }) => {
    await open(page);
    await start(page).click();
    for (const step of STEPS) {
      await expect(heading(page)).toHaveText(step.title);
      expect(await serious(page, ".spatial-main"), step.id).toEqual([]);
      if (step !== STEPS.at(-1)) await page.keyboard.press("ArrowRight");
    }
  });

  test.describe("with reduced motion", () => {
    test.use({ reducedMotion: "reduce" });
    test("cuts to each view instead of flying there", async ({ page }) => {
      await open(page);
      await start(page).click();
      await expect(label(page)).toBeVisible();
      // The label is placed anew on every frame, so it stands still only when the camera does.
      const at = () => label(page).evaluate((e) => e.style.transform);
      await page.waitForTimeout(300);
      const first = await at();
      for (let i = 0; i < 4; i++) {
        await page.waitForTimeout(100);
        expect(await at()).toBe(first);
      }
    });
  });

  test.describe("on a phone", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    test("fits, keeps its buttons in reach and the marked place clear of the card", async ({ page }) => {
      await open(page);
      await start(page).tap();
      for (const step of STEPS) {
        await expect(heading(page)).toHaveText(step.title);
        await expect(label(page)).toBeVisible();
        await page.waitForTimeout(1200);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
        // The rays and their label are drawn anew for every sweep, so one reading can fall between two of them.
        let mark = { x: 0, y: 0, width: 0, height: 0 };
        await expect(async () => {
          const found = await label(page).boundingBox();
          expect(found).not.toBeNull();
          mark = found!;
        }).toPass();
        const box = (await card(page).boundingBox())!,
          next = (await page.locator(".tour-actions .primary").boundingBox())!;
        expect(box.height).toBeLessThan(844 * 0.6);
        expect(mark.y + mark.height, step.id).toBeLessThanOrEqual(box.y);
        const strip = (await page.locator(".sensor-warning").boundingBox())!;
        expect(mark.y, step.id).toBeGreaterThanOrEqual(strip.y + strip.height);
        expect(next.height).toBeGreaterThanOrEqual(44);
        expect(next.y + next.height).toBeLessThanOrEqual(box.y + box.height + 1);
        await page.locator(".tour-actions .primary").tap();
      }
      await expect(page.locator(".tour-card")).toHaveCount(0);
    });
  });
});

test.describe("guided tour on other data", () => {
  test.use({ mockOptions: {} });
  test("is not offered: its figures describe the lab twin only", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
    await expect(start(page)).toHaveCount(0);
    await page.keyboard.press("g");
    await page.waitForTimeout(500);
    await expect(page.locator(".tour-card")).toHaveCount(0);
  });
});
