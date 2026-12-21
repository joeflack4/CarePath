import { useEffect, useRef } from "react";
import * as d3 from "d3";

export interface Result { id: number; value_num: number | null; unit: string; ref_low: number | null; ref_high: number | null; flag: string | null; status: string; observed_at: string }

export function Trend({ results, label }: { results: Result[]; label: string }) {
  const ref = useRef<SVGSVGElement>(null);
  useEffect(() => {
    const svg = d3.select(ref.current!); svg.selectAll("*").remove();
    const pts = results.filter(r => r.value_num != null);
    if (!pts.length) return;
    const W = 640, H = 260, m = { t: 12, r: 16, b: 32, l: 48 };
    const lo = pts[0].ref_low ?? 0, hi = pts[0].ref_high ?? 1;
    const vals = pts.map(p => p.value_num!).concat([lo, hi]);
    const span = Math.max(...vals) - Math.min(...vals) || 1;
    const x = d3.scaleTime([m.l, W - m.r]).domain(d3.extent(pts, p => new Date(p.observed_at)) as [Date, Date]);
    if (pts.length === 1) x.domain([new Date(+x.domain()[0] - 864e5), new Date(+x.domain()[0] + 864e5)]);
    const y = d3.scaleLinear([Math.min(...vals) - span * 0.1, Math.max(...vals) + span * 0.1], [H - m.b, m.t]);
    svg.append("rect").attr("x", m.l).attr("width", W - m.l - m.r).attr("y", y(hi)).attr("height", Math.max(0, y(lo) - y(hi))).attr("class", "ref-band");
    svg.append("g").attr("transform", `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(6));
    svg.append("g").attr("transform", `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(6));
    svg.append("path").datum(pts).attr("class", "trend-line").attr("d", d3.line<Result>().x(d => x(new Date(d.observed_at))).y(d => y(d.value_num!)) as any);
    const abnormal = (d: Result) => !!d.flag && d.flag !== "N";
    const at = (d: Result) => `translate(${x(new Date(d.observed_at))},${y(d.value_num!)})`;
    // Abnormal results differ by shape and letter as well as colour
    svg.selectAll(".ring").data(pts.filter(d => d.status === "C")).join("circle").attr("class", "ring").attr("r", 9).attr("transform", at);
    svg.selectAll(".flag").data(pts.filter(abnormal)).join("text").attr("class", "flag").attr("transform", at).attr("dy", -11).attr("text-anchor", "middle").text(d => d.flag!);
    svg.selectAll(".dot").data(pts).join("path").attr("transform", at)
      .attr("d", d => d3.symbol(abnormal(d) ? d3.symbolTriangle : d3.symbolCircle, 80)())
      .attr("class", d => (abnormal(d) ? "dot abnormal" : "dot"))
      .append("title").text(d => `${d.observed_at}: ${d.value_num} ${d.unit} (${d.flag ?? "-"})${d.status === "C" ? ", corrected" : ""}`);
  }, [results]);
  return <svg ref={ref} viewBox="0 0 640 260" role="img" className="chart" aria-label={`${label} trend with reference range shaded; abnormal results are triangles labelled with their flag, corrected results have a ring. Values also appear in the table below.`} />;
}
