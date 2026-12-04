import { useState, type FormEvent } from "react";
import { Scale, ShieldCheck } from "lucide-react";
import { ApiError, loginUser, setAccessToken, type AuthUser } from "../api";

export function AuthPanel({
  onAuthenticated,
}: {
  onAuthenticated: (user: AuthUser) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const session = await loginUser({ email, password });
      setAccessToken(session.access_token);
      onAuthenticated(session.user);
    } catch (reason) {
      setError(
        reason instanceof ApiError
          ? reason.message
          : "Could not sign in. Please try again.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-shell">
      <section aria-labelledby="auth-title" className="auth-card">
        <div className="auth-brand">
          <div className="brand-mark">
            <Scale size={19} strokeWidth={2.25} />
          </div>
          <div>
            <strong>LexForge</strong>
            <span>REGULATORY INTELLIGENCE</span>
          </div>
        </div>
        <div className="auth-intro">
          <span className="eyebrow">SECURE WORKSPACE</span>
          <h1 id="auth-title">Sign in to LexForge</h1>
          <p>Use an account provisioned by your LexForge administrator.</p>
        </div>
        <form className="auth-form" onSubmit={(event) => void submit(event)}>
          <label className="field">
            <span>Email address</span>
            <input
              autoComplete="username"
              maxLength={320}
              onChange={(event) => setEmail(event.target.value)}
              required
              type="email"
              value={email}
            />
          </label>
          <label className="field">
            <span>Password</span>
            <input
              autoComplete="current-password"
              maxLength={128}
              onChange={(event) => setPassword(event.target.value)}
              required
              type="password"
              value={password}
            />
          </label>
          {error && (
            <div className="auth-error" role="alert">
              {error}
            </div>
          )}
          <button
            className="button button-primary auth-submit"
            disabled={submitting}
            type="submit"
          >
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>
        <div className="auth-security-note">
          <ShieldCheck size={16} />
          Sessions are held in memory and expire automatically.
        </div>
      </section>
    </main>
  );
}
