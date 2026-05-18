import { createContext, useContext, useState, useCallback, useMemo, useEffect, useRef } from 'react';
import { AUTH_STORAGE_KEY } from '@/constants';
import { storage } from '@/utils/storage';
import { isTokenExpired, getTokenExpiryMs } from '@/utils/token';
import toast from 'react-hot-toast';

const AuthContext = createContext(null);

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};

function loadValidUser() {
  const saved = storage.get(AUTH_STORAGE_KEY);
  if (!saved?.token) return null;
  if (isTokenExpired(saved.token)) {
    storage.remove(AUTH_STORAGE_KEY);
    return null;
  }
  return saved;
}

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(loadValidUser);
  const [loading, setLoading] = useState(false);
  const timerRef = useRef(null);

  const isAuthenticated = !!user;

  const clearTimer = useCallback(() => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const logout = useCallback(() => {
    clearTimer();
    setUser(null);
    storage.remove(AUTH_STORAGE_KEY);
  }, [clearTimer]);

  const scheduleAutoLogout = useCallback((token) => {
    clearTimer();
    const msLeft = getTokenExpiryMs(token);
    if (msLeft <= 0) {
      logout();
      return;
    }
    if (msLeft < Infinity) {
      timerRef.current = setTimeout(() => {
        toast.error('Session expired — please sign in again');
        logout();
      }, msLeft);
    }
  }, [clearTimer, logout]);

  useEffect(() => {
    if (user?.token) {
      scheduleAutoLogout(user.token);
    }
    return clearTimer;
  }, [user, scheduleAutoLogout, clearTimer]);

  const login = useCallback((userData) => {
    setUser(userData);
    storage.set(AUTH_STORAGE_KEY, userData);
  }, []);

  const signup = useCallback((userData) => {
    setUser(userData);
    storage.set(AUTH_STORAGE_KEY, userData);
  }, []);

  const updateUser = useCallback((updatedData) => {
    setUser((prev) => {
      const updated = { ...prev, ...updatedData };
      storage.set(AUTH_STORAGE_KEY, updated);
      return updated;
    });
  }, []);

  const value = useMemo(
    () => ({
      user,
      isAuthenticated,
      loading,
      setLoading,
      login,
      signup,
      logout,
      updateUser,
    }),
    [user, isAuthenticated, loading, login, signup, logout, updateUser]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};
