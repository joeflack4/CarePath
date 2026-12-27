# Databases: MongoDB and Postgres

CarePath uses two databases, each for what suits it. Both are optional: without them, everything is kept in memory, and is lost at a restart.

| What | Database | Why |
|---|---|---|
| Patient record: patients, growth, lab results | MongoDB | FHIR resources are nested documents, and each kind looks different |
| Lab messages | MongoDB | One document each: the raw text and what became of it |
| Chat history | MongoDB | One document for each conversation. A TTL index deletes it after a week |
| Visits, claims, documents, sign-ins | MongoDB | They live in the same store |
| Agents: cases, approvals, actions, queue, inbox, switches | Postgres | Strict rules, such as "one approval counts once", and an audit trail |
| [Experiments](design-experiments.md): runs, conversations, what each day has cost | Postgres | They must survive a restart, and so must the limit for a day |
| [The help assistant](help-assistant.md): the user guide in pages, sections, links and passages, in the schema `help` | Postgres with pgvector | The agent service searches it by words and by meaning. Its user can use only that schema. It's filled again from the guide at any time |
| [The guideline search](design-guidelines.md): public documents in sections and passages, and each day's cost, in the schema `guidelines` | Postgres with pgvector | Searched by meaning and by words in one place. Its user can use only that schema. The documents are in this repository, so it can be filled again |
| [Search by meaning](design-search.md), which is off: passages and their vectors | Postgres with pgvector | One query can search and keep to one patient. It has its own table and `VECTOR_DATABASE_URL`, and no memory or MongoDB version |

**To be fair to both:** either could do all of it. MongoDB also has unique indexes and changes a document in a single step. The agents went to Postgres mainly
because a Neon account was there already.

**Now live:** Postgres on Neon, for the agents and experiments. The rest is in memory until a MongoDB cluster exists ([below](#switching-mongodb-on)).

## One interface

Code never talks to a database directly. It uses `DataStore` in [`service_db_api/db/base.py`](../service_db_api/db/base.py): find, insert, update one, delete one. Behind it are
`MongoStore`, `PostgresStore` and `MemoryStore`, and [`tests/test_store.py`](../tests/test_store.py) runs the same tests on all three. In CI they run on real databases.

- **Racing callers:** `update_one` changes a record only if it still matches the filter, in one step. So a lock, a claim or a decision has exactly one winner.
- **Indexes and unique fields** are listed once, in `INDEXES`.
- **`leave_out`** keeps big fields, such as a message's raw text, from being sent when nobody needs them.

## What MongoDB does here

- **Deletes by itself:** a TTL index on `_expires` removes chats after `MONGODB_CHAT_LOG_DAYS`, and sign-ins when they end. MongoDB looks about once a minute.
- **Fresh sample data:** "lab results from the last week" would grow old. At a start, data older than `MONGODB_REFRESH_DAYS` is loaded again. What visitors
  added to the record goes with it, and chats stay.
- **Room for the free plan:** a page takes at most 5 operations. The first start, and the weekly refresh, take about 1,100. The free cluster allows 100 a second,
  so that start takes some seconds longer.

## If a database can't be reached

| | At the start | While running |
|---|---|---|
| MongoDB | With `FALL_BACK_TO_MEMORY`, the app starts with memory and says so in its log. `/api/health` shows which store is in use | Requests that need it fail until it's back |
| Postgres | The agents use the app's own store, and the page says that cases will be lost | The same |

Leave `FALL_BACK_TO_MEMORY` off when several copies run, as on AWS: each would see its own data.

A free Atlas cluster is paused after 30 days without a connection. Resume it in Atlas, and then run `gh workflow run deploy.yml`.

## Backups

Only the Postgres database needs them: the rest is sample data in memory.

- **Every night** at 08:41 UTC, [`backup.yml`](../.github/workflows/backup.yml) saves the live database to a file, with a user that can only read. It restores
  the file into a throwaway database, compares the two, and only then stores it. Now: `gh workflow run backup.yml`.
- **Where:** the private Google Cloud bucket `carepath-backups-358109219573`, for 30 days. The workflow may add files there, but not read, change or delete
  them. It costs nothing while the project stores less than 5 GB in all.
- **Left out:** the chat's limits, and the secret behind their address hashes. After a restore, everyone starts with a fresh count.
- **If it fails,** GitHub sends its usual email. The run's page says what went wrong.
- **For the last 6 hours,** Neon itself is quicker: its Free plan can restore to any moment since then (Backup & restore, in its console).

**Setting it up,** once, by the owner of the Google Cloud project: `scripts/backup_bucket.sh` makes the bucket, and `scripts/allow_schedule.sh` lets
scheduled runs of this repository's `main` sign in to Google. Without the second, only runs started by hand work.

**Restoring.** This throws away what the database holds. Try it on a new, empty Neon project first, without `--replace`:

```bash
gcloud storage ls gs://carepath-backups-358109219573
```

```bash
gcloud storage cp gs://carepath-backups-358109219573/agents-....jsonl.gz .
```

```bash
TARGET_DATABASE_URL="$(security find-generic-password -s carepath-neon-url -w)" python scripts/backup_database.py restore agents-....jsonl.gz --replace
```

It's all or nothing: if anything fails, the database stays as it was. The app needs no restart.

## Switching MongoDB on

1. In [Atlas](https://cloud.mongodb.com), make a project just for CarePath and a **free** cluster on Google Cloud, in Iowa (`us-central1`) if it's offered, close to the app.
2. Add a database user with a generated password and only `readWrite` on the database `carepath`.
3. Under Network Access, allow `0.0.0.0/0`. Cloud Run has no fixed address, so the password and TLS protect it.
4. Copy the string for drivers and put the password in it. Then save it on the Mac and in Google Secret Manager. The first command asks for it, without showing it:

   ```bash
   security add-generic-password -U -s carepath-mongodb-uri -a "$USER" -w
   ```

   ```bash
   python3 scripts/set_secrets.py mongodb
   ```

5. In `deploy/targets.json`, set `"DATA_STORE": "mongo"`, add `"MONGODB_SEED_IF_EMPTY": "true"`, `"MONGODB_REFRESH_DAYS": "7"`, `"MONGODB_CHAT_LOG_DAYS": "7"` and
   `"FALL_BACK_TO_MEMORY": "true"` to `env`, and `"MONGODB_URI": "carepath-mongodb-uri:latest"` to `secrets`. Merge.

To switch it off, set `"DATA_STORE": "memory"` and merge.
