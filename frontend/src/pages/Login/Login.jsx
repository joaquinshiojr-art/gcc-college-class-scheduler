
import { useState } from 'react';
import './Login.css';
import { api, saveToken } from '../../api';

function Login({ onLogin }) {
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(true);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [registerMode, setRegisterMode] = useState(false);

  function handleLogin(e) {
    e.preventDefault();

    setLoading(true); setError('');
    api(registerMode ? '/auth/register' : '/auth/login', { method: 'POST', body: JSON.stringify(registerMode ? { email, username, name: displayName, password } : { username: username || email, password }) })
      .then((result) => { saveToken(result.token); onLogin?.(result.user); })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={handleLogin}>
        <div className="college-logo">
          <img
            src="https://www.gcc.edu.ph/assets/img/themes/gcc_logo.png"
            alt="Grace Christian College logo"
            onError={(e) => {
              e.currentTarget.style.display = 'none';
            }}
          />
        </div>

        <h1>Grace Christian College</h1>
        <p className="subtitle">Class Scheduling System</p>

        <div className="form-group">
          <label htmlFor="identity">{registerMode ? 'Email Address' : 'Username / Email'}</label>
          <input id="identity" type={registerMode ? 'email' : 'text'} value={registerMode ? email : (username || email)}
            onChange={(e) => registerMode ? setEmail(e.target.value) : setUsername(e.target.value)}
            placeholder={registerMode ? 'Enter your email address' : 'Enter your username or email'} required />
        </div>

        {registerMode && <>
          <div className="form-group"><label htmlFor="username">Username</label><input id="username" type="text" value={username} onChange={e => setUsername(e.target.value)} placeholder="Choose a username" required /></div>
          <div className="form-group"><label htmlFor="displayName">Full Name</label><input id="displayName" type="text" value={displayName} onChange={e => setDisplayName(e.target.value)} placeholder="Enter your full name" required /></div>
        </>}
        <div className="form-group">
          <label htmlFor="password">Password</label>

          <div className="password-wrapper">
            <input
              id="password"
              type={showPassword ? 'text' : 'password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter your password"
              minLength={registerMode ? 10 : undefined}
              required
            />

            <button
              className="show-password"
              type="button"
              onClick={() => setShowPassword(!showPassword)}
            >
              {showPassword ? 'Hide' : 'Show'}
            </button>
          </div>
        </div>

        {!registerMode && <div className="login-options">
          <label className="remember-label">
            <input
              type="checkbox"
              checked={rememberMe}
              onChange={(e) => setRememberMe(e.target.checked)}
            />
            Remember me
          </label>

          <button
            type="button"
            className="forgot-link"
            onClick={() =>
              alert('Password recovery will be added later.')
            }
          >
            Forgot Password?
          </button>
        </div>}

        {error && <p role="alert" className="login-error">{error}</p>}
        <button className="login-button" type="submit" disabled={loading}>
          {loading ? 'Please wait...' : registerMode ? 'Create Account' : 'Log In'}
        </button>
        <button type="button" className="forgot-link" onClick={() => { setRegisterMode(v => !v); setError(''); }}>
          {registerMode ? 'Back to Login' : 'Create a new account'}
        </button>
      </form>
    </main>
  );
}

export default Login;
