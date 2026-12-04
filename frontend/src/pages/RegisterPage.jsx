import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { registerUser } from "../api/auth";
import { useTheme } from "../context/ThemeContext";
import "./AuthenticationPages.css";
import PasswordInput from "../components/PasswordInput";

function ÎnregistrarePage() {
  const { isDark } = useTheme();
  const { t } = useTranslation();

  const [form, setForm] = useState({
    name: "",
    email: "",
    password: "",
  });

  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const navigate = useNavigate();

  function handleChange(e) {
    setForm({ ...form, [e.target.name]: e.target.value });
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setSubmitting(true);

    try {
      await registerUser({
        ...form,
        name: form.name.trim(),
        email: form.email.trim(),
      });
      navigate("/login");
    } catch (err) {
      setError(err.message || t("register.error"));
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

        <h2>{t("register.title")}</h2>

        <input
          className="auth-input"
          name="name"
          autoComplete="name"
          placeholder={t("register.name")}
          value={form.name}
          onChange={handleChange}
          disabled={submitting}
          required
        />

        <input
          className="auth-input"
          name="email"
          type="email"
          autoComplete="email"
          placeholder={t("register.email")}
          value={form.email}
          onChange={handleChange}
          disabled={submitting}
          required
        />

        <PasswordInput
          name="password"
          autoComplete="new-password"
          minLength={8}
          placeholder={t("register.password")}
          value={form.password}
          onChange={handleChange}
          disabled={submitting}
        />

        <button className="auth-submit" type="submit" disabled={submitting}>
          {submitting ? t("common.loading") : t("register.submit")}
        </button>

        {error && (
          <p className="auth-error" role="alert">
            {error}
          </p>
        )}

        <p className="auth-switch">
          {t("register.hasAccount")}{" "}
          <button
            type="button"
            onClick={() => navigate("/login")}
          >
            {t("register.login")}
          </button>
        </p>
      </form>
    </div>
  );
}

export default ÎnregistrarePage;
