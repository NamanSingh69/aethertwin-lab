// The change view reads a file the user picked, so the parser is strict: one
// clear sentence for whatever is wrong, and nothing half-read reaches the scene.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { MAX_REPORT_BYTES, changeItems, parseChangeReport } from "../src/lib/changeReport";
import { ChangeResult } from "../src/components/changes/ChangePanel";

const sample = readFileSync(resolve(import.meta.dirname, "../e2e/fixtures/change_report.synthetic.json"), "utf8");
const fixture = (name: string) => readFileSync(resolve(import.meta.dirname, "../e2e/fixtures", name), "utf8");
/** Written by tools/change_report.py on two SYNTHETIC rooms. */
const accepted = fixture("change_tool_accepted.synthetic.json"),
  refused = fixture("change_tool_refused.synthetic.json");
/** A report that lists changes; a refusal fails the test. */
const changes = (text: string) => {
  const report = parseChangeReport(text);
  if (report.refused !== null) throw new Error("not a refusal");
  return report;
};
const base = () => JSON.parse(sample) as Record<string, any>;
const edited = (edit: (report: Record<string, any>) => void) => {
  const report = base();
  edit(report);
  return JSON.stringify(report);
};

describe("change report file", () => {
  it("reads every change and keeps extra keys as plain text", () => {
    const report = changes(sample);
    expect(report.appeared).toEqual([{ centre: [1.6, 2.4, 0.35], size: [0.6, 0.5, 0.7], cells: 84 }]);
    expect(report.disappeared).toHaveLength(1);
    expect(report.moved[0]).toMatchObject({ from: [-1, 3.6, 0.3], to: [1.4, 4.4, 0.3], distance: 2.53 });
    expect(report.unseenShare).toBe(0.184);
    expect(report.extras).toContainEqual(["synthetic", "true"]);
  });

  it("reads what tools/change_report.py writes", () => {
    const report = changes(accepted);
    expect(changeItems(report).map((item) => item.name)).toEqual(["Appeared 1", "Moved 1"]);
    expect([report.before, report.after]).toEqual(["monday", "friday"]);
    expect(report.evidence).toContain("SYNTHETIC scans");
    expect(report.limits.length).toBe(5);
    expect(report.extras).toEqual([]);
  });

  it("keeps a refusal apart from a report without changes", () => {
    const report = parseChangeReport(refused);
    expect(report.refused).toContain("ambiguous: another pose 6.80 m away");
    expect(report).not.toHaveProperty("moved");
    expect(report).not.toHaveProperty("unseenShare");
  });

  it("accepts a report without changes, flat boxes and the full range of the unseen share", () => {
    for (const share of [0, 1]) {
      const text = JSON.stringify({ appeared: [], disappeared: [], moved: [], unseen_share: share });
      expect(changeItems(changes(text))).toEqual([]);
    }
    // A group of points on one wall has no depth: size 0 along one axis is real output.
    expect(changes(edited((r) => (r.appeared[0].size = [0.4, 0, 0.8]))).appeared[0]!.size[1]).toBe(0);
  });

  it.each<[string, string, RegExp]>([
    ["text that is not JSON", "{oops", /not valid JSON/],
    ["Python's NaN", '{"appeared": [], "disappeared": [], "moved": [], "unseen_share": NaN}', /not valid JSON/],
    ["a list", "[]", /not a change report/],
    ["null", "null", /not a change report/],
    ["a missing list", edited((r) => delete r.moved), /"moved" must be a list/],
    ["a list of the wrong type", edited((r) => (r.appeared = {})), /"appeared" must be a list/],
    ["an item that is not an object", edited((r) => (r.appeared = [3])), /appeared 1 must be an object/],
    ["a short centre", edited((r) => (r.appeared[0].centre = [1, 2])), /appeared 1: "centre" must be three numbers/],
    ["numbers as text", edited((r) => (r.disappeared[0].centre = ["1", 2, 3])), /disappeared 1: "centre"/],
    ["an infinite position", edited((r) => (r.moved[0].to = [1, 2, 0])).replace("[1,2,0]", "[1,2,1e999]"), /moved 1: "to"/],
    ["a position far outside a room", edited((r) => (r.appeared[0].centre = [5000, 0, 0])), /appeared 1: "centre".*1000 m/],
    ["a negative size", edited((r) => (r.appeared[0].size = [1, -1, 1])), /appeared 1: "size"/],
    ["no cells", edited((r) => (r.appeared[0].cells = 0)), /appeared 1: "cells"/],
    ["a negative distance", edited((r) => (r.moved[0].distance = -1)), /moved 1: "distance"/],
    ["a distance that disagrees with the positions", edited((r) => (r.moved[0].distance = 9)), /moved 1: "distance" is 9 m but/],
    ["no unseen share", edited((r) => delete r.unseen_share), /"unseen_share" must be a number from 0 to 1/],
    ["an unseen share in percent", edited((r) => (r.unseen_share = 18)), /"unseen_share" must be a number from 0 to 1/],
    ["too many changes", edited((r) => (r.appeared = Array(500).fill(r.appeared[0]))), /more than 200 changes/],
    ["an empty refusal", JSON.stringify({ refused: "" }), /"refused" must be a reason/],
    ["a refusal that lists changes", edited((r) => (r.refused = "no fit")), /both refuses and lists changes/],
    ["changes from scans that were not aligned", edited((r) => (r.alignment = { accepted: false })), /not aligned/],
    ["another frame or unit", edited((r) => (r.frame = "camera frame, feet")), /"frame" is "camera frame, feet"/],
    ["a huge file", " ".repeat(MAX_REPORT_BYTES + 1), /larger than/],
  ])("refuses %s with a clear message", (_, text, message) => {
    expect(() => parseChangeReport(text)).toThrow(message);
  });
});

describe("change list", () => {
  const show = (text: string, mapRevision?: string) =>
    renderToStaticMarkup(
      createElement(ChangeResult, {
        report: parseChangeReport(text),
        mapRevision,
        selected: null,
        onSelect: () => {},
      }),
    );

  it("names each kind in words and symbols, and always states the unseen share", () => {
    const html = show(sample);
    for (const phrase of ["Appeared 1", "Disappeared 1", "Moved 1", "2.53 m", "18.4 %"]) expect(html).toContain(phrase);
    const empty = show(JSON.stringify({ appeared: [], disappeared: [], moved: [], unseen_share: 0.4 }));
    expect(empty).toContain("40 %");
    expect(empty).toContain("No change found in what both scans saw");
  });

  it("shows file text as text, never as markup, and cuts it short", () => {
    const html = show(edited((r) => (r.note = `<img src=x onerror=alert(1)>\u202e${"a".repeat(900)}`)));
    expect(html).toContain("&lt;img src=x");
    expect(html).not.toContain("<img");
    expect(html).not.toContain("\u202e");
    expect(html.length).toBeLessThan(6000);
  });

  it("gives the reason of a refusal and never says that nothing changed", () => {
    const html = show(refused);
    for (const phrase of ["could not be compared", "6.80 m away", "does not mean that nothing changed", "monday", "other"])
      expect(html).toContain(phrase);
    for (const phrase of ["No change found", "Show all", "was not seen in the later scan"]) expect(html).not.toContain(phrase);
  });

  it("names both scans, the evidence and the limits", () => {
    const html = show(accepted);
    for (const phrase of ["monday", "friday", "SYNTHETIC scans", "at least 0.3 m wide"]) expect(html).toContain(phrase);
  });

  it("warns when the file names another twin than the one on screen", () => {
    const text = edited((r) => (r.map_revision = "aaaa"));
    expect(show(text, "bbbb")).toContain("made for another twin");
    expect(show(text, "aaaa")).not.toContain("made for another twin");
  });
});
