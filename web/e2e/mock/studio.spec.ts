import type { Locator, Page } from "@playwright/test";
import { test, expect, frameNumber } from "../support/test";

test.describe("studio shell", () => {
  test("streams binary frames into the 3D viewport without errors", async ({
    page,
    service,
    errors,
  }) => {
    await page.goto("/");
    await expect(page.getByText("Connected", { exact: true })).toBeVisible();
    await expect(page.locator(".viewport canvas")).toBeVisible();
    const first = await frameNumber(page);
    await expect.poll(() => frameNumber(page)).toBeGreaterThan(first);
    await expect(page.locator(".source-badge")).toHaveText(/Simulation/);
    await expect(page.getByRole("img", { name: /3D LiDAR: fresh observations/ })).toBeVisible();
    expect(service.sockets.length).toBe(1);
    expect(errors).toEqual([]);
  });

  test("layer toggles change only presentation state", async ({ page, service }) => {
    await page.goto("/");
    const flow = page.getByRole("checkbox", { name: "Scene flow" });
    await expect(flow).toBeChecked();
    await page.locator(".layer-row", { hasText: "Scene flow" }).click();
    await expect(flow).not.toBeChecked();
    await expect(page.locator(".section-title", { hasText: "Layers" })).toContainText("6");
    expect(service.commands).toEqual([]);
  });

  test("pause is queued, then reported as applied", async ({ page, service }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Pause processing" }).click();
    await expect(page.getByRole("status").filter({ hasText: /Queued pause|Applied pause/ })).toBeVisible();
    await expect.poll(() => service.commands.map((c) => c.action)).toEqual(["pause"]);
    await expect(page.getByRole("button", { name: "Resume processing" })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole("button", { name: "Process one frame" })).toBeEnabled();
  });

  test("route planning sends explicit finite endpoints", async ({ page, service }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Plan a safe route" }).click();
    const start = page.getByLabel("Start · x, y, z (m)");
    const goal = page.getByLabel("Goal · x, y, z (m)");
    await start.fill("-4, -3, 0.3");
    await goal.fill("not a point");
    await expect(page.getByRole("button", { name: "Plan route" })).toBeDisabled();
    await goal.fill("3, 2.5, 0.3");
    await page.getByRole("button", { name: "Plan route" }).click();
    await expect.poll(() => service.commands.at(-1)).toMatchObject({
      action: "set_start_goal",
      payload: { start: [-4, -3, 0.3], goal: [3, 2.5, 0.3] },
    });
  });

  test("selecting a tracked entity opens the inspector", async ({ page }) => {
    await page.goto("/");
    await page.locator(".track-row").filter({ hasText: "Person" }).first().click();
    await expect(page.getByRole("button", { name: "Focus on selected entity" })).toBeVisible();
    await page.getByRole("button", { name: "Clear selected entity" }).click();
    await expect(page.getByText("Explore the scene")).toBeVisible();
  });

  test("zone editor traps focus and restores it on Escape", async ({ page }) => {
    await page.goto("/");
    const opener = page.getByRole("button", { name: /Protected zones/ });
    await expect(opener).toBeEnabled();
    await opener.click();
    const modal = page.locator(".modal");
    await expect(modal).toBeVisible();
    for (let i = 0; i < 25; i++) await page.keyboard.press("Tab");
    await expect(modal.locator(":focus")).toHaveCount(1);
    await page.keyboard.press("Escape");
    await expect(modal).toBeHidden();
    await expect(opener).toBeFocused();
  });

  test("events drawer lists streamed alerts", async ({ page }) => {
    await page.goto("/");
    const button = page.locator(".event-button");
    await expect(button).toContainText(/[1-9]\d* events/);
    await button.click();
    await expect(page.locator(".events-drawer")).toContainText("person inside protected zone");
  });
});

test.describe("before the first scene", () => {
  test.use({ mockOptions: { holdFrames: true } });
  test("the zone editor sends nothing until it has the configured zones", async ({ page, service }) => {
    await page.goto("/");
    const opener = page.getByRole("button", { name: /Protected zones/ });
    await expect(opener).toBeEnabled();
    await opener.click();
    const modal = page.locator(".modal");
    const apply = modal.getByRole("button", { name: "Apply zones" });
    await expect(modal.getByRole("status")).toContainText("Waiting for the current zones");
    await expect(apply).toBeDisabled();
    // Nothing can be drawn yet, so the arriving zones never meet a half-made list.
    await expect(modal.getByRole("button", { name: "+ Add zone" })).toHaveCount(0);

    service.releaseFrames();
    await expect(modal.getByRole("button", { name: "Bench" })).toBeVisible();
    await modal.getByRole("button", { name: "+ Add zone" }).click();
    // Later scenes do not touch the draft.
    await page.waitForTimeout(600);
    await apply.click();
    await expect.poll(() => service.commands.length).toBe(1);
    const sent = service.commands[0].payload as { geofences: { name: string }[] };
    expect(sent.geofences.map((zone) => zone.name)).toEqual(["Bench", "Zone 2"]);
  });
});

test.describe("protected zones", () => {
  const zone = (name: string) => ({
    name,
    center: [1, 1, 0.9] as [number, number, number],
    half_extents: [0.5, 0.5, 0.9] as [number, number, number],
    yaw: 0,
    severity_level: 2,
  });
  const open = async (page: Page) => {
    await page.getByRole("button", { name: /Protected zones/ }).click();
    return page.locator(".modal");
  };
  const names = (modal: Locator) => modal.locator(".zone-names button").filter({ hasNotText: "Add zone" });
  const inForce = (service: { zones: { name: string }[] }) => service.zones.map((z) => z.name);

  test("a second zone added while paused keeps the first", async ({ page, service }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Pause processing" }).click();
    await expect(page.getByRole("button", { name: "Resume processing" })).toBeVisible({ timeout: 15_000 });
    let modal = await open(page);
    await modal.getByRole("button", { name: "+ Add zone" }).click();
    await modal.getByLabel("Name").fill("A");
    await modal.getByRole("button", { name: "Apply zones" }).click();
    await expect(modal).toBeHidden();
    expect(inForce(service)).toEqual(["Bench", "A"]);

    modal = await open(page);
    await expect(names(modal)).toHaveText(["Bench", "A"]);
    await modal.getByRole("button", { name: "+ Add zone" }).click();
    await modal.getByLabel("Name").fill("B");
    await modal.getByRole("button", { name: "Apply zones" }).click();
    await expect(modal).toBeHidden();
    expect(inForce(service)).toEqual(["Bench", "A", "B"]);
  });

  test("a lost answer is never called not applied: the change may be in force", async ({ page, service }) => {
    await page.goto("/");
    const modal = await open(page);
    await modal.getByRole("button", { name: "+ Add zone" }).click();
    await page.route("**/api/v2/commands", async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      service.changeZones([zone("Bench"), zone("Zone 2")]); // the service took it ...
      await route.abort(); // ... and the answer got lost
    });
    for (let press = 0; press < 2; press++) {
      await modal.getByRole("button", { name: "Apply zones" }).click();
      await expect(modal.getByRole("alert")).toContainText("Not known whether");
      await expect(modal.getByRole("alert")).not.toContainText("Not applied");
    }
    await modal.getByRole("button", { name: "Reload current" }).click();
    await expect(names(modal)).toHaveText(["Bench", "Zone 2"]);
    await expect(modal.getByRole("alert")).toBeHidden();
  });

  test("another operator's change is not overwritten, it is explained and reload shows it", async ({ page, service }) => {
    await page.goto("/");
    const modal = await open(page);
    await modal.getByRole("button", { name: "+ Add zone" }).click();
    service.changeZones([zone("Bench"), zone("Theirs")]);
    await modal.getByRole("button", { name: "Apply zones" }).click();
    await expect(modal.getByRole("alert")).toContainText("Not applied");
    await expect(modal.getByRole("alert")).toContainText("Reload current");
    expect(inForce(service)).toEqual(["Bench", "Theirs"]);
    // The draft is kept until the operator reloads.
    await expect(names(modal)).toHaveText(["Bench", "Zone 2"]);

    await modal.getByRole("button", { name: "Reload current" }).click();
    await expect(names(modal)).toHaveText(["Bench", "Theirs"]);
    await modal.getByRole("button", { name: "+ Add zone" }).click();
    await modal.getByRole("button", { name: "Apply zones" }).click();
    await expect(modal).toBeHidden();
    expect(inForce(service)).toEqual(["Bench", "Theirs", "Zone 3"]);
  });

  test("a list from before a service restart is not sent, even at the same revision", async ({ page, service }) => {
    await page.goto("/");
    const modal = await open(page);
    await expect(names(modal)).toHaveText(["Bench"]);
    service.restart([zone("Press")]);
    await modal.getByRole("button", { name: "Apply zones" }).click();
    await expect(modal.getByRole("alert")).toContainText("Not applied");
    expect(service.commands).toEqual([]);
  });

  test("while a command is still being applied there is no list to edit", async ({ page, service }) => {
    await page.goto("/");
    service.settle(false);
    const modal = await open(page);
    await expect(modal.getByRole("status")).toContainText("Waiting for the current zones");
    await expect(modal.getByRole("button", { name: "Apply zones" })).toBeDisabled();
    service.changeZones([zone("Late")]);
    service.settle(true);
    await expect(names(modal)).toHaveText(["Late"]);
    await expect(modal.getByRole("button", { name: "Apply zones" })).toBeEnabled();
  });

  test("really no zones stays possible", async ({ page, service }) => {
    await page.goto("/");
    let modal = await open(page);
    await modal.getByRole("button", { name: "Remove zone" }).click();
    await modal.getByRole("button", { name: "Apply zones" }).click();
    await expect(modal).toBeHidden();
    expect(inForce(service)).toEqual([]);
    modal = await open(page);
    await expect(modal.getByText("Add a zone to begin.")).toBeVisible();
    await expect(modal.getByRole("button", { name: "Apply zones" })).toBeEnabled();
  });
});

test.describe("an older service", () => {
  test.use({ mockOptions: { olderService: true } });
  test("the zone editor says why it cannot be used and sends nothing", async ({ page, service }) => {
    await page.goto("/");
    await page.getByRole("button", { name: /Protected zones/ }).click();
    const modal = page.locator(".modal");
    await expect(modal.getByRole("status")).toContainText("older version");
    await expect(modal.getByRole("button", { name: "Apply zones" })).toBeDisabled();
    await expect(modal.getByRole("button", { name: "+ Add zone" })).toHaveCount(0);
    expect(service.commands).toEqual([]);
  });
});

test.describe("viewer role", () => {
  test.use({ mockOptions: { role: "viewer" } });
  test("controls stay visible but disabled", async ({ page, service }) => {
    await page.goto("/");
    await expect(page.locator(".role-badge")).toHaveText("viewer");
    await expect(page.getByRole("button", { name: "Pause processing" })).toBeDisabled();
    await page.getByRole("button", { name: "Plan a safe route" }).click();
    await expect(page.getByRole("button", { name: "Plan route" })).toBeDisabled();
    expect(service.commands).toEqual([]);
  });
});

test.describe("private session", () => {
  test.use({ mockOptions: { requireLogin: true } });
  test("signs in with a credential and then streams", async ({ page, errors }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Connect to AetherTwin" })).toBeVisible();
    const credential = page.getByLabel("Session credential");
    await credential.fill("wrong-credential");
    await credential.press("Enter");
    await expect(page.getByRole("alert").filter({ hasText: "Invalid access credential" })).toBeVisible();
    await credential.fill("e2e-operator-credential-0000000000000");
    await page.getByRole("button", { name: "Open session" }).click();
    await expect(page.getByText("Connected", { exact: true })).toBeVisible();
    // The failed attempts are expected 401 responses, not application errors.
    expect(errors.filter((e) => !/401/.test(e))).toEqual([]);
  });
});
