import { useEffect, useState } from 'react'
import { getVisualEngines } from './api'
import type { VisualEngineStatus } from './api'

export default function VisualEngines() {
  const [status, setStatus] = useState<VisualEngineStatus | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function check() {
    setBusy(true)
    setError('')
    try {
      setStatus(await getVisualEngines())
    } catch (err) {
      setStatus(null)
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => { void check() }, [])

  return <section className="card">
    <div className="actions">
      <h2>Visual engines</h2>
      <button disabled={busy} onClick={check}>{busy ? 'Checking…' : 'Check models'}</button>
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {status && <>
      <p><strong>Image:</strong> {status.image.checkpoint} · {status.image.reference === 'ipadapter' ? 'IP-Adapter conditioning' : 'img2img references'} · {status.image.ready ? 'Models detected' : 'Setup needed'}</p>
      <p><strong>Motion:</strong> {status.video.message} {status.video.ready && 'Models detected.'}</p>
      {[...new Set([...status.image.issues, ...status.video.issues])].map(issue => <p key={issue} className="error">{issue}</p>)}
      <p className="muted">Checks installed nodes and model filenames, not available VRAM or render quality. See docs/visual-engines.md for setup.</p>
    </>}
  </section>
}
