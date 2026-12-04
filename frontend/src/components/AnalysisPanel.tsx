import {
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import {
  AlertCircle,
  ArrowRight,
  BadgeCheck,
  BookOpen,
  ChevronDown,
  ChevronUp,
  CircleCheck,
  FileText,
  LoaderCircle,
  MapPin,
  Scale,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import {
  ApiError,
  createAnalysis,
  type AnalysisResponse,
  type HealthResponse,
  type Regulation,
} from "../api";

const COMMON_JURISDICTIONS = [
  "United States",
  "European Union",
  "United Kingdom",
  "Canada",
  "India",
  "Singapore",
];

interface AnalysisPanelProps {
  regulations: Regulation[];
  health: HealthResponse | null;
  initialResult: AnalysisResponse | null;
  onAnalysisComplete: (result: AnalysisResponse) => void;
}

export function AnalysisPanel({
  regulations,
  health,
  initialResult,
  onAnalysisComplete,
}: AnalysisPanelProps) {
  const [productName, setProductName] = useState("");
  const [description, setDescription] = useState("");
  const [jurisdictions, setJurisdictions] = useState<string[]>([]);
  const [jurisdictionDraft, setJurisdictionDraft] = useState("");
  const [regulationIds, setRegulationIds] = useState<string[]>([]);
  const [result, setResult] = useState<AnalysisResponse | null>(initialResult);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const addJurisdiction = (value: string) => {
    const jurisdiction = value.trim();
    if (
      jurisdiction &&
      !jurisdictions.some(
        (existing) => existing.toLowerCase() === jurisdiction.toLowerCase(),
      )
    ) {
      setJurisdictions((current) => [...current, jurisdiction]);
    }
    setJurisdictionDraft("");
  };

  const handleJurisdictionKeyDown = (
    event: KeyboardEvent<HTMLInputElement>,
  ) => {
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      addJurisdiction(jurisdictionDraft);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setResult(null);

    if (jurisdictions.length === 0) {
      setError("Add at least one target jurisdiction to continue.");
      return;
    }

    setLoading(true);
    try {
      const analysis = await createAnalysis({
        product_name: productName.trim(),
        feature_description: description.trim(),
        target_jurisdictions: jurisdictions,
        regulation_ids: regulationIds,
      });
      setResult(analysis);
      onAnalysisComplete(analysis);
    } catch (requestError) {
      const message =
        requestError instanceof ApiError
          ? requestError.message
          : "The analysis could not be completed.";
      setError(message);
    } finally {
      setLoading(false);
    }
  };

  const toggleRegulation = (regulationId: string) => {
    setRegulationIds((selected) =>
      selected.includes(regulationId)
        ? selected.filter((item) => item !== regulationId)
        : [...selected, regulationId],
    );
  };

  return (
    <div className="page-stack">
      <header className="page-heading">
        <div>
          <div className="eyebrow">LEGAL ANALYSIS / NEW RUN</div>
          <h1>Analyze a product feature</h1>
          <p>
            Map a product workflow to source-backed obligations across
            jurisdictions.
          </p>
        </div>
        <div className="heading-stamp">
          <Scale size={17} />
          <span>Evidence-led review</span>
        </div>
      </header>

      <div className="analysis-layout">
        <form className="panel analysis-form" onSubmit={handleSubmit}>
          <div className="panel-heading">
            <div className="panel-icon lavender">
              <Sparkles size={18} />
            </div>
            <div>
              <h2>Feature context</h2>
              <p>Describe what the product does. Unknown details stay unknown.</p>
            </div>
          </div>

          <div className="field">
            <label htmlFor="product-name">Product or feature name</label>
            <input
              id="product-name"
              maxLength={300}
              onChange={(event) => setProductName(event.target.value)}
              placeholder="e.g. Patient Data Vault"
              required
              value={productName}
            />
          </div>

          <div className="field">
            <div className="label-row">
              <label htmlFor="feature-description">Feature description</label>
              <span className="field-hint">Be specific about data and flows</span>
            </div>
            <textarea
              id="feature-description"
              maxLength={10_000}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="Describe the functionality, data collected, processing, storage, sharing, and users affected..."
              required
              rows={7}
              value={description}
            />
            <span className="character-count">{description.length}/10,000</span>
          </div>

          <div className="field">
            <div className="label-row">
              <label>Target jurisdictions</label>
              <span className="field-hint">Choose or add your own</span>
            </div>
            <div className="jurisdiction-options">
              {COMMON_JURISDICTIONS.map((jurisdiction) => {
                const selected = jurisdictions.includes(jurisdiction);
                return (
                  <button
                    className={`jurisdiction-option${selected ? " selected" : ""}`}
                    key={jurisdiction}
                    onClick={() =>
                      setJurisdictions((current) =>
                        selected
                          ? current.filter((item) => item !== jurisdiction)
                          : [...current, jurisdiction],
                      )
                    }
                    type="button"
                  >
                    {selected && <CircleCheck size={13} />}
                    {jurisdiction}
                  </button>
                );
              })}
            </div>
            <div className="inline-input">
              <MapPin size={16} />
              <input
                aria-label="Add a jurisdiction"
                onChange={(event) => setJurisdictionDraft(event.target.value)}
                onKeyDown={handleJurisdictionKeyDown}
                placeholder="Add another jurisdiction and press Enter"
                value={jurisdictionDraft}
              />
              <button
                className="text-button"
                disabled={!jurisdictionDraft.trim()}
                onClick={() => addJurisdiction(jurisdictionDraft)}
                type="button"
              >
                Add
              </button>
            </div>
            {jurisdictions.length > 0 && (
              <div className="selected-tags" aria-label="Selected jurisdictions">
                {jurisdictions.map((jurisdiction) => (
                  <button
                    className="selected-tag"
                    key={jurisdiction}
                    onClick={() =>
                      setJurisdictions((current) =>
                        current.filter((item) => item !== jurisdiction),
                      )
                    }
                    title={`Remove ${jurisdiction}`}
                    type="button"
                  >
                    {jurisdiction}
                    <span aria-hidden="true">×</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="field">
            <div className="label-row">
              <label htmlFor="regulation-filter">Regulation filter</label>
              <span className="field-hint">Optional · all documents if empty</span>
            </div>
            {regulations.length === 0 ? (
              <div className="empty-inline">
                <BookOpen size={16} />
                <span>Upload regulations in the Legal library to filter evidence.</span>
              </div>
            ) : (
              <div className="regulation-picker" id="regulation-filter">
                {regulations.map((regulation) => (
                  <label className="check-row" key={regulation.id}>
                    <input
                      checked={regulationIds.includes(regulation.id)}
                      onChange={() => toggleRegulation(regulation.id)}
                      type="checkbox"
                    />
                    <span className="check-copy">
                      <strong>{regulation.title}</strong>
                      <small>
                        {regulation.jurisdiction} · v{regulation.version}
                      </small>
                    </span>
                  </label>
                ))}
              </div>
            )}
          </div>

          {!health?.llm.configured && (
            <div className="inline-notice warning-notice">
              <ShieldAlert size={17} />
              <div>
                <strong>AI provider not configured</strong>
                <span>
                  Analysis needs an OpenAI or Gemini provider configured on the
                  backend. You can still submit; the API will return its setup
                  message.
                </span>
              </div>
            </div>
          )}

          {error && (
            <div className="form-error" role="alert">
              <AlertCircle size={17} />
              <span>{error}</span>
            </div>
          )}

          <div className="form-footer">
            <p>
              <BadgeCheck size={15} />
              Citations are checked against the source database.
            </p>
            <button className="button button-primary" disabled={loading} type="submit">
              {loading ? (
                <>
                  <LoaderCircle className="spin" size={16} />
                  Running analysis
                </>
              ) : (
                <>
                  Run analysis
                  <ArrowRight size={16} />
                </>
              )}
            </button>
          </div>
        </form>

        <aside className="analysis-aside">
          <div className="panel process-panel">
            <div className="aside-title">
              <div>
                <span className="eyebrow">WORKFLOW</span>
                <h2>What happens next</h2>
              </div>
              <div className="process-counter">01 — 04</div>
            </div>
            <ol className="workflow-steps">
              <li className="workflow-step active-step">
                <div className="step-marker">01</div>
                <div>
                  <strong>Understand the feature</strong>
                  <span>Structure product details without filling gaps.</span>
                </div>
              </li>
              <li className="workflow-step">
                <div className="step-marker">02</div>
                <div>
                  <strong>Find legal evidence</strong>
                  <span>Retrieve exact clauses from your indexed library.</span>
                </div>
              </li>
              <li className="workflow-step">
                <div className="step-marker">03</div>
                <div>
                  <strong>Compare obligations</strong>
                  <span>Flag potential conflicts only where evidence supports it.</span>
                </div>
              </li>
              <li className="workflow-step">
                <div className="step-marker">04</div>
                <div>
                  <strong>Validate citations</strong>
                  <span>Check clause IDs, sections, and quotations in SQLite.</span>
                </div>
              </li>
            </ol>
          </div>

          <div className="trust-card">
            <div className="trust-icon">
              <FileText size={18} />
            </div>
            <div>
              <strong>Source text stays intact</strong>
              <p>
                Evidence excerpts come from stored statutes—not generated
                summaries. Relevance is not legal applicability.
              </p>
            </div>
          </div>
        </aside>
      </div>

      {result && <AnalysisResults result={result} />}
    </div>
  );
}

function AnalysisResults({ result }: { result: AnalysisResponse }) {
  const [expandedObligation, setExpandedObligation] = useState<string | null>(
    null,
  );
  const statusLabel = {
    completed: "Analysis complete",
    requires_review: "Review required",
    insufficient_evidence: "Insufficient evidence",
  }[result.analysis_status];
  const validationGood =
    result.citation_validation.status === "valid" ||
    result.citation_validation.status === "not_applicable";

  return (
    <section className="results-section" aria-labelledby="results-title">
      <div className="results-header">
        <div>
          <div className="eyebrow">SAVED ANALYSIS · {result.analysis_id.slice(0, 8)}</div>
          <h2 id="results-title">{statusLabel}</h2>
        </div>
        <span className={`status-pill ${result.analysis_status}`}>
          <span className="status-dot" />
          {result.analysis_status.replaceAll("_", " ")}
        </span>
      </div>

      <div className="results-metrics">
        <div className="result-metric">
          <span className="result-metric-icon">
            <BookOpen size={17} />
          </span>
          <div>
            <strong>{result.obligations.length}</strong>
            <span>source-backed obligations</span>
          </div>
        </div>
        <div className="result-metric">
          <span className="result-metric-icon conflict-icon">
            <Scale size={17} />
          </span>
          <div>
            <strong>{result.conflicts.length}</strong>
            <span>potential conflicts</span>
          </div>
        </div>
        <div className="result-metric">
          <span className="result-metric-icon citation-icon">
            {validationGood ? <CircleCheck size={17} /> : <AlertCircle size={17} />}
          </span>
          <div>
            <strong>{result.citation_validation.status.replaceAll("_", " ")}</strong>
            <span>
              {result.citation_validation.validated_citation_count} citations checked
            </span>
          </div>
        </div>
      </div>

      {result.insufficient_evidence_reason && (
        <div className="inline-notice warning-notice result-notice" role="status">
          <AlertCircle size={18} />
          <span>{result.insufficient_evidence_reason}</span>
        </div>
      )}
      {!validationGood && result.citation_validation.errors.length > 0 && (
        <div className="inline-notice warning-notice result-notice" role="alert">
          <ShieldAlert size={18} />
          <div>
            <strong>Some citations did not validate</strong>
            <span>{result.citation_validation.errors[0].message}</span>
          </div>
        </div>
      )}

      <div className="result-feature panel">
        <div className="panel-heading compact-heading">
          <div className="panel-icon blue">
            <Sparkles size={17} />
          </div>
          <div>
            <h3>{result.feature_analysis.feature_name}</h3>
            <p>{result.feature_analysis.product_functionality}</p>
          </div>
        </div>
        <div className="feature-facts">
          <FactList label="Data collected" items={result.feature_analysis.data_collected} />
          <FactList
            label="Processing activities"
            items={result.feature_analysis.data_processing_activities}
          />
          <FactList
            label="Storage locations"
            items={result.feature_analysis.storage_locations}
          />
          <FactList
            label="Sharing behavior"
            items={result.feature_analysis.data_sharing_behavior}
          />
        </div>
        {result.feature_analysis.unknown_fields.length > 0 && (
          <p className="unknown-note">
            Unspecified: {result.feature_analysis.unknown_fields.join(", ")}
          </p>
        )}
      </div>

      <div className="results-columns">
        <section className="result-list-panel">
          <div className="section-title-row">
            <div>
              <span className="eyebrow">LEGAL EVIDENCE</span>
              <h3>Obligations</h3>
            </div>
            <span className="count-badge">{result.obligations.length}</span>
          </div>
          {result.obligations.length === 0 ? (
            <EmptyResult
              icon={<BookOpen size={19} />}
              title="No obligations extracted"
              body="The evidence or citation checks did not support any obligation candidates."
            />
          ) : (
            <div className="result-card-list">
              {result.obligations.map((obligation) => {
                const expanded = expandedObligation === obligation.id;
                return (
                  <article className="obligation-card" key={obligation.id}>
                    <div className="obligation-topline">
                      <span className="jurisdiction-label">
                        {obligation.jurisdiction}
                      </span>
                      <span className="obligation-kind">
                        {obligation.obligation_nature}
                      </span>
                    </div>
                    <h4>{obligation.obligation_summary}</h4>
                    <p className="obligation-source">
                      {obligation.regulation_name} · {obligation.section_reference}
                    </p>
                    <div className="obligation-action">
                      <span>Required action</span>
                      <p>{obligation.action_required}</p>
                    </div>
                    <button
                      className="expand-source"
                      onClick={() =>
                        setExpandedObligation(expanded ? null : obligation.id)
                      }
                      type="button"
                    >
                      <span>
                        <FileText size={14} />
                        {expanded ? "Hide source text" : "View exact source text"}
                      </span>
                      {expanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                    </button>
                    {expanded && (
                      <blockquote className="source-quote">
                        {obligation.exact_legal_text}
                        <footer>
                          Clause ID: <code>{obligation.source_clause_id}</code>
                        </footer>
                      </blockquote>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>

        <section className="result-list-panel">
          <div className="section-title-row">
            <div>
              <span className="eyebrow">CROSS-JURISDICTIONAL REVIEW</span>
              <h3>Potential conflicts</h3>
            </div>
            <span className="count-badge">{result.conflicts.length}</span>
          </div>
          {result.conflicts.length === 0 ? (
            <EmptyResult
              icon={<CircleCheck size={19} />}
              title={
                result.conflict_assessment_status === "no_conflicts_detected"
                  ? "No conflicts detected"
                  : "No conflict findings"
              }
              body={
                result.conflict_assessment_status === "insufficient_evidence"
                  ? "There was not enough source-verified evidence to compare obligations."
                  : "The available obligations did not produce a potential conflict."
              }
            />
          ) : (
            <div className="result-card-list">
              {result.conflicts.map((conflict) => (
                <article className="conflict-card" key={conflict.id}>
                  <div className="conflict-card-header">
                    <span className={`conflict-type ${conflict.conflict_type}`}>
                      {conflict.conflict_type} conflict
                    </span>
                    <span className={`severity ${conflict.severity}`}>
                      {conflict.severity}
                    </span>
                  </div>
                  <p className="conflict-explanation">{conflict.explanation}</p>
                  <div className="conflict-pair">
                    <div>
                      <span>{conflict.regulation_a.jurisdiction}</span>
                      <strong>
                        {conflict.regulation_a.regulation_name} ·{" "}
                        {conflict.regulation_a.section_reference}
                      </strong>
                    </div>
                    <span className="pair-connector">↔</span>
                    <div>
                      <span>{conflict.regulation_b.jurisdiction}</span>
                      <strong>
                        {conflict.regulation_b.regulation_name} ·{" "}
                        {conflict.regulation_b.section_reference}
                      </strong>
                    </div>
                  </div>
                  {conflict.conditions.length > 0 && (
                    <div className="condition-line">
                      <strong>Conditions</strong>
                      <span>{conflict.conditions.join(" · ")}</span>
                    </div>
                  )}
                  <div className="technical-impact">
                    <strong>Technical implications</strong>
                    <span>{conflict.technical_implications}</span>
                  </div>
                  <div className="conflict-evidence">
                    {conflict.evidence.map((item) => (
                      <details key={item.clause_id}>
                        <summary>
                          <FileText size={13} />
                          Evidence · {item.clause_id.slice(0, 8)}
                        </summary>
                        <blockquote>{item.exact_text}</blockquote>
                      </details>
                    ))}
                  </div>
                  <p className="confidence-line">
                    Model confidence: {Math.round(conflict.confidence * 100)}% ·
                    Potential finding only
                  </p>
                </article>
              ))}
            </div>
          )}
        </section>
      </div>

      <p className="legal-disclaimer">{result.disclaimer}</p>
    </section>
  );
}

function FactList({ label, items }: { label: string; items: string[] }) {
  return (
    <div className="feature-fact">
      <span>{label}</span>
      <strong>{items.length > 0 ? items.join(", ") : "Unknown"}</strong>
    </div>
  );
}

function EmptyResult({
  icon,
  title,
  body,
}: {
  icon: ReactNode;
  title: string;
  body: string;
}) {
  return (
    <div className="empty-result">
      <span>{icon}</span>
      <strong>{title}</strong>
      <p>{body}</p>
    </div>
  );
}
