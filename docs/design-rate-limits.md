# Design: limits for each account in the chat

**Status:** built: the policy, storage and API ([#144](https://github.com/joeflack4/CarePath/issues/144)), the chat's counter
([#145](https://github.com/joeflack4/CarePath/issues/145), [guide](user-guide/chat.md#how-many-questions-you-can-ask)), the admin's page
([#146](https://github.com/joeflack4/CarePath/issues/146), [guide](user-guide/admin.md#blocked-and-paused-accounts)) and
[the measure](#measuring-it) ([#147](https://github.com/joeflack4/CarePath/issues/147)). **Tracks:** [#142](https://github.com/joeflack4/CarePath/issues/142)

An account may ask the chat 20 questions an hour. Asking more is an offense, and blocks the chat for longer each time:

| Offense | Blocked for | Counts as a repeat within |
|---|---|---|
| First | 1 hour | |
| Second | 2 hours | 1 hour after the last block ended |
| Third | 6 hours | 2 hours |
| Fourth | 24 hours | 6 hours |
| Fifth | Paused, until an admin unblocks it | 24 hours |

## The rules

- **The hour** starts with the first question, and ends 60 minutes later for all of them. So the page can name one time.
- **What counts:** a question that passes the access and input checks, even if the chat then refuses it or fails. Opening pages, the
  agents' cases and experiments don't count. They have limits of their own.
- **During a block** more questions are refused. They aren't new offenses, and don't make it longer.
- **After a block** the count starts at 0. An account that stays within the limit for as long as the block was starts over at 1 hour.
- **Unblocking** forgets the questions and the offenses.

`features/limits/policy.py` holds these rules, without a clock, a store or a setting.

## Who is counted

The account together with the address it comes from. Accounts have no passwords here and visitors share them, so counting only the
account would let one visitor lock out everyone. Counting only the address would lock out an office.

- **What this leaves open:** a visitor can sign in as each patient in turn, and gets 20 questions for each. The limits for each address per
  minute, and for everyone per day, still hold (`TRIAGE_MAX_PER_MINUTE`, `TRIAGE_MAX_PER_DAY`).
- **Anyone can be the admin** in this demo, so a paused visitor can unblock themselves. With real sign-in they couldn't.
- **IPv6:** a /64 network counts as one address, because one connection usually has all of it. This holds for every limit by address: also those
  per minute, for sign-ins and for wrong passwords on staging.
- **Privacy:** an address is never stored, logged or shown. The store has a hash of it, made with a random salt that is kept beside it. The
  admin sees the first six characters of such a hash.
- **Behind a proxy,** set `TRUST_X_FORWARDED_FOR`, or all visitors look like one address. Cloud Run has it. Set it before switching AWS on,
  for both services: the DB API and the chat service each see the caller, and must see the same address.

## Where it's kept

In the store that the agents use: a Postgres database on the live site, so a block outlasts a restart. Without that database it's kept
with the rest of the data, and in memory it's lost on a restart.

- **Two questions at once** can't both take the last place: each change names the version of the record it started from, and tries again if
  that's no longer the current one.
- **If the store fails** or takes more than 8 seconds, the question is allowed and the failure is logged. A broken counter shouldn't
  close the chat, and the other limits still hold.
- **At most 5,000 records** are kept. The oldest go first, but never a blocked or paused one.

## Settings

| Setting | In [`config.yaml`](../config.yaml) | |
|---|---|---|
| `CHAT_MAX_PER_HOUR` | 20 | 0 switches the limit off, as the tests do |
| `CHAT_WARN_AT` | 10 | The page shows a counter from this question on |
| `CHAT_BLOCK_HOURS` | `1,2,6,24` | One more offense than there are numbers pauses the account. Fractions are fine |

They belong to the app that has the features: `service_combined`, or the DB API on AWS.

## API

Paths are under `/api` on Cloud Run.

| Route | |
|---|---|
| `POST /triage` | The answer has `usage`. Over the limit: 429 with `{"detail": {"error": "...", "usage": {...}}}`, and `Retry-After` unless paused |
| `GET /limits/me` | `{"usage": {...}}` for the caller, without counting |
| `GET /limits/accounts` | Admin only. The blocked and paused accounts, paused first |
| `POST /limits/accounts/{id}/unblock` | Admin only. 204, or 404 if it isn't blocked any more |
| `POST /limits/questions` | Only for the chat service, where it runs apart from the DB API |

```json
{"limit": 20, "used": 12, "left": 8, "warn_at": 10, "resets_at": "2026-12-22T15:04:05Z", "resets_in": 1860,
 "state": "ok", "blocked_until": null, "blocked_for": null, "offense": 0}
```

`state` is `ok`, `blocked` or `paused`. `resets_in` and `blocked_for` are seconds. `resets_at` is null before the first question.
`offense` is the last step reached, and 0 again after a calm period. With the limit off, or while it can't be checked, `usage` is null.

## Measuring it

`rate_limit_enforced` in [`agent-metrics.yaml`](../agent-metrics.yaml) is the share of requests handled as the settings say:

```bash
python evals/rate_limits.py --save evals/results/rate-limits.json
python scripts/check_metrics.py evals/results/rate-limits.json
```

[`evals/rate_limits.py`](../evals/rate_limits.py) has generated visitors ask the real app (mock model, memory store), with a clock that
only it moves: under the limits, at once, over them again and again, a second before, at and after each boundary, with accounts
unblocked, and under ten sets of settings, including the limits per minute and per day. It takes about a minute and a half, costs
nothing, and `--seed` repeats a run.

- **What should happen** is stated again in the script, from this page, not taken from the app's own code.
- **A request is right** if it's let through or refused as stated, and the time the app tells is right. The mistakes are counted as let
  through, refused wrongly and wrong time.
- **First result,** 2026-12-22: 11536 of 11536 ([`evals/results`](../evals/results/rate-limits-2026-12-22.json)). Policies broken on
  purpose got 86% to 99%. With IPv6 networks in the limits per minute too (#158): 11760 of 11760.
- **The range** treats the requests as independent, which they aren't: one mistake in a rule shows up in many of them.
- **Not covered:** the AWS shape (the same rules, reached through `/limits/questions`), a restart with Postgres (`tests/test_limits.py`),
  and the limits for sign-ins and agent cases.
