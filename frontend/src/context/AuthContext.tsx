import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api, tokenStorage } from '../api/client';
import type { DietType, Profile, User } from '../types/api';

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (payload: {
    email: string;
    password: string;
    full_name: string;
    city: string;
    diet: DietType;
    allergens: string[];
    budget?: number;
  }) => Promise<void>;
  startEvalSession: (payload: {
    diet: DietType;
    allergens: string[];
    city: string;
    budget?: number;
  }) => Promise<void>;
  logout: () => void;
  refreshUser: () => Promise<void>;
  updateProfile: (payload: Partial<{
    diet: DietType;
    allergens: string[];
    city: string;
    budget: number | null;
    default_address: string | null;
  }>) => Promise<Profile>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    const token = tokenStorage.getAccess();
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const me = await api.getMe();
      setUser(me);
    } catch {
      tokenStorage.clear();
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshUser();
  }, [refreshUser]);

  const login = async (email: string, password: string) => {
    const data = await api.login(email, password);
    tokenStorage.setTokens(data.access_token, data.refresh_token);
    setUser(data.user);
  };

  const signup = async (payload: {
    email: string;
    password: string;
    full_name: string;
    city: string;
    diet: DietType;
    allergens: string[];
    budget?: number;
  }) => {
    const data = await api.signup(payload);
    tokenStorage.setTokens(data.access_token, data.refresh_token);
    setUser(data.user);
  };

  const startEvalSession = async (payload: {
    diet: DietType;
    allergens: string[];
    city: string;
    budget?: number;
  }) => {
    const { token } = await api.evalToken(payload);
    tokenStorage.setTokens(token, null);
    const me = await api.getMe();
    setUser(me);
  };

  const logout = () => {
    const rt = tokenStorage.getRefresh();
    const access = tokenStorage.getAccess();
    if (access) {
      void api.logout(rt).catch(() => {
        // Best-effort server-side revocation; always clear local tokens.
      });
    }
    tokenStorage.clear();
    setUser(null);
  };

  const updateProfile = async (
    payload: Partial<{
      diet: DietType;
      allergens: string[];
      city: string;
      budget: number | null;
      default_address: string | null;
    }>,
  ) => {
    const updated = await api.updateProfile(payload);
    setUser((prev) => (prev ? { ...prev, profile: updated } : prev));
    return updated;
  };

  return (
    <AuthContext.Provider
      value={{ user, loading, login, signup, startEvalSession, logout, refreshUser, updateProfile }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
