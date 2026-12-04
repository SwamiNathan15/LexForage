import { useState, type FormEvent } from "react";
import { KeyRound } from "lucide-react";
import { ApiError, changePassword } from "../api";

export function AccountPanel({
  onPasswordChanged,
}: {
  onPasswordChanged: () => void;
}) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (newPassword !== confirmation) {
      setError("The new password entries do not match.");
      return;
    }
    setSubmitting(true);
    try {
      await changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      onPasswordChanged();
    } catch (reason) {
      setError(
        reason instanceof ApiError
          ? reason.message
          : "Could not update the password.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="page-stack account-page">
      <header className="page-heading">
        <div>
          <div className="eyebrow">ACCOUNT SECURITY</div>
          <h1>My account</h1>
          <p>Update your password. Changing it signs out all active sessions.</p>
        </div>
      </header>
      <section className="panel account-password-panel">
        <div className="panel-heading">
          <div className="panel-icon lavender"><KeyRound size={18} /></div>
          <div>
            <h2>Change password</h2>
            <p>Use at least 12 characters. Your current password is required.</p>
          </div>
        </div>
        <form className="account-password-form" onSubmit={(event) => void submit(event)}>
          <label className="field">
            <span>Current password</span>
            <input
              autoComplete="current-password"
              maxLength={128}
              onChange={(event) => setCurrentPassword(event.target.value)}
              required
              type="password"
              value={currentPassword}
            />
          </label>
          <label className="field">
            <span>New password</span>
            <input
              autoComplete="new-password"
              minLength={12}
              maxLength={128}
              onChange={(event) => setNewPassword(event.target.value)}
              required
              type="password"
              value={newPassword}
            />
          </label>
          <label className="field">
            <span>Confirm new password</span>
            <input
              autoComplete="new-password"
              minLength={12}
              maxLength={128}
              onChange={(event) => setConfirmation(event.target.value)}
              required
              type="password"
              value={confirmation}
            />
          </label>
          {error && <div className="auth-error" role="alert">{error}</div>}
          <button className="button button-primary" disabled={submitting} type="submit">
            {submitting ? "Updating..." : "Update password"}
          </button>
        </form>
      </section>
    </div>
  );
}
