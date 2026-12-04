import { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  getCurrentUser,
  loginUser as apiLogin,
  logoutAllDevices as apiLogoutAll,
  logoutUser as apiLogout,
} from "../api/auth";
import { onSessionExpired } from "../api/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    try {
      const me = await getCurrentUser();
      setUser(me);
      return me;
    } catch {
      setUser(null);
      return null;
    }
  }, []);

  useEffect(() => {
    // Clean up any legacy token left from older builds.
    try {
      localStorage.removeItem("token");
    } catch {
      // ignore storage access issues
    }
    refreshUser().finally(() => setLoading(false));
  }, [refreshUser]);

  useEffect(() => {
    return onSessionExpired(() => {
      setUser(null);
    });
  }, []);

  async function login(credentials) {
    await apiLogin(credentials);
    return refreshUser();
  }

  async function logout() {
    try {
      await apiLogout();
    } catch {
      // ignore server error, still clear local state
    }
    setUser(null);
  }

  async function logoutAll() {
    try {
      await apiLogoutAll();
    } catch {
      // ignore server error, still clear local state
    }
    setUser(null);
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        login,
        logout,
        logoutAll,
        refreshUser,
        checkAuth: refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
