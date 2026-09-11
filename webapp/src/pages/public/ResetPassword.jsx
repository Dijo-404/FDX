import useAsyncAction from "../../hooks/useAsyncAction";
import { api } from "../../lib/api";
import PasswordInput from "../../components/PasswordInput";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

export default function ResetPassword() {
  const { token } = useParams();
  const navigate = useNavigate();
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
      await api("/v2/auth/reset-password", {
        method: "POST",
        body: JSON.stringify({ token, password }),
      });
      navigate("/login", {
        replace: true,
        state: { message: "Password updated. Sign in with your new password." },
      });
    });
  }
  return (
    <main className="public-shell">
      <form className="login-card public-auth-card card" onSubmit={submit}>
        <span className="login-mark">FDX</span>
        <div>
          <p className="eyebrow">Secure reset</p>
          <h1>Choose a new password</h1>
        </div>
        <div className="field">
          <label htmlFor="new-password">New password</label>
          <PasswordInput
            id="new-password"

            minLength="10"
            aria-describedby={
              validationError ? "password-help password-error" : "password-help"
            }
            autoComplete="new-password"
            required
            value={password}
            onChange={(event) => {
              setPassword(event.target.value);
              setValidationError("");
            }}
          />
        </div>
        <div className="field">
          <label htmlFor="confirm-password">Confirm password</label>
          <PasswordInput
            id="confirm-password"
            aria-invalid={Boolean(validationError)}

            minLength="10"
            aria-describedby={
              validationError ? "password-help password-error" : "password-help"
            }
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(event) => {
              setConfirm(event.target.value);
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
          {action.pending ? "Resetting…" : "Reset password"}
        </button>
        <Link to="/login" className="text-link">
          Cancel
        </Link>
      </form>
    </main>
  );
}
