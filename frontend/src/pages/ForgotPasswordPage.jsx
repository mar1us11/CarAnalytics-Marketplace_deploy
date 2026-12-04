import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { requestPasswordReset } from "../api/auth";
import { useTheme } from "../context/ThemeContext";
import "./AuthenticationPages.css";

function ForgotPasswordPage() {
  const { isDark } = useTheme();
  const { t } = useTranslation();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setSubmitting(true);

    try {
      await requestPasswordReset(email.trim());
      setSent(true);
    } catch (err) {
      setError(err.message || t("forgotPassword.error"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-page">
      <form className="auth-form" onSubmit={handleSubmit}>
        <Link to="/" className="auth-brand-header" aria-label="FaceAuto Home">
          <img
            src={isDark ? "/brand/logo3_1.svg" : "/brand/logo3_1-dark.svg"}
            alt="FaceAuto"
            className="auth-brand-logo"
          />
        </Link>

        <h2>{t("forgotPassword.title")}</h2>
        <p className="auth-subtitle">{t("forgotPassword.description")}</p>

        {sent ? (
          <div className="auth-success" role="status">
            {t("forgotPassword.sentMessage")}
          </div>
        ) : (
          <>
            <input
              className="auth-input"
              name="email"
              type="email"
              autoComplete="email"
              placeholder={t("login.email")}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={submitting}
              required
            />

            <button className="auth-submit" type="submit" disabled={submitting}>
              {submitting ? t("common.loading") : t("forgotPassword.submit")}
            </button>
          </>
        )}

        {error && (
          <p className="auth-error" role="alert">
            {error}
          </p>
        )}

        <p className="auth-switch">
          <button type="button" onClick={() => navigate("/login")}>
            {t("forgotPassword.backToLogin")}
          </button>
        </p>
      </form>
    </div>
  );
}

export default ForgotPasswordPage;
