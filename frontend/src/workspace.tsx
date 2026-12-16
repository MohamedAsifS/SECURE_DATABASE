import { type FormEvent, useEffect, useState } from 'react'
import { auth, connectionRequest, type Connection, SessionEnded } from './auth'
import { AgentGuide } from './product'

export function Workspace({ email, onSignedOut }: { email: string; onSignedOut: () => void }) {
  const [connection, setConnection] = useState<Connection | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [attempt, retry] = useState(0)
  const [editing, setEditing] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    setLoaded(false)
    setError('')
    connectionRequest('GET', controller.signal).then(result => {
      if (controller.signal.aborted) return
      setConnection(result.connected ? result : null)
      if (!result.connected && result.requires_reconnect) {
        setNotice('This deployment could not read your saved connection. Re-enter your database details to reconnect.')
      }
      setLoaded(true)
    }).catch(problem => {
      if (controller.signal.aborted) return
      if (problem instanceof SessionEnded) onSignedOut()
      else setError('Could not load your connection. Check that the service is available and retry.')
    })
    return () => controller.abort()
  }, [attempt, onSignedOut])

  async function perform(work: () => Promise<void>, fallback: string) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try { await work() } catch (problem) {
      if (problem instanceof SessionEnded) onSignedOut()
      else setError(fallback)
    } finally { setBusy(false) }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    void perform(async () => {
      try {
        const result = await connectionRequest('PUT', undefined, {
          ...Object.fromEntries(values), host: String(values.get('host')).trim(), port: Number(values.get('port'))
        })
        if (!result.connected) throw new Error('Connection was not saved')
        setConnection(result)
        setEditing(false)
        setNotice('Connection saved. You can now ask your agent to list tables.')
      } finally {
        const password = form.elements.namedItem('password') as HTMLInputElement
        password.value = ''
      }
    }, 'Could not save the connection. Check the hostname, credentials, and TLS setting.')
  }

  function remove() {
    void perform(async () => {
      await connectionRequest('DELETE')
      setConnection(null)
      setRemoving(false)
      setNotice('Connection removed from your MCP clients.')
    }, 'Could not remove the connection. Try again.')
  }

  function logout() {
    void perform(async () => {
      await auth.logout()
      onSignedOut()
    }, 'Could not sign out. Try again.')
  }

  return <>
    <section className="wrap workspace">
      <div className="workspace-head"><div><h1>Your workspace</h1><p>Signed in as <strong>{email}</strong></p></div><button className="button subtle" disabled={busy} onClick={logout}>Sign out</button></div>
      <div className="panel connection-panel" aria-busy={busy || (!loaded && !error)}>
        <h2>PostgreSQL connection</h2>
        {error && <p role="alert" className="feedback error">{error}</p>}
        {notice && <p role="status" className="feedback">{notice}</p>}
        {!loaded && (error ? <button className="button subtle" onClick={() => retry(n => n + 1)}>Retry</button> : <p role="status">Loading connection…</p>)}
        {loaded && <>
          <p><strong>{connection ? 'Connected' : 'No database connected'}</strong>{connection && <> · {connection.database_name} at {connection.host}</>}</p>
          {connection && !editing && !removing && <div className="actions"><button className="button subtle" disabled={busy} onClick={() => setEditing(true)}>Replace connection</button><button className="button subtle" disabled={busy} onClick={() => setRemoving(true)}>Disconnect</button></div>}
          {removing && <div className="confirm"><p>Remove this saved connection from all of your MCP clients?</p><div className="actions"><button className="button primary" disabled={busy} onClick={remove}>Remove connection</button><button className="button subtle" disabled={busy} onClick={() => setRemoving(false)}>Cancel</button></div></div>}
          {(!connection || editing) && <form onSubmit={save}>
            <p className="muted">Use a public PostgreSQL host with TLS and a dedicated read-only user.</p>
            <fieldset disabled={busy}>
              <div className="host-input"><label>Hostname<input name="host" defaultValue={connection?.host} maxLength={255} autoCapitalize="none" spellCheck={false} required /></label><label>Port<input name="port" type="number" min="1" max="65535" defaultValue={connection?.port ?? 5432} required /></label></div>
              <label>Database name<input name="database_name" defaultValue={connection?.database_name} maxLength={255} required /></label>
              <label>Read-only username<input name="username" defaultValue={connection?.username} maxLength={255} required /></label>
              <label>Database password<input name="password" type="password" autoComplete="off" maxLength={1024} required /></label>
              <label>TLS<select name="ssl_mode" defaultValue={connection?.ssl_mode === 'verify-full' ? 'verify-full' : 'require'}><option value="require">Require encryption</option><option value="verify-full">Verify certificate and hostname</option></select></label>
              <div className="actions"><button className="button primary" type="submit">{busy ? 'Saving…' : connection ? 'Save replacement' : 'Save connection'}</button>{editing && <button className="button subtle" type="button" onClick={() => setEditing(false)}>Cancel</button>}</div>
            </fieldset>
          </form>}
        </>}
      </div>
    </section>
    <AgentGuide />
  </>
}
