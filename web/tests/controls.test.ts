import { describe, it, expect, vi, afterEach } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import {
  centerZoneClearance,
  parsePoint,
  positionStd,
  validZone,
} from "../src/lib/geometry";
import {
  canControl,
  sourceLabel,
  sensorWarnings,
  observationIdentity,
  metadataOnly,
} from "../src/lib/status";
import { sendCommand } from "../src/lib/api";
import { Inspector } from "../src/components/Inspector";
import App from "../src/App";
import { ZoneEditor } from "../src/components/ZoneEditor";
import { loadZonesInForce, sameState } from "../src/lib/zones";
import { scene, track } from "./fixtures";
import type { Bootstrap, Zone } from "../src/lib/types";
const bootstrap: Bootstrap = {
  protocol_version: 2,
  identity: "test",
  role: "operator",
  source_mode: "sim",
  hardware_status: "not_tested",
  map_revision: "map-1",
  map_manifest_url: "/map",
  control_revision: 4,
  capabilities: { pause: true, seek: false },
  latest: null,
};
describe("truthful controls and geometry", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("requires explicit operator capability and honors unsupported controls", () => {
    expect(canControl(bootstrap, "pause")).toBe(true);
    expect(canControl(bootstrap, "seek")).toBe(false);
    expect(canControl({ ...bootstrap, role: "viewer" }, "pause")).toBe(false);
    expect(canControl(bootstrap, "set_start_goal")).toBe(false);
  });
  it("uses the current replay source instead of recorded synthetic origin", () => {
    expect(
      sourceLabel(
        { ...scene, diagnostics: { source_mode: "replay", synthetic: true } },
        bootstrap,
      ),
    ).toBe("Replay");
    expect(sensorWarnings(scene)).toEqual([]);
    expect(
      sensorWarnings({
        ...scene,
        diagnostics: { s2_degraded: true, painting: "camera_unavailable" },
      }),
    ).toHaveLength(2);
  });
  it("keeps repeated snapshot identity stable rather than inventing fresh observations", () => {
    expect(observationIdentity(scene, "stream")).toBe(
      observationIdentity({ ...scene }, "stream"),
    );
    expect(observationIdentity({ ...scene, frame_id: 11 }, "stream")).not.toBe(
      observationIdentity(scene, "stream"),
    );
  });
  it("keeps fallback bulk arrays out of React metadata without mutating input", () => {
    const metadata = metadataOnly(scene);
    expect(metadata.voxels?.centers).toBeUndefined();
    expect(metadata.path).toBeUndefined();
    expect(metadata.tracks).toBe(scene.tracks);
    expect(scene.voxels?.centers).toHaveLength(1);
  });
  it("computes signed CENTER distance for rotated, intersecting and outside zones", () => {
    const zone: Zone = {
      name: "Rotated",
      center: [0, 0, 0],
      half_extents: [2, 1, 1],
      yaw: Math.PI / 2,
      severity_level: 2,
    };
    expect(centerZoneClearance([0, 0, 0], zone)).toBe(-1);
    expect(centerZoneClearance([0, 3, 0], zone)).toBeCloseTo(1);
    expect(centerZoneClearance([2, 0, 0], zone)).toBeCloseTo(1);
    expect(centerZoneClearance([0, 2, 0], zone)).toBeCloseTo(0);
  });
  it("validates finite route and zone edits", () => {
    expect(parsePoint("1, 2, .6")).toEqual([1, 2, 0.6]);
    for (const input of ["1,2", "1,,2", "NaN,2,3", "Infinity,0,0"])
      expect(() => parsePoint(input)).toThrow();
    expect(
      validZone({
        name: "z",
        center: [0, 0, 0],
        half_extents: [1, 1, 1],
        yaw: 0,
        severity_level: 2,
      }),
    ).toBe(true);
    expect(
      validZone({
        name: "z",
        center: [0, 0, 0],
        half_extents: [-1, 1, 1],
        yaw: 0,
        severity_level: 2,
      }),
    ).toBe(false);
  });
  it("reports measured position uncertainty and never creates missing covariance", () => {
    expect(positionStd(track)).toEqual([0.2, 0.3, 0.4]);
    expect(positionStd({ ...track, covariance: undefined })).toBeNull();
  });
  it("sends transactional revisions, map identity and session cookies", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ status: "accepted", revision: 5 }),
    });
    vi.stubGlobal("fetch", fetchMock);
    await sendCommand(bootstrap, "pause", {}, 2);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v2/commands");
    expect(init.credentials).toBe("same-origin");
    expect(JSON.parse(init.body)).toMatchObject({
      expected_revision: 2,
      map_revision: "map-1",
      action: "pause",
    });
  });
  it("sends a change with the map and run it was built on, not with the newest known", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: "accepted", revision: 5 }) });
    vi.stubGlobal("fetch", fetchMock);
    await sendCommand(bootstrap, "set_geofences", {}, 2, { mapRevision: "map-2", sessionId: "run-2" });
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({
      expected_revision: 2,
      map_revision: "map-2",
      session_id: "run-2",
    });
  });
  it("renders actual entity values with precise clearance and uncertainty labels", () => {
    const html = renderToStaticMarkup(
      createElement(Inspector, {
        scene,
        selected: 7,
        onSelect: () => {},
        onFocus: () => {},
        onClear: () => {},
        latencies: [250],
      }),
    );
    expect(html).toContain("Robot cart");
    expect(html).toContain("Position σ, XYZ");
    expect(html).toContain("0.200, 0.300, 0.400 m");
    expect(html).toContain("No predicted contact");
    expect(html).not.toContain("60 FPS");
  });
  it("retains all workspaces and keyboard track/source choices in the compact dock", () => {
    const html = renderToStaticMarkup(createElement(App));
    const menu =
      html.match(/aria-label="All workspaces"([\s\S]*?)<\/nav>/)?.[1] ?? "";
    for (const label of ["Explore", "Live", "Replay", "Commission"])
      expect(menu).toContain(label);
    expect(html).toContain('aria-label="Mobile data source"');
    expect(html).toContain('aria-label="Select tracked entity"');
  });
});

describe("zone editor", () => {
  afterEach(() => vi.unstubAllGlobals());
  const editor = (zones: Zone[] | null) =>
    renderToStaticMarkup(
      createElement(ZoneEditor, {
        inForce: zones && { revision: 4, mapRevision: "map-1", zones },
        bootstrap: { ...bootstrap, capabilities: { set_geofences: true } },
        onReload: () => {},
        onApply: async () => null,
        onClose: () => {},
      }),
    );
  const applyButton = (html: string) => html.match(/<button[^>]*>Apply zones<\/button>/)![0];
  it("offers no zone list to send before the configured zones are known", () => {
    const html = editor(null);
    expect(applyButton(html)).toContain("disabled");
    expect(html).not.toContain("Add zone");
    expect(html).toContain("Waiting for the current zones");
  });
  it("starts from the configured zones, also when there are none", () => {
    const zone: Zone = { name: "Press", center: [0, 0, 1], half_extents: [1, 1, 1], severity_level: 2 };
    const html = editor([zone]);
    expect(html).toContain("Press");
    expect(applyButton(html)).not.toContain("disabled");
    expect(applyButton(editor([]))).not.toContain("disabled");
  });
  it("reads the zones in force with their revision, and tells unknown from none", async () => {
    const answer = (extra: object) =>
      vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ ...bootstrap, session_id: "run-1", ...extra }))));
    const press = { name: "Press", center: [0, 0, 1], half_extents: [1, 1, 1], yaw: 0.2, severity_level: 2 };
    answer({ control_revision: 9, zones_in_force: { revision: 7, zones: [press] } });
    const seven = await loadZonesInForce();
    expect(seven).toEqual({ revision: 7, mapRevision: "map-1", sessionId: "run-1", zones: [press] });
    answer({ zones_in_force: { revision: 7, zones: [] } });
    expect(await loadZonesInForce()).toMatchObject({ revision: 7, zones: [] });
    answer({ zones_in_force: null });
    expect(await loadZonesInForce()).toBeNull();
    answer({});
    expect(await loadZonesInForce()).toBeUndefined();
    answer({ zones_in_force: { zones: null, revision: 7 } });
    await expect(loadZonesInForce()).rejects.toThrow("unreadable");
    expect(sameState(seven!, { ...seven! })).toBe(true);
    for (const other of [{ revision: 8 }, { sessionId: "run-2" }, { mapRevision: "map-2" }])
      expect(sameState(seven!, { ...seven!, ...other })).toBe(false);
  });
});
