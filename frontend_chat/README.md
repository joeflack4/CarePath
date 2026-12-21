# CarePath frontend

Visitors see it as "AI Powered Health Record App" (`src/brand.js` and `index.html`).

React and Vite. The API addresses are set when it's built:

| | `VITE_CHAT_API_URL` | `VITE_DB_API_URL` |
|---|---|---|
| Local development (default) | `http://localhost:8002` | `http://localhost:8001` |
| Cloud Run (set in the root `Dockerfile`) | `/api` | `/api` |
| AWS (set by `make frontend-build`) | Load balancer address | Load balancer address |

```bash
npm ci
npm run dev
npm run lint
npm run build
```

Browser tests run against a running app, `http://localhost:8080` by default (`make run-combined`):

```bash
npx playwright install chromium
BASE_URL=http://localhost:8080 npm run test:e2e
```
