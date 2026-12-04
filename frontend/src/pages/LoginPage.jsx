import { useState } from "react";
import { useNavigate, useLocation, Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import "./AuthenticationPages.css";
import PasswordInput from "../components/PasswordInput";

function getSafeRedirectPath(from) {
  if (typeof from === "string" && from.startsWith("/") && !from.startsWith("//")) {
    return from;
  }
  return "/";
}

function AutentificarePage() {
  const { login } = useAuth();
  const { isDark } = useTheme();
  const { t } = useTranslation();

  const [form, setForm] = useState({
    email: "",
    password: "",
  });

  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const navigate = useNavigate();
  const location = useLocation();

  function handleChange(e) {
    setForm({
      ...form,
      [e.target.name]: e.target.value,
    });
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setSubmitting(true);

    try {
      await login({
        email: form.email.trim(),
        password: form.password,
      });

      const destination = getSafeRedirectPath(location.state?.from);
      navigate(destination, { replace: true });
    } catch (err) {
      setError(err.message || t("login.error"));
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

        <h2>{t("login.title")}</h2>

        <input
          className="auth-input"
          name="email"
          type="email"
          autoComplete="email"
          placeholder={t("login.email")}
          value={form.email}
          onChange={handleChange}
          disabled={submitting}
          required
        />

        <PasswordInput
          name="password"
          autoComplete="current-password"
          placeholder={t("login.password")}
          value={form.password}
          onChange={handleChange}
          disabled={submitting}
        />

        <div className="auth-forgot-row">
          <Link to="/forgot-password" className="auth-forgot-link">
            {t("login.forgotPassword")}
          </Link>
        </div>

        <button className="auth-submit" type="submit" disabled={submitting}>
          {submitting ? t("common.loading") : t("login.submit")}
        </button>

        {error && (
          <p className="auth-error" role="alert">
            {error}
          </p>
        )}

        <p className="auth-switch">
          {t("login.noAccount")}{" "}
          <button
            type="button"
            onClick={() => navigate("/register")}
          >
            {t("login.createAccount")}
          </button>
        </p>
      </form>
    </div>
  );
}

export default AutentificarePage;
