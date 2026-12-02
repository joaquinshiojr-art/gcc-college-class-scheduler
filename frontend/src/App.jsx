import { useEffect, useState } from 'react';
import Login from './pages/Login/Login';
import Dashboard from './pages/Dashboard/Dashboard';
import { api, clearToken, getToken } from './api';

function App() {
  const [page, setPage] = useState(() => (getToken() ? 'dashboard' : 'login'));
  const [user, setUser] = useState(() => {
    try { return getToken() ? JSON.parse(localStorage.getItem('gcc-auth-user') || 'null') : null; } catch { return null; }
  });
  useEffect(() => { if (getToken()) api('/auth/me').then(data => { setUser(data.user); localStorage.setItem('gcc-auth-user', JSON.stringify(data.user)); }).catch(() => { clearToken(); localStorage.removeItem('gcc-auth-user'); setUser(null); }); }, []);
  function handleLogin(nextUser) { setUser(nextUser); localStorage.setItem('gcc-auth-user', JSON.stringify(nextUser)); setPage('dashboard'); }
  function handleLogout() { api('/auth/logout', { method: 'POST' }).catch(() => {}); clearToken(); localStorage.removeItem('gcc-auth-user'); setUser(null); setPage('login'); }
  if (!user) return <Login onLogin={handleLogin} />;
  return <Dashboard page={page} onNavigate={setPage} onLogout={handleLogout} user={user} />;
}
export default App;
