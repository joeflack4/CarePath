import { useEffect, useState } from "react";
import { GrowthChart } from "./GrowthChart";
import type { Measure, Sex } from "../shared/growth";
import type { Series } from "../shared/observations";
import { DISCLAIMER, band, parentSummary } from "../shared/wording";

interface Growth { patient: { id: string; name: string; sex: Sex; birthDate: string }; series: Series; skipped: { reason: string; date?: string }[]; fetched: number }
const LABEL: Record<Measure, string> = { height: "Height", weight: "Weight", bmi: "BMI" };
const UNIT: Record<Measure, string> = { height: "cm", weight: "kg", bmi: "kg/m²" };
const ERRORS: Record<string, string> = {
  access_denied: "Access was denied, so no data was loaded.",
  missing_scope: "The growth data permission (Observation.read) was not granted, so no data was loaded.",
  session_expired: "Your session expired. Launch again to continue.",
  state_mismatch: "The sign-in response did not match this browser session, so it was ignored. Please launch again.",
  no_session: "The sign-in session was not found. Please launch again.",
  no_patient: "No patient was selected for this launch.",
  missing_iss: "No FHIR server (iss) was provided.",
  iss_not_allowed: "That FHIR server is not on this demo's allow list.",
  discovery_failed: "The FHIR server could not be reached.",
  token_failed: "The FHIR server did not accept the sign-in. Please launch again.",
};

export function App() {
  const params = new URLSearchParams(location.search);
  const error = params.get("error");
  const [auth, setAuth] = useState<{ authenticated: boolean; expired: boolean } | null>(null);
  const [data, setData] = useState<Growth | null>(null);
  const [problem, setProblem] = useState<string | null>(error ? (ERRORS[error] || "The sign-in did not finish. Please launch again.") : null);
  const [measure, setMeasure] = useState<Measure>("height");

  useEffect(() => { fetch("api/session").then(r => r.json()).then(a => { setAuth(a); if (a.expired) setProblem(ERRORS.session_expired); }); }, []);
  useEffect(() => {
    if (!auth?.authenticated) return;
    fetch("api/growth").then(async r => {
      const body = await r.json();
      if (!r.ok) { setProblem(ERRORS[body.error] || body.message || body.error); if (body.error === "session_expired") setAuth({ authenticated: false, expired: true }); return; }
      setData(body);
    });
  }, [auth?.authenticated]);

  const logout = async () => { await fetch("api/logout", { method: "POST" }); location.href = "./"; };
  const points = data?.series[measure] ?? [];
  const plotted = points.filter(p => p.percentile != null); // only ages 2 to 20 can be placed on the CDC curves
  const ageNow = data ? (Date.now() - Date.parse(data.patient.birthDate)) / (365.2425 * 86400000) : 0;
  const anyPlottable = !!data && (Object.values(data.series).flat() as { percentile: number | null }[]).some(p => p.percentile != null);
  const skippedByReason = Object.entries((data?.skipped ?? []).reduce<Record<string, number>>((m, s) => ((m[s.reason] = (m[s.reason] ?? 0) + 1), m), {}));
  const latest = [...points].reverse().find(p => p.percentile != null);

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <div className="demo-banner" role="note">Demo, synthetic data only. Not for clinical use.</div>
      <header>
        <a className="home" href="home">← Back to CarePath</a>
        <h1>Growth chart</h1>
        <p className="tag">SMART on FHIR demo. Synthetic data only.</p>
        {auth?.authenticated && <button onClick={logout}>Sign out</button>}
      </header>
      <main id="main">
        {problem && <p role="alert" className="alert">{problem}</p>}
        {auth && !auth.authenticated && (
          <section aria-labelledby="launch-h">
            <h2 id="launch-h">{auth.expired ? "Session expired" : "Launch"}</h2>
            <p>Start from the built-in synthetic server, or the public SMART sandbox (needs internet). In real use an EHR starts the launch for you.</p>
            <ul className="launch-list">
              <li><a className="btn" href="launch?iss=mock&launch=demo-girl">Demo: Avery (girl, 14)</a></li>
              <li><a className="btn" href="launch?iss=mock&launch=demo-boy">Demo: Jordan (boy, 9)</a></li>
              <li><a className="btn alt" href="launch?iss=https://launch.smarthealthit.org/v/r4/fhir">SMART sandbox (standalone launch)</a></li>
              <li><a className="btn alt" href="launch?iss=mock&launch=denied">Test: user denies access</a></li>
              <li><a className="btn alt" href="launch?iss=mock&launch=noscope">Test: scope not granted</a></li>
              <li><a className="btn alt" href="launch?iss=mock&launch=expired">Test: token expires after 1 s</a></li>
            </ul>
          </section>
        )}
        {auth?.authenticated && !data && !problem && <p>Loading growth data…</p>}
        {data && (
          <>
            <section aria-labelledby="pt">
              <h2 id="pt">{data.patient.name}</h2>
              <p>Born {data.patient.birthDate}, {data.patient.sex}. {data.fetched} observations read; {data.skipped.length} skipped.</p>
              {skippedByReason.length > 0 && (
                <details className="small"><summary>Why records were skipped</summary>
                  <ul>{skippedByReason.map(([r, n]) => <li key={r}>{n} x {r}</li>)}</ul>
                </details>
              )}
              <div role="tablist" aria-label="Measurement" className="tabs">
                {(Object.keys(LABEL) as Measure[]).map(m => (
                  <button key={m} role="tab" aria-selected={m === measure} onClick={() => setMeasure(m)}>{LABEL[m]}</button>
                ))}
              </div>
              {!anyPlottable && (
                <p role="status" className="alert">
                  {data.fetched === 0
                    ? "No height, weight or BMI measurements were found for this patient."
                    : `This patient is about ${Math.floor(ageNow)} years old. The CDC charts used here cover ages 2 to 20, so there is nothing to plot. Measurements are listed in the table.`}
                </p>
              )}
              {points.length > plotted.length && anyPlottable && (
                <p className="small">{points.length - plotted.length} of {points.length} {LABEL[measure].toLowerCase()} measurements are outside ages 2 to 20: listed in the table, not plotted.</p>
              )}
              <GrowthChart measure={measure} sex={data.patient.sex} points={plotted} />
            </section>
            <section aria-labelledby="parent-h" className="parent">
              <h2 id="parent-h">Summary for parents</h2>
              {!anyPlottable ? <p>No measurements between ages 2 and 20 to summarize.</p> : latest ? (
                <>
                  <p className="band">{band(latest.percentile!).label}</p>
                  <p>{parentSummary(measure, latest.percentile, latest.date)}</p>
                </>
              ) : <p>No measurements between ages 2 and 20 to summarize.</p>}
              <p className="small">{DISCLAIMER}</p>
            </section>
            <section aria-labelledby="tbl-h">
              <h2 id="tbl-h">Data table: {LABEL[measure]}</h2>
              <div className="scroll" tabIndex={0}><table>
                <caption className="sr-only">{LABEL[measure]} measurements with percentile</caption>
                <thead><tr><th scope="col">Date</th><th scope="col">Age (years)</th><th scope="col">{LABEL[measure]} ({UNIT[measure]})</th><th scope="col">Percentile</th></tr></thead>
                <tbody>
                  {points.map(p => (
                    <tr key={p.date + p.value}><td>{p.date}</td><td>{p.ageYears.toFixed(1)}</td><td>{p.value}</td><td>{p.percentile == null ? "n/a (outside 2-20)" : Math.round(p.percentile)}</td></tr>
                  ))}
                </tbody>
              </table></div>
            </section>
          </>
        )}
      </main>
    </>
  );
}
