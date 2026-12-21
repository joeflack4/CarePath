// Small helpers for the two hand-drawn SVG charts.
import { useEffect, useRef, useState } from 'react';

export function scale([from, to], [start, end]) {
  return (value) => start + ((value - from) / (to - from || 1)) * (end - start);
}

/** Round axis values inside a range, about `count` of them. */
export function ticks(from, to, count = 5) {
  const rough = (to - from) / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough);
  const found = [];
  for (let n = Math.ceil(from / step); n * step <= to + step / 1e6; n += 1) found.push(Number((n * step).toPrecision(12)));
  return found;
}

export function path(points) {
  return points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('');
}

/** The width an element has on screen, so charts are drawn at real size and their text stays readable. */
export function useWidth() {
  const ref = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

/** Which point the pointer is nearest to. */
export function usePointer(positions) {
  const [active, setActive] = useState(null);
  function onPointerMove(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const [x, y] = [event.clientX - box.left, event.clientY - box.top];
    let best = null;
    positions.forEach((p, i) => {
      const distance = Math.hypot(p[0] - x, p[1] - y);
      if (distance < 60 && (best === null || distance < best.distance)) best = { i, distance };
    });
    setActive(best && best.i);
  }
  return [active !== null && active < positions.length ? active : null, { onPointerMove, onPointerLeave: () => setActive(null) }];
}
