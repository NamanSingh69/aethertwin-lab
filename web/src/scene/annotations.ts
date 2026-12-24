import * as T from "three";
import type { Vec3 } from "../lib/types";
import type { SceneOverlay } from "./SpatialRenderer";
import "./annotations.css";

export type Segment = [Vec3, Vec3];
export interface BarStyle {
  color: string;
  /** Line width in CSS pixels, the same at every distance. */
  width?: number;
  opacity?: number;
}

const add = (a: Vec3, b: Vec3, k = 1): Vec3 => [a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2]];

/** The twelve edges of an axis-aligned box. */
export function boxEdges(centre: Vec3, size: Vec3): Segment[] {
  const corner = (i: number): Vec3 =>
    centre.map((c, axis) => c + ((i >> axis) & 1 ? 0.5 : -0.5) * size[axis]!) as Vec3;
  return Array.from({ length: 8 }, (_, i) =>
    [1, 2, 4].filter((bit) => !(i & bit)).map((bit): Segment => [corner(i), corner(i | bit)]),
  ).flat();
}

/** Cuts segments into dashes; both ends of every segment stay drawn. */
export function dashed(segments: Segment[], dash = 0.09): Segment[] {
  return segments.flatMap(([a, b]) => {
    const along = add(b, a, -1),
      length = Math.hypot(...along);
    if (length < 1e-6) return [];
    // An odd number of equal parts, every second one drawn.
    const parts = Math.min(199, 2 * Math.max(1, Math.round(length / dash / 2)) + 1);
    return Array.from({ length: (parts + 1) / 2 }, (_, i): Segment => [
      add(a, along, (2 * i) / parts),
      add(a, along, (2 * i + 1) / parts),
    ]);
  });
}

export interface LabelBox {
  x: number;
  y: number;
  width: number;
  height: number;
}
/**
 * Positions for labels centred on their anchors, first come first served: a
 * label that would cover an earlier one moves up or down; null when its anchor
 * is off screen or no free place is near.
 */
export function placeLabels(labels: LabelBox[], width: number, height: number) {
  const placed: LabelBox[] = [];
  return labels.map((label) => {
    if (label.x < 0 || label.x > width || label.y < 0 || label.y > height) return null;
    // Long labels near the side stay readable.
    const half = label.width / 2 + 4,
      x = Math.min(Math.max(label.x, half), Math.max(half, width - half));
    for (const step of [0, -1, 1, -2, 2, -3, 3]) {
      const y = label.y + step * (label.height + 4);
      const free = placed.every(
        (p) => Math.abs(p.x - x) >= (p.width + label.width) / 2 || Math.abs(p.y - y) >= (p.height + label.height) / 2,
      );
      if (!free) continue;
      placed.push({ ...label, x, y });
      return { x, y };
    }
    return null;
  });
}

/** Marks and labels over the scene. They are drawn on top of the map, so walls never hide them. */
export class Annotations implements SceneOverlay {
  readonly object = new T.Group();
  readonly labels = document.createElement("div");
  private anchors: Array<{ point: T.Vector3; element: HTMLElement; size: [number, number] | null }> = [];
  private pixel = { value: 0.001 };
  private scratch = new T.Vector3();
  constructor() {
    this.labels.className = "scene-labels";
    // The panel beside the scene says the same in text.
    this.labels.setAttribute("aria-hidden", "true");
  }
  private put(mesh: T.Mesh, order: number) {
    mesh.renderOrder = order;
    mesh.frustumCulled = false;
    this.object.add(mesh);
  }
  private material(color: string, opacity: number) {
    return new T.MeshBasicMaterial({
      color,
      transparent: true,
      opacity,
      depthTest: false,
      depthWrite: false,
      fog: false,
      toneMapped: false,
    });
  }
  bars(segments: Segment[], { color, width = 2, opacity = 1 }: BarStyle) {
    const material = this.material(color, opacity),
      mesh = new T.InstancedMesh(new T.BoxGeometry(1, 1, 1), material, segments.length),
      pixel = this.pixel;
    material.onBeforeCompile = (shader) => {
      shader.uniforms.uPixel = pixel;
      shader.vertexShader = shader.vertexShader
        .replace("#include <common>", "#include <common>\nuniform float uPixel;")
        .replace(
          "#include <begin_vertex>",
          `#include <begin_vertex>
  transformed.xy *= ${width.toFixed(1)} * uPixel * max(0.01, (projectionMatrix * modelViewMatrix * instanceMatrix * vec4(0.0, 0.0, position.z, 1.0)).w);`,
        );
    };
    material.customProgramCacheKey = () => `bar-${width}`;
    const up = new T.Vector3(0, 0, 1),
      matrix = new T.Matrix4();
    segments.forEach(([a, b], i) => {
      const start = new T.Vector3(...a),
        along = new T.Vector3(...b).sub(start),
        length = Math.max(1e-6, along.length());
      matrix.compose(
        start.addScaledVector(along, 0.5),
        new T.Quaternion().setFromUnitVectors(up, along.divideScalar(length)),
        new T.Vector3(1, 1, length),
      );
      mesh.setMatrixAt(i, matrix);
    });
    this.put(mesh, 21);
  }
  /** Box edges, solid or dashed, with a faint fill. */
  box(centre: Vec3, size: Vec3, style: BarStyle & { dash?: boolean; fill?: number }) {
    const edges = boxEdges(centre, size);
    this.bars(style.dash ? dashed(edges) : edges, style);
    const fill = new T.Mesh(
      new T.BoxGeometry(...(size.map((v) => Math.max(v, 0.01)) as Vec3)),
      this.material(style.color, style.fill ?? 0.12),
    );
    fill.position.set(...centre);
    this.put(fill, 20);
  }
  arrow(from: Vec3, to: Vec3, style: BarStyle) {
    const along = add(to, from, -1),
      length = Math.hypot(...along);
    if (length < 1e-3) return;
    const head = Math.min(0.3, length * 0.4),
      unit = along.map((v) => v / length) as Vec3;
    this.bars([[from, add(to, unit, -head)]], style);
    const cone = new T.Mesh(new T.ConeGeometry(head * 0.4, head, 16), this.material(style.color, 1));
    cone.position.set(...add(to, unit, -head / 2));
    cone.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), new T.Vector3(...unit));
    this.put(cone, 22);
  }
  /** A ring on the floor and a pole up to `height`, for a single spot. */
  pin(at: Vec3, height: number, radius: number, style: BarStyle) {
    const point = (i: number): Vec3 => [
      at[0] + radius * Math.cos((i * Math.PI) / 24),
      at[1] + radius * Math.sin((i * Math.PI) / 24),
      at[2],
    ];
    this.bars([...Array.from({ length: 48 }, (_, i): Segment => [point(i), point(i + 1)]), [at, add(at, [0, 0, height])]], style);
  }
  /** `text` is always set as text, never as markup. */
  label(at: Vec3, text: string, className = "") {
    const element = document.createElement("span");
    element.className = `scene-label ${className}`;
    element.textContent = text;
    this.labels.append(element);
    this.anchors.push({ point: new T.Vector3(...at), element, size: null });
  }
  update(camera: T.PerspectiveCamera, width: number, height: number) {
    this.pixel.value = (2 * Math.tan((camera.fov * Math.PI) / 360)) / height;
    camera.updateMatrixWorld();
    const boxes = this.anchors.map((anchor) => {
      anchor.size ??= [anchor.element.offsetWidth, anchor.element.offsetHeight];
      const p = this.scratch.copy(anchor.point).project(camera),
        [w, h] = anchor.size;
      // Behind the camera counts as off screen.
      return p.z > 1
        ? { x: -1, y: -1, width: w, height: h }
        : { x: ((p.x + 1) / 2) * width, y: ((1 - p.y) / 2) * height - h / 2 - 6, width: w, height: h };
    });
    placeLabels(boxes, width, height).forEach((spot, i) => {
      const { style } = this.anchors[i]!.element;
      style.visibility = spot ? "visible" : "hidden";
      if (spot) style.transform = `translate(${spot.x.toFixed(1)}px, ${spot.y.toFixed(1)}px) translate(-50%, -50%)`;
    });
  }
}
