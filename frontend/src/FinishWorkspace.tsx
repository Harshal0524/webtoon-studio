import { useEffect, useState } from 'react'
import { getFinish, removeMouth, removeSound, renderFinal, saveMouth, uploadSound } from './api'
import type { FinishOptions, FinishStatus, MouthPlacement, MouthRect, SoundAsset, SoundTrack, Storyboard } from './api'
import './finish.css'

const initial: FinishOptions = {
  use_motion: true, generate_missing_motion: false, include_dialogue: true, generate_missing_dialogue: false,
  lip_sync: 'off', lip_shots: [], interpolation: 'off', upscale: 'off', resolution: '1080p', voice_gain: 1, tracks: [],
}
function defaultTrack(asset: SoundAsset): SoundTrack {
  return { asset_id: asset.id, gain: asset.kind === 'music' ? 0.15 : 0.6, start_seconds: 0,
    shot_id: null, loop: asset.kind === 'music' }
}
function active(status: FinishStatus | null) {
  return ['queued', 'running'].includes(status?.job?.state ?? '')
}

function MouthEditor({ row, image, disabled, onSave, onRemove }: {
  row: MouthPlacement; image?: string; disabled: boolean;
  onSave: (rect: MouthRect, file?: File) => void; onRemove: () => void
}) {
  const [rect, setRect] = useState<MouthRect>(row.rect ?? { x: 0.45, y: 0.55, width: 0.1, height: 0.07 })
  const [file, setFile] = useState<File>()
  const valid = rect.x + rect.width <= 1 && rect.y + rect.height <= 1 && rect.width >= 0.005 && rect.height >= 0.005
  return <details className="mouth-editor">
    <summary>{row.shot_id} · {row.speaker} {row.rect ? '— saved' : '— needs atlas'}</summary>
    {image && <div className="mouth-canvas">
      <img src={image} alt={`Approved ${row.shot_id} keyframe`} />
      <div className="mouth-region" style={{ left: `${rect.x * 100}%`, top: `${rect.y * 100}%`,
        width: `${rect.width * 100}%`, height: `${rect.height * 100}%` }} />
    </div>}
    <div className="rectangle-inputs">
      {(Object.keys(rect) as (keyof MouthRect)[]).map(key => <label key={key}>{key} (%)
        <input type="number" min={key === 'width' || key === 'height' ? 0.5 : 0} max={100} step={0.5}
          value={Math.round(rect[key] * 1000) / 10} disabled={disabled}
          onChange={e => setRect(old => ({ ...old, [key]: Math.min(1, Math.max(0, Number(e.target.value) / 100)) }))} />
      </label>)}
    </div>
    <label>3×3 RGBA PNG (A–H, X; row-major)
      <input type="file" accept="image/png" disabled={disabled} onChange={e => setFile(e.target.files?.[0])} />
    </label>
    {row.atlas_url && <img className="mouth-atlas" src={row.atlas_url} alt="Saved mouth atlas" />}
    <div className="actions">
      <button disabled={disabled || !valid || (!file && !row.rect)} onClick={() => onSave(rect, file)}>Save mouth placement</button>
      {row.rect && <button disabled={disabled} onClick={onRemove}>Remove</button>}
    </div>
  </details>
}

export default function FinishWorkspace({ runId, storyboard }: { runId: string; storyboard: Storyboard }) {
  const [status, setStatus] = useState<FinishStatus | null>(null)
  const [options, setOptions] = useState<FinishOptions>(initial)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [soundKind, setSoundKind] = useState<'music' | 'sfx'>('music')
  const [sound, setSound] = useState<File>()
  const running = active(status)
  const disabled = running || !!busy

  useEffect(() => {
    let alive = true
    getFinish(runId).then(value => {
      if (!alive) return
      setStatus(value)
      setOptions(value.latest?.options ?? { ...initial, include_dialogue: value.dialogue_ready || value.voice_tools.voice.configured,
        generate_missing_dialogue: !value.dialogue_ready && value.voice_tools.voice.configured,
        tracks: value.audio.map(defaultTrack) })
    }).catch(err => { if (alive) setError((err as Error).message) })
    return () => { alive = false }
  }, [runId])

  useEffect(() => {
    if (!running) return
    let alive = true
    const id = window.setInterval(() => {
      getFinish(runId).then(value => { if (alive) setStatus(value) })
        .catch(err => { if (alive) setError((err as Error).message) })
    }, 2000)
    return () => { alive = false; window.clearInterval(id) }
  }, [runId, running])

  function update(change: Partial<FinishOptions>) { setOptions(old => ({ ...old, ...change })) }
  function trackChange(asset: SoundAsset, change: Partial<SoundTrack>) {
    setOptions(old => {
      const track = old.tracks.find(t => t.asset_id === asset.id) ?? defaultTrack(asset)
      return { ...old, tracks: [...old.tracks.filter(t => t.asset_id !== asset.id), { ...track, ...change }] }
    })
  }
  async function perform(label: string, task: () => Promise<FinishStatus>, addedAudio = false) {
    setBusy(label); setError('')
    try {
      const value = await task()
      if (addedAudio) {
        const previous = new Set(status?.audio.map(a => a.id))
        setOptions(old => ({ ...old, tracks: [...old.tracks, ...value.audio.filter(a => !previous.has(a.id)).map(defaultTrack)] }))
      }
      setStatus(value)
      setOptions(old => ({ ...old, tracks: old.tracks.filter(t => value.audio.some(a => a.id === t.asset_id)) }))
    } catch (err) { setError((err as Error).message) }
    finally { setBusy('') }
  }
  const rows = status?.placements ?? []
  const speakingShots = [...new Set(rows.map(row => row.shot_id))]
  function lipEligible(shotId: string) {
    const speakers = rows.filter(row => row.shot_id === shotId)
    return options.lip_sync === 'sprites' ? speakers.every(row => row.rect) : speakers.length === 1
  }
  const readyLip = options.lip_sync === 'off' || (options.include_dialogue && options.lip_shots.length > 0 &&
    options.lip_shots.every(lipEligible))
  const readyVoice = !options.include_dialogue || !status?.dialogue_lines || status.dialogue_ready ||
    (options.generate_missing_dialogue && status.voice_tools.voice.configured)
  const canRender = !!status?.ffmpeg_available && readyLip && readyVoice &&
    (options.lip_sync !== 'musetalk' || status.musetalk.configured) &&
    (options.lip_sync !== 'sprites' || status.cues_ready || status.voice_tools.mouth_cues.configured) &&
    (options.interpolation !== 'rife' || status.rife.configured) &&
    (options.upscale !== 'realesrgan' || status.realesrgan.configured) &&
    (!options.generate_missing_motion || (options.use_motion && status.motion_engine.configured))
  return <section className="card finish-workspace">
    <div className="actions">
      <h2>Final episode export</h2>
      <button disabled={!!busy} onClick={() => perform('Checking finishing tools…', () => getFinish(runId))}>Refresh status</button>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {busy && <p className="loading" role="status">{busy}</p>}
    {!status && !error && <p role="status">Checking export tools…</p>}
    {status && <>
      <div className="finish-readiness">
        <span>FFmpeg: {status.ffmpeg_available ? 'ready' : 'missing'}</span>
        <span>Dialogue: {status.dialogue_ready ? 'ready' : status.dialogue_lines ? 'not generated' : 'no lines'}</span>
        <span>Motion: {status.motion_shots}/{status.shot_count} shots</span>
      </div>
      <fieldset disabled={disabled}>
        <legend>Sources and output</legend>
        <label><input type="checkbox" checked={options.use_motion} onChange={e => update({ use_motion: e.target.checked, generate_missing_motion: e.target.checked && options.generate_missing_motion })}/> Use generated motion</label>
        <label><input type="checkbox" checked={options.generate_missing_motion} disabled={!options.use_motion || !status.motion_engine.configured}
          onChange={e => update({ generate_missing_motion: e.target.checked })}/> Generate missing motion clips (may take a long time)</label>
        <label><input type="checkbox" checked={options.include_dialogue} onChange={e => update({ include_dialogue: e.target.checked,
          ...(e.target.checked ? {} : { lip_sync: 'off', lip_shots: [] }) })}/> Include approved dialogue</label>
        {status.dialogue_lines > 0 && !status.dialogue_ready && <label><input type="checkbox" checked={options.generate_missing_dialogue}
          disabled={!options.include_dialogue || !status.voice_tools.voice.configured} onChange={e => update({ generate_missing_dialogue: e.target.checked })}/> Generate missing voice audio</label>}
        <label>Dialogue gain {options.voice_gain.toFixed(2)} <input type="range" min={0} max={2} step={0.05} value={options.voice_gain} onChange={e => update({ voice_gain: Number(e.target.value) })}/></label>
        <div className="finish-grid">
          <label>Resolution <select value={options.resolution} onChange={e => update({ resolution: e.target.value as FinishOptions['resolution'], upscale: e.target.value === 'preview' ? 'off' : options.upscale })}>
            <option value="1080p">1920×1080</option><option value="preview">1024×576</option>
          </select></label>
          <label>Frame rate <select value={options.interpolation} onChange={e => update({ interpolation: e.target.value as FinishOptions['interpolation'] })}>
            <option value="off">24 fps</option><option value="duplicate">48 fps (frame duplication)</option>
            <option value="rife" disabled={!status.rife.configured}>48 fps (RIFE interpolation)</option>
          </select></label>
          <label>Upscaler <select value={options.upscale} onChange={e => update({ upscale: e.target.value as FinishOptions['upscale'] })}>
            <option value="off">Lanczos resize</option><option value="realesrgan" disabled={!status.realesrgan.configured || options.resolution !== '1080p'}>Real-ESRGAN anime 2×</option>
          </select></label>
        </div>
        <details><summary>Optional model readiness</summary>
          <p>RIFE: {status.rife.message}</p><p>Real-ESRGAN: {status.realesrgan.message}</p>
          <p>MuseTalk: {status.musetalk.message}</p><p>Voice: {status.voice_tools.voice.message}</p><p>Rhubarb: {status.voice_tools.mouth_cues.message}</p>
        </details>
      </fieldset>
      {speakingShots.length > 0 && <fieldset disabled={disabled}>
        <legend>Visual lip-sync</legend>
        <label>Engine <select value={options.lip_sync} disabled={!options.include_dialogue} onChange={e => update({ lip_sync: e.target.value as FinishOptions['lip_sync'], lip_shots: [] })}>
          <option value="off">None</option><option value="sprites">Rhubarb + mouth sprite atlas (fixed keyframe)</option>
          <option value="musetalk" disabled={!status.musetalk.configured}>MuseTalk 1.5 (single visible speaker)</option>
        </select></label>
        {options.lip_sync === 'sprites' && <>
          <p className="muted">Upload a 3×3 transparent mouth atlas per speaker and align the rectangle. Selected shots use the approved still instead of camera or generated motion.</p>
          {rows.map(row => <MouthEditor key={row.id + String(!!row.rect)} row={row} image={storyboard.shots.find(s => s.shot_id === row.shot_id)?.keyframe_url}
            disabled={disabled} onSave={(rect, file) => perform('Saving mouth atlas…', () => saveMouth(runId, row.id, rect, file))}
            onRemove={() => perform('Removing mouth atlas…', () => removeMouth(runId, row.id))}/>)}
        </>}
        {options.lip_sync === 'musetalk' && <p className="muted">Select only shots with one clearly visible speaking face. Anime face detection and identity preservation vary; review every result.</p>}
        {options.lip_sync !== 'off' && <div className="finish-grid">
          {speakingShots.map(shotId => <label key={shotId}><input type="checkbox" checked={options.lip_shots.includes(shotId)} disabled={!lipEligible(shotId)}
            onChange={e => update({ lip_shots: e.target.checked ? [...options.lip_shots, shotId] : options.lip_shots.filter(id => id !== shotId) })}/>
            {shotId} · {rows.filter(r => r.shot_id === shotId).map(r => r.speaker).join(', ')}</label>)}
        </div>}
        <p className="muted">Only selected shots are lip-synced. Unselected shots retain their existing animation.</p>
      </fieldset>}
      <fieldset disabled={disabled}>
        <legend>Soundtrack and effects</legend>
        <div className="actions">
          <select aria-label="Audio kind" value={soundKind} onChange={e => setSoundKind(e.target.value as 'music' | 'sfx')}>
            <option value="music">Background music</option><option value="sfx">Sound effect</option>
          </select>
          <input type="file" aria-label="Audio file" accept="audio/*,.wav,.mp3,.flac,.ogg,.m4a,.aac,.opus" onChange={e => setSound(e.target.files?.[0])}/>
          <button disabled={!sound} onClick={() => { if (sound) void perform('Importing audio…', () => uploadSound(runId, sound, soundKind), true) }}>Import audio</button>
        </div>
        <p className="muted">Use original or authorized local recordings. Set effects relative to a shot, or place audio at an absolute episode time.</p>
        {status.audio.map(asset => {
          const included = options.tracks.find(t => t.asset_id === asset.id)
          const track = included ?? defaultTrack(asset)
          return <article className="sound-row" key={asset.id}>
            <div className="actions"><label><input type="checkbox" checked={!!included} onChange={e => e.target.checked ? trackChange(asset, {}) : update({ tracks: options.tracks.filter(t => t.asset_id !== asset.id) })}/>{asset.name} · {asset.kind} · {asset.duration_seconds.toFixed(2)}s</label>
              <button onClick={() => perform('Removing audio…', () => removeSound(runId, asset.id))}>Remove</button></div>
            <audio controls preload="none" src={asset.url}/>
            {included && <div className="finish-grid">
              <label>Position <select value={track.shot_id ?? ''} onChange={e => trackChange(asset, { shot_id: e.target.value || null })}>
                <option value="">Episode time</option>{storyboard.shots.map(shot => <option key={shot.shot_id} value={shot.shot_id}>{shot.shot_id}</option>)}
              </select></label>
              <label>Offset (s) <input type="number" min={0} max={600} step={0.1} value={track.start_seconds} onChange={e => trackChange(asset, { start_seconds: Number(e.target.value) })}/></label>
              <label>Gain {track.gain.toFixed(2)} <input type="range" min={0} max={2} step={0.05} value={track.gain} onChange={e => trackChange(asset, { gain: Number(e.target.value) })}/></label>
              {asset.kind === 'music' && <label><input type="checkbox" checked={track.loop} onChange={e => trackChange(asset, { loop: e.target.checked })}/> Loop music</label>}
            </div>}
          </article>
        })}
      </fieldset>
      <div className="actions">
        <button className="approve" disabled={disabled || !canRender} onClick={() => perform('Queueing final export…', () => renderFinal(runId, options))}>Render final episode</button>
        {!canRender && <span className="muted">Complete the selected engine/voice/shot requirements first.</span>}
      </div>
      {status.job && <div className={status.job.state === 'failed' ? 'error' : 'finish-job'} role="status">
        <strong>{status.job.state}: {status.job.message}</strong>
        {running && <progress max={Math.max(status.job.total, 1)} value={status.job.completed}/>}
        {running && <p className="muted">Export continues on the local backend if you close this page. Keep the backend running.</p>}
      </div>}
      {status.latest && <div className="preview-video">
        <h3>Latest exported episode</h3>
        <video controls playsInline preload="metadata" src={status.latest.video_url}/>
        <p className="muted">{status.latest.width}×{status.latest.height} · {status.latest.fps} fps · {status.latest.duration_seconds}s · {status.latest.lip_synced_shots}/{status.latest.speaking_shots} speaking shots processed for lip sync</p>
        <div className="actions">
          <a href={status.latest.video_url} download>Download MP4</a>
          <a href={status.latest.audio_url} download>Download mixed WAV</a>
          {status.latest.subtitles_url && <a href={status.latest.subtitles_url} download>Download subtitles</a>}
          <a href={status.latest.report_url} download>Download render report</a>
        </div>
      </div>}
    </>}
  </section>
}
