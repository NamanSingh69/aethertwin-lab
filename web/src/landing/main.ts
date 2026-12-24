// Showcase landing page. One camera moves through a real LiDAR recording while
// the page scrolls normally: from the cart's eye level, up to a plan of what
// the laser reached. The returns, their order, brightness and distances are the
// recording's own (scan.json says how many are shown); camera, cut-away and
// timing beyond 1x are presentation. The page reads the same without any of it.
import "./landing.css";
import still from "./img/room.jpg?url";
import { createRenderer, View, type Clock, type Shot, type Status, type V3 } from "./render";
import { CEILING_CUT, loadScan, meta, type Scan } from "./scan";

const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
const $ = <T extends Element = HTMLElement>(id: string) => document.getElementById(id) as unknown as T;
const root = document.documentElement;
const SWEEPS_PER_SECOND = meta.sweeps / meta.seconds,
  /** The trace of the first sweep: 100 times slower than recorded, then a rest. */
  TRACE_PER_SECOND = (meta.first_sweep * SWEEPS_PER_SECOND) / 100,
  TRACE_REST = TRACE_PER_SECOND * 2.5,
  FLOOR = -meta.sensor_height_m;
const deg = (v: number) => (v * Math.PI) / 180,
  clamp = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v)),
  smooth = (v: number) => ((v = clamp(v)), v * v * (3 - 2 * v)),
  mix = (a: number, b: number, t: number) => a + (b - a) * t;

/** One camera position per section of the walk. Distances fit `span` metres into the free part of the screen. */
function shots(width: number, height: number, headline: number): Shot[] {
  const phone = width < 900,
    aspect = width / height,
    // The floor line, where the sensor stands, sits just above the headline block on any screen.
    horizon = clamp(1 - (2 * (height - headline - 40)) / height + (phone ? 0.344 : 0.447), 0.25, 1.3),
    // Share of the screen the scene may use once text stands beside (or, on a phone, below) it.
    free: [number, number] = phone ? [0.94, 0.5] : [0.6, 0.84],
    beside: [number, number] = phone ? [0, 0.42] : [0.38, -0.02],
    fit = (fov: number, spanX: number, spanY: number) => {
      const half = Math.tan(fov / 2);
      return Math.max(spanX / 2 / (half * aspect * free[0]), spanY / 2 / (half * free[1]));
    },
    base = { cells: 0, solo: 0, grid: 0, cut: 9 };
  return [
    { ...base, target: [0, 0, 0.17], yaw: deg(274), pitch: deg(phone ? 14 : 16), dist: 0.55, fov: deg(phone ? 88 : 74), shift: [0, horizon], dot: phone ? 1.6 : 2.1 },
    { ...base, target: [0.3, 0.1, 1.15], yaw: deg(326), pitch: deg(-9), dist: phone ? 4.6 : 4.1, fov: deg(phone ? 74 : 62), shift: phone ? [0, clamp(0.42 + (800 - height) / 500, 0.42, 0.9)] : beside, solo: 1, cut: 9, dot: phone ? 1.6 : 2 },
    { ...base, target: [0.9, 2.4, 0.5], yaw: deg(416), pitch: deg(-38), dist: fit(deg(38), 14.6, 7.6), fov: deg(38), shift: beside, cut: CEILING_CUT, dot: phone ? 1.4 : 2 },
    { ...base, target: [-0.4, 0.6, 0.5], yaw: deg(436), pitch: deg(-42), dist: fit(deg(34), phone ? 12.4 : 11.6, 6), fov: deg(34), shift: beside, cut: CEILING_CUT, cells: 1, dot: phone ? 1.2 : 1.6 },
    { ...base, target: [1.2, 3.2, 0], yaw: deg(450), pitch: deg(-89), dist: fit(deg(30), 18.4, 13.5), fov: deg(30), shift: beside, cut: 1.2, grid: 1, dot: phone ? 1 : 1.3 },
  ];
}

function between(list: Shot[], at: number): Shot {
  const i = Math.min(list.length - 1, Math.floor(at)),
    a = list[i]!,
    b = list[Math.min(list.length - 1, i + 1)]!,
    t = at - i,
    n = (key: "yaw" | "pitch" | "fov" | "cut" | "cells" | "solo" | "grid" | "dot") => mix(a[key], b[key], t);
  return {
    target: a.target.map((v, k) => mix(v, b.target[k]!, t)) as V3,
    // Distance moves by ratio, so the rise feels even from half a metre to twenty.
    dist: a.dist * (b.dist / a.dist) ** t,
    shift: [mix(a.shift[0], b.shift[0], t), mix(a.shift[1], b.shift[1], t)],
    yaw: n("yaw"), pitch: n("pitch"), fov: n("fov"), cut: n("cut"), dot: n("dot"),
    cells: smooth(n("cells") * 1.5 - 0.25), solo: n("solo"), grid: smooth(n("grid") * 1.6 - 0.6),
  };
}

function start({ scan, mesh }: { scan: Scan; mesh: Float32Array }) {
  const stage = $("stage"), view = $("view"), canvas = $<HTMLCanvasElement>("scan"),
    draw = createRenderer(canvas, scan, mesh, onStatus),
    camera = new View(),
    steps = [...document.querySelectorAll<HTMLElement>("#walk .step")],
    play = $<HTMLButtonElement>("play"), fast = $<HTMLButtonElement>("fast"), time = $<HTMLInputElement>("time"),
    readSweep = $("read-sweep"), readTime = $("read-time"),
    beam = $<SVGLineElement>("beam"), dot = $<SVGCircleElement>("cart-dot"), ring = $<SVGCircleElement>("cart-ring"),
    headline = document.querySelector("h1")!, cartTag = $("cart-tag"), readOut = $("read-out"), scale = $("scale"),
    clock: Clock = { sweep: calm.matches ? meta.sweeps + 999 : 1, cool: 5, trace: 0 };
  let list: Shot[] = [], edges: number[] = [],
    width = 1, height = 1, ratio = 1, quality = 2,
    at = -1, looked: [number, number] = [0, 0], look: [number, number] = [0, 0],
    playing = !calm.matches, speed = 1, onScreen = true, frame = 0, last = 0, slow = 0,
    picked = -1, pointer: [number, number] | null = null;

  // Nothing plays until the scene can be drawn, and nothing asks for frames while the GPU is away.
  let scene: Status | "loading" = "loading", picture: HTMLImageElement | undefined;
  function onStatus(now: Status) {
    scene = now === "back" ? "loading" : now;
    if (now === "failed") return showStill();
    if (now === "lost") stage.insertBefore((picture ??= stillImage()), view);
    if (now === "ready") {
      picture?.remove();
      $("controls").hidden = false;
      root.classList.add("lit");
      label();
    }
    stage.classList.toggle("lost", now === "lost" || (now === "back" && !!picture));
    last = performance.now();
    wake();
  }

  function measure() {
    width = view.clientWidth;
    height = view.clientHeight;
    ratio = Math.min(window.devicePixelRatio || 1, quality);
    // Setting a size, even the same one, makes the browser allocate the whole picture again.
    const wide = Math.round(width * ratio), tall = Math.round(height * ratio);
    if (canvas.width !== wide) canvas.width = wide;
    if (canvas.height !== tall) canvas.height = tall;
    list = shots(width, height, headline.closest(".step")!.getBoundingClientRect().bottom - headline.getBoundingClientRect().top);
    const top = $("walk").getBoundingClientRect().top + window.scrollY;
    edges = steps.slice(1).map((step) => step.offsetTop + top);
    wake();
  }

  /** Where the camera should be: whole numbers rest on a section, fractions are on the way. */
  function wanted() {
    const line = window.scrollY + window.innerHeight * 0.62, reach = window.innerHeight * 0.42;
    return edges.reduce((sum, edge) => sum + smooth((line - edge) / (2 * reach) + 0.5), 0);
  }

  function wake() {
    if (!frame && onScreen && !document.hidden && scene !== "lost" && scene !== "failed") frame = requestAnimationFrame(tick);
  }

  function pick(shot: Shot) {
    picked = -1;
    if (!pointer) return;
    const [px, py] = pointer, reach = (18 / width) * 2, tall = height / width, seen = Math.min(meta.sweeps, clock.sweep);
    let best = reach * reach;
    for (let i = 0; i < scan.count; i++) {
      if (scan.tags[2 * i]! > seen) break;
      const z = scan.xyz[3 * i + 2]!;
      if (z > shot.cut) continue;
      const p = camera.project(scan.xyz[3 * i]!, scan.xyz[3 * i + 1]!, z);
      if (p[2] < 0.05) continue;
      const dx = p[0] - px, dy = (p[1] - py) * tall, d = dx * dx + dy * dy;
      if (d < best) (best = d), (picked = i);
    }
  }

  const toScreen = (p: V3): [number, number] => [((p[0] + 1) / 2) * width, ((1 - p[1]) / 2) * height];
  function place(node: HTMLElement, x: number, y: number) {
    node.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
  }

  /** The blue marks: the sensor, and its line to one return. */
  function annotate(shot: Shot) {
    const cart = camera.project(0, 0, 0), [cx, cy] = toScreen(cart);
    for (const node of [dot, ring]) {
      node.setAttribute("cx", cx.toFixed(1));
      node.setAttribute("cy", cy.toFixed(1));
    }
    // On a phone the headline sits right under the sensor, so its label waits for the next section.
    cartTag.hidden = at > 1.5 || (width < 900 && at < 0.6);
    // Right of the sensor, else left of it, else above it: never past the edge.
    const room = cartTag.offsetWidth + 26, right = cx + room < width, left = cx > room;
    place(cartTag, right ? cx + 18 : left ? cx - room + 8 : clamp(cx - room / 2, 8, width - room), right || left ? cy - 12 : cy - 40);
    const tracing = shot.solo > 0.5 && picked < 0 && clock.trace < meta.first_sweep,
      index = picked >= 0 ? picked : tracing ? Math.floor(clock.trace) : -1;
    beam.toggleAttribute("hidden", index < 0);
    readOut.hidden = index < 0;
    if (index < 0) return;
    const p = camera.project(scan.xyz[3 * index]!, scan.xyz[3 * index + 1]!, scan.xyz[3 * index + 2]!), [x, y] = toScreen(p);
    beam.setAttribute("x1", cx.toFixed(1));
    beam.setAttribute("y1", cy.toFixed(1));
    beam.setAttribute("x2", x.toFixed(1));
    beam.setAttribute("y2", y.toFixed(1));
    // The trace moves too fast to read; only a return the visitor points at gets its distance.
    readOut.hidden = picked < 0;
    if (picked >= 0) {
      readOut.textContent = `${(scan.range[index]! / 100).toFixed(2)} m, sweep ${scan.tags[2 * index]! + 1}`;
      place(readOut, clamp(x + 14, 8, width - 190), clamp(y - 34, 70, height - 40));
    }
  }

  function readouts(shot: Shot) {
    const sweep = clamp(Math.floor(clock.sweep), 1, meta.sweeps);
    // Beside "It starts as one sweep" the clock counts that sweep, not the recording.
    const one = shot.solo > 0.5, count = (n: number) => n.toLocaleString("en");
    fast.hidden = time.hidden = one;
    readSweep.textContent = one
      ? `${count(clamp(Math.floor(clock.trace), 0, meta.first_sweep))} of ${count(meta.first_sweep)} returns`
      : `${count(sweep)} of ${count(meta.sweeps)} sweeps`;
    readTime.textContent = one ? "1/100 speed" : `${Math.min(meta.seconds, sweep / SWEEPS_PER_SECOND).toFixed(1)} s`;
    if (document.activeElement !== time || playing) time.value = String(sweep);
    const wide = at > 1.6;
    scale.hidden = !wide;
    if (wide) {
      const a = camera.project(-1, 0, FLOOR), b = camera.project(1, 0, FLOOR);
      (scale.firstElementChild as HTMLElement).style.width = `${(Math.hypot(b[0] - a[0], ((b[1] - a[1]) * height) / width) * width) / 2}px`;
    }
  }

  function tick(now: number) {
    frame = 0;
    const step = Math.min(0.1, (now - last) / 1000 || 0.016);
    last = now;
    const goal = wanted();
    at = at < 0 || calm.matches ? (calm.matches ? Math.round(goal) : goal) : Math.abs(goal - at) < 0.0005 ? goal : at + (goal - at) * (1 - Math.exp(-step * 7));
    for (const k of [0, 1] as const) {
      // Looking around belongs to one section; it eases back as the camera leaves.
      look[k] *= calm.matches ? 1 : 1 - clamp(Math.abs(goal - at) * 6) * 0.12;
      looked[k] = calm.matches ? look[k] : looked[k] + (look[k] - looked[k]) * (1 - Math.exp(-step * 12));
    }
    // Leaving the first view brings the recording to its end: later sections need the whole room.
    const moving = playing && scene === "ready";
    if (moving) clock.sweep += step * SWEEPS_PER_SECOND * speed;
    const least = smooth((at - 0.75) / 1.1) * meta.sweeps;
    if (clock.sweep < least) clock.sweep = least;
    clock.cool = calm.matches ? 0 : 4 * Math.sqrt(speed);
    const shot = between(list, at);
    shot.yaw += looked[0];
    shot.pitch = clamp(shot.pitch + looked[1], deg(-89), deg(75));
    if (shot.solo > 0.02) {
      // At rest the sweep is simply complete; Play draws it again.
      if (!playing && clock.trace === 0) clock.trace = 1e6;
      else if (moving) clock.trace = (clock.trace + step * TRACE_PER_SECOND) % (meta.first_sweep + TRACE_REST);
    } else clock.trace = 0;
    camera.set(shot, width, height);
    if (pointer) pick(shot);
    const drawn = draw(camera, shot, clock, ratio);
    annotate(shot);
    readouts(shot);
    stage.classList.toggle("beside", at > 0.22);
    stage.classList.toggle("done", at > 1.6);
    // A device that cannot keep up gets fewer pixels before it gets fewer frames.
    slow = step > 0.03 ? slow + 1 : Math.max(0, slow - 1);
    if (slow > 24 && quality > 1) {
      quality = quality > 1.5 ? 1.5 : 1;
      slow = 0;
      measure();
    }
    const busy =
      !drawn ||
      at !== (calm.matches ? Math.round(goal) : goal) ||
      Math.abs(look[0] - looked[0]) + Math.abs(look[1] - looked[1]) > 0.0005 ||
      (playing && (clock.sweep < meta.sweeps + 40 || shot.solo > 0.02));
    if (finished() !== ended) label();
    if (busy) wake();
  }

  // In the first view the recording runs once; the single sweep of the next section repeats until paused.
  let ended = false;
  const finished = () => clock.sweep >= meta.sweeps && at < 0.5;
  function label() {
    ended = finished();
    play.textContent = ended ? "Play again" : playing ? "Pause" : "Play";
  }
  play.addEventListener("click", () => {
    if (finished()) (clock.sweep = 1), (playing = true);
    else playing = !playing;
    label();
    last = performance.now();
    wake();
  });
  fast.addEventListener("click", () => {
    speed = speed === 1 ? 10 : 1;
    fast.setAttribute("aria-pressed", String(speed === 10));
    wake();
  });
  time.addEventListener("input", () => {
    playing = false;
    clock.sweep = Number(time.value) >= meta.sweeps ? meta.sweeps + 999 : Number(time.value);
    label();
    wake();
  });

  // Look around: drag with a mouse or sideways with a finger, or use the arrow keys.
  let held: [number, number] | null = null;
  const turn = (dx: number, dy: number) => {
    look = [look[0] + dx, clamp(look[1] + dy, deg(-50), deg(50))];
    wake();
  };
  view.addEventListener("pointerdown", (event) => {
    held = [event.clientX, event.clientY];
    view.setPointerCapture(event.pointerId);
  });
  view.addEventListener("pointermove", (event) => {
    const box = view.getBoundingClientRect();
    if (held) {
      const reach = shotReach();
      turn((event.clientX - held[0]) * reach, event.pointerType === "touch" ? 0 : (event.clientY - held[1]) * reach);
      held = [event.clientX, event.clientY];
      pointer = null;
    } else pointer = [((event.clientX - box.left) / width) * 2 - 1, 1 - ((event.clientY - box.top) / height) * 2];
    wake();
  });
  const release = () => (held = null);
  view.addEventListener("pointerup", (event) => {
    const box = view.getBoundingClientRect();
    // A tap reads the return under the finger.
    if (event.pointerType === "touch") pointer = [((event.clientX - box.left) / width) * 2 - 1, 1 - ((event.clientY - box.top) / height) * 2];
    release();
    wake();
  });
  view.addEventListener("pointercancel", release);
  view.addEventListener("pointerleave", (event) => {
    if (event.pointerType === "touch") return;
    pointer = null;
    picked = -1;
    wake();
  });
  const shotReach = () => (at < 0.5 ? deg(74) / height : deg(0.25));
  view.addEventListener("keydown", (event) => {
    const by = deg(6), keys: Record<string, [number, number]> = { ArrowLeft: [by, 0], ArrowRight: [-by, 0], ArrowUp: [0, by], ArrowDown: [0, -by] }, move = keys[event.key];
    if (!move) return;
    event.preventDefault();
    turn(...move);
  });
  view.tabIndex = 0;

  new IntersectionObserver(([entry]) => {
    onScreen = entry?.isIntersecting ?? true;
    last = performance.now();
    wake();
  }).observe(stage);
  document.addEventListener("visibilitychange", () => ((last = performance.now()), wake()));
  window.addEventListener("scroll", () => ((pointer = null), wake()), { passive: true });
  new ResizeObserver(measure).observe(view);
  void document.fonts.ready.then(measure);
  calm.addEventListener("change", () => ((clock.sweep = meta.sweeps + 999), (playing = !calm.matches), label(), wake()));
  measure();
}

/** Without WebGL2 or the data file, the page shows one still of the same scene. */
function showStill() {
  root.classList.remove("walks", "lit");
  $("controls").hidden = true;
  $("view").replaceWith(stillImage());
}

function stillImage() {
  const image = new Image(1600, 450);
  image.className = "still";
  image.src = still;
  image.alt = "The lab from the cart: walls, stools and cupboards drawn only by laser returns.";
  return image;
}

/** Dots that cross each bar in the time one frame took, ten times slower than real. */
function race() {
  const lanes = [...document.querySelectorAll<HTMLElement>("#race li")], button = $<HTMLButtonElement>("race-toggle");
  if (calm.matches || !("animate" in Element.prototype)) return;
  const runs = lanes.map((lane) => {
    const runner = document.createElement("em"), bar = lane.querySelector("i")!;
    bar.append(runner);
    return runner.animate([{ left: "0%" }, { left: "100%" }], { duration: Number(lane.dataset.ms) * 10, iterations: Infinity });
  });
  let paused = false, seen = false;
  const update = () => runs.forEach((run) => (paused || !seen || document.hidden ? run.pause() : run.play()));
  button.hidden = false;
  button.addEventListener("click", () => {
    paused = !paused;
    button.textContent = paused ? "Run dots" : "Pause dots";
    update();
  });
  new IntersectionObserver(([entry]) => ((seen = entry?.isIntersecting ?? false), update())).observe($("race"));
  document.addEventListener("visibilitychange", update);
}

race();
// Set before the first paint, so the page does not change height when the data arrives.
root.classList.add("walks");
loadScan().then(start).catch(showStill);
