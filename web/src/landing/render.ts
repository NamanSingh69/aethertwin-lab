// Draws the scan with plain WebGL2: points that arrive sweep by sweep, the same
// points as 8 cm cells, and one slice of the planning grid. No library.
import { CELL, meta, type Scan } from "./scan";

export type V3 = [number, number, number];

/** Everything one frame needs. Angles in radians, lengths in metres. */
export interface Shot {
  target: V3;
  yaw: number;
  pitch: number;
  dist: number;
  /** Vertical field of view. */
  fov: number;
  /** Where the target sits on screen, in clip units. */
  shift: [number, number];
  /** Returns above this height are cut away. */
  cut: number;
  /** 0 points, 1 cells. */
  cells: number;
  /** 1 leaves only the first sweep lit. */
  solo: number;
  /** 1 shows the planning grid. */
  grid: number;
  dot: number;
}

export interface Clock {
  /** Sweeps revealed so far; keeps running past the last one so the newest cools. */
  sweep: number;
  /** Sweeps it takes a return to cool. */
  cool: number;
  /** Returns of the first sweep drawn by the slow trace. */
  trace: number;
}

const POINTS_VERTEX = `#version 300 es
precision highp float;
layout(location=0) in vec3 at; layout(location=1) in uvec2 tag;
uniform vec3 eye, fwd, side, up; uniform vec2 focal, shift; uniform float px, tall, reach, dot_, cut, cells, solo, grid, sweep, cool, trace;
uniform int first;
flat out vec3 tint; flat out vec3 centre; flat out float cube; out float big;
const float CELL = ${CELL.toFixed(3)};
vec3 ramp(float t) {
  vec3 a = vec3(.20,.065,.07), b = vec3(.62,.17,.15), c = vec3(1.,.47,.35), d = vec3(1.,.90,.85);
  return t < .4 ? mix(a, b, t / .4) : t < .75 ? mix(b, c, (t - .4) / .35) : mix(c, d, (t - .75) / .25);
}
void main() {
  float light = float(tag.y & 31u) / 31.; bool lead = (tag.y & 256u) != 0u;
  vec3 mid = (floor(at / CELL) + .5) * CELL;
  float k = smoothstep(0., 1., clamp(cells * 1.6 - length(at.xy) * .06, 0., 1.));
  vec3 p = mix(at, mid, k), d = p - eye;
  float z = dot(d, fwd), age = sweep - float(tag.x);
  bool hidden = z < .05 || age < 0. || at.z > cut || (k > .98 && !lead);
  gl_Position = hidden ? vec4(2., 2., 2., 1.) : vec4(vec2(dot(d, side), dot(d, up)) * focal + shift * z, z * 1.0004 - .06, z);
  float hot = cool > 0. ? exp(-age / cool) : 0., show = 1., size = dot_;
  if (gl_VertexID < first && solo > 0.) {
    float t = trace - float(gl_VertexID);
    hot = mix(hot, t < 0. ? 0. : exp(-t / 300.), solo); show = mix(1., t < 0. ? .42 : 1.6, solo); size += solo * 1.5;
  } else { show = mix(1., .2, solo); hot *= 1. - solo; }
  // Far returns fall back a little, so the near room reads first.
  float depth = clamp(1.2 - (z - reach) * .035, .45, 1.25);
  tint = ramp(pow(light, 1.25)) * depth * show;
  tint = mix(tint, vec3(.96, .84, .80), grid * .9);
  tint = mix(tint, vec3(1., .93, .89), hot * .92);
  cube = k; centre = mid;
  gl_PointSize = mix((size + hot * 1.1) * px, 1.75 * CELL * focal.y * tall * .5 / z, k);
  big = gl_PointSize;
}`;

const POINTS_FRAGMENT = `#version 300 es
precision highp float;
flat in vec3 tint; flat in vec3 centre; flat in float cube; in float big; out vec4 colour;
uniform vec3 eye, fwd, side, up; uniform vec2 focal, shift, size;
void main() {
  if (cube > .6) {
    vec2 s = (gl_FragCoord.xy / size * 2. - 1. - shift) / focal;
    vec3 ray = fwd + side * s.x + up * s.y, inv = 1. / ray;
    vec3 a = (centre - ${(CELL * 0.45).toFixed(4)} - eye) * inv, b = (centre + ${(CELL * 0.45).toFixed(4)} - eye) * inv, lo = min(a, b), hi = max(a, b);
    float near = max(max(lo.x, lo.y), lo.z), far = min(min(hi.x, hi.y), hi.z);
    if (near > far) discard;
    float shade = near == lo.z ? 1.12 : near == lo.y ? .74 : .5;
    colour = vec4(tint * shade, 1.); return;
  }
  vec2 q = gl_PointCoord * 2. - 1.;
  if (big > 3.2 && dot(q, q) > 1.) discard;
  colour = vec4(tint, 1.);
}`;

const GRID_VERTEX = `#version 300 es
precision highp float;
layout(location=0) in vec4 at;
uniform vec3 eye, fwd, side, up; uniform vec2 focal, shift; uniform float grid;
out vec4 tint;
void main() {
  vec3 d = at.xyz - eye; float z = dot(d, fwd);
  gl_Position = vec4(vec2(dot(d, side), dot(d, up)) * focal + shift * z, z * 1.0004 - .06, z);
  // Known space opens outwards from the cart.
  float on = smoothstep(0., 1., clamp(grid * 4.2 - length(at.xy) * .26, 0., 1.));
  tint = at.w > 1.5 ? vec4(1., .47, .35, 1.) : at.w > .5 ? vec4(.36, .125, .125, 1.) : vec4(.62, .46, .44, 1.);
  tint *= on;
}`;
const GRID_FRAGMENT = `#version 300 es
precision highp float;
in vec4 tint; out vec4 colour;
void main() { if (tint.a < .02) discard; colour = tint; }`;

function program(gl: WebGL2RenderingContext, vertex: string, fragment: string) {
  const p = gl.createProgram();
  for (const [type, source] of [
    [gl.VERTEX_SHADER, vertex],
    [gl.FRAGMENT_SHADER, fragment],
  ] as const) {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, source);
    gl.compileShader(s);
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  const at = new Map<string, WebGLUniformLocation | null>();
  return {
    handle: p,
    use: () => gl.useProgram(p),
    u: (name: string) => (at.has(name) ? at.get(name)! : (at.set(name, gl.getUniformLocation(p, name)), at.get(name)!)),
  };
}

/** The camera's axes and scale for one shot, shared by the shaders and by picking. */
export class View {
  eye: V3 = [0, 0, 0];
  fwd: V3 = [1, 0, 0];
  side: V3 = [0, -1, 0];
  up: V3 = [0, 0, 1];
  focal: [number, number] = [1, 1];
  shift: [number, number] = [0, 0];

  set(shot: Shot, width: number, height: number) {
    const cp = Math.cos(shot.pitch),
      sp = Math.sin(shot.pitch),
      cy = Math.cos(shot.yaw),
      sy = Math.sin(shot.yaw),
      f = 1 / Math.tan(shot.fov / 2);
    this.fwd = [cp * cy, cp * sy, sp];
    this.side = [sy, -cy, 0];
    this.up = [-sp * cy, -sp * sy, cp];
    this.eye = shot.target.map((v, i) => v - this.fwd[i]! * shot.dist) as V3;
    this.focal = [(f * height) / width, f];
    this.shift = shot.shift;
  }

  /** Clip-space x, y and depth of a point; depth <= 0 is behind the camera. */
  project(x: number, y: number, z: number): V3 {
    const dx = x - this.eye[0],
      dy = y - this.eye[1],
      dz = z - this.eye[2],
      w = dx * this.fwd[0] + dy * this.fwd[1] + dz * this.fwd[2];
    return [
      ((dx * this.side[0] + dy * this.side[1]) * this.focal[0]) / w + this.shift[0],
      ((dx * this.up[0] + dy * this.up[1] + dz * this.up[2]) * this.focal[1]) / w + this.shift[1],
      w,
    ];
  }
}

/** "ready" once the shaders can draw, "lost" while the browser has taken the GPU away, "back" when it returns it, "failed" when they never will. */
export type Status = "ready" | "lost" | "back" | "failed";

/** Returns the draw call; it answers false while there is nothing on screen yet. */
export function createRenderer(canvas: HTMLCanvasElement, scan: Scan, mesh: Float32Array, status: (now: Status) => void) {
  const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, powerPreference: "high-performance" });
  if (!gl) throw new Error("no WebGL2");
  let points!: ReturnType<typeof program>, slice!: ReturnType<typeof program>, pointsArray: WebGLVertexArrayObject, sliceArray: WebGLVertexArrayObject;
  let ready = false;

  function setup() {
    points = program(gl!, POINTS_VERTEX, POINTS_FRAGMENT);
    slice = program(gl!, GRID_VERTEX, GRID_FRAGMENT);
    const buffer = (data: ArrayBufferView) => {
      gl!.bindBuffer(gl!.ARRAY_BUFFER, gl!.createBuffer());
      gl!.bufferData(gl!.ARRAY_BUFFER, data as BufferSource, gl!.STATIC_DRAW);
    };
    gl!.bindVertexArray((pointsArray = gl!.createVertexArray()));
    buffer(scan.xyz);
    gl!.enableVertexAttribArray(0);
    gl!.vertexAttribPointer(0, 3, gl!.FLOAT, false, 0, 0);
    buffer(scan.tags);
    gl!.enableVertexAttribArray(1);
    gl!.vertexAttribIPointer(1, 2, gl!.UNSIGNED_SHORT, 0, 0);
    gl!.bindVertexArray((sliceArray = gl!.createVertexArray()));
    buffer(mesh);
    gl!.enableVertexAttribArray(0);
    gl!.vertexAttribPointer(0, 4, gl!.FLOAT, false, 0, 0);
    gl!.enable(gl!.DEPTH_TEST);
    gl!.clearColor(0x15 / 255, 0x0b / 255, 0x0c / 255, 1);
  }
  setup();
  canvas.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    ready = false;
    status("lost");
  });
  canvas.addEventListener("webglcontextrestored", () => {
    setup();
    status("back");
  });

  /** Shaders compile beside the page where the browser can do that; asking for their result earlier would freeze it. */
  function compiled() {
    const parallel = gl!.getExtension("KHR_parallel_shader_compile"), both = [points.handle, slice.handle];
    if (parallel && !both.every((p) => gl!.getProgramParameter(p, parallel.COMPLETION_STATUS_KHR))) return false;
    if (!both.every((p) => gl!.getProgramParameter(p, gl!.LINK_STATUS))) {
      if (!gl!.isContextLost()) status("failed");
      return false;
    }
    ready = true;
    status("ready");
    return true;
  }

  function camera(p: ReturnType<typeof program>, view: View) {
    p.use();
    for (const name of ["eye", "fwd", "side", "up"] as const) gl!.uniform3fv(p.u(name), view[name]);
    gl!.uniform2fv(p.u("focal"), view.focal);
    gl!.uniform2fv(p.u("shift"), view.shift);
  }

  return function draw(view: View, shot: Shot, clock: Clock, ratio: number): boolean {
    if (gl.isContextLost() || (!ready && !compiled())) return false;
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (shot.grid > 0.001) {
      camera(slice, view);
      gl.uniform1f(slice.u("grid"), shot.grid);
      gl.bindVertexArray(sliceArray);
      gl.disable(gl.DEPTH_TEST);
      gl.drawArrays(gl.TRIANGLES, 0, mesh.length / 4);
      gl.enable(gl.DEPTH_TEST);
    }
    camera(points, view);
    gl.uniform2f(points.u("size"), canvas.width, canvas.height);
    gl.uniform1f(points.u("px"), ratio);
    gl.uniform1f(points.u("tall"), canvas.height);
    gl.uniform1f(points.u("reach"), shot.dist);
    gl.uniform1f(points.u("dot_"), shot.dot);
    for (const name of ["cut", "cells", "solo", "grid"] as const) gl.uniform1f(points.u(name), shot[name]);
    for (const name of ["sweep", "cool", "trace"] as const) gl.uniform1f(points.u(name), clock[name]);
    gl.uniform1i(points.u("first"), meta.first_sweep);
    gl.bindVertexArray(pointsArray);
    gl.drawArrays(gl.POINTS, 0, scan.count);
    return true;
  };
}
