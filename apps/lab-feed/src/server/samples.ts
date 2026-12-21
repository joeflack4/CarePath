import { seedThroughMllp } from "./seed.js";
import { generateSamples } from "./synthetic.js";

export type SampleSender = () => { messages: number; durationMs: number } | { retryAfterS: number };

/**
 * Sends one batch of synthetic messages at a time through the MLLP listener, spaced out so the dashboard visibly
 * moves. Everyone shares the limit: one batch, then a pause.
 */
export function sampleSender(port: number, host: string, { delayMs = 500, pauseMs = 10_000, log = console.error as (s: string) => void } = {}): SampleSender {
  let freeAt = 0;
  return () => {
    const now = Date.now();
    if (now < freeAt) return { retryAfterS: Math.ceil((freeAt - now) / 1000) };
    const items = generateSamples(new Date(now));
    const durationMs = items.length * delayMs;
    freeAt = now + durationMs + pauseMs;
    seedThroughMllp(port, host, items, delayMs).catch(e => log(`Sample messages failed: ${e.message}`));
    return { messages: items.length, durationMs };
  };
}
