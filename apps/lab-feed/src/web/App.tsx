import { useEffect, useState } from "react";
import { Trend, type Result } from "./Trend";

interface Patient { id: number; mrn: string; family_name: string; given_name: string; birth_date: string; sex: string; results: number; abnormal: number }
interface Test { loinc: string; name: string; unit: string; panel: string }
interface Report {
  totals: { processed: number; error: number; duplicate: number; all: number };
  timing: { avg_delay_s: number | null; max_delay_s: number | null; avg_processing_ms: number | null; last_received: string | null };
  hourly: { hour: string; total: number; processed: number; errors: number; duplicates: number }[];
  topErrors: { error: string; ack_code: string; n: number; last_seen: string }[];
  recent: { id: number; control_id: string; received_at: string; status: string; ack_code: string; error: string | null }[];
}
const FLAG: Record<string, string> = { N: "Normal", L: "Low", H: "High", LL: "Critical low", HH: "Critical high", A: "Abnormal" };

function useJson<T>(url: string | null, every = 3000): T | null {
  const [data, setData] = useState<T | null>(null);
  useEffect(() => {
    if (!url) { setData(null); return; }
    let live = true;
    const load = () => fetch(url).then(r => r.json()).then(d => live && setData(d)).catch(() => {});
    load(); const t = setInterval(load, every);
    return () => { live = false; clearInterval(t); };
  }, [url, every]);
  return data;
}

export function App() {
  const report = useJson<Report>("/api/feed-report");
  const patients = useJson<Patient[]>("/api/patients");
  const tests = useJson<Test[]>("/api/tests", 60000);
  const [pid, setPid] = useState<number | null>(null);
  const [loinc, setLoinc] = useState("718-7");
  useEffect(() => { if (pid == null && patients?.length) setPid(patients[0].id); }, [patients, pid]);
  const results = useJson<Result[]>(pid ? `/api/results?patient=${pid}&loinc=${loinc}` : null);
  const test = tests?.find(t => t.loinc === loinc);
  const stale = report?.timing.last_received ? (Date.now() - Date.parse(report.timing.last_received)) / 60000 : null;

  return (
    <>
      <div className="demo-banner" role="note">Demo, synthetic data only. No real patients.</div>
      <header>
        <h1>Lab feed dashboard</h1>
        <p className="tag">HL7 v2 ORU^R01 to FHIR. Synthetic data only. Refreshes every 3 seconds.</p>
      </header>
      <main>
        <section aria-labelledby="feed-h">
          <h2 id="feed-h">Feed health</h2>
          {!report ? <p>Loading…</p> : (
            <>
              <dl className="cards">
                <div><dt>Messages</dt><dd>{report.totals.all}</dd></div>
                <div><dt>Processed</dt><dd>{report.totals.processed}</dd></div>
                <div className={report.totals.error ? "bad" : ""}><dt>Rejected (NAK)</dt><dd>{report.totals.error}</dd></div>
                <div><dt>Duplicates</dt><dd>{report.totals.duplicate}</dd></div>
                <div><dt>Avg delay</dt><dd>{report.timing.avg_delay_s ?? "-"} s</dd></div>
                <div><dt>Avg processing</dt><dd>{report.timing.avg_processing_ms ?? "-"} ms</dd></div>
              </dl>
              <p className={stale != null && stale > 60 ? "warn" : "small"}>
                Last message received: {report.timing.last_received ?? "never"}{stale != null && stale > 60 ? " (feed may be stalled)" : ""}
              </p>
              {report.topErrors.length > 0 && (
                <table><caption>Top rejection reasons</caption>
                  <thead><tr><th scope="col">Reason</th><th scope="col">ACK</th><th scope="col">Count</th><th scope="col">Last seen</th></tr></thead>
                  <tbody>{report.topErrors.map(e => <tr key={e.error + e.ack_code}><td>{e.error}</td><td>{e.ack_code}</td><td>{e.n}</td><td>{e.last_seen}</td></tr>)}</tbody>
                </table>
              )}
              <table><caption>Messages per hour (UTC)</caption>
                <thead><tr><th scope="col">Hour</th><th scope="col">Total</th><th scope="col">Processed</th><th scope="col">Errors</th><th scope="col">Duplicates</th></tr></thead>
                <tbody>{report.hourly.slice(0, 6).map(h => <tr key={h.hour}><td>{h.hour}</td><td>{h.total}</td><td>{h.processed}</td><td>{h.errors}</td><td>{h.duplicates}</td></tr>)}</tbody>
              </table>
            </>
          )}
        </section>

        <section aria-labelledby="res-h">
          <h2 id="res-h">Result trends</h2>
          <div className="controls">
            <label>Patient{" "}
              <select value={pid ?? ""} onChange={e => setPid(Number(e.target.value))}>
                {patients?.map(p => <option key={p.id} value={p.id}>{p.family_name}, {p.given_name} ({p.mrn}) - {p.results} results, {p.abnormal} abnormal</option>)}
              </select>
            </label>
            <label>Test{" "}
              <select value={loinc} onChange={e => setLoinc(e.target.value)}>
                {tests?.map(t => <option key={t.loinc} value={t.loinc}>{t.panel}: {t.name.split(" [")[0]} ({t.loinc})</option>)}
              </select>
            </label>
          </div>
          {results && results.length > 0 ? (
            <>
              <Trend results={results} label={test?.name ?? loinc} />
              <table><caption className="sr-only">Results for {test?.name}</caption>
                <thead><tr><th scope="col">Observed</th><th scope="col">Value</th><th scope="col">Reference</th><th scope="col">Flag</th><th scope="col">Status</th></tr></thead>
                <tbody>{[...results].reverse().map(r => (
                  <tr key={r.id} className={r.flag && r.flag !== "N" ? "abn" : ""}>
                    <td>{r.observed_at.replace("T", " ").slice(0, 16)}</td><td>{r.value_num ?? "text"} {r.unit}</td>
                    <td>{r.ref_low}-{r.ref_high}</td><td>{r.flag ? FLAG[r.flag] : "-"}</td><td>{r.status === "C" ? "Corrected" : "Final"}</td>
                  </tr>))}</tbody>
              </table>
            </>
          ) : <p>No results for this patient and test yet.</p>}
        </section>
      </main>
    </>
  );
}