import { useState } from "react";
import { ApiError, login, register } from "../services/api.js";

export default function AuthPanel({ onAuthenticated }) {
  const [mode, setMode] = useState("signin");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      const data = mode === "signup" ? await register(username, password) : await login(username, password);
      setPassword("");
      onAuthenticated(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not complete sign-in. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  const isSignup = mode === "signup";

  return (
    <div className="auth-panel" aria-live="polite">
      <p className="panel-index">Account / {isSignup ? "Sign up" : "Sign in"}</p>
      <h3>{isSignup ? "Create an account" : "Sign in to your account"}</h3>
      <p className="panel-note">
        Your saved investigations stay private to your account. Username and password only.
      </p>
      <form className="auth-form" onSubmit={handleSubmit} noValidate>
        <label className="field-label" htmlFor={`auth-username-${mode}`}>Username</label>
        <input
          id={`auth-username-${mode}`}
          name="username"
          type="text"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck="false"
          placeholder="3-32 letters, numbers, . _ -"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
        />
        <label className="field-label" htmlFor={`auth-password-${mode}`}>Password</label>
        <input
          id={`auth-password-${mode}`}
          name="password"
          type="password"
          autoComplete={isSignup ? "new-password" : "current-password"}
          placeholder={isSignup ? "At least 12 characters" : "Your password"}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        <button type="submit" className="btn-primary" disabled={busy}>
          {busy ? "Please wait..." : isSignup ? "Create account" : "Sign in"}
        </button>
      </form>
      {error && (
        <div className="result result-error auth-error">
          <p className="result-message">{error}</p>
        </div>
      )}
      <button
        type="button"
        className="auth-link"
        onClick={() => {
          setMode(isSignup ? "signin" : "signup");
          setError(null);
        }}
      >
        {isSignup ? "Already have an account? Sign in" : "New here? Create an account"}
      </button>
    </div>
  );
}
