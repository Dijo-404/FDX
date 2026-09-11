import useAsyncAction from "../../hooks/useAsyncAction";
import { api } from "../../lib/api";
import PasswordInput from "../../components/PasswordInput";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
export default function AcceptInvite() {
  const { token } = useParams();
  const navigate = useNavigate();
  const { setAuthenticatedSession } = useAuth();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const action = useAsyncAction();
  const [validationError, setValidationError] = useState("");
  const error = validationError || action.error;
  async function submit(event) {
    event.preventDefault();
    setValidationError("");
    if (password !== confirm) {
      setValidationError("Passwords do not match.");
      return;
    }
    await action.run(async () => {
      const payload = await api(`/v2/auth/invitations/${token}/accept`, {
        method: "POST",
        body: JSON.stringify({ password }),
      });
      setAuthenticatedSession(payload);
      const user = payload?.data?.user ?? payload?.user;
      navigate(
        user?.role === "collaborator" ? "/collaborator" : "/organization",
        { replace: true },
      );
    });
  }
  return (
    <main className="public-shell">
      <form className="login-card public-auth-card card" onSubmit={submit}>
        <span className="login-mark">FDX</span>
        <div>
          <p className="eyebrow">Secure invitation</p>
          <h1>Create your password</h1>
          <p className="login-sub">Activate your invited FDX account.</p>
        </div>
        <div className="field">
          <label htmlFor="invite-password">New password</label>
          <PasswordInput
            id="invite-password"

            minLength="10"
            aria-describedby={
              validationError ? "password-help password-error" : "password-help"
            }
            autoComplete="new-password"
            required
            value={password}
            onChange={(e) => {
              setPassword(e.target.value);
              setValidationError("");
            }}
          />
        </div>
        <div className="field">
          <label htmlFor="invite-password-confirmation">Confirm password</label>
          <PasswordInput
            id="invite-password-confirmation"
            aria-invalid={Boolean(validationError)}

            minLength="10"
            aria-describedby={
              validationError ? "password-help password-error" : "password-help"
            }
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(e) => {
              setConfirm(e.target.value);
              setValidationError("");
            }}
          />
        </div>
        <p id="password-help" className="field-help">
          Use at least 10 characters.
        </p>
        {error ? (
          <p id="password-error" className="login-error" role="alert">
            {error}
          </p>
        ) : null}
        <button type="submit" className="btn primary" disabled={action.pending}>
          {action.pending ? "Activating…" : "Activate account"}
        </button>
        <Link to="/login" className="text-link">
          Back to sign in
        </Link>
      </form>
    </main>
  );
}
