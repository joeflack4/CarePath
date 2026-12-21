import { DatabaseSync } from "node:sqlite";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const MIGRATIONS = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../migrations");

export const MAX_MESSAGES = 1000;

// Keeps the newest messages. Older ones go, with the orders they opened and any results that depend on either.
export function prune(db: DatabaseSync, max = MAX_MESSAGES) {
  const oldest = db.prepare("SELECT id FROM messages ORDER BY id DESC LIMIT 1 OFFSET ?").get(max - 1) as { id: number } | undefined;
  if (!oldest) return;
  db.exec("BEGIN");
  try {
    db.prepare("DELETE FROM results WHERE message_id < ? OR order_id IN (SELECT id FROM orders WHERE message_id < ?)").run(oldest.id, oldest.id);
    db.prepare("DELETE FROM orders WHERE message_id < ?").run(oldest.id);
    db.prepare("DELETE FROM messages WHERE id < ?").run(oldest.id);
    db.exec("COMMIT");
  } catch (e) { db.exec("ROLLBACK"); throw e; }
}

export function openDb(file: string): DatabaseSync {
  if (file !== ":memory:") fs.mkdirSync(path.dirname(path.resolve(file)), { recursive: true });
  const db = new DatabaseSync(file);
  db.exec("PRAGMA foreign_keys = ON; PRAGMA journal_mode = WAL;");
  migrate(db);
  return db;
}

// Applies each NNN_*.sql file once, in order, recording it in schema_migrations.
export function migrate(db: DatabaseSync) {
  db.exec("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)");
  const done = new Set((db.prepare("SELECT name FROM schema_migrations").all() as { name: string }[]).map(r => r.name));
  for (const f of fs.readdirSync(MIGRATIONS).filter(f => f.endsWith(".sql")).sort()) {
    if (done.has(f)) continue;
    db.exec("BEGIN");
    try {
      db.exec(fs.readFileSync(path.join(MIGRATIONS, f), "utf8"));
      db.prepare("INSERT INTO schema_migrations VALUES (?, ?)").run(f, new Date().toISOString());
      db.exec("COMMIT");
    } catch (e) { db.exec("ROLLBACK"); throw e; }
  }
}
