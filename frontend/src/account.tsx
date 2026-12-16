import { type FormEvent, useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import {
  auth, errorCode, explainError, isInvalidConsent, refreshSession, SessionEnded, type Session
} from './auth'
import { Workspace } from './workspace'

type Screen = 'signin' | 'signup' | 'forgot' | 'verify' | 'reset' | 'consent' | 'invalid'
type Consent = { name: string; scope: string; redirect: string }

function returnToClient(url: string) {
  const target = new URL(url)
  if (target.protocol !== 'https:' && target.protocol !== 'http:') throw new Error('Invalid return address')
  history.replaceState(null, '', '/connect')
  window.location.assign(target.href)
}

const headings: Record<Screen, string> = {
  signin: 'Sign in', signup: 'Create your account', forgot: 'Reset your password',
  verify: 'Enter your email code', reset: 'Choose a new password',
  consent: 'Authorize your agent', invalid: 'Restart authorization'
}

export default function Account() {
  const location = useLocation()
  // Sign-in screens are local state so the original consent URL survives the entire flow.
  const oauthPage = location.pathname === '/oauth/consent'
  const authorizationId = oauthPage ? new URLSearchParams(location.search).get('authorization_id') : null
  return <AccountFlow key={oauthPage ? `consent:${authorizationId}` : 'account'}
    path={location.pathname} authorizationId={authorizationId} missingAuthorization={oauthPage && !authorizationId} />
}

function AccountFlow({ path, authorizationId, missingAuthorization }: {
  path: string; authorizationId: string | null; missingAuthorization: boolean
}) {
  const navigate = useNavigate()
  const [screen, setScreen] = useState<Screen>(missingAuthorization ? 'invalid' : path === '/signup' ? 'signup' : 'signin')
  const [email, setEmail] = useState('')
  const [account, setAccount] = useState<Session | null>(null)
  const [consent, setConsent] = useState<Consent | null>(null)
  const [purpose, setPurpose] = useState<'signup' | 'recovery'>('signup')
  const [cooldown, setCooldown] = useState(0)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [restoring, setRestoring] = useState(!missingAuthorization)
  const heading = useRef<HTMLHeadingElement>(null)
  const onSignedOut = useCallback(() => {
    setAccount(null)
    setConsent(null)
    setScreen('signin')
    setNotice('Sign in to manage your database connection.')
  }, [])
  const restoreSession = useEffectEvent(signedIn)

  useEffect(() => {
    if (missingAuthorization) return
    let active = true
    void auth.session().then(async session => {
      if (active && session) await restoreSession(session)
    }).catch(() => {
      if (active) setNotice('Sign in again to continue.')
    }).finally(() => {
      if (active) setRestoring(false)
    })
    return () => { active = false }
  }, [missingAuthorization])

  useEffect(() => {
    if (!account) return
    let active = true
    let timer: number | undefined
    let checking = false
    const refreshAt = account.expires_at * 1000 - 60_000

    function schedule(delay: number) {
      window.clearTimeout(timer)
      timer = window.setTimeout(check, delay)
    }

    function check() {
      if (checking || document.visibilityState !== 'visible') return
      if (Date.now() < refreshAt) {
        schedule(refreshAt - Date.now())
        return
      }
      checking = true
      void refreshSession().then(next => {
        if (!active) return
        if (next.expires_at === account?.expires_at) schedule(5_000)
        else setAccount(current => current === account ? next : current)
      }).catch(problem => {
        if (!active) return
        if (problem instanceof SessionEnded) onSignedOut()
        else schedule(15_000)
      }).finally(() => { checking = false })
    }

    schedule(Math.max(1_000, refreshAt - Date.now()))
    window.addEventListener('focus', check)
    document.addEventListener('visibilitychange', check)
    return () => {
      active = false
      window.clearTimeout(timer)
      window.removeEventListener('focus', check)
      document.removeEventListener('visibilitychange', check)
    }
  }, [account, onSignedOut])

  useEffect(() => { heading.current?.focus() }, [screen])
  useEffect(() => {
    if (!account && !authorizationId && !missingAuthorization) {
      setScreen(path === '/signup' ? 'signup' : 'signin')
    }
  }, [path, authorizationId, missingAuthorization, account])
  useEffect(() => {
    if (!cooldown) return
    const timeout = window.setTimeout(() => setCooldown(seconds => seconds - 1), 1000)
    return () => window.clearTimeout(timeout)
  }, [cooldown])

  function go(next: Screen, message = '') {
    setScreen(next)
    setError('')
    setNotice(message)
  }

  function showCode(type: 'signup' | 'recovery', message: string, sent = true) {
    setPurpose(type)
    if (sent) setCooldown(60)
    go('verify', message)
  }

  async function perform(op: () => Promise<void>, fallback: string) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try { await op() } catch (problem) {
      if (problem instanceof SessionEnded) onSignedOut()
      else setError(explainError(problem, fallback))
    }
    finally { setBusy(false) }
  }

  async function signedIn(session: Session) {
    if (authorizationId) {
      try {
        const details = await auth.consent(authorizationId)
        if ('redirect_url' in details) {
          returnToClient(details.redirect_url)
          return
        }
        setConsent({
          name: details.client_name,
          scope: details.scope || 'No additional identity scopes',
          redirect: details.redirect_uri
        })
      } catch (problem) {
        if (!isInvalidConsent(problem)) throw problem
        go('invalid')
        return
      }
      setAccount(session)
      go('consent')
    } else {
      setAccount(session)
      navigate('/connect', { replace: true })
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    const address = String(fields.get('email') || email).trim()
    const password = String(fields.get('password') || '')
    if ((screen === 'signup' || screen === 'reset') && password !== fields.get('confirmation')) {
      setError('Passwords must match.')
      const confirmation = form.elements.namedItem('confirmation') as HTMLInputElement
      confirmation.focus()
      return
    }
    void perform(async () => {
      setEmail(address)
      if (screen === 'signin') {
        try {
          await signedIn(await auth.login(address, password))
        } catch (problem) {
          if (errorCode(problem) !== 'email_not_confirmed') throw problem
          showCode('signup', 'Enter your confirmation code or request a fresh one.', false)
        }
      } else if (screen === 'signup') {
        await auth.signup(address, password)
        showCode('signup', 'If the address can be registered, a code will arrive shortly.')
      } else if (screen === 'forgot') {
        await auth.sendCode(address, 'recovery')
        showCode('recovery', 'If the address has an account, a code will arrive shortly.')
      } else if (screen === 'verify') {
        const result = await auth.verify(email, String(fields.get('code')), purpose)
        if ('recovery' in result) go('reset')
        else await signedIn(result)
      } else if (screen === 'reset') {
        try {
          await auth.resetPassword(password)
        } catch (problem) {
          if (!(problem instanceof SessionEnded)) throw problem
          go('forgot', 'Your reset session expired. Request a new code.')
          return
        }
        go('signin', 'Password updated. Sign in with your new password.')
      }
    }, screen === 'verify' ? 'Could not verify the code. Check it or request a new one.' : 'This request could not be completed. Try again.').finally(() => {
      for (const input of form.querySelectorAll<HTMLInputElement>('input[type="password"], input[name="code"]')) input.value = ''
    })
  }

  function resend() {
    void perform(async () => {
      await auth.sendCode(email, purpose)
      setCooldown(60)
      setNotice('If a code can be sent to this address, it will arrive shortly.')
    }, 'Could not request another code. Try again shortly.')
  }

  function decide(approve: boolean) {
    if (!authorizationId) return
    void perform(async () => {
      try {
        returnToClient((await auth.decide(authorizationId, approve)).redirect_url)
      } catch (problem) {
        if (!isInvalidConsent(problem)) throw problem
        go('invalid')
      }
    }, 'Could not complete authorization. Try again.')
  }

  if (restoring) return <div className="wrap account-shell"><p role="status">Checking session…</p></div>
  if (account && !authorizationId) return <Workspace email={account.user.email} onSignedOut={onSignedOut} />
  const canSubmit = !busy
  const needsEmail = ['signin', 'signup', 'forgot'].includes(screen)
  const needsPassword = ['signin', 'signup', 'reset'].includes(screen)
  const newPassword = screen === 'signup' || screen === 'reset'
  const labels: Partial<Record<Screen, string>> = { signup: 'Create account', forgot: 'Send reset code', verify: 'Verify code', reset: 'Save new password' }

  return <div className="wrap account-shell"><section className="panel account-panel" aria-busy={busy}>
    <h1 tabIndex={-1} ref={heading}>{headings[screen]}</h1>
    {screen === 'signin' && <p>{authorizationId ? 'Sign in to review this client’s request.' : 'Manage the PostgreSQL connection your agents can use.'}</p>}
    {screen === 'signup' && <p>We’ll email you a code to verify your address.</p>}
    {screen === 'verify' && <p>Enter the 6–10 digit code sent to <strong>{email}</strong>.</p>}
    {notice && <p role="status" className="feedback">{notice}</p>}
    {error && <p role="alert" className="feedback error">{error}</p>}
    {screen === 'invalid' ? <><p>Return to your MCP client and start the connection again.</p><Link to="/connect">Open database setup →</Link></>
      : screen === 'consent' && consent ? <>
        <p>Approving allows this client to inspect tables, run read-only queries, and view or remove your saved connection.</p>
        <dl><dt>Client</dt><dd>{consent.name}</dd><dt>Signed in as</dt><dd>{account?.user.email}</dd><dt>Requested scopes</dt><dd>{consent.scope}</dd><dt>Return address</dt><dd>{consent.redirect}</dd></dl>
        <div className="actions"><button className="button primary" disabled={busy} onClick={() => decide(true)}>Approve access</button><button className="button subtle" disabled={busy} onClick={() => decide(false)}>Deny</button></div>
      </> : <>
        <form onSubmit={submit} key={screen}>
          <fieldset disabled={!canSubmit}>
            {needsEmail && <label>Email<input name="email" type="email" autoComplete="username" defaultValue={email} onChange={event => setEmail(event.target.value)} maxLength={254} required /></label>}
            {needsPassword && <label>{screen === 'reset' ? 'New password' : 'Password'}<input name="password" type="password" autoComplete={newPassword ? 'new-password' : 'current-password'} minLength={newPassword ? 8 : undefined} required /></label>}
            {newPassword && <label>Confirm password<input name="confirmation" type="password" autoComplete="new-password" required /></label>}
            {screen === 'verify' && <label>Verification code<input name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6,10}" maxLength={10} required /></label>}
            <button className="button primary" type="submit">{busy ? 'Working…' : labels[screen] ?? 'Sign in'}</button>
          </fieldset>
        </form>
        <div className="account-links">
          {screen === 'signin' && <><button disabled={busy} onClick={() => go('signup')}>Create an account</button><button disabled={busy} onClick={() => go('forgot')}>Forgot password?</button></>}
          {screen === 'verify' && <><button disabled={!canSubmit || cooldown > 0} onClick={resend}>{cooldown ? `Resend in ${cooldown}s` : 'Resend code'}</button><button disabled={busy} onClick={() => go(purpose === 'signup' ? 'signup' : 'forgot')}>Change email</button></>}
          {screen !== 'signin' && <button disabled={busy} onClick={() => go('signin')}>Back to sign in</button>}
        </div>
      </>}
  </section></div>
}
