import React, {useCallback, useState, type FormEvent} from 'react'
import {createRoot} from 'react-dom/client'
import {Activity, ShieldCheck} from 'lucide-react'
import {PredictMed} from './PredictMed'
import {PredictMedApi, ApiError} from './api'
import './standalone.css'

function Standalone() {
  const [mode, setMode] = useState<'demo'|'api'>(
    import.meta.env.VITE_PREDICTMED_MODE === 'api' ? 'api' : 'demo'
  )
  const [token, setToken] = useState<string|null>(null)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const getAccessToken = useCallback(() => token, [token])

  const onUnauthorized = useCallback(() => {
    setToken(current => current === token ? null : current)
  }, [token])

  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setBusy(true)
    setError('')

    try {
      const result = await new PredictMedApi().request<{
        access_token: string
        token_type: string
      }>('/auth/login', {
        method: 'POST',
        body: JSON.stringify({username, password})
      })

      if (!result.access_token ||
          result.token_type.toLowerCase() !== 'bearer') {
        throw new Error('Invalid authentication response.')
      }

      const authenticated = new PredictMedApi(
        '/api/v1', () => result.access_token
      )

      await authenticated.request(
        '/detection/patients?offset=0&limit=1'
      )

      setToken(result.access_token)
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? 'Authentication failed. Please check your credentials.'
          : (err as Error).message
      )
    } finally {
      setPassword('')
      setBusy(false)
    }
  }

  if (location.protocol === 'file:') {
    return <PredictMed mode="demo"/>
  }

  if (mode === 'demo') {
    return <>
      <div className="pm-session-bar">
        <span>Fictional demonstration</span>
        <button onClick={() => setMode('api')}>
          Connect to backend
        </button>
      </div>
      <PredictMed mode="demo"/>
    </>
  }

  if (!token) {
    return <main className="pm-login">
      <section className="pm-login-card">
        <Activity size={36}/>
        <h1>PredictMed</h1>
        <p>Sign in to the clinical research workspace.</p>
        <form onSubmit={login}>
          <label>Username
            <input
              autoComplete="username"
              value={username}
              onChange={e => setUsername(e.target.value)}
              required
            />
          </label>
          <label>Password
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={e => setPassword(e.target.value)}
              required
            />
          </label>
          {error && <p role="alert" className="pm-login-error">{error}</p>}
          <button type="submit" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        <button onClick={() => {
          setError('')
          setPassword('')
          setMode('demo')
        }}>Return to demo</button>
        <small><ShieldCheck size={16}/> Research use only</small>
      </section>
    </main>
  }

  return <>
    <div className="pm-session-bar">
      <span>Signed in as {username}</span>
      <button onClick={() => {
        setToken(null)
        setPassword('')
        setError('')
      }}>Sign out</button>
    </div>

    <PredictMed
      mode="api"
      getAccessToken={getAccessToken}
      onUnauthorized={onUnauthorized}
    />
  </>
}

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <Standalone/>
  </React.StrictMode>
)
