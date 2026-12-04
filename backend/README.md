# LexForge Backend

The backend foundation provides FastAPI, environment-based settings, SQLite
initialization through SQLAlchemy, CORS configuration, and a health endpoint.
Phase 2 adds normalized legal-domain models and typed Pydantic request/response
schemas. Phase 3 adds regulatory document ingestion and citation-verified
semantic retrieval. Phase 4 adds an evidence-grounded, LLM-assisted legal
analysis workflow with deterministic citation checks.

## Requirements

- Python 3.12+
- pip

## Local setup (Ubuntu / VS Code)

Open the `backend/` directory in VS Code, then run these commands in its terminal:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

In VS Code, select the backend virtual environment as the Python interpreter:
`backend/.venv/bin/python` from the repository root, or `.venv/bin/python` when
the `backend/` directory itself is open.

The API is available at <http://127.0.0.1:8000>. Interactive documentation is at
<http://127.0.0.1:8000/docs>, and the health check is at
<http://127.0.0.1:8000/api/v1/health>.

The health endpoint reports SQLite, ChromaDB, and LLM provider configuration. It
never returns key values. The application starts without an LLM key. The embedding
model is loaded lazily when the first document is indexed or a search is performed;
the default Sentence Transformer model may need to download on first use.

## Accounts and access control

Protected API operations require a user account. There is no public registration
or default password. On the first run, set both `BOOTSTRAP_ADMIN_EMAIL` and
`BOOTSTRAP_ADMIN_PASSWORD` in `.env`; use a unique password with at least 12
characters. The bootstrap account is created only while the users table is empty,
so changing those environment values later does not reset an existing password.
Remove both bootstrap variables after the first successful startup. Administrators
can create and disable accounts from the frontend's **Team access** page or via
`POST /api/v1/auth/users`.

Passwords are hashed with Argon2id. Login issues a random bearer token whose hash
alone is stored in SQLite; tokens expire after `AUTH_SESSION_TTL_HOURS` (8 by
default) and can be revoked at logout or when an account is disabled. The frontend
keeps the bearer token in memory, so a browser reload requires signing in again.
Health remains public and exposes only service status. Legal documents form a
shared corpus: authenticated analysts may search/read it, while ingestion and
account administration require an administrator. New analyses are owned by the
creating account; other analysts receive `404` when requesting them. Existing
records without an owner remain available to administrators only.

## Legal document ingestion and search

Upload a PDF or UTF-8 TXT document in Swagger at
<http://127.0.0.1:8000/docs> using `POST /api/v1/regulations/ingest`. Supply:

- `title` (optional; defaults to the uploaded filename)
- `jurisdiction` (required)
- `document_version` (defaults to `1.0`)
- `effective_date` (optional, ISO date)
- `file` (PDF or TXT; maximum size is configured by `MAX_UPLOAD_SIZE_BYTES`)

For example, from a terminal:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/regulations/ingest \
  -F 'title=Example Data Protection Act' \
  -F 'jurisdiction=Exampleland' \
  -F 'document_version=1.0' \
  -F 'effective_date=2025-01-01' \
  -F 'file=@./example-statute.txt'
```

Ingestion stores the original upload under `DOCUMENT_STORAGE_PATH`, extracts
PDF/TXT text, splits at recognized legal headings, and persists each exact text
slice and SHA-256 hash in SQLite. Unknown structures are retained as unclassified;
the parser does not invent a section number. ChromaDB indexes the exact clauses
with their source identifiers and version metadata.

Use `POST /api/v1/regulations/search` to retrieve evidence:

```json
{
  "query": "Healthcare patient data storage and cross-border transfer requirements",
  "jurisdictions": ["Exampleland"],
  "regulation_ids": [],
  "top_k": 10,
  "minimum_relevance": 0.3
}
```

The response includes the original clause text, regulation and clause IDs,
jurisdiction, section, version, page, content hash, and a relevance score. Relevance
measures semantic similarity only; it does not establish legal applicability or an
obligation. An empty result explicitly reports insufficient source-verified
evidence. Before returning a match, retrieval checks the vector metadata against
the regulation and clause in SQLite, and returns the exact text from SQLite rather
than from ChromaDB.

Use `GET /api/v1/regulations`, `GET /api/v1/regulations/{id}`, and
`GET /api/v1/regulations/{id}/sections` to inspect persisted source metadata and
clauses. Verify a search citation by matching its `clause_id` to a returned
`sections[].id`, then compare `exact_text` and `content_hash` with the stored
clause. The text is retained as extracted from the source; PDF text extraction
cannot guarantee preservation of visual layout or scanned pages.

Automated ingestion/search tests use documents explicitly titled as synthetic test
corpora and a deterministic test-only embedding backend. These are test fixtures,
not legal sources or production retrieval results.

## Multi-agent legal analysis

Configure `LLM_PROVIDER=openai` or `LLM_PROVIDER=gemini` in `.env`, and set the
matching `OPENAI_API_KEY` or `GEMINI_API_KEY`. The default `none` provider keeps
the app startable but Phase 4 analysis requests return `503` until a provider is
configured. API keys are never included in health responses. Feature descriptions
and retrieved legal text are sent to the configured provider for analysis.

Submit a feature in Swagger at <http://127.0.0.1:8000/docs> using
`POST /api/v1/analysis`:

```json
{
  "product_name": "Patient Data Vault",
  "feature_description": "Stores patient health data for hospitals in India and the European Union.",
  "target_jurisdictions": ["India", "European Union"],
  "regulation_ids": []
}
```

`regulation_ids` is optional and may restrict retrieval to specified ingested
regulations. The workflow analyzes the feature, retrieves source clauses, extracts
candidate obligations, compares obligation pairs, validates citations against
SQLite, and persists the result. Unspecified product details are represented as
unknown. Obligations and potential conflicts are candidates for qualified human
review, not legal conclusions; semantic relevance does not establish applicability.
When the knowledge base has insufficient evidence, the response explicitly reports
that status. Citation failures withhold obligation and conflict candidates and
mark the result `requires_review`.

The response includes `analysis_id`, `feature_analysis`, `obligations`,
`conflicts`, `conflict_assessment_status`, `citation_validation`, and
`analysis_status`. Inspect saved results with:

- `GET /api/v1/analysis/{analysis_id}`
- `GET /api/v1/analysis/{analysis_id}/conflicts`

The feature-analysis service uses the selected provider; automated tests mock
provider responses and require no real API keys. The legacy analysis request
contract (`feature`, `jurisdictions`, and the four quality requirements) remains
available for compatibility.

## Other workflow APIs

The API also provides:

- Legacy `POST /api/v1/analysis` with `feature`, `jurisdictions`, and a
  `requirements` object containing free-text `code_quality`, `security`,
  `efficiency`, and `accessibility` criteria.
- Legacy analysis architecture and policy endpoints.
- `POST /api/v1/amendments/simulate` with `analysis_id`, `amendment_text`, and an
  optional `jurisdiction`; `GET /api/v1/amendments/{id}` returns the saved impact.
- `GET /api/v1/reports/{analysis_id}` and `/pdf`.

Open `/docs` for complete request and response schemas.

## Phase 2 domain models and schemas

The normalized SQLAlchemy 2.0 models are in `app/models/entities.py`; enum values
are shared from `app/models/enums.py`. They cover regulations and immutable,
versioned legal clauses; feature analyses and their obligations, conflicts,
architecture/policy specifications, and versions; and regulation amendments.
UUID primary keys, UTC-aware timestamps, JSON columns for structured data,
indexes, and foreign-key relationships are defined on these models. Clause
versions are retained as separate rows and constrained by regulation, clause
identifier, and version number.

Pydantic v2 request models are in `app/schemas/requests.py`; ORM-compatible
response models are in `app/schemas/responses.py`. Response models enable
`from_attributes=True` so endpoint handlers can validate/serialize SQLAlchemy
objects with `model_validate`. The pre-existing MVP endpoints retain their
current request/response contracts for compatibility; the new normalized
contracts are available for the API's domain endpoints without replacing those
tables or silently migrating existing data.

`Base.metadata.create_all()` adds missing tables without dropping existing data.
On SQLite, initialization also upgrades the Phase 2 `regulations` and
`legal_clauses` table shapes by copying existing rows into the updated schema.
Existing regulation rows without a source-file hash keep it unknown (`null`); the
system does not fabricate a hash. The normalized analysis and amendment tables
are named `feature_analyses` and `regulation_amendments` to coexist with the
earlier MVP persistence tables.

Configure `LLM_PROVIDER` as `openai` or `gemini` and provide the corresponding
`OPENAI_API_KEY` or `GEMINI_API_KEY` in `.env` to report an LLM as configured.
The default provider is `none`.

## Run tests

```bash
pytest
```

No generated legal-analysis output should be treated as legal advice.
