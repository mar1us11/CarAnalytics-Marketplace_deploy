import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { confirmPasswordReset } from "../api/auth";
import { useTheme } from "../context/ThemeContext";
import PasswordInput from "../components/PasswordInput";
import "./AuthenticationPages.css";

function ResetPasswordPage() {
  const { isDark } = useTheme();
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const token = (searchParams.get("token") || "").trim();

  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    if (submitting) return;
    setError("");

    if (!token) {
      setError(t("resetPassword.missingToken"));
      return;
    }

    if (newPassword.length < 8) {
      setError(t("resetPassword.tooShort"));
      return;
    }

    if (newPassword !== confirmPassword) {
      setError(t("resetPassword.mismatch"));
      return;
    }

    setSubmitting(true);
    try {
      await confirmPasswordReset({ token, new_password: newPassword });
      setDone(true);
    } catch (err) {
      setError(err.message || t("resetPassword.error"));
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

        <h2>{t("resetPassword.title")}</h2>

        {done ? (
          <>
            <div className="auth-success" role="status">
              {t("resetPassword.successMessage")}
            </div>
            <button
              className="auth-submit"
              type="button"
              onClick={() => navigate("/login", { replace: true })}
            >
              {t("login.submit")}
            </button>
          </>
        ) : !token ? (
          <>
            <p className="auth-error" role="alert">
              {t("resetPassword.missingToken")}
            </p>
            <p className="auth-switch">
              <button type="button" onClick={() => navigate("/forgot-password")}>
                {t("resetPassword.requestNew")}
              </button>
            </p>
          </>
        ) : (
          <>
            <p className="auth-subtitle">{t("resetPassword.description")}</p>

            <PasswordInput
              name="new_password"
              autoComplete="new-password"
              minLength={8}
              placeholder={t("resetPassword.newPassword")}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              disabled={submitting}
            />

            <PasswordInput
              name="confirm_password"
              autoComplete="new-password"
              minLength={8}
              placeholder={t("resetPassword.confirmPassword")}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              disabled={submitting}
            />

            <button className="auth-submit" type="submit" disabled={submitting}>
              {submitting ? t("common.loading") : t("resetPassword.submit")}
            </button>

            {error && (
              <p className="auth-error" role="alert">
                {error}
              </p>
            )}

            <p className="auth-switch">
              <button type="button" onClick={() => navigate("/forgot-password")}>
                {t("resetPassword.requestNew")}
              </button>
            </p>
          </>
        )}
      </form>
    </div>
  );
}

export default ResetPasswordPage;
