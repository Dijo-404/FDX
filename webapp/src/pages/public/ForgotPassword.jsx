import useAsyncAction from "../../hooks/useAsyncAction";
import { api } from "../../lib/api";
import { useState } from "react";
import { Link } from "react-router-dom";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const action = useAsyncAction();
  const error = action.error;

  async function submit(event) {
    event.preventDefault();
    setMessage("");
    await action.run(async () => {
      await api("/v2/auth/forgot-password", {
        method: "POST",
        body: JSON.stringify({ email }),
      });
      setMessage(
        "If an account uses this email, you will receive a password reset link.",
      );
    });
  }
  return (
    <main className="public-shell">
      <form className="login-card public-auth-card card" onSubmit={submit}>
        <span className="login-mark">FDX</span>
        <div>
          <p className="eyebrow">Account recovery</p>
          <h1>Reset password</h1>
          <p className="login-sub">
            Enter your account email to receive a secure reset link.
          </p>
        </div>
        <div className="field">
          <label htmlFor="reset-email">Email</label>
          <input
            id="reset-email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>
        {message ? (
          <p className="success-text" role="status">
            {message}
          </p>
        ) : null}
        {error ? (
          <p className="login-error" role="alert">
            {error}
          </p>
        ) : null}
        <button type="submit" className="btn primary" disabled={action.pending}>
          {action.pending ? "Sending…" : "Send reset link"}
        </button>
        <Link to="/login" className="text-link">
          Back to sign in
        </Link>
      </form>
    </main>
  );
}
