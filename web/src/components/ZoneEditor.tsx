import { useEffect, useRef, useState } from "react";
import { useFocusTrap } from "../hooks/useFocusTrap";
import type { Bootstrap, Vec3, Zone } from "../lib/types";
import { validZone } from "../lib/geometry";
import { canControl } from "../lib/status";
import { loadZonesInForce, sameState, type ZonesInForce } from "../lib/zones";
import { Icon } from "./Icon";
const RETRY_MS = 1000;
const WAITING =
  "Waiting for the current zones. The service gives them once every earlier command is applied; until then nothing can be changed here.";
const TOO_OLD =
  "This service is an older version that does not report which zones are in force, so they cannot be changed here. Update the service.";
const UNREACHABLE =
  "The zones in force could not be loaded. Trying again; until then nothing can be changed here.";
const CHANGED =
  "Not applied: the system changed after this list was loaded (another operator, the source or a restart), or the service refused it. " +
  "Reload current shows the zones in force; the changes made here are then lost.";
const UNCHECKED = "Not applied: the zones in force could not be checked. Nothing was sent; try again.";
const UNKNOWN =
  "Not known whether this change is in force: the service's answer did not arrive. Reload current shows the zones in force; the changes made here are then lost.";

/** The editor on the zones the service has in force: loaded when it opens, checked again before anything is sent. */
export function LiveZoneEditor({
  bootstrap,
  onApply,
  onClose,
}: {
  bootstrap: Bootstrap;
  onApply: (zones: Zone[], base: ZonesInForce) => Promise<boolean | null>;
  onClose: () => void;
}) {
  const [inForce, setInForce] = useState<ZonesInForce | null>(null),
    [waiting, setWaiting] = useState(WAITING);
  const open = useRef(true);
  const unknown = useRef(false); // an answer was lost: until a reload nothing may be called applied or not applied
  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
    };
  }, []);
  useEffect(() => {
    if (inForce) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      const answer = await loadZonesInForce().catch(() => "failed" as const);
      if (disposed) return;
      if (answer && answer !== "failed") {
        setInForce(answer);
        return;
      }
      setWaiting(answer === "failed" ? UNREACHABLE : answer === undefined ? TOO_OLD : WAITING);
      timer = setTimeout(() => void load(), RETRY_MS);
    };
    void load();
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [inForce]);
  const apply = async (zones: Zone[], base: ZonesInForce) => {
    // The service refuses an older revision itself; a restarted one counts from zero again, so compare the run too.
    if (unknown.current) return UNKNOWN;
    let now: ZonesInForce | null | undefined;
    try {
      now = await loadZonesInForce();
    } catch {
      return UNCHECKED;
    }
    if (!open.current) return UNCHECKED;
    if (!now || !sameState(now, base)) return CHANGED;
    const accepted = await onApply(zones, base);
    unknown.current = accepted === null;
    return accepted ? null : unknown.current ? UNKNOWN : CHANGED;
  };
  return (
    <ZoneEditor
      inForce={inForce}
      waiting={waiting}
      bootstrap={bootstrap}
      onReload={() => {
        unknown.current = false;
        setInForce(null);
      }}
      onApply={apply}
      onClose={onClose}
    />
  );
}

export function ZoneEditor({
  inForce,
  waiting = WAITING,
  bootstrap,
  onReload,
  onApply,
  onClose,
}: {
  /** The zones in force, or null while they are not known. */
  inForce: ZonesInForce | null;
  waiting?: string;
  bootstrap: Bootstrap;
  /** Drops `inForce` and loads it again. */
  onReload: () => void;
  /** Sends the list built on `base`; null when accepted, otherwise the reason to show. */
  onApply: (zones: Zone[], base: ZonesInForce) => Promise<string | null>;
  onClose: () => void;
}) {
  // Apply replaces every configured zone, so nothing may be edited or sent
  // before the current ones are known (null). The draft keeps the state it was built on.
  const [draft, setDraft] = useState(inForce),
    [index, setIndex] = useState(0),
    [pending, setPending] = useState(false),
    [error, setError] = useState("");
  const dialog = useRef<HTMLElement>(null);
  const zones = draft?.zones ?? [];
  const setZones = (next: Zone[]) => draft && setDraft({ ...draft, zones: next });
  const reload = () => {
    setDraft(null);
    setIndex(0);
    setError("");
    onReload();
  };
  // The answer arrives after the editor opens or reloads; a draft is never replaced under the operator's hands.
  useEffect(() => {
    if (!draft && inForce) setDraft(inForce);
  }, [draft, inForce]);
  useFocusTrap(dialog, onClose);
  const zone = zones[index];
  const edit = (patch: Partial<Zone>) =>
    setZones(zones.map((z, i) => (i === index ? { ...z, ...patch } : z)));
  const changeVector = (
    field: "center" | "half_extents",
    axis: number,
    value: number,
  ) => {
    if (!zone) return;
    const vector = [...zone[field]] as Vec3;
    vector[axis] = value;
    edit({ [field]: vector });
  };
  const apply = async () => {
    if (!draft) return;
    if (!zones.every(validZone)) {
      setError(
        "Every zone needs a name, finite coordinates and positive half extents.",
      );
      return;
    }
    setPending(true);
    setError("");
    try {
      const problem = await onApply(zones, draft);
      if (problem) setError(problem);
      else onClose();
    } finally {
      setPending(false);
    }
  };
  return (
    <div className="modal-scrim">
      <section
        ref={dialog}
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="zone-heading"
      >
        <div className="modal-head">
          <div>
            <span className="eyebrow">TRANSACTIONAL EDITOR</span>
            <h2 id="zone-heading">Protected zones</h2>
          </div>
          <button
            className="icon-button"
            onClick={onClose}
            aria-label="Close zone editor"
          >
            <Icon name="close" />
          </button>
        </div>
        <p className="caption">
          Monitoring zones report intersection. A zone becomes a navigation
          keep-out only through a configured backend policy.
        </p>
        <div className="zone-editor">
          <div className="zone-names">
            {zones.map((z, i) => (
              <button
                className={i === index ? "active" : ""}
                key={i}
                onClick={() => setIndex(i)}
              >
                <Icon name="fence" />
                {z.name || "Unnamed zone"}
              </button>
            ))}
            {draft && (
              <button
                onClick={() => {
                  setZones([
                    ...zones,
                    {
                      name: `Zone ${zones.length + 1}`,
                      center: [0, 0, 0.9],
                      half_extents: [0.6, 0.6, 0.9],
                      yaw: 0,
                      severity_level: 2,
                    },
                  ]);
                  setIndex(zones.length);
                }}
              >
                + Add zone
              </button>
            )}
          </div>
          {zone ? (
            <div className="zone-fields">
              <label>
                Name
                <input
                  value={zone.name}
                  onChange={(e) => edit({ name: e.target.value })}
                  maxLength={64}
                />
              </label>
              {(["center", "half_extents"] as const).map((field) => (
                <fieldset key={field}>
                  <legend>
                    {field === "center" ? "Center (m)" : "Half extents (m)"}
                  </legend>
                  <div className="triple-input">
                    {["X", "Y", "Z"].map((axis, i) => (
                      <label key={axis}>
                        {axis}
                        <input
                          type="number"
                          step="0.05"
                          value={zone[field][i]}
                          onChange={(e) =>
                            changeVector(field, i, e.target.valueAsNumber)
                          }
                        />
                      </label>
                    ))}
                  </div>
                </fieldset>
              ))}
              <div className="two-input">
                <label>
                  Yaw (degrees)
                  <input
                    type="number"
                    step="5"
                    value={
                      Math.round((((zone.yaw ?? 0) * 180) / Math.PI) * 100) /
                      100
                    }
                    onChange={(e) =>
                      edit({ yaw: (e.target.valueAsNumber * Math.PI) / 180 })
                    }
                  />
                </label>
                <label>
                  Severity
                  <select
                    value={zone.severity_level}
                    onChange={(e) =>
                      edit({ severity_level: Number(e.target.value) })
                    }
                  >
                    <option value={1}>Warning</option>
                    <option value={2}>Critical</option>
                    <option value={3}>Critical · high</option>
                  </select>
                </label>
              </div>
              <button
                className="text-button danger-text"
                onClick={() => {
                  setZones(zones.filter((_, i) => i !== index));
                  setIndex(Math.max(0, index - 1));
                }}
              >
                Remove zone
              </button>
            </div>
          ) : draft ? (
            <div className="caption">Add a zone to begin.</div>
          ) : (
            <div className="caption" role="status">
              {waiting}
            </div>
          )}
        </div>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <div className="modal-footer">
          <span className="caption">
            {draft && `Base revision ${draft.revision} · `}changes apply together
          </span>
          <button className="button ghost" disabled={pending} onClick={reload}>
            Reload current
          </button>
          <button
            className="button primary"
            disabled={!draft || pending || !canControl(bootstrap, "set_geofences")}
            onClick={() => void apply()}
          >
            {pending ? "Submitting…" : "Apply zones"}
          </button>
        </div>
      </section>
    </div>
  );
}
