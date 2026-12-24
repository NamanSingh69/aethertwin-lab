// Every figure in the guided tour names the repository file it comes from and
// a phrase that must appear there, like the landing page's (landing.test.ts).
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { STEPS, readingOf, stepText } from "../src/tour/content";
import { LAB_MAP_REVISION, tourAvailable } from "../src/tour/gate";
import { initialLayers } from "../src/lib/types";
import { scene } from "./fixtures";

const repo = resolve(import.meta.dirname, "../..");
const squash = (text: string) => text.replace(/\*\*/g, "").replace(/\s+/g, " ");
const file = (source: string) => squash(readFileSync(resolve(repo, source), "utf8"));
/** Figures only: "3D" is a word. */
const numbers = (text: string) => text.replaceAll("3D", "").match(/\d+(?:[.,]\d+)*/g) ?? [];

describe("guided tour", () => {
  it("has the five steps in order", () => {
    expect(STEPS.map((step) => step.id)).toEqual(["cart", "sweep", "twin", "position", "unproven"]);
  });

  it("backs every fact with a phrase from a file in the repository", () => {
    for (const step of STEPS) {
      expect(step.facts.length, step.id).toBeGreaterThan(0);
      for (const { text, source, evidence } of step.facts) {
        expect(existsSync(resolve(repo, source)), source).toBe(true);
        expect(file(source), `${source}: ${evidence}`).toContain(evidence);
        expect(stepText(step), `${step.id} does not say "${text}"`).toContain(text);
        for (const number of numbers(text)) expect(numbers(evidence), `${text} / ${evidence}`).toContain(number);
      }
    }
  });

  it("leaves no number in the text without a fact", () => {
    for (const step of STEPS) {
      let rest = stepText(step);
      for (const fact of step.facts) rest = rest.replaceAll(fact.text, "");
      expect(numbers(rest), step.id).toEqual([]);
    }
  });

  it("gives every not-proven point its own source, and claims no accuracy", () => {
    const last = STEPS.at(-1)!;
    expect(last.points!.length).toBeGreaterThanOrEqual(4);
    for (const point of last.points!) expect(last.facts.some((fact) => point.includes(fact.text)), point).toBe(true);
    const all = STEPS.map(stepText).join(" ").toLowerCase();
    for (const phrase of ["accurate to", "guarantee", "certified", "millimet", "real time", "real-time", "100%"])
      expect(all).not.toContain(phrase);
    expect(stepText(STEPS[3]!)).toContain("not proof");
  });

  it("stays short enough to read aloud", () => {
    for (const step of STEPS) expect(stepText(step).split(/\s+/).length, step.id).toBeLessThanOrEqual(95);
  });

  it("asks only for layers the studio has", () => {
    for (const step of STEPS) for (const layer of step.layers) expect(Object.keys(initialLayers)).toContain(layer);
  });

  it("reads its live numbers from the frame on screen, or says nothing", () => {
    const frame = { ...scene, validity: { localization: true }, diagnostics: { ...scene.diagnostics, observation_counts: { lidar: 5099 } } };
    expect(readingOf("sweep", frame, 1400)).toBe("5,099 laser returns, drawn as 1,400 cubes");
    expect(readingOf("sweep", scene, 1400)).toBeNull();
    expect(readingOf("position", frame, 0)).toBe("x 0.00 m, y -4.00 m, marked valid by the software");
    expect(readingOf("position", { ...frame, validity: { localization: false } }, 0)).toContain("not marked valid");
    expect(readingOf("position", { ...frame, sensor_pose_world: [] }, 0)).toBeNull();
    expect(readingOf("cart", frame, 0)).toBeNull();
  });

  it("is offered only for a replay on the lab twin its figures describe", () => {
    const run = JSON.parse(readFileSync(resolve(repo, "reports/lab/live_run_lidar_only_15min/progress.json"), "utf8"));
    expect(JSON.stringify(run)).toContain(`"map_revision":"${LAB_MAP_REVISION}"`);
    expect(tourAvailable("Replay", LAB_MAP_REVISION)).toBe(true);
    expect(tourAvailable("Live", LAB_MAP_REVISION)).toBe(false);
    expect(tourAvailable("Simulation", LAB_MAP_REVISION)).toBe(false);
    expect(tourAvailable("Replay", "mockrevision0001")).toBe(false);
    expect(tourAvailable("Replay", undefined)).toBe(false);
  });
});
