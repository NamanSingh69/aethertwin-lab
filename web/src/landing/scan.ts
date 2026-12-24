// The recording behind the landing page: a subset of the returns of one parked
// 120-second LiDAR recording, in recorded order (tools/export_landing_scan.py
// states which returns are kept and the byte layout this file reads).
import url from "./scan.bin?url";
import meta from "./scan.json";

export { meta };

export interface Scan {
  count: number;
  /** x, y, z in metres about the sensor window; the floor is at -sensor_height_m. */
  xyz: Float32Array;
  /** Distance from the sensor in centimetres, as recorded. */
  range: Uint16Array;
  /** Per point: sweep number, then intensity (0..31) with bit 8 set on the first point of its 8 cm cell. */
  tags: Uint16Array;
  /** The planner's 25 cm grid, one bit per cell in x, y, z order. */
  known: Uint8Array;
  occupied: Uint8Array;
}

/** Edge of the cells the page snaps points to, as in the lab twin (8 cm). */
export const CELL = 0.08;
/** Where the map view cuts the ceiling away, in metres above the sensor; the page states how many returns are below. */
export const CEILING_CUT = 2.02;

async function inflate(raw: ArrayBuffer): Promise<ArrayBuffer> {
  const head = new Uint8Array(raw, 0, 2);
  // Some servers mark .gz files as an encoding, and the browser has then unpacked them already.
  if (head[0] !== 0x1f || head[1] !== 0x8b) return raw;
  return new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
}

export function decode(buffer: ArrayBuffer): Scan {
  const bytes = new Uint8Array(buffer),
    n = meta.shown,
    deltas = (at: number) => {
      const out = new Int32Array(n);
      for (let i = 0, sum = 0; i < n; i++) {
        const z = bytes[at + i]! | (bytes[at + n + i]! << 8);
        out[i] = sum += (z >> 1) ^ -(z & 1);
      }
      return out;
    },
    az = deltas(0),
    el = deltas(2 * n),
    cm = deltas(4 * n),
    xyz = new Float32Array(3 * n),
    range = new Uint16Array(n),
    tags = new Uint16Array(2 * n),
    // One bit per 8 cm cell: 41 m each way and 5 m of height, three times the recorded reach.
    seen = new Uint8Array((512 * 512 * 64) / 8),
    rad = Math.PI / 180;
  let sweep = 0,
    left = bytes[7 * n]! | (bytes[7 * n + 1]! << 8);
  for (let i = 0; i < n; i++) {
    while (left === 0) {
      sweep++;
      const at = 7 * n + 2 * sweep;
      left = bytes[at]! | (bytes[at + 1]! << 8);
    }
    left--;
    const a = az[i]! * meta.units.azimuth_deg * rad,
      e = el[i]! * meta.units.elevation_deg * rad,
      r = cm[i]! * meta.units.range_m,
      x = r * Math.cos(e) * Math.cos(a),
      y = r * Math.cos(e) * Math.sin(a),
      z = r * Math.sin(e),
      cell = (((Math.floor(x / CELL) + 256) * 512 + Math.floor(y / CELL) + 256) * 64 + Math.floor(z / CELL) + 8),
      byte = cell >> 3,
      bit = 1 << (cell & 7);
    xyz[3 * i] = x;
    xyz[3 * i + 1] = y;
    xyz[3 * i + 2] = z;
    range[i] = cm[i]!;
    tags[2 * i] = sweep;
    tags[2 * i + 1] = bytes[6 * n + i]! | (seen[byte]! & bit ? 0 : 256);
    seen[byte]! |= bit;
  }
  const grid = 7 * n + 2 * meta.sweeps,
    bits = Math.ceil((meta.grid.shape[0]! * meta.grid.shape[1]! * meta.grid.shape[2]!) / 8);
  return { count: n, xyz, range, tags, known: bytes.slice(grid, grid + bits), occupied: bytes.slice(grid + bits, grid + 2 * bits) };
}

/** The scan and its grid slice, prepared in steps so the page keeps answering in between. */
export async function loadScan(): Promise<{ scan: Scan; mesh: Float32Array }> {
  const breathe = () => new Promise((resolve) => setTimeout(resolve));
  const response = await fetch(url);
  if (!response.ok) throw new Error(String(response.status));
  const data = await inflate(await response.arrayBuffer());
  await breathe();
  const scan = decode(data);
  await breathe();
  const mesh = gridMesh(scan);
  await breathe();
  return { scan, mesh };
}

/** One horizontal slice of the planner's grid as triangles: x, y, z, kind (0 unknown, 1 free, 2 occupied). */
export function gridMesh(scan: Scan): Float32Array {
  const [nx, ny, nz] = meta.grid.shape as [number, number, number],
    [ox, oy, oz] = meta.grid.origin as [number, number, number],
    size = meta.grid.cell_m,
    turn = meta.rotation,
    out: number[] = [];
  for (let i = 0; i < nx; i++)
    for (let j = 0; j < ny; j++) {
      const bit = (i * ny + j) * nz + meta.grid.slice,
        on = (set: Uint8Array) => (set[bit >> 3]! >> (7 - (bit & 7))) & 1,
        kind = on(scan.occupied) ? 2 : on(scan.known) ? 1 : 0,
        // Unknown cells are only a speck, so the known room keeps its shape.
        half = kind ? 0.47 * size : 0.06 * size,
        corner = (sx: number, sy: number) => {
          const x = ox + (i + 0.5) * size + sx * half,
            y = oy + (j + 0.5) * size + sy * half,
            z = oz + (meta.grid.slice + 0.5) * size;
          out.push(...turn.map((row) => row[0]! * x + row[1]! * y + row[2]! * z), kind);
        };
      corner(-1, -1), corner(1, -1), corner(1, 1), corner(-1, -1), corner(1, 1), corner(-1, 1);
    }
  return new Float32Array(out);
}
