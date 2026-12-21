import net from "node:net";
import { CR, EB, SB } from "./mllp.js";
import { generateFeed, type FeedItem } from "./synthetic.js";

// Sends the synthetic feed through a real MLLP listener, one message at a time, and resolves with the ACK codes
// once every message has been answered. Used at startup so a public demo is never empty, and for the sample messages button.
export function seedThroughMllp(port: number, host = "127.0.0.1", items: FeedItem[] = generateFeed(), delayMs = 0): Promise<Record<string, number>> {
  return new Promise((resolve, reject) => {
    const socket = net.connect(port, host);
    const counts: Record<string, number> = {};
    const end = Buffer.from([EB, CR]);
    let buf = Buffer.alloc(0), next = 0;
    const sendNext = () => {
      if (next === items.length) { socket.end(); return resolve(counts); }
      socket.write(Buffer.concat([Buffer.from([SB]), Buffer.from(items[next++].message, "utf8"), end]));
    };
    socket.on("connect", sendNext);
    socket.on("error", reject);
    socket.on("close", () => { if (next < items.length || Object.values(counts).reduce((a, b) => a + b, 0) < items.length) reject(new Error("MLLP connection closed before the feed was acknowledged")); });
    socket.on("data", chunk => {
      buf = Buffer.concat([buf, chunk]);
      for (let i = buf.indexOf(end); i >= 0; i = buf.indexOf(end)) {
        const ack = buf.subarray(0, i).toString("utf8");
        buf = buf.subarray(i + 2);
        const code = /MSA\|(\w+)\|/.exec(ack)?.[1] ?? "??";
        counts[code] = (counts[code] ?? 0) + 1;
        if (delayMs) setTimeout(sendNext, delayMs); else sendNext();
      }
    });
  });
}
