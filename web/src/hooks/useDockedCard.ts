import { useEffect, useRef, type RefObject } from "react";
import type { SpatialRenderer } from "../scene/SpatialRenderer";

/** Height of the sensor warning above the scene; changes.css and tour.css put it there on phones. */
const WARNING_STRIP = 52;

/**
 * A panel docked over the scene, at the left or (phones) along the bottom.
 * The renderer centres its picture in the space left free, and `place` runs
 * again when the panel or the view changes size, and when a value in `deps` changes.
 */
export function useDockedCard(
  card: RefObject<HTMLElement | null>,
  renderer: SpatialRenderer | null,
  place: (renderer: SpatialRenderer) => void,
  deps: unknown[],
) {
  const placeRef = useRef(place);
  placeRef.current = place;
  useEffect(() => {
    const element = card.current,
      view = element?.offsetParent;
    if (!element || !view || !renderer) return;
    const update = () => {
      const docked = element.offsetWidth > view.clientWidth * 0.7;
      renderer.setInset(
        docked
          ? { left: 0, bottom: view.clientHeight - element.offsetTop, top: WARNING_STRIP }
          : { left: element.offsetLeft + element.offsetWidth, bottom: 0, top: 0 },
      );
      placeRef.current(renderer);
    };
    // Reports once at the start, so a step always gets its first view from here.
    const observer = new ResizeObserver(update);
    observer.observe(element);
    observer.observe(view);
    return () => observer.disconnect();
  }, [card, renderer, ...deps]);
  useEffect(() => () => renderer?.setInset({ left: 0, bottom: 0, top: 0 }), [renderer]);
}
