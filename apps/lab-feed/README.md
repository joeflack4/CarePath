# Lab feed

Receives HL7 v2 `ORU^R01` lab results over MLLP, stores them in SQLite, serves them as FHIR R4 and shows a live dashboard.
Synthetic data only.

It normally runs inside CarePath; see [docs/apps.md](../../docs/apps.md). To run it alone, after `npm ci` in `apps/`:

```bash
npm run build && npm start   # http://localhost:4000, MLLP on 127.0.0.1:2575
npm run feed                 # In a second terminal: sends 57 messages and prints each answer
npm test
```

| Situation | Answer |
|---|---|
| Stored | `AA` |
| Same message id again | `AA`, recorded as a duplicate, nothing stored twice |
| Bad content (value, code, unit, missing segment, second final result) | `AE`, and nothing but the message log changes |
| Not HL7, or the wrong type or version | `AR` |

A result sent again with status `C` replaces the earlier value and is shown as corrected.

- **FHIR (read only):** `fhir/Patient/<id>`, `fhir/Observation?patient=<id>[&code=<loinc>]`
- **Dashboard API:** `api/feed-report`, `api/patients`, `api/tests`, `api/results`, `api/sample-messages`
- **Code:** `hl7.ts` (parser), `mllp.ts` (listener), `ingest.ts` (checks, answers, storage), `fhir.ts`, `samples.ts`

It accepts 11 blood count and metabolic panel tests. Reference ranges are rough demo values. The FHIR check is a small one
written for this project, not the official validator.
