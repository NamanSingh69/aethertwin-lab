// The showcase landing page (web/landing.html) is static HTML. Every figure on
// it names the repository file it comes from (data-source) and a phrase that
// must appear in that file (data-evidence), so the page cannot drift from the
// recorded evidence. The scene's scan file must match its metadata.
import { existsSync, readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import meta from "../src/landing/scan.json";
import { CEILING_CUT, decode, gridMesh } from "../src/landing/scan";

const web = resolve(import.meta.dirname, ".."),
  repo = resolve(web, ".."),
  html = readFileSync(resolve(web, "landing.html"), "utf8");
const squash = (text: string) => text.replace(/\*\*/g, "").replace(/\s+/g, " ");
const facts = [...html.matchAll(/data-source="([^"]+)"\s+data-evidence="([^"]+)"/g)].map(([, source, evidence]) => ({
  source: source!,
  evidence: evidence!,
}));

describe("showcase landing page", () => {
  it("backs every figure with a phrase from a file in the repository", () => {
    expect(facts.length).toBeGreaterThanOrEqual(10);
    for (const { source, evidence } of facts) {
      expect(existsSync(resolve(repo, source)), source).toBe(true);
      expect(squash(readFileSync(resolve(repo, source), "utf8")), `${source}: ${evidence}`).toContain(evidence);
    }
  });

  it("leaves no ledger entry or measured bar without a source", () => {
    const tiles = html.match(/<tr class="entry"[^>]*>/g) ?? [],
      bars = html.match(/<li (?:class="live" )?data-ms="\d+"[^>]*>/g) ?? [];
    // The sixth entry of the old ledger (381 to 240 ms) is now the heading of the chart, which cites each bar.
    expect(tiles.length).toBe(5);
    expect(bars.length).toBe(5);
    for (const tag of [...tiles, ...bars]) expect(tag).toMatch(/data-source="[^"]+"\s+data-evidence="[^"]+"/);
    // Each bar's label, its evidence and its drawn width (a share of 400 ms) are the same number.
    const css = readFileSync(resolve(web, "src/landing/landing.css"), "utf8");
    bars.forEach((tag, i) => {
      const ms = tag.match(/data-ms="(\d+)"/)![1]!;
      expect(tag).toContain(`p50 ${ms} ms`);
      expect(html).toContain(`<b>${ms}</b>`);
      expect(css).toContain(`.lanes li:nth-child(${i + 1}) i { width: ${Number(ms) / 4}%; }`);
    });
  });

  it("says the replay is recorded, states the limits, and makes no verification claim", () => {
    const text = html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
    for (const phrase of [
      "Recorded, not live",
      "A fit, not accuracy",
      "older ones are skipped by design",
      "not live. Each change",
      "trained on synthetic data only",
      "No camera-LiDAR calibration yet",
      "No accuracy against ground truth",
      "pushed by hand",
      "planned work, not a result",
      "never connected to the rig",
    ])
      expect(text, phrase).toContain(phrase);
    for (const phrase of ["millimet", "guarantee", "certified", "state-of-the-art", "100%"])
      expect(text.toLowerCase(), phrase).not.toContain(phrase);
    // "verified" appears only to say what is NOT verified yet or what a later phase must show.
    for (const hit of text.matchAll(/.{0,60}verified.{0,20}/gi))
      expect(hit[0]).toMatch(/not marked hardware-verified|30-minute verified run/);
  });

  it("links only to pages of the static site, the public repository and the author's portfolio", () => {
    const hrefs = [...html.matchAll(/href="([^"]+)"/g)].map((m) => m[1]!);
    for (const href of hrefs)
      expect(href).toMatch(/^(#[\w-]+|\.\/|\.\/replay|\.\/explainer|https:\/\/github\.com\/NamanSingh69\/aethertwin-lab|https:\/\/naman-singh-ai\.vercel\.app)$/);
    expect(html).not.toMatch(/\/api\/|\/ws\/|wss?:\/\//);
  });

  it("ships a scan that matches its metadata, and says how much of the recording it shows", () => {
    const raw = gunzipSync(readFileSync(resolve(web, "src/landing/scan.bin"))),
      cells = meta.grid.shape[0]! * meta.grid.shape[1]! * meta.grid.shape[2]!;
    expect(raw.length).toBe(7 * meta.shown + 2 * meta.sweeps + 2 * Math.ceil(cells / 8));
    const scan = decode(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length) as ArrayBuffer);
    let first = 0;
    for (let i = 0; i < scan.count; i++) {
      const sweep = scan.tags[2 * i]!;
      if (sweep === 0) first++;
      // Recorded order, and a distance that is the length of the drawn vector.
      if (i) expect(sweep >= scan.tags[2 * i - 2]!).toBe(true);
      if (i % 997 === 0)
        expect(Math.hypot(scan.xyz[3 * i]!, scan.xyz[3 * i + 1]!, scan.xyz[3 * i + 2]!)).toBeCloseTo(scan.range[i]! / 100, 4);
    }
    expect(first).toBe(meta.first_sweep);
    expect(scan.tags[2 * scan.count - 2]!).toBeLessThan(meta.sweeps);
    expect(meta.shown).toBeLessThanOrEqual(meta.returns);
    const count = (n: number) => n.toLocaleString("en");
    // The map view shows only what is below the ceiling cut, and the text says how many that is.
    let below = 0;
    for (let i = 0; i < scan.count; i++) if (scan.xyz[3 * i + 2]! <= CEILING_CUT) below++;
    expect(html).toContain(`<span id="read-below">${count(below)}</span>`);
    expect(html).toContain(`<span id="read-first-all">${count(meta.first_sweep_returns)}</span>`);
    expect(html).toContain(`<span id="read-points">${count(meta.shown)} of ${count(meta.returns)}</span>`);
    expect(html).toContain(`<b id="read-first">${count(meta.first_sweep)}</b>`);
    expect(html).toContain(`<span id="read-sweep">${count(meta.sweeps)} of ${count(meta.sweeps)} sweeps</span> <span id="read-time">${meta.seconds} s</span>`);
    // The planning-grid slice: every cell drawn once, and the known count the text states.
    const mesh = gridMesh(scan);
    let known = 0;
    for (let i = 3; i < mesh.length; i += 24) if (mesh[i]! > 0) known++;
    expect(mesh.length / 24).toBe(meta.grid.slice_cells);
    expect(known).toBe(meta.grid.slice_known);
    expect(html).toContain(`<span id="read-known">${count(meta.grid.slice_known)} of ${count(meta.grid.slice_cells)}</span>`);
    // The twin's own size is quoted from the lab fact sheet, not from this subset.
    expect(readFileSync(resolve(repo, "reports/lab/POSTER_FACTS.md"), "utf8")).toContain("61,367 surface points");
  });

  it("claims no more than its sources: bench rehearsals, LiDAR-only run, libraries named", () => {
    expect(html).toContain("rehearsals on a bench recording, not live");
    expect(html).toMatch(/for 15 minutes, LiDAR-only/);
    expect(html).toContain("built on Open3D, PyTorch and Unitree’s LiDAR SDK");
    expect(html).not.toMatch(/what it tracks|own code/);
  });

  it("keeps identifiers of the recording out of the public scan files", () => {
    const text = readFileSync(resolve(web, "src/landing/scan.json"), "utf8");
    expect(text).not.toMatch(/Users|\/home\/|serial|boot_id|session|host|\d+\.\d+\.\d+\.\d+/i);
  });

  it("carries no inline script, style element or style attribute", () => {
    expect(html).not.toMatch(/<style|\sstyle=|\son\w+=/);
    expect(html.match(/<script[^>]*>/gi)).toEqual(['<script type="module" src="/src/landing/main.ts">']);
  });
});
