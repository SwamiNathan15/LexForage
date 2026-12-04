import { useMemo, useState, type FormEvent } from "react";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileText,
  FolderOpen,
  LoaderCircle,
  Search,
  Upload,
} from "lucide-react";
import {
  ApiError,
  getRegulationSections,
  ingestRegulation,
  searchRegulations,
  type Regulation,
  type RegulationClause,
  type RetrievedEvidence,
} from "../api";

interface LibraryPanelProps {
  regulations: Regulation[];
  onRefresh: () => Promise<void>;
}

export function LibraryPanel({ regulations, onRefresh }: LibraryPanelProps) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [jurisdiction, setJurisdiction] = useState("");
  const [version, setVersion] = useState("1.0");
  const [effectiveDate, setEffectiveDate] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [uploadMessage, setUploadMessage] = useState("");
  const [expandedRegulation, setExpandedRegulation] = useState<string | null>(
    null,
  );
  const [sections, setSections] = useState<Record<string, RegulationClause[]>>(
    {},
  );
  const [sectionLoading, setSectionLoading] = useState<string | null>(null);
  const [sectionError, setSectionError] = useState("");
  const [query, setQuery] = useState("");
  const [searchJurisdictions, setSearchJurisdictions] = useState<string[] | null>(
    null,
  );
  const [minimumRelevance, setMinimumRelevance] = useState(0.3);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [searchResults, setSearchResults] = useState<RetrievedEvidence[]>([]);
  const [searchMessage, setSearchMessage] = useState("");

  const jurisdictionsInLibrary = useMemo(
    () => [...new Set(regulations.map((item) => item.jurisdiction))].sort(),
    [regulations],
  );
  const selectedSearchJurisdictions =
    searchJurisdictions ?? jurisdictionsInLibrary;

  const handleUpload = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setUploadError("");
    setUploadMessage("");
    if (!file) {
      setUploadError("Choose a PDF or TXT file to upload.");
      return;
    }

    const formData = new FormData();
    formData.append("title", title.trim());
    formData.append("jurisdiction", jurisdiction.trim());
    formData.append("document_version", version.trim());
    if (effectiveDate) formData.append("effective_date", effectiveDate);
    formData.append("file", file);

    setUploading(true);
    try {
      const ingested = await ingestRegulation(formData);
      setUploadMessage(
        `${ingested.title} indexed: ${ingested.indexed_clauses} clauses from ${ingested.total_pages} pages.`,
      );
      setFile(null);
      setTitle("");
      setJurisdiction("");
      setVersion("1.0");
      setEffectiveDate("");
      setSearchJurisdictions((current) =>
        (current ?? jurisdictionsInLibrary).includes(jurisdiction.trim())
          ? current ?? jurisdictionsInLibrary
          : [...(current ?? jurisdictionsInLibrary), jurisdiction.trim()],
      );
      const fileInput = document.getElementById(
        "regulation-file",
      ) as HTMLInputElement | null;
      if (fileInput) fileInput.value = "";
      await onRefresh();
    } catch (requestError) {
      setUploadError(
        requestError instanceof ApiError
          ? requestError.message
          : "The document could not be uploaded.",
      );
    } finally {
      setUploading(false);
    }
  };

  const toggleSections = async (regulationId: string) => {
    if (expandedRegulation === regulationId) {
      setExpandedRegulation(null);
      return;
    }
    setExpandedRegulation(regulationId);
    setSectionError("");
    if (sections[regulationId]) return;

    setSectionLoading(regulationId);
    try {
      const response = await getRegulationSections(regulationId);
      setSections((current) => ({ ...current, [regulationId]: response.sections }));
    } catch (requestError) {
      setSectionError(
        requestError instanceof ApiError
          ? requestError.message
          : "Could not load clauses for this regulation.",
      );
    } finally {
      setSectionLoading(null);
    }
  };

  const handleSearch = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSearchError("");
    setSearchMessage("");
    setSearchResults([]);
    if (selectedSearchJurisdictions.length === 0) {
      setSearchError("Select at least one jurisdiction for evidence search.");
      return;
    }

    setSearching(true);
    try {
      const response = await searchRegulations({
        query: query.trim(),
        jurisdictions: selectedSearchJurisdictions,
        regulation_ids: [],
        top_k: 10,
        minimum_relevance: minimumRelevance,
      });
      setSearchResults(response.results);
      setSearchMessage(
        response.message ??
          (response.insufficient_evidence
            ? "No source-verified clauses met the relevance threshold."
            : `${response.total_results} source-verified results found.`),
      );
    } catch (requestError) {
      setSearchError(
        requestError instanceof ApiError
          ? requestError.message
          : "Evidence search could not be completed.",
      );
    } finally {
      setSearching(false);
    }
  };

  return (
    <div className="page-stack">
      <header className="page-heading">
        <div>
          <div className="eyebrow">KNOWLEDGE BASE</div>
          <h1>Legal library</h1>
          <p>Manage source documents and search exact, citation-ready clauses.</p>
        </div>
        <div className="heading-stamp">
          <BookOpen size={17} />
          <span>{regulations.length} indexed documents</span>
        </div>
      </header>

      <section className="library-top-grid">
        <form className="panel upload-panel" onSubmit={handleUpload}>
          <div className="panel-heading">
            <div className="panel-icon lavender">
              <Upload size={18} />
            </div>
            <div>
              <h2>Add a regulation</h2>
              <p>Upload an official PDF or plain-text statute.</p>
            </div>
          </div>
          <div className="upload-fields">
            <div className="field">
              <label htmlFor="reg-title">Document title</label>
              <input
                id="reg-title"
                maxLength={500}
                onChange={(event) => setTitle(event.target.value)}
                placeholder="Defaults to filename"
                value={title}
              />
            </div>
            <div className="field two-field">
              <div>
                <label htmlFor="reg-jurisdiction">Jurisdiction</label>
                <input
                  id="reg-jurisdiction"
                  maxLength={120}
                  onChange={(event) => setJurisdiction(event.target.value)}
                  placeholder="e.g. India"
                  required
                  value={jurisdiction}
                />
              </div>
              <div>
                <label htmlFor="reg-version">Version</label>
                <input
                  id="reg-version"
                  maxLength={50}
                  onChange={(event) => setVersion(event.target.value)}
                  required
                  value={version}
                />
              </div>
            </div>
            <div className="field two-field">
              <div>
                <label htmlFor="reg-effective-date">Effective date</label>
                <input
                  id="reg-effective-date"
                  onChange={(event) => setEffectiveDate(event.target.value)}
                  type="date"
                  value={effectiveDate}
                />
              </div>
              <div>
                <label htmlFor="regulation-file">Source file</label>
                <input
                  accept=".pdf,.txt,application/pdf,text/plain"
                  id="regulation-file"
                  onChange={(event) =>
                    setFile(event.target.files?.[0] ?? null)
                  }
                  required
                  type="file"
                />
              </div>
            </div>
          </div>
          {uploadError && (
            <div className="form-error" role="alert">
              <AlertCircle size={16} />
              <span>{uploadError}</span>
            </div>
          )}
          {uploadMessage && (
            <div className="form-success" role="status">
              <CheckCircle2 size={16} />
              <span>{uploadMessage}</span>
            </div>
          )}
          <div className="form-footer upload-footer">
            <span className="field-hint">PDF or TXT · configured size limit</span>
            <button className="button button-primary" disabled={uploading} type="submit">
              {uploading ? (
                <>
                  <LoaderCircle className="spin" size={16} />
                  Indexing
                </>
              ) : (
                <>
                  <Upload size={15} />
                  Upload document
                </>
              )}
            </button>
          </div>
        </form>

        <form className="panel search-panel" onSubmit={handleSearch}>
          <div className="panel-heading">
            <div className="panel-icon blue">
              <Search size={18} />
            </div>
            <div>
              <h2>Search legal evidence</h2>
              <p>Semantic matches include exact source text and relevance.</p>
            </div>
          </div>
          <div className="field">
            <label htmlFor="legal-query">What do you need to verify?</label>
            <textarea
              id="legal-query"
              maxLength={10_000}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="e.g. Restrictions on cross-border transfer of health data"
              required
              rows={4}
              value={query}
            />
          </div>
          <div className="field">
            <div className="label-row">
              <label>Jurisdictions</label>
              <span className="field-hint">
                {selectedSearchJurisdictions.length} selected
              </span>
            </div>
            <div className="jurisdiction-options search-jurisdictions">
              {jurisdictionsInLibrary.length === 0 ? (
                <span className="field-hint">
                  Add statutes to choose available jurisdictions.
                </span>
              ) : (
                jurisdictionsInLibrary.map((item) => {
                  const selected = selectedSearchJurisdictions.includes(item);
                  return (
                    <button
                      className={`jurisdiction-option${selected ? " selected" : ""}`}
                      key={item}
                      onClick={() =>
                        setSearchJurisdictions(
                          selected
                            ? selectedSearchJurisdictions.filter(
                                (value) => value !== item,
                              )
                            : [...selectedSearchJurisdictions, item],
                        )
                      }
                      type="button"
                    >
                      {item}
                    </button>
                  );
                })
              )}
            </div>
          </div>
          <div className="field relevance-field">
            <div className="label-row">
              <label htmlFor="minimum-relevance">Minimum relevance</label>
              <strong>{minimumRelevance.toFixed(2)}</strong>
            </div>
            <input
              id="minimum-relevance"
              max="0.9"
              min="0"
              onChange={(event) =>
                setMinimumRelevance(Number(event.target.value))
              }
              step="0.05"
              type="range"
              value={minimumRelevance}
            />
          </div>
          {searchError && (
            <div className="form-error" role="alert">
              <AlertCircle size={16} />
              <span>{searchError}</span>
            </div>
          )}
          <div className="form-footer search-footer">
            <span className="field-hint">
              Similarity is not proof of legal applicability.
            </span>
            <button className="button button-primary" disabled={searching} type="submit">
              {searching ? (
                <>
                  <LoaderCircle className="spin" size={16} />
                  Searching
                </>
              ) : (
                <>
                  <Search size={15} />
                  Search clauses
                </>
              )}
            </button>
          </div>
        </form>
      </section>

      {searchMessage && (
        <section className="search-results-section">
          <div className="section-title-row">
            <div>
              <span className="eyebrow">SOURCE-VERIFIED RESULTS</span>
              <h2>{searchMessage}</h2>
            </div>
            {searchResults.length > 0 && (
              <span className="count-badge">{searchResults.length}</span>
            )}
          </div>
          {searchResults.length > 0 ? (
            <div className="evidence-grid">
              {searchResults.map((item) => (
                <article className="evidence-card" key={item.clause_id}>
                  <div className="evidence-card-top">
                    <span>{item.jurisdiction}</span>
                    <strong>{Math.round(item.relevance_score * 100)}% match</strong>
                  </div>
                  <h3>{item.statute_name}</h3>
                  <p className="evidence-section">
                    {item.section_number ?? "Unclassified"}
                    {item.subsection_number ? `(${item.subsection_number})` : ""}
                    {" · "}Version {item.document_version}
                    {item.source_page ? ` · Page ${item.source_page}` : ""}
                  </p>
                  <blockquote>{item.exact_text}</blockquote>
                  <div className="evidence-card-foot">
                    <span>Clause {item.clause_id.slice(0, 8)}</span>
                    <span>SHA-256 {item.content_hash.slice(0, 12)}…</span>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <div className="empty-library search-empty">
              <span className="empty-library-icon">
                <Search size={20} />
              </span>
              <div>
                <strong>No clauses met this threshold</strong>
                <p>Try a broader search phrase or lower the relevance threshold.</p>
              </div>
            </div>
          )}
        </section>
      )}

      <section className="library-list-section">
        <div className="section-title-row">
          <div>
            <span className="eyebrow">DOCUMENT INVENTORY</span>
            <h2>Indexed regulations</h2>
          </div>
          <span className="count-badge">{regulations.length}</span>
        </div>
        {regulations.length === 0 ? (
          <div className="empty-library">
            <span className="empty-library-icon">
              <FolderOpen size={21} />
            </span>
            <div>
              <strong>Your legal library is empty</strong>
              <p>
                Upload a statute above to index its clauses and use it in
                evidence search and feature analysis.
              </p>
            </div>
          </div>
        ) : (
          <div className="document-table-wrap">
            <table className="document-table">
              <thead>
                <tr>
                  <th>Regulation</th>
                  <th>Jurisdiction</th>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Added</th>
                  <th aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {regulations.map((regulation) => (
                  <RegulationRow
                    expanded={expandedRegulation === regulation.id}
                    key={regulation.id}
                    loading={sectionLoading === regulation.id}
                    onToggle={() => void toggleSections(regulation.id)}
                    regulation={regulation}
                    sections={sections[regulation.id] ?? []}
                    sectionError={
                      expandedRegulation === regulation.id ? sectionError : ""
                    }
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function RegulationRow({
  regulation,
  expanded,
  loading,
  sections,
  sectionError,
  onToggle,
}: {
  regulation: Regulation;
  expanded: boolean;
  loading: boolean;
  sections: RegulationClause[];
  sectionError: string;
  onToggle: () => void;
}) {
  return (
    <>
      <tr>
        <td>
          <div className="document-name-cell">
            <span className="document-icon">
              <FileText size={17} />
            </span>
            <span>
              <strong>{regulation.title}</strong>
              <small>{regulation.source_filename}</small>
            </span>
          </div>
        </td>
        <td>{regulation.jurisdiction}</td>
        <td>v{regulation.version}</td>
        <td>
          <span
            className={`status-pill small-status ${
              regulation.ingestion_status === "ingested" ? "completed" : "pending"
            }`}
          >
            <span className="status-dot" />
            {regulation.ingestion_status}
          </span>
        </td>
        <td>{formatDate(regulation.created_at)}</td>
        <td className="table-action">
          <button
            aria-expanded={expanded}
            aria-label={`${expanded ? "Hide" : "View"} clauses for ${regulation.title}`}
            className="icon-button"
            onClick={onToggle}
            type="button"
          >
            {loading ? (
              <LoaderCircle className="spin" size={16} />
            ) : expanded ? (
              <ChevronUp size={16} />
            ) : (
              <ChevronDown size={16} />
            )}
          </button>
        </td>
      </tr>
      {expanded && (
        <tr className="sections-row">
          <td colSpan={6}>
            {sectionError ? (
              <p className="sections-error">{sectionError}</p>
            ) : sections.length > 0 ? (
              <div className="sections-list">
                {sections.slice(0, 8).map((section) => (
                  <details className="section-item" key={section.id}>
                    <summary>
                      <span>
                        {section.section_number ?? "Unclassified"}
                        {section.subsection_number
                          ? `(${section.subsection_number})`
                          : ""}
                      </span>
                      <span className="section-preview">
                        {section.exact_text.slice(0, 100)}
                        {section.exact_text.length > 100 ? "…" : ""}
                      </span>
                    </summary>
                    <blockquote>{section.exact_text}</blockquote>
                  </details>
                ))}
                {sections.length > 8 && (
                  <span className="field-hint">
                    Showing 8 of {sections.length} clauses.
                  </span>
                )}
              </div>
            ) : (
              <p className="sections-empty">
                {loading ? "Loading source clauses…" : "No extracted clauses available."}
              </p>
            )}
          </td>
        </tr>
      )}
    </>
  );
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(new Date(value));
}
