// Captures the landing page's own images from a running showcase preview:
//   node tools/capture-landing.mjs http://127.0.0.1:4180 [studio]
// Writes room.jpg (the still for visitors without WebGL or scripts) and og.jpg
// (link preview) into src/landing/img/, both from the real scene with the whole
// recording shown. With "studio" it also refreshes studio.jpg from the replay.
import { resolve } from "node:path";
import { chromium } from "@playwright/test";

const [base = "http://127.0.0.1:4180", studioToo] = process.argv.slice(2);
const img = resolve(import.meta.dirname, "..", "src", "landing", "img");
// A real GPU where there is one; Chromium falls back to software rendering.
const browser = await chromium.launch({ args: ["--use-angle=default", "--ignore-gpu-blocklist"] });

async function scene(name, viewport, css, quality, height = viewport.height) {
  const page = await browser.newPage({ viewport, deviceScaleFactor: 1, reducedMotion: "reduce", bypassCSP: true });
  await page.goto(`${base}/`);
  await page.locator("html.lit").waitFor();
  await page.addStyleTag({ content: css });
  // The scene places its floor line from the headline, so let it measure the page again.
  await page.setViewportSize({ ...viewport, height: viewport.height - 1 });
  await page.waitForTimeout(300);
  await page.setViewportSize(viewport);
  await page.waitForTimeout(1200);
  await page.screenshot({ path: resolve(img, name), type: "jpeg", quality, clip: { x: 0, y: 0, width: viewport.width, height } });
  await page.close();
}

try {
  await scene("room.jpg", { width: 1600, height: 900 }, ".topbar, .step, .hud, .tag, .marks, .stage::before { visibility: hidden !important; } .stage::before { display: none; }", 62, 450);
  // Link-preview crop: headline and scene; details are unreadable at card size.
  await scene("og.jpg", { width: 1200, height: 630 }, ".topbar nav, .hud, .hero-side { display: none !important; } .hero { padding-bottom: 52px !important; } h1 { font-size: 82px !important; } .wordmark { font-size: 30px !important; }", 84);
  if (studioToo) {
    const studio = await browser.newPage({ viewport: { width: 1440, height: 810 }, deviceScaleFactor: 1 });
    await studio.goto(`${base}/replay`);
    await studio.locator(".connection-pill", { hasText: "Recorded replay" }).waitFor({ timeout: 60_000 });
    // Let the map tiles finish streaming before the picture.
    await studio.waitForFunction(() => !/Loading measured map/.test(document.body.innerText), null, { timeout: 120_000 }).catch(() => {});
    await studio.waitForTimeout(6000);
    await studio.screenshot({ path: resolve(img, "studio.jpg"), type: "jpeg", quality: 82 });
    await studio.close();
  }
} finally {
  await browser.close();
}
