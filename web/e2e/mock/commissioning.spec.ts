import type { Page } from "@playwright/test";
import { test, expect } from "../support/test";

const running = {
  id: "job-1",
  kind: "discovery",
  label: "Resource discovery",
  status: "running",
  max_frames: 8,
  created_at_unix: 1_760_000_000,
  promotion_performed: false,
  logs: [],
  artifacts: [],
};
/** The inventory always answers; `reject` decides what a start or cancel gets. */
async function commissioning(page: Page, jobs: unknown[], state = { polls: 0, reject: true }) {
  await page.route("**/api/v2/commissioning**", async (route) => {
    if (route.request().method() === "POST")
      return state.reject
        ? route.fulfill({ status: 409, json: { detail: "The bounded job queue is full." } })
        : route.fulfill({ status: 202, json: running });
    state.polls += 1;
    return route.fulfill({
      json: {
        enabled: true,
        sources: [],
        twins: [],
        correspondence_files: [],
        kinds: [{ kind: "discovery", label: "Resource discovery" }],
        limits: {
          queue_capacity: 2,
          max_frames: 128,
          max_job_seconds: 300,
          aggregate_output_bytes: 1024,
          measured_output_bytes: 0,
          concurrent_jobs: 1,
        },
        live_jobs_enabled: false,
        live_job_reason: "",
        automatic_promotion: false,
        jobs,
      },
    });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Commission" }).first().click();
  await expect(page.getByRole("button", { name: "Start bounded job" })).toBeEnabled();
  return state;
}
const alert = (page: Page) => page.getByRole("region", { name: "Guided commissioning" }).getByRole("alert");

for (const [what, button, jobs] of [
  ["start", "Start bounded job", []],
  ["cancel", "Cancel this job", [running]],
] as const)
  test(`a refused ${what} stays on screen until the next attempt`, async ({ page }) => {
    const state = await commissioning(page, [...jobs]);
    await page.getByRole("button", { name: button }).click();
    await expect(alert(page)).toContainText("queue is full");
    const seen = state.polls;
    await expect.poll(() => state.polls).toBeGreaterThan(seen + 1); // two more successful polls
    await expect(alert(page)).toContainText("queue is full");
    state.reject = false;
    await page.getByRole("button", { name: button }).click();
    await expect(alert(page)).toHaveCount(0);
  });
