import { requestJSON } from "./api";
import type { Bootstrap, Zone } from "./types";
import { zoneYaw } from "./geometry";

/** The zones in force and exactly which state of which run they belong to. */
export interface ZonesInForce {
  revision: number;
  mapRevision: string;
  sessionId?: string;
  zones: Zone[];
}

/**
 * Asks the service which protected zones it uses now. Never read them from a scene for editing: none is published
 * while processing is paused. null: a command is still being applied. undefined: the service is too old to say.
 */
export async function loadZonesInForce(): Promise<ZonesInForce | null | undefined> {
  const data = await requestJSON<Bootstrap>("/api/v2/bootstrap?include_latest=false", { cache: "no-store" });
  const answer = data.zones_in_force;
  if (!answer) return answer;
  if (!Number.isInteger(answer.revision) || !Array.isArray(answer.zones))
    throw new Error("The service gave an unreadable zone list.");
  return {
    revision: answer.revision,
    mapRevision: data.map_revision,
    sessionId: data.session_id,
    zones: answer.zones.map((z) => ({
      ...z,
      yaw: zoneYaw(z),
      center: [...z.center],
      half_extents: [...z.half_extents],
    })),
  };
}

/** Whether nothing was commanded, switched or restarted between the two answers. */
export const sameState = (a: ZonesInForce, b: ZonesInForce) =>
  a.revision === b.revision && a.mapRevision === b.mapRevision && a.sessionId === b.sessionId;
