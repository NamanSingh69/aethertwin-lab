import { describe, expect, it } from "vitest";
import { boxEdges, dashed, placeLabels } from "../src/scene/annotations";
import { fitDistance } from "../src/scene/picking";

const length = ([a, b]: [number[], number[]]) => Math.hypot(...a.map((v, i) => v - b[i]!));

describe("scene annotations", () => {
  it("draws a box as its twelve edges around the reported centre", () => {
    const edges = boxEdges([1, 2, 3], [2, 4, 6]);
    expect(edges).toHaveLength(12);
    expect(edges.reduce((sum, edge) => sum + length(edge), 0)).toBeCloseTo(4 * (2 + 4 + 6));
    const x = edges.flat().map((p) => p[0]!), z = edges.flat().map((p) => p[2]!);
    expect([Math.min(...x), Math.max(...x)]).toEqual([0, 2]);
    expect([Math.min(...z), Math.max(...z)]).toEqual([0, 6]);
  });

  it("dashes an edge without leaving its ends, and keeps a zero-length edge harmless", () => {
    const parts = dashed([[[0, 0, 0], [1, 0, 0]]]);
    expect(parts.length).toBeGreaterThan(2);
    expect(parts.reduce((sum, part) => sum + length(part), 0)).toBeLessThan(0.8);
    expect(parts[0]![0]).toEqual([0, 0, 0]);
    expect(parts.at(-1)![1]![0]).toBeCloseTo(1);
    expect(dashed([[[1, 1, 1], [1, 1, 1]]])).toEqual([]);
  });

  it("moves colliding labels apart and drops what is off screen", () => {
    const at = (x: number, y: number) => ({ x, y, width: 80, height: 20 });
    const [a, b, c, d] = placeLabels([at(100, 100), at(110, 104), at(400, 300), at(-300, 50)], 600, 400);
    expect(a).toEqual({ x: 100, y: 100 });
    expect(Math.abs(b!.y - a!.y)).toBeGreaterThanOrEqual(20);
    expect(c).toEqual({ x: 400, y: 300 });
    expect(d).toBeNull();
  });

  it("stands further back when a panel or a narrow screen leaves less room", () => {
    const open = fitDistance(1, 45, 1000, 800, { left: 0, bottom: 0, top: 0 });
    expect(open).toBeCloseTo(1 / Math.sin((22.5 * Math.PI) / 180));
    expect(fitDistance(1, 45, 1000, 800, { left: 0, bottom: 400, top: 0 })).toBeGreaterThan(open * 1.8);
    expect(fitDistance(1, 45, 1000, 800, { left: 0, bottom: 200, top: 200 })).toBeGreaterThan(open * 1.8);
    expect(fitDistance(1, 45, 390, 800, { left: 0, bottom: 0, top: 0 })).toBeGreaterThan(open * 1.8);
  });
});
