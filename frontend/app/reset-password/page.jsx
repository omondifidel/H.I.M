"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";

export default function ResetPasswordPage() {
  const [token, setToken] = useState("");
  const [ready, setReady] = useState(false);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setToken(new URLSearchParams(window.location.search).get("token") || "");
    setReady(true);
  }, []);

  async function submit(event) {
    event.preventDefault();
    setError("");
    if (password.length < 8) {
      setError("Use at least 8 characters.");
      return;
    }
    if (password !== confirm) {
      setError("The passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await api("/api/auth/password/reset", { method: "POST", body: { token, new_password: password } });
      setDone(true);
    } catch (err) {
      setError(err.message || "This reset link could not be used.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="reset-page">
      <section className="reset-card">
        <Link href="/" className="reset-brand">HIM Ministries</Link>
        {done ? (
          <>
            <div className="reset-mark" aria-hidden="true">✓</div>
            <h1>Password updated</h1>
            <p>Your password has been changed. Sign in with your new password.</p>
            <Link href="/" className="cta">Return to sign in</Link>
          </>
        ) : (
          <>
            <span className="greet">ACCOUNT SECURITY</span>
            <h1>Choose a new password</h1>
            <p>This link works once and expires after 30 minutes.</p>
            {!ready ? <p className="muted">Checking your link…</p> : !token ? (
              <p className="err" role="alert">This reset link is missing or invalid. Request a new one from the sign-in page.</p>
            ) : (
              <form className="reset-form" onSubmit={submit}>
                <label>
                  <span>New password</span>
                  <input type="password" autoComplete="new-password" minLength={8} maxLength={128} value={password}
                    onChange={(event) => setPassword(event.target.value)} required />
                </label>
                <label>
                  <span>Confirm new password</span>
                  <input type="password" autoComplete="new-password" minLength={8} maxLength={128} value={confirm}
                    onChange={(event) => setConfirm(event.target.value)} required />
                </label>
                {error && <p className="err" role="alert">{error}</p>}
                <button className="cta" disabled={busy}>{busy ? <><span className="spin" />Updating…</> : "Set new password"}</button>
              </form>
            )}
            {!token && ready && <Link href="/" className="alt reset-back">Back to sign in</Link>}
          </>
        )}
      </section>
    </main>
  );
}
