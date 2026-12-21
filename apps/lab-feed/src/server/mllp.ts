import net from "node:net";
import { processMessage } from "./ingest.js";
import { prune } from "./db.js";
import type { DatabaseSync } from "node:sqlite";

export const MAX_MESSAGE_BYTES = 256 * 1024;

export const SB = 0x0b, EB = 0x1c, CR = 0x0d;
export const frame = (msg: string) => Buffer.concat([Buffer.from([SB]), Buffer.from(msg, "utf8"), Buffer.from([EB, CR])]);

// MLLP framing: <VT> message <FS><CR>. Handles messages split across TCP packets and several per packet.
export function startMllp(db: DatabaseSync, port: number, host = "127.0.0.1", log: (s: string) => void = () => {}): Promise<net.Server> {
  const server = net.createServer(socket => {
    let buf = Buffer.alloc(0);
    socket.on("data", chunk => {
      buf = Buffer.concat([buf, chunk]);
      for (;;) {
        const start = buf.indexOf(SB);
        if (start < 0) { buf = Buffer.alloc(0); return; }
        const end = buf.indexOf(Buffer.from([EB, CR]), start + 1);
        if (end < 0) { buf = buf.subarray(start); if (buf.length > MAX_MESSAGE_BYTES) socket.destroy(); return; }
        if (end - start > MAX_MESSAGE_BYTES) return void socket.destroy();
        const raw = buf.subarray(start + 1, end).toString("utf8");
        buf = buf.subarray(end + 2);
        try {
          const r = processMessage(db, raw);
          prune(db);
          log(`${r.status} ${r.controlId} ${r.ackCode}${r.error ? " - " + r.error : ""}`);
          socket.write(frame(r.ack));
        } catch (e) {
          log(`internal error: ${(e as Error).message}`);
          socket.write(frame(`MSH|^~\\&|LABFEED|DEMO|||${new Date().toISOString().replace(/\D/g, "").slice(0, 14)}||ACK|X|P|2.5.1\rMSA|AE||Internal error, retry later`));
        }
      }
    });
    socket.on("error", () => {});
  });
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => resolve(server));
  });
}
