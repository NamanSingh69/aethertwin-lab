import type { Page } from "@playwright/test";
import { test, expect } from "../support/test";

/** `?view=` links (the explainer's) when the first scene is late. */
const TOP = "0.0 -0.0 19.6";
const SENSOR = "0.0 -5.0 2.9"; // behind and above the mock sensor pose
const camera = (page: Page) => page.locator(".viewport").getAttribute("data-camera");
/** Where the camera is once it has stopped. */
async function rests(page: Page, at: string) {
  await expect.poll(() => camera(page), { timeout: 15_000 }).toBe(at);
  await page.waitForTimeout(2000); // longer than any camera flight
  expect(await camera(page)).toBe(at);
}

test.describe("before the first scene", () => {
  test.use({ mockOptions: { holdFrames: true } });
  test("a sensor view waits for the sensor pose", async ({ page, service }) => {
    await page.goto("/?view=sensor");
    await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
    await page.waitForTimeout(2500); // the renderer reports itself after about a second
    service.releaseFrames();
    await rests(page, SENSOR);
  });

  test("a view chosen while waiting is kept", async ({ page, service }) => {
    await page.goto("/?view=sensor");
    await expect(page.locator(".viewport")).toHaveAttribute("data-camera", /\d/);
    await page.waitForTimeout(1500);
    await page.keyboard.press("t");
    await rests(page, TOP);
    service.releaseFrames();
    await expect(page.locator(".viewport-stats strong").first()).toHaveText(/\d/);
    await page.waitForTimeout(2000);
    await rests(page, TOP);
  });
});

test.describe("before the first voxels", () => {
  test.use({ mockOptions: { holdVoxels: true, frameInterval: 50 } });
  test("the first populated scene does not stop the move to the view", async ({ page, service }) => {
    await page.goto("/?view=top");
    // The renderer's first report starts the move, so the voxels arrive during it.
    await page.waitForFunction(() => document.querySelector(".viewport")?.hasAttribute("data-camera"), null, { polling: 20 });
    service.releaseVoxels();
    await rests(page, TOP);
  });
});
