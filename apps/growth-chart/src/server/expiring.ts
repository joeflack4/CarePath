// A Map whose entries expire after a fixed time and which never holds more than `max` entries.
// Every entry lives for the same time, so insertion order is also expiry order: expired entries are
// always at the front, and when the cap is hit the oldest entry is the one dropped.
export class ExpiringMap<V> {
  private items = new Map<string, { value: V; expires: number }>();
  constructor(private ttlMs: number, private max: number, private now: () => number = Date.now) {}

  get size() { this.purge(); return this.items.size; }

  get(key: string): V | undefined {
    const e = this.items.get(key);
    if (!e) return undefined;
    if (e.expires <= this.now()) { this.items.delete(key); return undefined; }
    return e.value;
  }

  set(key: string, value: V) {
    this.items.delete(key);
    this.purge();
    while (this.items.size >= this.max) this.items.delete(this.items.keys().next().value!);
    this.items.set(key, { value, expires: this.now() + this.ttlMs });
  }

  delete(key: string) { this.items.delete(key); }

  private purge() {
    const t = this.now();
    for (const [k, e] of this.items) { if (e.expires > t) break; this.items.delete(k); }
  }
}
