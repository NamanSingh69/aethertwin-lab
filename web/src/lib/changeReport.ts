import type { Vec3 } from "./types";

/** A place where a surface appeared or disappeared; metres in the twin's floor frame, z up. */
export interface ChangePlace {
  centre: Vec3;
  size: Vec3;
  cells: number;
}
export interface ChangeMove {
  from: Vec3;
  to: Vec3;
  size: Vec3;
  distance: number;
}
/** What a report says about itself, all of it plain text. */
interface ReportInfo {
  before: string | null;
  after: string | null;
  evidence: string | null;
  limits: string[];
  mapRevision: string | null;
  /** Other top-level values of the file, shown as text and never interpreted. */
  extras: Array<[string, string]>;
}
/** tools/change_report.py could not lay the scans on each other: nothing is known about changes. */
export interface Refusal extends ReportInfo {
  refused: string;
}
export interface ChangeReport extends ReportInfo {
  refused: null;
  appeared: ChangePlace[];
  disappeared: ChangePlace[];
  moved: ChangeMove[];
  /** Share of the earlier surface the later scan never saw. */
  unseenShare: number;
}
export type ChangeKind = "appeared" | "disappeared" | "moved";
export interface ChangeItem {
  id: string;
  kind: ChangeKind;
  name: string;
  /** Where the object is now, or was last seen. */
  at: Vec3;
  /** Where a moved object came from. */
  from?: Vec3;
  size: Vec3;
  distance?: number;
}

export const MAX_REPORT_BYTES = 2_000_000;
const MAX_CHANGES = 200;
const MAX_METRES = 1000;
const MAX_EXTRAS = 8;
const MAX_LIMITS = 20;
/** The scene's own frame; the only one the tool writes. */
const FRAME = "twin floor frame, metres, z up";
const CHANGE_KEYS = ["appeared", "disappeared", "moved", "unseen_share"];
const KNOWN_KEYS = new Set([...CHANGE_KEYS, "frame", "before", "after", "evidence", "refused", "map_revision"]);
/** The report rounds positions to 1 mm; more disagreement than this is a damaged file. */
const DISTANCE_TOLERANCE_M = 0.02;

const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
/** File text is shown as plain text, without control or direction-changing characters. */
const plain = (value: unknown, limit: number) => {
  const text = String(value).replace(/\p{C}/gu, "");
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
};

function vector(value: unknown, where: string, low: number): Vec3 {
  if (!Array.isArray(value) || value.length !== 3 || !value.every(finite))
    throw new Error(`${where} must be three numbers.`);
  if (value.some((v) => v < low || v > MAX_METRES))
    throw new Error(`${where} must lie between ${low} and ${MAX_METRES} m.`);
  return value as Vec3;
}

function list<R>(file: Record<string, unknown>, kind: ChangeKind, read: (item: Record<string, unknown>, at: string) => R) {
  const items = file[kind];
  if (!Array.isArray(items)) throw new Error(`"${kind}" must be a list.`);
  if (items.length > MAX_CHANGES) throw new Error(`The file lists more than ${MAX_CHANGES} changes.`);
  return items.map((item, i) => {
    const at = `${kind} ${i + 1}`;
    if (!item || typeof item !== "object" || Array.isArray(item)) throw new Error(`${at} must be an object.`);
    return read(item as Record<string, unknown>, at);
  });
}

const place = (item: Record<string, unknown>, at: string): ChangePlace => {
  const centre = vector(item.centre, `${at}: "centre"`, -MAX_METRES),
    size = vector(item.size, `${at}: "size"`, 0);
  if (!Number.isSafeInteger(item.cells) || (item.cells as number) < 1)
    throw new Error(`${at}: "cells" must be a whole number above 0.`);
  return { centre, size, cells: item.cells as number };
};

const move = (item: Record<string, unknown>, at: string): ChangeMove => {
  const from = vector(item.from, `${at}: "from"`, -MAX_METRES),
    to = vector(item.to, `${at}: "to"`, -MAX_METRES),
    size = vector(item.size, `${at}: "size"`, 0),
    distance = item.distance;
  if (!finite(distance) || distance < 0) throw new Error(`${at}: "distance" must be a number of metres, 0 or more.`);
  const actual = Math.hypot(to[0] - from[0], to[1] - from[1], to[2] - from[2]);
  if (Math.abs(actual - distance) > DISTANCE_TOLERANCE_M)
    throw new Error(`${at}: "distance" is ${distance} m but the two positions are ${actual.toFixed(2)} m apart.`);
  return { from, to, size, distance };
};

/** Reads a change_report.json; throws one clear sentence for anything that is not one. */
export function parseChangeReport(text: string): ChangeReport | Refusal {
  if (text.length > MAX_REPORT_BYTES) throw new Error(`The file is larger than ${MAX_REPORT_BYTES / 1e6} MB.`);
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    throw new Error("The file is not valid JSON.");
  }
  if (!value || typeof value !== "object" || Array.isArray(value))
    throw new Error("The file is not a change report.");
  const file = value as Record<string, unknown>;
  if (file.frame !== undefined && file.frame !== FRAME)
    throw new Error(`"frame" is "${plain(file.frame, 60)}", but only "${FRAME}" can be drawn here.`);
  const words = (key: string) => (typeof file[key] === "string" ? plain(file[key], 200) : null);
  const info: ReportInfo = {
    before: words("before"),
    after: words("after"),
    evidence: words("evidence"),
    limits: (Array.isArray(file.limits) ? file.limits : [])
      .filter((line) => typeof line === "string")
      .slice(0, MAX_LIMITS)
      .map((line) => plain(line, 400)),
    mapRevision: words("map_revision"),
    extras: Object.entries(file)
      .filter(([key, v]) => !KNOWN_KEYS.has(key) && ["string", "number", "boolean"].includes(typeof v))
      .slice(0, MAX_EXTRAS)
      .map(([key, v]): [string, string] => [plain(key, 40), plain(v, 160)]),
  };
  if (file.refused !== undefined) {
    if (typeof file.refused !== "string" || !file.refused.trim())
      throw new Error('"refused" must be a reason in words.');
    if (CHANGE_KEYS.some((key) => key in file)) throw new Error("The file both refuses and lists changes.");
    return { ...info, refused: plain(file.refused, 400) };
  }
  if ((file.alignment as { accepted?: unknown } | null | undefined)?.accepted === false)
    throw new Error("The file lists changes between scans that were not aligned.");
  const report = {
    appeared: list(file, "appeared", place),
    disappeared: list(file, "disappeared", place),
    moved: list(file, "moved", move),
  };
  if (report.appeared.length + report.disappeared.length + report.moved.length > MAX_CHANGES)
    throw new Error(`The file lists more than ${MAX_CHANGES} changes.`);
  const unseenShare = file.unseen_share;
  if (!finite(unseenShare) || unseenShare < 0 || unseenShare > 1)
    throw new Error('"unseen_share" must be a number from 0 to 1.');
  return { ...info, ...report, unseenShare, refused: null };
}

/** One entry per change, in the order the list and the scene number them. */
export function changeItems(report: ChangeReport): ChangeItem[] {
  const places = (kind: "appeared" | "disappeared", name: string) =>
    report[kind].map(
      ({ centre, size }, i): ChangeItem => ({ id: `${kind}-${i}`, kind, name: `${name} ${i + 1}`, at: centre, size }),
    );
  return [
    ...places("appeared", "Appeared"),
    ...places("disappeared", "Disappeared"),
    ...report.moved.map(
      ({ from, to, size, distance }, i): ChangeItem => ({
        id: `moved-${i}`,
        kind: "moved",
        name: `Moved ${i + 1}`,
        at: to,
        from,
        size,
        distance,
      }),
    ),
  ];
}

/** Signs beside the colours, in the scene and in the list. */
export const CHANGE_SIGN: Record<ChangeKind, string> = { appeared: "+", disappeared: "−", moved: "→" };
