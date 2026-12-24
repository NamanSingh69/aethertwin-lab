// The guided tour's words. Every number is a fact with the repository file it
// comes from and a phrase that must appear there; tests/tour.test.ts enforces it.
import type { LayerName, Metadata } from "../lib/types";

export interface Fact {
  /** The words as the step says them. */
  text: string;
  source: string;
  /** Must appear in `source` (bold marks and line breaks ignored). */
  evidence: string;
}
export type StepId = "cart" | "sweep" | "twin" | "position" | "unproven";
export interface Step {
  id: StepId;
  title: string;
  text: string;
  points?: string[];
  facts: Fact[];
  /** Layers shown during the step; all others are hidden. */
  layers: LayerName[];
}

const LAB = "reports/lab/README.md",
  FACTS = "reports/lab/POSTER_FACTS.md";

export const STEPS: Step[] = [
  {
    id: "cart",
    title: "This is the cart",
    text:
      "A small cart, pushed by hand, carries a laser scanner called a LiDAR. It measures how far away things are. " +
      "The outline in the scene marks where the cart stood. It is drawn at the size we measured with a tape: " +
      "22.9 x 15.2 cm. The laser looks out 9.0 cm above the floor.",
    facts: [
      { text: "pushed by hand", source: FACTS, evidence: "pushed by hand (motors off)" },
      { text: "22.9 x 15.2 cm", source: "reports/lab/rig_measurements.md", evidence: "9 in x 6 in = 22.9 x 15.2 cm" },
      { text: "9.0 cm above the floor", source: LAB, evidence: "centre 9.0 cm above the floor" },
    ],
    layers: ["map"],
  },
  {
    id: "sweep",
    title: "One sweep of the laser",
    text:
      "The laser sends its measurements in batches called sweeps, 11.98 a second in this recording. " +
      "Each cube is a place the laser hit. The thin lines join the laser to some of those places. " +
      "Where there are no cubes, this sweep saw nothing. The cube colours are guesses by software that has not been " +
      "tested on real rooms, so ignore them.",
    facts: [
      { text: "11.98 a second", source: LAB, evidence: "1,435 sweeps at 11.98 Hz" },
      { text: "not been tested on real rooms", source: "web/src/explainer/content.ts", evidence: "It has only seen synthetic training data so far, so its labels are not evaluated." },
    ],
    layers: ["voxels"],
  },
  {
    id: "twin",
    title: "The measured twin",
    text:
      "Add up 120 seconds of sweeps and you get a 3D copy of the room, called a twin. It rests on 61,367 surface points. " +
      "Software filled in the smooth surface between them. What the laser could not see from its one spot is " +
      "missing or guessed. The laser measures no colour, so the grey is our choice.",
    facts: [
      { text: "120 seconds", source: LAB, evidence: "120 s, empty room, cart on the start mark" },
      { text: "61,367 surface points", source: FACTS, evidence: "61,367 surface points" },
      { text: "filled in the smooth surface", source: "reports/lab/twin_static/reconstruction.json", evidence: '"display_mesh_source": "poisson_inferred_preview"' },
      { text: "from its one spot", source: LAB, evidence: "LiDAR sees from the start mark only" },
    ],
    layers: ["map"],
  },
  {
    id: "position",
    title: "How the cart knows where it is",
    text:
      "It compares what the laser sees (cubes) with the twin (grey), as you find yourself on a map by the walls around you. " +
      "The marker is the position it worked out. In a live run of 15 minutes that afternoon, the first try was accepted, " +
      "with a typical gap of 3.4 cm between sweep and twin. That means the two fit together. " +
      "It is not proof that the position is right.",
    facts: [
      { text: "live run of 15 minutes", source: LAB, evidence: "live run lasted 15 minutes" },
      { text: "the first try was accepted", source: LAB, evidence: "accepted on the first attempt" },
      { text: "3.4 cm between sweep and twin", source: LAB, evidence: "ICP RMSE 3.4 cm" },
      { text: "not proof", source: LAB, evidence: "(a fit to the twin, not accuracy)" },
    ],
    layers: ["map", "voxels"],
  },
  {
    id: "unproven",
    title: "What is not proven yet",
    text: "Seen from above: the laser stood in one place only. These are still open.",
    points: [
      "Accuracy: the twin has not been checked against independent measurements.",
      "Level: this map leans about 4 degrees, because the scanner did. The program now warns about that.",
      "Camera: it is not lined up with the laser yet, so the live run used the laser only.",
      "Speed: half of the frames took longer than 140 ms. The target is 35 ms.",
      "Endurance: the live run lasted 15 minutes. The full test needs 30.",
      "Driving: the cart does not drive itself.",
    ],
    facts: [
      { text: "one place only", source: LAB, evidence: "LiDAR sees from the start mark only" },
      { text: "not been checked against independent measurements", source: FACTS, evidence: "accuracy against independent ground truth" },
      { text: "leans about 4 degrees", source: "docs/LAB_DAY.md", evidence: "5 November map leans about 4 degrees" },
      { text: "the live run used the laser only", source: FACTS, evidence: "Camera-LiDAR calibration (the live run was LiDAR-only)" },
      { text: "took longer than 140 ms", source: LAB, evidence: "p50 140 ms" },
      { text: "The target is 35 ms", source: LAB, evidence: "The 35 ms target is not met" },
      { text: "lasted 15 minutes", source: LAB, evidence: "live run lasted 15 minutes" },
      { text: "The full test needs 30", source: LAB, evidence: "not the measured 30-minute run" },
      { text: "does not drive itself", source: FACTS, evidence: "physical LED halo; autonomous driving" },
    ],
    layers: ["map"],
  },
];

/** Everything a step says, as one string. */
export const stepText = (step: Step) => [step.title, step.text, ...(step.points ?? [])].join(" ");

/** The repository files behind a step, each once. */
export const stepSources = (step: Step) => [...new Set(step.facts.map((fact) => fact.source))];

/** A number read from the frame on screen, or null when the frame does not hold it. */
export function readingOf(id: StepId, scene: Metadata, cubes: number): string | null {
  if (id === "sweep") {
    const returns = scene.diagnostics.observation_counts?.lidar;
    return Number.isInteger(returns) && cubes > 0
      ? `${returns.toLocaleString("en")} laser returns, drawn as ${cubes.toLocaleString("en")} cubes`
      : null;
  }
  if (id !== "position") return null;
  const x = scene.sensor_pose_world?.[0]?.[3],
    y = scene.sensor_pose_world?.[1]?.[3];
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
  // Avoid "-0.00".
  const metres = (v: number) => (Math.abs(v) < 0.005 ? 0 : v).toFixed(2);
  return `x ${metres(x!)} m, y ${metres(y!)} m, ${scene.validity?.localization ? "marked valid" : "not marked valid"} by the software`;
}
