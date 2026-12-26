import { useEffect, useState } from 'react'
import { buildDubbedPreview, generateDialogue, generateMouthCues, getDialogue, saveVoiceCast } from './api'
import type { DialogueStatus, VoiceAssignment } from './api'
import './dialogue.css'

export default function DialogueWorkspace({ runId, series }: { runId: string; series?: string }) {
  const [status, setStatus] = useState<DialogueStatus | null>(null)
  const [cast, setCast] = useState<VoiceAssignment[]>([])
  const [rememberSeries, setRememberSeries] = useState(!!series)
  const [useMotion, setUseMotion] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [revision, setRevision] = useState(0)
  const [saved, setSaved] = useState(false)
  const dirty = JSON.stringify(cast) !== JSON.stringify(status?.cast ?? [])

  function accept(value: DialogueStatus) {
    setStatus(value)
    setCast(value.cast)
    setRevision(v => v + 1)
  }

  useEffect(() => {
    let alive = true
    getDialogue(runId).then(value => { if (alive) accept(value) })
      .catch(err => { if (alive) setError((err as Error).message) })
    return () => { alive = false }
  }, [runId])

  async function perform(label: string, task: () => Promise<DialogueStatus>) {
    setBusy(label)
    setError('')
    setSaved(false)
    try {
      accept(await task())
      setSaved(label === 'Saving voice cast…')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy('')
    }
  }

  function edit(index: number, change: Partial<VoiceAssignment>) {
    setCast(old => old.map((value, i) => i === index ? { ...value, ...change } : value))
    setSaved(false)
  }

  const media = (url: string) => `${url}?v=${revision}`
  return <section className="card dialogue-workspace">
    <div className="actions">
      <h2>Dialogue &amp; voice</h2>
      <button disabled={!!busy} onClick={() => perform('Checking dialogue engines…', () => getDialogue(runId))}>Refresh status</button>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {busy && <p className="loading" role="status">{busy}</p>}
    {!status && !error && <p role="status">Checking voice tools…</p>}
    {status && status.line_count === 0 && <p className="muted">No dialogue in this storyboard. Use the silent animation preview.</p>}
    {status && status.line_count > 0 && <>
      <p className="muted">Kokoro: {status.voice.message}. Rhubarb: {status.mouth_cues.message}.</p>
      <p>{status.line_count} dialogue lines · {cast.length} speakers</p>
      <div className="voice-cast">
        {cast.map((item, index) => <div className="voice-row" key={item.speaker}>
          <strong>{item.speaker}</strong>
          <label>Voice
            <select value={item.voice} disabled={!!busy} onChange={e => edit(index, { voice: e.target.value })}>
              {status.voices.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
            </select>
          </label>
          <label>Speed: {item.speed.toFixed(2)}×
            <input type="range" min={0.75} max={1.3} step={0.05} value={item.speed} disabled={!!busy}
              onChange={e => edit(index, { speed: Number(e.target.value) })} />
          </label>
        </div>)}
      </div>
      <div className="actions">
        {series && <label><input type="checkbox" checked={rememberSeries} disabled={!!busy}
          onChange={e => setRememberSeries(e.target.checked)} /> Remember voices for this series</label>}
        <button disabled={!!busy} onClick={() => perform('Saving voice cast…', () => saveVoiceCast(runId, cast, rememberSeries))}>Save voice cast</button>
        <button className="approve" disabled={!!busy || dirty || !status.voice.configured}
          onClick={() => perform('Generating dialogue audio…', () => generateDialogue(runId, !!status.timeline))}>
          {status.timeline ? 'Regenerate dialogue' : 'Generate dialogue'}
        </button>
      </div>
      {dirty && <p className="muted">Save the updated cast before generating or using its dialogue.</p>}
      {saved && <p className="muted" role="status">Voice cast saved.</p>}
      {!dirty && status.timeline && <>
        <div className="dialogue-summary">
          <strong>Dialogue timeline · {status.timeline.duration_seconds}s</strong>
          <p className="muted">Original storyboard: {status.timeline.original_seconds}s · {status.timeline.extended_shots} shots extended to fit speech.</p>
          {status.timeline.extended_shots > 0 && <p className="muted">{status.timeline.shots.filter(shot => shot.duration_seconds > shot.original_seconds).map(shot => `${shot.shot_id}: ${shot.original_seconds}s → ${shot.duration_seconds}s`).join(' · ')}</p>}
          {status.audio_url && <audio controls preload="metadata" src={media(status.audio_url)} />}
          <div className="actions">
            {status.audio_url && <a href={status.audio_url} download>Download dialogue WAV</a>}
            {status.subtitles_url && <a href={status.subtitles_url} download>Download subtitles (SRT)</a>}
          </div>
          <details>
            <summary>Review {status.timeline.lines.length} voice lines</summary>
            <div className="voice-lines">
              {status.timeline.lines.map(line => <article className="voice-line" key={line.line_id}>
                <strong>{line.speaker} · {line.shot_id}</strong>
                <p>{line.text}</p>
                <span className="muted">{line.start_seconds.toFixed(2)}–{line.end_seconds.toFixed(2)}s</span>
                <audio controls preload="none" src={media(line.audio_url)} />
              </article>)}
            </div>
          </details>
        </div>
        <div className="actions">
          <button disabled={!!busy || !status.mouth_cues.configured}
            onClick={() => perform('Analyzing speech for mouth cues…', () => generateMouthCues(runId))}>
            {status.cues_url ? 'Regenerate mouth cues' : 'Generate mouth cues'}
          </button>
          {status.cues_url && <a href={status.cues_url} download>Download mouth-cue JSON</a>}
        </div>
        <p className="muted">Mouth cues contain real audio timings for 2D mouth shapes. The video is not yet lip-synced; it needs character mouth artwork and tracking.</p>
        <div className="actions">
          <label><input type="checkbox" checked={useMotion} disabled={!!busy} onChange={e => setUseMotion(e.target.checked)}/> Use generated motion clips</label>
          <button className="approve" disabled={!!busy || !status.ffmpeg_available}
            onClick={() => perform('Rendering dubbed preview…', () => buildDubbedPreview(runId, useMotion))}>Build dubbed preview</button>
        </div>
        {status.dubbed_url && <div className="preview-video">
          <h3>Dubbed preview</h3>
          <video controls playsInline preload="metadata" src={media(status.dubbed_url)} />
          <a href={status.dubbed_url} download>Download dubbed MP4</a>
        </div>}
      </>}
    </>}
  </section>
}
