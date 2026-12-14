import { lazy, Suspense, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Route, Routes, useLocation } from 'react-router-dom'
import { Landing } from './product'
import './styles.css'

const Account = lazy(() => import('./account'))

function App() {
  const { pathname, hash } = useLocation()
  useEffect(() => {
    if (hash === '#agent' || hash === '#demo') {
      document.getElementById(hash.slice(1))?.scrollIntoView()
    } else {
      window.scrollTo(0, 0)
    }
  }, [pathname, hash])

  return <>
    <a className="skip" href="#main-content">Skip to content</a>
    <header className="top"><div className="wrap nav">
      <Link className="brand" to="/" aria-label="Secure Database home"><span className="mark" aria-hidden="true">▰<br />▰</span>Secure Database</Link>
      <nav aria-label="Main navigation"><Link className="nav-guide" to="/#agent">Connect your agent</Link><Link className="button subtle" to="/signin">Sign in</Link></nav>
    </div></header>
    <main id="main-content" tabIndex={-1}>
      <Suspense fallback={<div className="wrap account-shell"><p role="status">Loading account…</p></div>}>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/signin" element={<Account />} />
          <Route path="/signup" element={<Account />} />
          <Route path="/connect" element={<Account />} />
          <Route path="/oauth/consent" element={<Account />} />
          <Route path="*" element={<div className="wrap account-shell"><h1>Page not found</h1><Link to="/">Back to Secure Database</Link></div>} />
        </Routes>
      </Suspense>
    </main>
    <footer className="foot"><div className="wrap foot-inner"><span>Secure Database</span><Link to="/#agent">MCP setup guide ↑</Link></div></footer>
  </>
}

createRoot(document.getElementById('root')!).render(<BrowserRouter><App /></BrowserRouter>)
