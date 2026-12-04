# LexForge Frontend

React, TypeScript, and Vite frontend for the LexForge FastAPI backend.

## Run locally

From the `frontend/` directory:

```bash
npm install
cp .env.example .env
npm run dev
```

Open <http://localhost:5173>. The API base URL defaults to
`http://127.0.0.1:8000/api/v1`; override it with `VITE_API_BASE_URL` when the
backend runs elsewhere. The backend must allow the frontend's origin in
`CORS_ORIGINS`.

Sign in with an account provisioned by a LexForge administrator. On the backend's
first start, configure `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` in
`backend/.env`; there is no public sign-up or default account. Administrators can
create and disable accounts from **Team access**. The access token stays in
browser memory and is cleared on sign-out, expiry, or page reload.

## Features

- Overview with live backend, SQLite, ChromaDB, and LLM provider health.
- Account sign-in, administrator-managed team access, and per-account analysis ownership.
- Self-service password changes revoke active sessions.
- Feature analysis form with jurisdiction and regulation filters; displays
  source-backed obligations, exact clause text, potential conflicts, and citation
  validation results.
- Legal library for PDF/TXT ingestion, regulation browsing, clause inspection, and
  semantic legal-evidence search.
- Responsive layouts, keyboard-visible focus states, and reduced-motion support.

Analysis requires an OpenAI or Gemini provider configured in the backend. The UI
surfaces API errors when the provider is unavailable. Legal output is AI-assisted
research for human review and is not legal advice.

## Validate

```bash
npm run build
npm run lint
```
