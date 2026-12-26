import { useEffect, useState } from 'react'
import { buildPreview, generateMotion, getAnimation } from './api'
import type { AnimationStatus, Storyboard } from './api'

export default function AnimationWorkspace({ runId, storyboard }: { runId: string; storyboard: Storyboard }) {
  const [status, setStatus] = useState<AnimationStatus | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [useMotion, setUseMotion] = useState(true)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let alive = true
    getAnimation(runId).then(value => { if (alive) setStatus(value) })
      .catch(err => { if (alive) setError((err as Error).message) })
    return () => { alive = false }
  }, [runId])

  async function run(label: string, task: () => Promise<AnimationStatus>) {
    setBusy(label)
    setError('')
    try {
      setStatus(await task())
      setRevision(value => value + 1)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy('')
    }
  }

  const motionCount = Object.keys(status?.motion_urls ?? {}).length
  return <section className="card animation-workspace">
    <h2>2D animation</h2>
    <p className="muted">Generate individual shots with your local image-to-video workflow, or assemble approved stills into a lightweight camera-motion animatic. The animatic does not animate character limbs or faces.</p>
    {error && <div className="error" role="alert">{error}</div>}
    {busy && <div className="loading" role="status">{busy}</div>}
    {!status && !error && <p role="status">Checking render tools…</p>}
    <div className="actions">
      <button disabled={!!busy} onClick={() => run('Checking tools…', () => getAnimation(runId))}>Refresh media status</button>
      {status && <span className="muted">{motionCount}/{storyboard.total_shots} generated motion clips</span>}
    </div>
    {status && <>
      {!status.ffmpeg_available && <p className="error">Install FFmpeg on your PC: <code>sudo pacman -S ffmpeg</code></p>}
      <p className="muted">Image-to-video: {status.video_workflow.message}</p>
      <div className="animation-shots">
        {storyboard.shots.map(shot => {
          const motion = status.motion_urls[shot.shot_id]
          return <article className="animation-shot" key={shot.shot_id}>
            <h3>{shot.shot_id} · {shot.duration_seconds}s</h3>
            {motion ? <video controls playsInline preload="metadata" src={`${motion}?v=${revision}`} /> : shot.keyframe_url && <img src={shot.keyframe_url} alt={`Still for ${shot.shot_id}`} loading="lazy" />}
            <p className="muted">{motion ? 'Generated motion clip' : 'Approved still'} · {shot.camera_movement}</p>
            <button disabled={!!busy || !status.ffmpeg_available || !status.video_workflow.configured}
              onClick={() => run(`Generating motion for ${shot.shot_id}…`, () => generateMotion(runId, shot.shot_id, !!motion))}>{motion ? 'Regenerate motion' : 'Generate motion'}</button>
          </article>
        })}
      </div>
      <div className="actions">
        <label><input type="checkbox" checked={useMotion} disabled={!!busy} onChange={e => setUseMotion(e.target.checked)}/> Use generated motion clips where available</label>
        <button className="approve" disabled={!!busy || !status.ffmpeg_available} onClick={() => run('Rendering silent MP4 preview…', () => buildPreview(runId, useMotion))}>Build preview</button>
      </div>
      {status.preview_url && <div className="preview-video">
        <h3>Rendered preview</h3>
        <video controls playsInline preload="metadata" src={`${status.preview_url}?v=${revision}`} />
        <p className="muted">{status.preview?.duration_seconds ?? '?'} seconds · {status.preview?.generated_shots ?? 0} generated motion shots · silent MP4. Short generated clips are held at their last frame to match the storyboard.</p>
        <a href={status.preview_url} download={`${runId}-preview.mp4`}>Download MP4</a>
      </div>}
    </>}
  </section>
}
