import PasswordInput from "../components/PasswordInput";
import PageState from "../components/PageState";
import useAsyncAction from "../hooks/useAsyncAction";
import { useState } from "react";
import { Link, Navigate, useNavigate, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import "./Login.css";

export default function Login() {
  const { login, isAuthenticated, loading, user } = useAuth();
  const navigate = useNavigate();
  const { state } = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const action = useAsyncAction();
  const { error, pending: submitting } = action;

  if (loading)
    return (
      <main className="public-shell">
        <PageState loading title="Checking your session…" />
      </main>
    );

  if (isAuthenticated) {
    const home =
      user.role === "super_admin"
        ? "/admin"
        : user.role === "collaborator"
          ? "/collaborator"
          : "/organization";
    return <Navigate to={home} replace />;
  }

  async function handleSubmit(event) {
    event.preventDefault();
    await action.run(async () => {
      const { user: loggedInUser } = await login(email, password);
      const home =
        loggedInUser.role === "super_admin"
          ? "/admin"
          : loggedInUser.role === "collaborator"
            ? "/collaborator"
            : "/organization";
      navigate(home, { replace: true });
    });
  }

  return (
    <main className="login-shell">
      <div className="login-panel">
        <div className="login-brand">
          <div className="login-logo">
            <img src="/fdx-logo.png" alt="FDX" />
          </div>
          <p>Private event photo delivery, powered by face intelligence</p>
        </div>

        <form className="login-card card" onSubmit={handleSubmit}>
          <h1>Sign in</h1>
          <p className="login-sub">
            One secure login for FDX and organization administrators.
          </p>

          {state?.message && (
            <p className="notice success" role="status">
              {state.message}
            </p>
          )}
          <div className="field">
            <label htmlFor="email">Email</label>
            <input
              id="email"
              type="email"
              autoComplete="email"
              placeholder="you@organization.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </div>

          <div className="field">
            <label htmlFor="password">Password</label>
            <PasswordInput
              id="password"

              autoComplete="current-password"
              placeholder="••••••••"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </div>

          {error ? (
            <p className="login-error" role="alert">
              {error}
            </p>
          ) : null}

          <button
            type="submit"
            className="btn primary login-submit"
            disabled={submitting}
          >
            {submitting ? "Signing in..." : "Sign in"}
          </button>

          <Link to="/forgot-password" className="text-link">
            Forgot password?
          </Link>
        </form>
      </div>
    </main>
  );
}
