import { useEffect, useRef } from "react";
import * as d3 from "d3";
import { MAX_AGE, MIN_AGE, PERCENTILES, curve, type Measure, type Sex } from "../shared/growth";
import type { Point } from "../shared/observations";

const UNITS: Record<Measure, string> = { height: "cm", weight: "kg", bmi: "kg/m²" };

export function GrowthChart({ measure, sex, points }: { measure: Measure; sex: Sex; points: Point[] }) {
  const ref = useRef<SVGSVGElement>(null);
  useEffect(() => {
    const svg = d3.select(ref.current!);
    svg.selectAll("*").remove();
    const W = 720, H = 420, m = { t: 16, r: 44, b: 44, l: 52 };
    const curves = PERCENTILES.map(p => ({ p, pts: curve(measure, sex, p) }));
    const all = curves.flatMap(c => c.pts.map(d => d.value)).concat(points.map(d => d.value));
    const x = d3.scaleLinear([MIN_AGE, MAX_AGE], [m.l, W - m.r]);
    const y = d3.scaleLinear([d3.min(all)! * 0.97, d3.max(all)! * 1.03], [H - m.b, m.t]);
    svg.append("g").attr("transform", `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(9));
    svg.append("g").attr("transform", `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(8));
    svg.append("text").attr("x", W / 2).attr("y", H - 8).attr("text-anchor", "middle").attr("class", "axis-label").text("Age (years)");
    svg.append("text").attr("transform", "rotate(-90)").attr("x", -H / 2).attr("y", 14).attr("text-anchor", "middle").attr("class", "axis-label").text(`${measure === "bmi" ? "BMI" : measure} (${UNITS[measure]})`);
    const line = d3.line<{ age: number; value: number }>().x(d => x(d.age)).y(d => y(d.value));
    for (const c of curves) {
      svg.append("path").datum(c.pts).attr("d", line).attr("class", c.p === 50 ? "curve median" : "curve");
      const last = c.pts[c.pts.length - 1];
      svg.append("text").attr("x", x(last.age) + 4).attr("y", y(last.value) + 4).attr("class", "curve-label").text(`${c.p}`);
    }
    if (points.length) {
      svg.append("path").datum(points.map(p => ({ age: p.ageYears, value: p.value }))).attr("d", line).attr("class", "patient-line");
      svg.selectAll("circle").data(points).join("circle")
        .attr("cx", d => x(d.ageYears)).attr("cy", d => y(d.value)).attr("r", 4.5).attr("class", "patient-dot")
        .append("title").text(d => `${d.date}: ${d.value} ${UNITS[measure]}` + (d.percentile != null ? ` (${Math.round(d.percentile)}th percentile)` : ""));
    }
  }, [measure, sex, points]);
  return <svg ref={ref} viewBox="0 0 720 420" role="img" className="chart"
    aria-label={`${measure} growth chart with ${points.length} measurements plotted against 3rd to 97th percentile curves. A data table follows.`} />;
}
