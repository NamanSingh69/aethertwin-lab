import { CHANGE_SIGN, type ChangeItem, type ChangeKind } from "../lib/changeReport";
import type { Vec3 } from "../lib/types";
import { Annotations } from "./annotations";
import type { SceneView } from "./SpatialRenderer";

const COLOR: Record<ChangeKind, string> = { appeared: "#36e7b4", disappeared: "#efb85f", moved: "#4d9cf7" };

/**
 * Solid box: there now. Dashed box: no longer there. Arrow: where it went.
 * The report's frame (metres, floor frame, z up) is the scene's own frame.
 */
export function changeMarks(items: ChangeItem[], selected: string | null): Annotations {
  const marks = new Annotations();
  // Labels keep their place first come first served, so the chosen one goes first.
  const ordered = [...items].sort((a, b) => Number(b.id === selected) - Number(a.id === selected));
  for (const item of ordered) {
    const chosen = item.id === selected,
      faded = selected !== null && !chosen,
      style = { color: COLOR[item.kind], width: chosen ? 3.5 : 2, opacity: faded ? 0.45 : 1, fill: faded ? 0.04 : 0.14 };
    marks.box(item.at, item.size, { ...style, dash: item.kind === "disappeared" });
    if (item.from) {
      marks.box(item.from, item.size, { ...style, dash: true, fill: 0.03 });
      marks.arrow(item.from, item.at, style);
    }
    // Above the far corner of the lid as seen from the default direction, so the label leaves the box free.
    const lift = 0.35 * Math.hypot(item.size[0], item.size[1]),
      top: Vec3 = [item.at[0], item.at[1], item.at[2] + item.size[2] / 2 + lift];
    marks.label(top, `${CHANGE_SIGN[item.kind]} ${item.name}`, `${item.kind}${chosen ? " chosen" : ""}`);
  }
  return marks;
}

/** A view of one item, or of all of them; null when there is nothing to show. */
export function changeView(items: ChangeItem[], selected: string | null): SceneView | null {
  const shown = items.filter((item) => selected === null || item.id === selected);
  if (!shown.length) return null;
  const low: Vec3 = [Infinity, Infinity, Infinity],
    high: Vec3 = [-Infinity, -Infinity, -Infinity];
  for (const { at, from, size } of shown)
    for (const centre of from ? [at, from] : [at])
      for (let k = 0; k < 3; k++) {
        low[k] = Math.min(low[k]!, centre[k]! - size[k]! / 2);
        high[k] = Math.max(high[k]!, centre[k]! + size[k]! / 2);
      }
  const target = low.map((v, k) => (v + high[k]!) / 2) as Vec3,
    half = Math.hypot(...low.map((v, k) => high[k]! - v)) / 2;
  // Room around the boxes, so that the place in the room stays recognisable.
  return { target, radius: Math.max(half * 1.25, selected === null ? 3 : 1.2), from: [0.55, -0.65, 0.75] };
}
