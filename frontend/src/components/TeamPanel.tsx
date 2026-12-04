import { useCallback, useEffect, useState, type FormEvent } from "react";
import { UserPlus, Users } from "lucide-react";
import {
  ApiError,
  createUser,
  listUsers,
  setUserActive,
  type AuthUser,
} from "../api";

export function TeamPanel({ currentUserId }: { currentUserId: string }) {
  const [users, setUsers] = useState<AuthUser[]>([]);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<AuthUser["role"]>("analyst");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      setUsers(await listUsers());
      setError("");
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not load accounts.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    listUsers()
      .then((result) => {
        if (active) {
          setUsers(result);
          setError("");
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(
            reason instanceof ApiError
              ? reason.message
              : "Could not load accounts.",
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    setNotice("");
    try {
      await createUser({ email, password, role });
      setEmail("");
      setPassword("");
      setNotice("Account created. Share the password securely.");
      await refresh();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not create account.");
    } finally {
      setSubmitting(false);
    }
  }

  async function toggleActive(user: AuthUser) {
    setError("");
    setNotice("");
    try {
      await setUserActive(user.id, !user.is_active);
      setNotice(
        user.is_active
          ? "Account disabled and its active sessions revoked."
          : "Account re-enabled.",
      );
      await refresh();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not update account.");
    }
  }

  return (
    <div className="page-stack team-page">
      <header className="page-heading">
        <div>
          <div className="eyebrow">ADMINISTRATION</div>
          <h1>Team access</h1>
          <p>Create analyst accounts and disable access when it is no longer needed.</p>
        </div>
      </header>

      {error && <div className="workspace-alert" role="alert">{error}</div>}
      {notice && <div className="team-notice" role="status">{notice}</div>}

      <section className="panel team-create-panel">
        <div className="panel-heading">
          <div className="panel-icon lavender"><UserPlus size={18} /></div>
          <div>
            <h2>Create an account</h2>
            <p>Passwords must be at least 12 characters. Accounts are not self-registered.</p>
          </div>
        </div>
        <form className="team-create-form" onSubmit={(event) => void submit(event)}>
          <label className="field">
            <span>Email address</span>
            <input
              autoComplete="off"
              maxLength={320}
              onChange={(event) => setEmail(event.target.value)}
              required
              type="email"
              value={email}
            />
          </label>
          <label className="field">
            <span>Account password</span>
            <input
              autoComplete="new-password"
              minLength={12}
              maxLength={128}
              onChange={(event) => setPassword(event.target.value)}
              required
              type="password"
              value={password}
            />
          </label>
          <label className="field">
            <span>Role</span>
            <select onChange={(event) => setRole(event.target.value as AuthUser["role"])} value={role}>
              <option value="analyst">Analyst</option>
              <option value="admin">Administrator</option>
            </select>
          </label>
          <button className="button button-primary" disabled={submitting} type="submit">
            {submitting ? "Creating..." : "Create account"}
          </button>
        </form>
      </section>

      <section className="panel team-list-panel">
        <div className="section-title-row">
          <div>
            <span className="eyebrow">ACCESS CONTROL</span>
            <h2><Users size={18} /> Accounts</h2>
          </div>
          <span className="team-count">{users.length} total</span>
        </div>
        {loading ? (
          <p className="team-empty">Loading accounts...</p>
        ) : (
          <div className="team-user-list">
            {users.map((user) => (
              <article className="team-user-row" key={user.id}>
                <div className="team-user-avatar">{user.email.slice(0, 1).toUpperCase()}</div>
                <div className="team-user-copy">
                  <strong>{user.email}</strong>
                  <span>{user.role} · {user.is_active ? "Active" : "Disabled"}</span>
                </div>
                <button
                  className="button button-secondary team-status-button"
                  disabled={
                    user.id === currentUserId ||
                    (user.is_active &&
                      user.role === "admin" &&
                      users.filter(
                        (item) => item.role === "admin" && item.is_active,
                      ).length <= 1)
                  }
                  onClick={() => void toggleActive(user)}
                  type="button"
                >
                  {user.is_active ? "Disable" : "Enable"}
                </button>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
