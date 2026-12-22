export const stopped = (limit) => ['blocked', 'paused'].includes(limit?.usage.state);

/** Seconds as "1 h 5 min", "4 min 9 s" or "9 s" */
export function duration(seconds) {
  const [h, m, s] = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
  if (h) return `${h} h ${m} min`;
  return m ? `${m} min ${s} s` : `${s} s`;
}

/** The local time, with the day if it isn't today. Rounded up to the minute, so it has passed by then */
export function localTime(written) {
  const time = new Date(Math.ceil(Date.parse(written) / 60_000) * 60_000);
  const today = time.toDateString() === new Date().toDateString();
  return time.toLocaleString([], {
    ...(!today && { weekday: 'long', month: 'short', day: 'numeric' }),
    hour: 'numeric', minute: '2-digit',
  });
}
