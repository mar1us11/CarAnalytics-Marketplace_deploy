# React + Vite

This template provides a minimal setup to get React working in Vite with HMR and some Oxlint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the Oxlint configuration

If you are developing a production application, we recommend using TypeScript with type-aware lint rules enabled. Check out the [TS template](https://github.com/vitejs/vite/tree/main/packages/create-vite/template-react-ts) for information on how to integrate TypeScript and Oxlint's TypeScript related rules in your project.

## Price estimate API

The backend exposes `POST /price-estimate` for listing based vehicle price estimates. Start the API with `python -m uvicorn main:app --app-dir backend --reload`, then open `http://127.0.0.1:8000/docs` to try the endpoint.

## Deployment

Cloudflare builds from `frontend/` with `npm run build`. Wrangler reads `frontend/wrangler.jsonc` to serve React routes through the SPA fallback. Do not add a catch-all `_redirects` rewrite to `index.html`: it creates a redirect loop on Workers.

`GET /listings` returns at most 100 rows and accepts `limit` (1–100) and `offset`. Use `/listings/paginated` for totals and page counts; never load the full inventory into a single response.

For email on Cloud Run, configure `BREVO_API_KEY` as a runtime secret and `BREVO_SENDER_EMAIL` as a sender verified in Brevo. `BUG_REPORT_EMAIL` chooses the bug-report recipient. `FRONTEND_ORIGIN` must be the deployed frontend URL so reset links return to the website. Local `.env` files are not deployed. An SMTP fallback requires `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM`; port 587 requires STARTTLS and port 465 uses implicit TLS. Without an email provider, password-reset requests return 503 and bug reports remain saved in the database.

Email provider requests finish before the HTTP response is returned, because request-based Cloud Run instances may suspend background work after responding. Bug-report delivery logs distinguish Brevo acceptance from provider rejection; acceptance does not guarantee inbox delivery.

Use a stable, strong `SECRET_KEY` shared by all Cloud Run instances so sessions survive restarts. Keep credentials in runtime environment variables or Secret Manager, never in Git.
