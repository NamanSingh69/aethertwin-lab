import type { SceneFrame, Vec3 } from "../lib/types";
import { Annotations, type Segment } from "../scene/annotations";
import type { SceneView, SpatialRenderer } from "../scene/SpatialRenderer";
import type { StepId } from "./content";

// The cart from the tape (reports/lab/rig_measurements.md): length, width; the height is read off a photo there.
const CART: Vec3 = [0.229, 0.152, 0.135];
/** The cart's middle lies this far in front of the laser (same file, an estimate). */
const CART_AHEAD = 0.075;
const LASER_HEIGHT = 0.09;
const RAYS = 140;
const MINT = "#36e7b4",
  AMBER = "#efb85f";

/** Laser position and forward direction in the twin, from the frame; null when the frame has none. */
export function poseOf(frame: SceneFrame | null): { at: Vec3; ahead: Vec3 } | null {
  const m = frame?.scene.sensor_pose_world;
  if (!m || m.length < 3) return null;
  const column = (i: number) => m.slice(0, 3).map((row) => row[i]) as Vec3;
  const at = column(3),
    ahead = column(0);
  return [...at, ...ahead].every(Number.isFinite) ? { at, ahead } : null;
}

/** What each step points at: always something the recorded frame or the twin holds. */
export function tourMarks(id: StepId, frame: SceneFrame): Annotations | null {
  const pose = poseOf(frame);
  if (!pose) return null;
  const { at, ahead } = pose,
    marks = new Annotations(),
    floor: Vec3 = [at[0], at[1], at[2] - LASER_HEIGHT],
    along = (metres: number, z = at[2]): Vec3 => [at[0] + metres * ahead[0], at[1] + metres * ahead[1], z];
  if (id === "cart") {
    // The parked cart faces along the twin's x axis to within a degree, so its box is drawn unrotated.
    const middle = along(CART_AHEAD, floor[2] + CART[2] / 2);
    marks.box(middle, CART, { color: MINT, width: 2.5, fill: 0.2 });
    marks.label([middle[0], middle[1], floor[2] + CART[2] + 0.08], "The cart");
  } else if (id === "sweep") {
    const centers = frame.arrays["voxels.centers"] ?? [],
      cubes = Math.floor(centers.length / 3),
      step = Math.max(1, Math.ceil(cubes / RAYS)),
      rays: Segment[] = [];
    for (let i = 0; i < cubes; i += step)
      rays.push([at, [centers[3 * i]!, centers[3 * i + 1]!, centers[3 * i + 2]!]]);
    if (rays.length) marks.bars(rays, { color: MINT, width: 1, opacity: 0.3 });
    marks.label(at, "Laser");
  } else if (id === "position") {
    marks.pin(floor, 0.5, 0.3, { color: MINT, width: 2.5 });
    marks.arrow(along(0.3, floor[2]), along(1.1, floor[2]), { color: MINT, width: 2.5 });
    marks.label([floor[0], floor[1], floor[2] + 0.5], "Worked-out position");
  } else {
    marks.pin(floor, 0.6, 0.35, { color: AMBER, width: 2.5 });
    marks.label([floor[0], floor[1], floor[2] + 0.6], id === "twin" ? "Scanned from here" : "The only place the laser stood");
  }
  return marks;
}

/** The camera for a step, around the laser or around the whole twin. */
export function tourView(id: StepId, frame: SceneFrame | null, renderer: SpatialRenderer): SceneView {
  const at = poseOf(frame)?.at ?? [0, 0, 0];
  if (id === "cart") return { target: at, radius: 0.45, from: [1.1, -1.5, 1] };
  if (id === "sweep") return { target: at, radius: 5.5, from: [0.5, -0.7, 0.9] };
  if (id === "position") return { target: at, radius: 3, from: [-0.9, -1, 1.4] };
  const [low, high] = renderer.mapBounds() ?? [
    [at[0] - 6, at[1] - 6, 0],
    [at[0] + 6, at[1] + 6, 3],
  ];
  const target: Vec3 = [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, 0.6],
    radius = Math.hypot(high[0] - low[0], high[1] - low[1]) / 2;
  return id === "twin"
    ? { target, radius: radius * 0.85, from: [0.55, -0.65, 0.7] }
    : { target, radius: radius * 0.9, from: [0, -0.02, 1] };
}
