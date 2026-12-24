import { Plane, Vector3, type Ray } from "three";
import type { Vec3 } from "../lib/types";
export function floorPickPoint(ray: Ray, height: number | null): Vec3 | null {
  if (height === null || !Number.isFinite(height)) return null;
  const point = new Vector3();
  if (!ray.intersectPlane(new Plane(new Vector3(0, 0, 1), -height), point))
    return null;
  return [point.x, point.y, point.z];
}
/** Screen space, in CSS pixels, that a panel covers at the left or at the bottom of the view. */
export interface Inset {
  left: number;
  bottom: number;
  top: number;
}
/** Camera distance at which a sphere of `radius` fits the part of the view no panel covers. */
export function fitDistance(radius: number, fov: number, width: number, height: number, inset: Inset) {
  const free = Math.min(width - inset.left, height - inset.bottom - inset.top) / height;
  return radius / Math.sin(Math.atan(Math.max(0.05, free) * Math.tan((fov * Math.PI) / 360)));
}
