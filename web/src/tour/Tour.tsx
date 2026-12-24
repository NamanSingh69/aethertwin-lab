import { useEffect, useRef, useState, type RefObject } from "react";
import { Icon } from "../components/Icon";
import { useDockedCard } from "../hooks/useDockedCard";
import { useKeyboardShortcuts } from "../hooks/useKeyboardShortcuts";
import { initialLayers, type LayerName, type Layers, type Metadata, type SceneFrame } from "../lib/types";
import type { SpatialRenderer } from "../scene/SpatialRenderer";
import { STEPS, readingOf, stepSources } from "./content";
import { tourMarks, tourView } from "./marks";
import cartPhoto from "./cart.jpg";
import "./tour.css";

export default function Tour({
  renderer,
  latest,
  scene,
  playback,
  onLayers,
  onClose,
}: {
  renderer: SpatialRenderer | null;
  latest: RefObject<SceneFrame | null>;
  scene: Metadata;
  /** Playback of this viewer's own copy; null when pausing would stop a shared service. */
  playback: { paused: boolean; pause: () => void; resume: () => void } | null;
  onLayers: (layers: Layers) => void;
  onClose: () => void;
}) {
  const [index, setIndex] = useState(0);
  const card = useRef<HTMLElement>(null),
    heading = useRef<HTMLHeadingElement>(null),
    next = useRef<HTMLButtonElement>(null);
  const step = STEPS[index]!,
    last = index === STEPS.length - 1;
  const go = (to: number) => {
    if (to < 0 || to >= STEPS.length) return;
    setIndex(to);
    // Back is disabled on the first step; keep the keyboard user on a live control.
    if (to === 0 && document.activeElement?.closest(".tour-actions")) next.current?.focus();
  };
  useKeyboardShortcuts((key) => {
    if (key === "ArrowRight") go(index + 1);
    else if (key === "ArrowLeft") go(index - 1);
    else return false;
    return true;
  });
  useEffect(() => heading.current?.focus(), []);

  const layersRef = useRef(onLayers);
  layersRef.current = onLayers;
  useEffect(() => {
    const shown = Object.keys(initialLayers).map((name) => [name, step.layers.includes(name as LayerName)]);
    layersRef.current(Object.fromEntries(shown) as Layers);
    if (card.current) card.current.scrollTop = 0;
  }, [step]);

  // One sweep can only be looked at while it stands still; the replay goes on afterwards.
  const playbackRef = useRef(playback);
  playbackRef.current = playback;
  const hold = step.id === "sweep" && playback !== null;
  useEffect(() => {
    if (!hold || playbackRef.current?.paused) return;
    playbackRef.current?.pause();
    return () => playbackRef.current?.resume();
  }, [hold]);

  useEffect(() => {
    renderer?.setPlainMap(true);
    return () => renderer?.setPlainMap(false);
  }, [renderer]);
  useDockedCard(card, renderer, (view) => view.frameView(tourView(step.id, latest.current, view)), [step]);
  // The rays belong to one sweep, so they follow the frame; other marks stay.
  const sweepFrame = step.id === "sweep" ? scene.frame_id : 0;
  useEffect(() => {
    const marks = renderer && latest.current && tourMarks(step.id, latest.current);
    if (!marks) return;
    renderer.addOverlay(marks);
    return () => renderer.removeOverlay(marks);
  }, [renderer, step, sweepFrame, latest]);

  const cubes = Math.floor((latest.current?.arrays["voxels.centers"]?.length ?? 0) / 3),
    reading = readingOf(step.id, scene, cubes);
  return (
    <section ref={card} className="tour-card glass" aria-labelledby="tour-title">
      <div className="tour-head">
        <span>
          Guided tour, step {index + 1} of {STEPS.length}
        </span>
        <button className="icon-button" onClick={onClose} aria-label="Leave the tour" title="Leave the tour (Esc)">
          <Icon name="close" size={18} />
        </button>
      </div>
      <div className="tour-progress" aria-hidden="true">
        {STEPS.map((s, i) => (
          <i key={s.id} className={i <= index ? "done" : ""} />
        ))}
      </div>
      <div aria-live="polite">
        <h2 id="tour-title" ref={heading} tabIndex={-1}>
          {step.title}
        </h2>
        {step.id === "cart" && (
          <img
            src={cartPhoto}
            alt="The cart on the lab floor: a small wheeled plate with a depth camera at the front and the black LiDAR at the right edge."
          />
        )}
        <p>{step.text}</p>
        {hold && <p>The replay is paused here so that you can look at one sweep.</p>}
        {step.points && (
          <ul>
            {step.points.map((point) => (
              <li key={point}>{point}</li>
            ))}
          </ul>
        )}
      </div>
      {reading && (
        <p className="tour-reading">
          <span>On screen now, read from the recording</span>
          <strong>{reading}</strong>
        </p>
      )}
      <p className="tour-evidence">
        Evidence:{" "}
        {stepSources(step).map((source) => (
          <code key={source}>{source}</code>
        ))}
      </p>
      <div className="tour-actions">
        <button className="button ghost" onClick={() => go(index - 1)} disabled={index === 0}>
          Back
        </button>
        <button ref={next} className="button primary" onClick={() => (last ? onClose() : go(index + 1))}>
          {last ? "Finish" : "Next"}
        </button>
      </div>
    </section>
  );
}
