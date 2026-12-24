/**
 * The twin built from the lab recording of 5 Nov 2026. The tour's figures
 * describe this twin and no other, so the tour is offered only on a replay
 * that shows it (reports/lab/live_run_lidar_only_15min/progress.json).
 */
export const LAB_MAP_REVISION = "9b7ba2f6af958ec02e24aed4";

export const tourAvailable = (source: string, mapRevision: string | undefined) =>
  source === "Replay" && mapRevision === LAB_MAP_REVISION;
