import { useEffect, useState } from "react";
import {
  CHAPTERS,
  EVIDENCE_LABEL,
  MEASUREMENTS,
  ONE_LINER,
  PITCH,
  PROOF,
  ROADMAP,
  type Audience,
} from "./content";
import { Lab } from "./Labs";
import { STUDIO_HREF, studioLink } from "../lib/viewParams";

interface LiveState {
  source: string;
  stages: Array<[string, number]>;
}

const PORTFOLIO = "https://naman-singh-ai.vercel.app";

/** Static builds (the standalone explainer and the showcase) have no service to poll. */
const SHOWCASE = import.meta.env.VITE_SHOWCASE === "1";
export function livePollingEnabled(standalone: boolean) {
  return !standalone && !SHOWCASE;
}

/** Polls the running service when there is one; the standalone build has none. */
function useLiveState(enabled: boolean): LiveState | null {
  const [live, setLive] = useState<LiveState | null>(null);
  useEffect(() => {
    if (SHOWCASE || !enabled) return;
    let stopped = false;
    const poll = async () => {
      try {
        const response = await fetch("/api/v2/state", { credentials: "same-origin" });
        const scene = response.ok ? await response.json() : null;
        const stages = Object.entries((scene?.diagnostics?.module_ms ?? {}) as Record<string, number>)
          .filter(([, ms]) => Number.isFinite(ms))
          .sort((a, b) => b[1] - a[1]);
        if (!stopped) setLive(scene && scene.diagnostics ? { source: String(scene.source_mode ?? "unknown"), stages } : null);
      } catch {
        if (!stopped) setLive(null);
      }
    };
    void poll();
    const timer = window.setInterval(poll, 2000);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [enabled]);
  return live;
}

function chapterFromHash() {
  const index = CHAPTERS.findIndex((chapter) => `#${chapter.id}` === window.location.hash);
  return Math.max(0, index);
}

export default function Explainer({ standalone = false }: { standalone?: boolean }) {
  const [audience, setAudience] = useState<Audience>("simple");
  const [index, setIndex] = useState(chapterFromHash);
  const live = useLiveState(livePollingEnabled(standalone));
  const chapter = CHAPTERS[index];
  const go = (next: number) => {
    const bounded = (next + CHAPTERS.length) % CHAPTERS.length;
    setIndex(bounded);
    history.replaceState(null, "", `#${CHAPTERS[bounded].id}`);
  };
  useEffect(() => {
    const onHash = () => setIndex(chapterFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const maxStage = Math.max(1, ...(live?.stages.map(([, ms]) => ms) ?? []));

  const proven = PROOF.filter((p) => p.status !== "not_yet"), missing = PROOF.filter((p) => p.status === "not_yet");

  return (
    <div className="explainer">
      <a className="skip" href="#ex-title">
        Skip to content
      </a>
      <header className="topbar">
        <a className="wordmark" href={standalone ? "#overview" : "./"}>
          AetherTwin
        </a>
        <nav aria-label="Site">
          {!standalone && (
            <a href={STUDIO_HREF}>
              <span className="wide">Open the </span>3D studio
            </a>
          )}
          <a href={PORTFOLIO} rel="noopener">
            Naman Singh
          </a>
        </nav>
      </header>

      <main>
        <section className="ex-hero" aria-labelledby="ex-title">
          <h1 id="ex-title" tabIndex={-1}>
            {ONE_LINER}
          </h1>
          <div className="ex-intro">
            <p className="ex-pitch">{PITCH[audience]}</p>
            <div>
              <div className="ex-audience" role="radiogroup" aria-label="Explain it for">
                {(["simple", "engineer"] as const).map((value) => (
                  <label key={value}>
                    <input type="radio" name="audience" checked={audience === value} onChange={() => setAudience(value)} />
                    <span>{value === "simple" ? "Simply" : "For engineers"}</span>
                  </label>
                ))}
              </div>
              <p className="ex-fine">
                {live
                  ? `Connected to a running service (${live.source} data). Hardware: not verified.`
                  : SHOWCASE
                    ? "Showing recorded results. This public page is never connected to the sensors."
                    : "Showing recorded results. No running service is connected."}
              </p>
            </div>
          </div>
        </section>

        <section className="ex-pipeline" aria-labelledby="ex-pipeline-title">
          <h2 id="ex-pipeline-title">How it works, step by step</h2>
          <nav className="ex-steps" aria-label="Pipeline stages">
            {CHAPTERS.map((item, i) => (
              <button key={item.id} aria-current={i === index ? "step" : undefined} onClick={() => go(i)}>
                {item.short}
              </button>
            ))}
          </nav>

          <article className="ex-chapter" aria-labelledby="ex-chapter-title">
            <div>
              <h3 id="ex-chapter-title">{chapter.title}</h3>
              <p>{audience === "simple" ? chapter.simple : chapter.engineer}</p>
              <dl className="ex-problem">
                <div>
                  <dt>Problem</dt>
                  <dd>{chapter.problem}</dd>
                </div>
                <div>
                  <dt>Approach</dt>
                  <dd>{chapter.approach}</dd>
                </div>
                {audience === "engineer" && (
                  <div>
                    <dt>Code</dt>
                    <dd>
                      {chapter.code.map((path) => (
                        <code key={path}>{path}</code>
                      ))}
                    </dd>
                  </div>
                )}
              </dl>
              <div className="ex-actions">
                <button onClick={() => go(index - 1)} aria-label="Previous step">
                  Previous
                </button>
                <button onClick={() => go(index + 1)} aria-label="Next step">
                  Next
                </button>
                {!standalone && chapter.studio && (
                  <a href={studioLink(chapter.studio.layers, chapter.studio.view)}>Show this in the 3D studio</a>
                )}
              </div>
            </div>
            {chapter.lab ? (
              <div>
                <Lab id={chapter.lab} audience={audience} />
                <p className="ex-fine">A 2D teaching model with the project's constants. Not a measurement.</p>
              </div>
            ) : (
              <p className="ex-fine">
                {standalone
                  ? "This stage is best seen in the 3D studio, which runs alongside the project's service."
                  : SHOWCASE
                    ? "This stage has no small model here. The 3D studio shows it on the recorded replay (not live)."
                    : "This stage has no small model here. The 3D studio shows it on the running scene."}
              </p>
            )}
          </article>
        </section>

        {live && live.stages.length > 0 && (
          <section aria-labelledby="ex-live-title">
            <h2 id="ex-live-title">Right now, per stage</h2>
            <p className="ex-fine">Live from the running service on this computer, {live.source} data. Milliseconds per frame.</p>
            <ul className="ex-stage-bars">
              {live.stages.map(([name, ms]) => (
                <li key={name}>
                  <span>{name.replaceAll("_", " ")}</span>
                  <span className="ex-bar" style={{ width: `${(100 * ms) / maxStage}%` }} aria-hidden="true" />
                  <output>{ms.toFixed(1)} ms</output>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section aria-labelledby="ex-measured-title">
          <h2 id="ex-measured-title">What has been measured</h2>
          <table className="ex-figures">
            <thead>
              <tr>
                <th scope="col">Result</th>
                <th scope="col">What it is</th>
                <th scope="col">Conditions</th>
                <th scope="col">Measured on</th>
              </tr>
            </thead>
            <tbody>
              {MEASUREMENTS.map((m) => (
                <tr key={m.label}>
                  <th scope="row">
                    {m.before && <span>{m.before} to </span>}
                    {m.after}
                  </th>
                  <td>{m.label}</td>
                  <td>{m.note}</td>
                  <td>
                    {EVIDENCE_LABEL[m.where]}
                    {audience === "engineer" && <code>{m.source}</code>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section aria-labelledby="ex-proof-title">
          <h2 id="ex-proof-title">Proven so far</h2>
          <ul className="ex-proof">
            {proven.map((p) => (
              <li key={p.item}>
                <strong>
                  {p.item}
                  {p.status === "partial" && ", partly"}
                </strong>
                {p.detail}
              </li>
            ))}
          </ul>
        </section>

        <section className="ex-missing" aria-labelledby="ex-missing-title">
          <h2 id="ex-missing-title">Not yet</h2>
          <ul>
            {missing.map((p) => (
              <li key={p.item}>
                <strong>{p.item}</strong>
                {p.detail}
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="ex-roadmap-title">
          <h2 id="ex-roadmap-title">What happens next</h2>
          <table>
            <thead>
              <tr>
                <th scope="col">Phase</th>
                <th scope="col">Work</th>
                <th scope="col">Ends when this is measured</th>
              </tr>
            </thead>
            <tbody>
              {ROADMAP.map((r) => (
                <tr key={r.phase}>
                  <th scope="row">{r.phase}</th>
                  <td>{r.detail}</td>
                  <td>{r.ends}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </main>

      <footer className="foot">
        <p>
          Software and system design by Naman Singh, in a project team of six in the K-Explore Robotics programme at
          KIIT, Bhubaneswar.
        </p>
        <p>AetherTwin is a research platform, not a safety device. Visual effects in the studio are presentation only.</p>
        <nav aria-label="Footer">
          {!standalone && <a href="./">Home</a>}
          <a href="https://github.com/NamanSingh69/aethertwin-lab" rel="noopener">
            GitHub
          </a>
          <a href={PORTFOLIO} rel="noopener">
            Portfolio
          </a>
        </nav>
      </footer>
    </div>
  );
}
