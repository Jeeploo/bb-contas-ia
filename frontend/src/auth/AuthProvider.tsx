import { useEffect, useState, type ReactNode } from 'react';
import { request, ApiError, errorMessage, resetSessionCache } from '../api/client';
import type { AuthSession } from '../types';
import { AuthContext } from './AuthContext';
export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    request<AuthSession>('/auth/sessao').then(s => { if (active) setSession(s); }).catch(e => {
      if (active && !(e instanceof ApiError && e.status === 401)) setError(errorMessage(e));
    }).finally(() => { if (active) setLoading(false); });
    const expired = () => { resetSessionCache(); setSession(null); };
    window.addEventListener('bb-session-expired', expired);
    return () => { active = false; window.removeEventListener('bb-session-expired', expired); };
  }, []);
  async function login(matricula: string, senha: string, segundo_fator: string) {
    const result = await request<AuthSession>('/auth/login', { method:'POST', body:JSON.stringify({matricula,senha,segundo_fator}) });
    resetSessionCache();
    setSession(result); setError('');
  }
  async function logout() {
    try { await request('/auth/logout', { method:'POST' }); }
    catch (e) { if (!(e instanceof ApiError && e.status === 401)) throw e; }
    resetSessionCache();
    setSession(null); setError('');
  }
  return <AuthContext.Provider value={{session,loading,error,login,logout}}>{children}</AuthContext.Provider>;
}
