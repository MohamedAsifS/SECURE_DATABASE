import { useState } from 'react'
import { Link } from 'react-router-dom'
import { mcpEndpoint } from './config'

const clients = [
  { name: 'ChatGPT', docs: 'https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt', steps: [
    'Open the custom MCP creation flow in ChatGPT. In workspaces using the legacy flow, open Settings → Apps → Create. Access depends on your plan and workspace permissions.',
    'Name it Secure Database, paste the HTTPS endpoint, and select OAuth. Complete sign-in and consent, then scan tools or create the plugin as prompted.',
    'Enable Secure Database in a conversation where the app is available.'
  ] },
  { name: 'Claude', docs: 'https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp', steps: [
    'Open Customize → Connectors → Add → Add custom connector. In a managed workspace an owner may need to add it under Organization settings first.',
    'Name it Secure Database and paste the endpoint. Choose OAuth sign-in and automatic registration if the connector asks how to register the client.',
    'Connect the connector and enable it in your conversation.'
  ] },
  { name: 'Cursor', docs: 'https://cursor.com/guides/coding-agent-mcp', steps: [
    'Add the configuration below to your project’s .cursor/mcp.json or your global ~/.cursor/mcp.json. Merge the entry with any servers already configured.',
    'Open MCP settings, enable Secure Database, and complete the OAuth prompt.',
    'Use Agent mode and confirm Secure Database tools are available.'
  ] },
  { name: 'Other clients', docs: undefined, steps: [
    'Open your agent’s MCP settings and add a remote server that supports Streamable HTTP and OAuth.',
    'Paste the endpoint exactly as shown, including /mcp. Sign in in the browser and review the requested access.',
    'Return to the agent and enable the Secure Database tools.'
  ] }
]

export function CopyBlock({ value, label }: { value: string; label: string }) {
  const [message, setMessage] = useState('')
  async function copy() {
    setMessage('')
    try {
      await navigator.clipboard.writeText(value)
      setMessage('Copied.')
    } catch {
      setMessage('Select and copy the text manually.')
    }
  }
  return <div className="copy-block"><div><pre tabIndex={0}><code>{value}</code></pre><button className="button subtle" onClick={() => void copy()}>Copy {label}</button></div><span className="copy-status" role="status">{message}</span></div>
}

export function AgentGuide() {
  const [selected, select] = useState(0)
  const client = clients[selected]
  return <section className="agent wrap" id="agent" aria-labelledby="agent-heading">
    <div className="section-intro"><h2 id="agent-heading">Connect your agent</h2><p>Use the URL below in your client’s MCP settings. Sign in when it opens Secure Database and review the requested access.</p></div>
    <CopyBlock value={mcpEndpoint} label="URL" />
    <div className="client-options" role="group" aria-label="Choose your agent">
      {clients.map(({ name }, index) => <button className="client-option" key={name} aria-pressed={index === selected} onClick={() => select(index)}>{name}</button>)}
    </div>
    <div className="client-panel" aria-label={`${client.name} setup`}>
      <ol>{client.steps.map(step => <li key={step}>{step}</li>)}</ol>
      {selected === 2 && <CopyBlock label="JSON" value={JSON.stringify({ mcpServers: { 'secure-database': { url: mcpEndpoint } } }, null, 2)} />}
      {client.docs && <a href={client.docs} target="_blank" rel="noreferrer">Official {client.name} setup guide ↗</a>}
    </div>
    <div className="after-connect">
      <div><h3>Save your PostgreSQL connection</h3><p>Ask the agent to call <code>connect_database</code> and open the link it returns. Enter the credentials for a dedicated read-only role in that form.</p><Link to="/connect">Open connection workspace →</Link></div>
      <div><h3>Try your first prompt</h3><CopyBlock label="prompt" value="List the tables I can access and describe one of them." /><p>If the tools are missing, check that the connector is enabled. If a session expires, reconnect from the client.</p></div>
    </div>
  </section>
}

function ProductPreview() {
  return <figure className="preview" id="demo" aria-labelledby="demo-caption">
    <figcaption id="demo-caption"><span><i aria-hidden="true" /> Secure Database</span><span className="demo-label">Sample workspace</span></figcaption>
    <div className="preview-grid">
      <aside aria-label="Sample tables"><span>PUBLIC · TABLES</span><ul><li>customers</li><li className="current">orders</li><li>products</li></ul></aside>
      <div className="sample"><p className="prompt">How many orders did we ship last week?</p><p className="sample-action">READ-ONLY QUERY</p><div className="table-scroll"><table><thead><tr><th>Period</th><th>Orders shipped</th></tr></thead><tbody><tr><td>Last week</td><td>128</td></tr></tbody></table></div><p className="sample-result">128 orders shipped last week.</p></div>
    </div>
  </figure>
}

export function Landing() {
  return <>
    <section className="hero wrap">
      <div className="hero-copy"><h1>Explore PostgreSQL<br className="wide-break" /> from your agent<span>.</span></h1><p>Ask a question, inspect tables and relationships, and run read-only queries from the MCP client you already use.</p><div className="actions"><Link to="/signup" className="button primary">Get started <span aria-hidden="true">↗</span></Link><Link className="button subtle" to="/#agent">Connect your agent</Link></div></div>
      <ProductPreview />
    </section>
    <section className="product-steps wrap" aria-label="Getting started">
      <div><span>01</span><h2>Connect PostgreSQL</h2><p>Save one database connection using a dedicated read-only role.</p></div>
      <div><span>02</span><h2>Authorize your agent</h2><p>Add the remote MCP endpoint and approve access in your browser.</p></div>
      <div><span>03</span><h2>Ask a question</h2><p>Check a schema, follow a relationship, or query rows from a conversation.</p></div>
    </section>
    <AgentGuide />
  </>
}
