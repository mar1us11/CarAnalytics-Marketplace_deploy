import { Routes, Route, Navigate, useLocation } from "react-router-dom";
import { useEffect } from "react";
import Header from "./components/Header";
import HomePage from "./pages/HomePage";
import ListingsPage from "./pages/ListingsPage";
import LoginPage from "./pages/LoginPage";
import RegisterPage from "./pages/RegisterPage";
import ForgotPasswordPage from "./pages/ForgotPasswordPage";
import ResetPasswordPage from "./pages/ResetPasswordPage";
import ProfilePage from "./pages/ProfilePage";
import RecommendationsPage from "./pages/RecommendationsPage";
import AnomalyRiskPage from "./pages/AnomalyRiskPage";
import PriceEstimatePage from "./pages/PriceEstimatePage";
import SavedItemsPage from "./pages/SavedItemsPage";
import ComparatorPage from "./pages/ComparatorPage";
import AboutUsPage from "./pages/AboutUsPage";
import LegalPage from "./pages/LegalPage";
import { FavouritesProvider } from "./context/FavouritesContext";
import { ComparatorProvider } from "./context/ComparatorContext";

function ScrollToHash() {
  const { hash, pathname } = useLocation();

  useEffect(() => {
    if (!hash) return;
    // Wait a tick so the target page has rendered.
    const timer = setTimeout(() => {
      document.querySelector(hash)?.scrollIntoView({ behavior: "smooth" });
    }, 50);
    return () => clearTimeout(timer);
  }, [hash, pathname]);

  return null;
}

function App() {
  return (
    <ComparatorProvider>
    <FavouritesProvider><div>
      <Header />
      <ScrollToHash />

      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/about" element={<AboutUsPage />} />
        <Route path="/terms" element={<LegalPage type="terms" />} />
        <Route path="/privacy" element={<LegalPage type="privacy" />} />
        <Route path="/features" element={<Navigate to="/" replace />} />
        <Route path="/listings" element={<ListingsPage />} />
        <Route path="/comparator" element={<ComparatorPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/profile" element={<ProfilePage />} />
        <Route path="/my-listings" element={<Navigate to="/profile" replace />} />
        <Route path="/recommendations" element={<RecommendationsPage />} />
        <Route path="/create-listing" element={<Navigate to="/price-estimate" replace />} />
        <Route path="/anomaly-risk" element={<AnomalyRiskPage />} />
        <Route path="/price-estimate" element={<PriceEstimatePage />} />
        <Route path="/favourites/:id?" element={<SavedItemsPage kind="favourites" />} />
        <Route path="/saved-risk-assessments/:id?" element={<SavedItemsPage kind="risks" />} />
        <Route path="/saved-searches/:id?" element={<SavedItemsPage kind="searches" />} />
        <Route path="/saved-comparisons/:id?" element={<SavedItemsPage kind="comparisons" />} />
      </Routes>
    </div></FavouritesProvider>
    </ComparatorProvider>
  );
}

export default App;
