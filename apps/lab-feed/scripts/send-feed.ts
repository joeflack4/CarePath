// Sends a synthetic ORU^R01 feed to the MLLP listener and prints each ACK.
// Usage: npm run feed -- [host] [port] [delayMs]
import net from "node:net";
import { generateFeed } from "../src/server/synthetic.js";
import { CR, EB, SB } from "../src/server/mllp.js";

const [host = "127.0.0.1", port = "2575", delay = "0"] = process.argv.slice(2);
const items = generateFeed();
const socket = net.connect(Number(port), host);
let buf = "";
let waiting: ((ack: string) => void) | null = null;
socket.on("data", d => {
  buf += d.toString("utf8");
  const end = buf.indexOf(String.fromCharCode(EB, CR));
  if (end >= 0) { const ack = buf.slice(buf.indexOf(String.fromCharCode(SB)) + 1, end); buf = buf.slice(end + 2); waiting?.(ack); }
});
await new Promise<void>((res, rej) => { socket.once("connect", res); socket.once("error", rej); });

const counts: Record<string, number> = {};
for (const item of items) {
  const ack = await new Promise<string>(res => {
    waiting = res;
    socket.write(Buffer.concat([Buffer.from([SB]), Buffer.from(item.message), Buffer.from([EB, CR])]));
  });
  const code = /MSA\|(\w+)\|/.exec(ack)?.[1] ?? "??";
  counts[code] = (counts[code] ?? 0) + 1;
  console.log(`${code}  ${item.label}`);
  if (Number(delay)) await new Promise(r => setTimeout(r, Number(delay)));
}
console.log(`Sent ${items.length} messages. ACK codes:`, counts);
socket.end();