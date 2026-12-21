# Growth chart

A SMART on FHIR app that reads a child's height, weight and BMI and plots them on the CDC 2000 percentile curves, ages 2
to 20, with a fixed-wording summary for parents and a data table. Synthetic data only, not for clinical use.

It normally runs inside CarePath; see [docs/apps.md](../../docs/apps.md). To run it alone, after `npm ci` in `apps/`:

```bash
npm run build && npm start   # http://localhost:3000. Set APP_URL if the address is different
npm test
```

- **`src/server`:** the SMART client (`smart.ts`, `app.ts`) and a synthetic SMART and FHIR R4 server (`mock.ts`)
- **`src/shared`:** percentile maths, unit conversion and wording
- **`src/web`:** the page and D3 chart
- **`data/cdc`:** the CDC's own files. `node scripts/gen-cdc.mjs` turns them into `src/shared/cdc-data.ts`, and the tests check
  the maths against their percentile columns

Only the built-in server and the public SMART sandbox can be used as `iss`. There are no refresh tokens.
