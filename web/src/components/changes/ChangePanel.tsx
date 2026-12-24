import { useEffect, useRef, useState } from "react";
import { useDockedCard } from "../../hooks/useDockedCard";
import {
  CHANGE_SIGN,
  MAX_REPORT_BYTES,
  changeItems,
  parseChangeReport,
  type ChangeItem,
  type ChangeReport,
  type Refusal,
} from "../../lib/changeReport";
import type { SpatialRenderer } from "../../scene/SpatialRenderer";
import { changeMarks, changeView } from "../../scene/changeMarks";
import { Icon } from "../Icon";
import "./changes.css";

const metres = (values: number[]) => values.map((v) => v.toFixed(2)).join(", ");
const share = (value: number) => `${+(100 * value).toFixed(1)} %`;

function detail(item: ChangeItem) {
  const size = `${item.size.map((v) => v.toFixed(2)).join(" x ")} m`;
  return item.from
    ? `${item.distance!.toFixed(2)} m, from (${metres(item.from)}) to (${metres(item.at)}), size ${size}`
    : `Size ${size}, at (${metres(item.at)})`;
}

/** The loaded report as text: what the scene draws, in words. */
export function ChangeResult({
  report,
  mapRevision,
  selected,
  onSelect,
}: {
  report: ChangeReport | Refusal;
  mapRevision: string | undefined;
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  return (
    <>
      {report.refused === null ? (
        <p className="change-unseen">
          <strong>{share(report.unseenShare)}</strong> of the earlier surface was not seen in the later scan. Changes
          there are not in this list.
        </p>
      ) : (
        <p className="change-problem" role="alert">
          <strong>These two scans could not be compared.</strong> No change is listed, which does not mean that nothing
          changed. Reason: {report.refused}
        </p>
      )}
      {(report.before !== null || report.after !== null) && (
        <dl className="change-scans">
          <div>
            <dt>Earlier scan</dt>
            <dd>{report.before ?? "not named"}</dd>
          </div>
          <div>
            <dt>Later scan</dt>
            <dd>{report.after ?? "not named"}</dd>
          </div>
        </dl>
      )}
      {report.refused === null && (
        <ChangeList report={report} mapRevision={mapRevision} selected={selected} onSelect={onSelect} />
      )}
      {report.evidence && <p>{report.evidence}</p>}
      {report.limits.length > 0 && (
        <details>
          <summary>What this comparison cannot tell</summary>
          <ul>
            {report.limits.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </details>
      )}
      {report.extras.length > 0 && (
        <dl>
          {report.extras.map(([key, value], i) => (
            <div key={i}>
              <dt>{key}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </>
  );
}

function ChangeList({
  report,
  mapRevision,
  selected,
  onSelect,
}: {
  report: ChangeReport;
  mapRevision: string | undefined;
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  const items = changeItems(report);
  return (
    <>
      {report.mapRevision && mapRevision && report.mapRevision !== mapRevision && (
        <p className="change-problem" role="alert">
          This file was made for another twin than the one on screen, so the boxes may be in the wrong place.
        </p>
      )}
      {items.length ? (
        <>
          <button className="button ghost" aria-pressed={selected === null} onClick={() => onSelect(null)}>
            Show all {items.length}
          </button>
          <ul className="change-list">
            {items.map((item) => (
              <li key={item.id}>
                <button
                  className={item.kind}
                  aria-pressed={selected === item.id}
                  onClick={() => onSelect(item.id)}
                >
                  <b aria-hidden="true">{CHANGE_SIGN[item.kind]}</b>
                  <span>
                    <strong>{item.name}</strong>
                    <small>{detail(item)}</small>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <p>
            Positions are x, y, z in metres in the floor frame of the earlier scan, z up. The boxes fit the scene only if
            it shows the twin of that scan.
          </p>
        </>
      ) : (
        <p>No change found in what both scans saw.</p>
      )}
    </>
  );
}

export default function ChangePanel({
  renderer,
  mapRevision,
  onReport,
  onClose,
}: {
  renderer: SpatialRenderer | null;
  mapRevision: string | undefined;
  /** Called for every file read: does the scene show its changes, or is there nothing to draw? */
  onReport: (drawn: boolean) => void;
  onClose: () => void;
}) {
  const [loaded, setLoaded] = useState<{ name: string; report: ChangeReport | Refusal } | null>(null),
    [problem, setProblem] = useState(""),
    [selected, setSelected] = useState<string | null>(null);
  const card = useRef<HTMLElement>(null),
    heading = useRef<HTMLHeadingElement>(null),
    reads = useRef(0);
  useEffect(() => {
    heading.current?.focus();
    // A file still being read when the panel closes must not change the studio any more.
    return () => void reads.current++;
  }, []);

  /** Reads the file in this page; nothing is sent anywhere. */
  const open = async (file: File) => {
    const read = ++reads.current;
    try {
      if (file.size > MAX_REPORT_BYTES) throw new Error(`The file is larger than ${MAX_REPORT_BYTES / 1e6} MB.`);
      const report = parseChangeReport(await file.text());
      if (read !== reads.current) return;
      setLoaded({ name: file.name, report });
      setSelected(null);
      setProblem("");
      onReport(report.refused === null);
    } catch (cause) {
      if (read !== reads.current) return;
      setProblem(`${file.name}: ${cause instanceof Error ? cause.message : String(cause)}`);
    }
  };

  // A refusal has nothing to draw.
  const report = loaded?.report.refused === null ? loaded.report : undefined;
  useEffect(() => {
    if (!renderer || !report) return;
    renderer.setPlainMap(true);
    return () => renderer.setPlainMap(false);
  }, [renderer, report]);
  useEffect(() => {
    if (!renderer || !report) return;
    const marks = changeMarks(changeItems(report), selected);
    renderer.addOverlay(marks);
    return () => renderer.removeOverlay(marks);
  }, [renderer, report, selected]);
  useDockedCard(
    card,
    renderer,
    (view) => {
      const shown = report ? changeView(changeItems(report), selected) : null;
      if (shown) view.frameView(shown);
    },
    [report, selected],
  );

  return (
    <section ref={card} className="change-panel glass" aria-labelledby="change-title">
      <div className="change-head">
        <h2 id="change-title" ref={heading} tabIndex={-1}>
          What changed
        </h2>
        <button className="icon-button" onClick={onClose} aria-label="Close the change view" title="Close (Esc)">
          <Icon name="close" size={18} />
        </button>
      </div>
      {!loaded && (
        <p>
          Shows which objects appeared, disappeared or moved between two scans of the same room. Choose the
          change_report.json that AetherTwin wrote for them.
        </p>
      )}
      <label className="button primary change-file">
        <input
          className="sr-only"
          type="file"
          accept=".json,application/json"
          onChange={(event) => {
            const file = event.target.files?.[0];
            // Choosing the same file again must read it again.
            event.target.value = "";
            if (file) void open(file);
          }}
        />
        {loaded ? "Choose another file" : "Choose a change report"}
      </label>
      <p className="change-local">The file stays on this device. Nothing is uploaded.</p>
      {problem && (
        <p className="change-problem" role="alert">
          <strong>This file was not loaded.</strong> {problem}
          {loaded && " The earlier file is still shown."}
        </p>
      )}
      {loaded && (
        <>
          <p className="change-name">{loaded.name}</p>
          <ChangeResult report={loaded.report} mapRevision={mapRevision} selected={selected} onSelect={setSelected} />
        </>
      )}
    </section>
  );
}
