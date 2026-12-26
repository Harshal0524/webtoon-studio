import AnimationWorkspace from "./AnimationWorkspace"
import DialogueWorkspace from "./DialogueWorkspace"
import FinishWorkspace from "./FinishWorkspace"
import VisualEngines from "./VisualEngines"
import Memory from "./Memory"
import { useEffect, useState } from 'react'

import {
  startProduction,
  getProduction,
  reviewProduction,
  replaceReference,
  replaceKeyframe,
  getApprovedDesigns,
} from './api'

import type { Production, ApprovedDesign } from './api'

function App() {
  const [memory, setMemory] = useState(false)
  const [files, setFiles] = useState<File[]>([])
  const [series, setSeries] = useState(localStorage.getItem('productionSeries') || '')
  const [production, setProduction] =
    useState<Production | null>(null)

  const [runId, setRunId] = useState(
    localStorage.getItem('lastRunId') || ''
  )

  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [mediaRevision, setMediaRevision] = useState(0)
  const [designOptions, setDesignOptions] = useState<Record<string, ApprovedDesign[]>>({})
  const [selectedDesigns, setSelectedDesigns] = useState<Record<string, string>>({})
  const [designError, setDesignError] = useState('')
  const pendingCharacterRun = production?.status === 'awaiting_character_review' ? production.run_id : ''
  useEffect(() => {
    let alive = true
    setDesignOptions({}); setSelectedDesigns({}); setDesignError('')
    if (pendingCharacterRun) {
      getApprovedDesigns(pendingCharacterRun).then(options => { if (alive) setDesignOptions(options) })
        .catch(err => { if (alive) setDesignError((err as Error).message) })
    }
    return () => { alive = false }
  }, [pendingCharacterRun])

  function fresh(url: string) { return `${url}?v=${mediaRevision}` }
  async function replaceMedia(file: File | undefined, action: (file: File) => Promise<unknown>) {
    if (!file) return
    setBusy('Replacing review image…'); setError('')
    try { await action(file); setMediaRevision(value => value + 1) }
    catch (err) { setError((err as Error).message) }
    finally { setBusy('') }
  }

  function moveFile(index: number, direction: number) {
    const next = [...files]
    const target = index + direction

    if (target < 0 || target >= next.length) return

    ;[next[index], next[target]] = [next[target], next[index]]

    setFiles(next)
  }

  async function handleStart() {
    if (files.length < 1 || files.length > 4) {
      setError('Select between 1 and 4 panels.')
      return
    }

    setBusy('Analyzing panels and generating screenplay...')
    setError('')
    setProduction(null)

    try {
      const result = await startProduction(files, series)
      localStorage.setItem('productionSeries', series.trim())

      setProduction(result)
      setRunId(result.run_id)

      localStorage.setItem('lastRunId', result.run_id)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy('')
    }
  }

  async function handleLoad() {
    setBusy('Loading production...')
    setError('')

    try {
      const result = await getProduction(runId.trim())
      setProduction(result)
      localStorage.setItem('lastRunId', result.run_id)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy('')
    }
  }

  async function handleReview(approved: boolean) {
    if (!production) return

    setBusy(
      approved && ['awaiting_character_review', 'art_failed'].includes(production.status)
        ? 'Generating front, turnaround and expression reference sheets. This may take several minutes...'
        : approved && ['awaiting_storyboard_review', 'keyframe_failed'].includes(production.status)
        ? 'Generating 2D keyframes. This may take several minutes...'
        : 'Saving decision...'
)
    setError('')

    try {
      const result = await reviewProduction(
        production.run_id,
        approved,
        approved && production.status === 'awaiting_character_review' ? Object.fromEntries(Object.entries(selectedDesigns).filter(([, id]) => !!id)) : {}
      )

      setProduction(previous =>
        previous ? { ...previous, ...result } : null
      )
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy('')
    }
  }

  const screenplay = production?.screenplay

  return (
    <div className="studio">
      <aside className="sidebar">
        <h2>Webtoon Studio</h2>
        <p className="muted">Production workspace</p>

        <h3>Pipeline</h3>
        <button className={memory ? 'nav' : 'nav active'} onClick={() => setMemory(false)}>Production</button>
        <button className={memory ? 'nav active' : 'nav'} onClick={() => setMemory(true)}>Series memory</button>
      </aside>

      {memory && <Memory production={production} />}
      <main hidden={memory}>
        <header>
          <div>
            <h1>Production Studio</h1>
            <p className="muted">
              Create and review 2D character designs, storyboards, keyframes and motion.
            </p>
          </div>
        </header>

        <VisualEngines />

        <section className="card">
          <h2>Upload webtoon panels</h2>
          <p className="muted">
            Select up to four images in reading order.
          </p>

          <label className="series-field">Series (optional)
            <input type="text" maxLength={120} value={series} disabled={!!busy} placeholder="Use the same name as Series memory" onChange={e => setSeries(e.target.value)} />
          </label>
          <p className="muted">Approved designs are reused across runs with the same series and exact appearance. Leave blank for a standalone run.</p>
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            disabled={!!busy}
            onChange={event => {
              setFiles(Array.from(event.target.files || []))
            }}
          />

          {files.map((file, index) => (
            <div className="file-row" key={index}>
              <span>{index + 1}. {file.name}</span>

              <div className="actions">
                <button
                  disabled={!!busy || index === 0}
                  onClick={() => moveFile(index, -1)}
                >
                  ↑
                </button>

                <button
                  disabled={!!busy || index === files.length - 1}
                  onClick={() => moveFile(index, 1)}
                >
                  ↓
                </button>
              </div>
            </div>
          ))}

          <button
            className="primary"
            disabled={!!busy || files.length === 0 || files.length > 4}
            onClick={handleStart}
          >
            Start production
          </button>
        </section>

        <section className="card">
          <h2>Load saved production</h2>

          <div className="actions">
            <input
              type="text"
              placeholder="Production run ID"
              value={runId}
              disabled={!!busy}
              onChange={event => setRunId(event.target.value)}
            />

            <button
              disabled={!!busy || !runId.trim()}
              onClick={handleLoad}
            >
              Load
            </button>
          </div>
        </section>

        {busy && <div className="loading">{busy}</div>}
        {error && <div className="error">{error}</div>}

        {production && (
          <section className="card">
            <h2>Production status</h2>

            <span className={`status ${production.status}`}>
              {production.status.replaceAll('_', ' ')}
            </span>

            <p className="muted">
              {production.series ? `Series: ${production.series} · ` : ''}Run ID: {production.run_id}
            </p>
          </section>
        )}

        {screenplay && (
          <section className="card">
            <h2>{screenplay.title}</h2>
            <p>{screenplay.summary}</p>

            <h3>Characters</h3>

            <div className="actions">
              {screenplay.characters.map((character, index) => (
                <span className="tag" key={index}>
                  {character}
                </span>
              ))}
            </div>

            <h3>Scenes</h3>

            {screenplay.scenes.map((scene, index) => (
              <article className="scene" key={index}>
                <h3>
                  Scene {scene.scene_number} — {scene.location}
                </h3>

                <p className="muted">
                  {scene.estimated_duration} seconds ·
                  Panels {scene.source_panels.join(', ')}
                </p>

                <p><strong>Action:</strong> {scene.action}</p>
                <p>
                  <strong>Camera:</strong> {scene.camera_direction}
                </p>

                {scene.dialogue.map((dialogue, i) => (
                  <p className="dialogue" key={i}>
                    <strong>{dialogue.speaker}:</strong>{' '}
                    {dialogue.line}
                  </p>
                ))}
              </article>
            ))}

            {production?.status === 'awaiting_review' && (
              <div className="actions">
                <button
                  className="approve"
                  disabled={!!busy}
                  onClick={() => handleReview(true)}
                >
                  Approve screenplay
                </button>

                <button
                  className="reject"
                  disabled={!!busy}
                  onClick={() => handleReview(false)}
                >
                  Reject screenplay
                </button>
              </div>
            )}
          </section>
        )}

        {production?.character_error && (
          <div className="error"> Character generation failed: {production.character_error} </div>
          )
        }

        {production?.character_bible && (
          <section className="card">
            <h2>Character Bible &amp; 2D References</h2>
            {production.status === 'awaiting_character_review' && designError && <p className="muted">Could not load approved designs: {designError}</p>}
            {production.status === 'awaiting_art_review' && <p>Review every generated view for consistent identity and clothing before approving it for reuse.</p>}

            <div className="character-grid">
              {production.character_bible.characters.map(character => (
                <article
                  className="character-card"
                  key={character.character_id}
                >
                  <span className="tag">
                    {character.character_id}
                  </span>

                  {character.portrait_url ? (
                    <img
                      className="character-portrait"
                      src={fresh(character.portrait_url)}
                      alt={character.name}
                      loading="lazy"
                    />
                  ) : (
                    <div className="character-placeholder">
                      No artwork generated yet
                    </div>
                  )}

                  {production.status === 'awaiting_art_review' && character.portrait_url && <label className="replace-image">Replace front view (PNG)<input type="file" accept="image/png" disabled={!!busy} onChange={e => { void replaceMedia(e.target.files?.[0], file => replaceReference(production.run_id, character.character_id, 'front', file)); e.currentTarget.value = '' }} /></label>}
                  <h2>{character.name}</h2>
                  {character.art_reused && <span className="tag">Started from approved design</span>}
                  {!!character.references?.length && <div className="character-references">
                    {character.references.filter(ref => ref.view !== 'front').map(ref => <figure key={ref.view}>
                      <a href={fresh(ref.url)} target="_blank" rel="noreferrer"><img src={fresh(ref.url)} alt={`${character.name} ${ref.view}`} loading="lazy" /></a>
                      <figcaption>{ref.view === 'turnaround' ? 'Side & rear view sheet' : 'Expression sheet'}</figcaption>
                      {production.status === 'awaiting_art_review' && <label className="replace-image">Replace PNG<input type="file" accept="image/png" disabled={!!busy} onChange={e => { void replaceMedia(e.target.files?.[0], file => replaceReference(production.run_id, character.character_id, ref.view, file)); e.currentTarget.value = '' }} /></label>}
                    </figure>)}
                  </div>}

                  {production.status === 'awaiting_character_review' && !!designOptions[character.character_id]?.length && <div className="design-picker">
                    <label>Character design<select value={selectedDesigns[character.character_id] || ''} disabled={!!busy} onChange={e => setSelectedDesigns(values => ({...values, [character.character_id]: e.target.value}))}>
                      <option value="">Use this run's character profile</option>
                      {designOptions[character.character_id].map(design => <option key={design.design_id} value={design.design_id}>{design.appearance.clothing} · {design.appearance.hair} ({design.design_id.slice(0, 6)})</option>)}
                    </select></label>
                    {designOptions[character.character_id].filter(design => design.design_id === selectedDesigns[character.character_id]).map(design => <figure key={design.design_id}>
                      <img src={design.front_url} alt={`Approved design of ${character.name}`} />
                      <figcaption>Reuse this approved appearance instead of the new profile below.</figcaption>
                    </figure>)}
                  </div>}
                  <p><strong>Hair:</strong> {character.hair}</p>
                  <p><strong>Eyes:</strong> {character.eyes}</p>
                  <p><strong>Body:</strong> {character.body_type}</p>
                  <p><strong>Clothing:</strong> {character.clothing}</p>

                  <h3>Distinguishing features</h3>

                  <ul>
                    {character.distinguishing_features.map((feature, i) => (
                      <li key={i}>{feature}</li>
                    ))}
                  </ul>

                  <h3>Visual description</h3>

                  <p>{character.visual_description}</p>

                  <p className="muted">
                    Source panels: {character.source_panels.join(', ')}
                  </p>

                  {character.uncertainties.length > 0 && (
                    <>
                      <h3>Needs verification</h3>

                      <ul>
                        {character.uncertainties.map((item, i) => (
                          <li key={i}>{item}</li>
                        ))}
                      </ul>
                    </>
                  )}
                </article>
              ))}
              {production.status === 'awaiting_art_review' && (
                <div className="actions">
                  <button
                    className="approve"
                    disabled={!!busy}
                    onClick={() => handleReview(true)}
                  >
                    Approve reference sheets
                  </button>

                  <button
                    className="reject"
                    disabled={!!busy}
                    onClick={() => handleReview(false)}
                  >
                    Reject artwork
                  </button>
                </div>
              )}
            </div>

            {production.status === 'awaiting_character_review' && (
              <div className="actions">
                <button
                  className="approve"
                  disabled={!!busy}
                  onClick={() => handleReview(true)}
                >
                  Approve characters
                </button>

                <button
                  className="reject"
                  disabled={!!busy}
                  onClick={() => handleReview(false)}
                >
                  Reject characters
                </button>
              </div>
            )}
          </section>
        )}
        {production?.asset_warning && <div className="error">{production.asset_warning}</div>}
        {production?.art_error && (
          <div className="error">
            Artwork generation failed: {production.art_error}
            {production.status === 'art_failed' && <div className="actions"><button disabled={!!busy} onClick={() => handleReview(true)}>Retry missing reference images</button><button disabled={!!busy} onClick={() => handleReview(false)}>Stop</button></div>}
          </div>
        )}
        
        {production?.storyboard_error && (
          <div className="error">
            Storyboard generation failed:
            {production.storyboard_error}
          </div>
        )}

        {production?.storyboard && (
          <section className="card">
            <h2>Storyboard</h2>

            <div className="storyboard-summary">
              <div>
                <span className="muted">Total shots</span>
                <h2>{production.storyboard.total_shots}</h2>
              </div>

              <div>
                <span className="muted">Estimated duration</span>
                <h2>{production.storyboard.total_duration}s</h2>
              </div>
            </div>

            <div className="shot-timeline">
              {production.storyboard.shots.map(shot => (
                <div
                  className="timeline-shot"
                  key={shot.shot_id}
                  style={{ flexGrow: shot.duration_seconds }}
                >
                  {shot.shot_id}
                  <small>{shot.duration_seconds}s</small>
                </div>
              ))}
            </div>

            <div className="storyboard-grid">
              {production.storyboard.shots.map(shot => (
                <article
                  className="shot-card"
                  key={shot.shot_id}
                >
                  <span className="tag">{shot.shot_id}</span>

                  <h3>Scene {shot.scene_number}</h3>
                  {shot.keyframe_url && <figure className="keyframe-preview">
                    <a href={fresh(shot.keyframe_url)} target="_blank" rel="noreferrer"><img src={fresh(shot.keyframe_url)} alt={`Generated keyframe for ${shot.shot_id}`} loading="lazy" /></a>
                    <figcaption>{shot.reference_kind === 'panel' ? `Original composition reference: panel ${shot.reference_panel}` : shot.reference_kind === 'character' ? 'Original reference: approved single-character front view' : shot.reference_kind === 'text' ? 'Original generation: text only' : 'Generated shot keyframe'}{shot.identity_conditioned ? ' · IP-Adapter character reference' : ''}</figcaption>
                    {production.status === 'awaiting_keyframe_review' && <label className="replace-image">Replace keyframe (PNG)<input type="file" accept="image/png" disabled={!!busy} onChange={e => { void replaceMedia(e.target.files?.[0], file => replaceKeyframe(production.run_id, shot.shot_id, file)); e.currentTarget.value = '' }} /></label>}
                  </figure>}

                  <p className="muted">
                    {shot.shot_type.replaceAll('_', ' ')} ·
                    {' '}{shot.duration_seconds} seconds
                  </p>

                  {shot.reference_images.length > 0 && (
                    <div className="shot-references">
                      {shot.reference_images.map((url, index) => (
                        <img
                          key={index}
                          src={fresh(url)}
                          alt="Approved character reference"
                        />
                      ))}
                    </div>
                  )}

                  <p>
                    <strong>Action:</strong> {shot.action}
                  </p>

                  <p>
                    <strong>Camera:</strong> {shot.camera_movement}
                  </p>

                  {shot.dialogue.map((line, index) => (
                    <p className="dialogue" key={index}>
                      <strong>{line.speaker}:</strong> {line.line}
                    </p>
                  ))}

                  <details>
                    <summary>Keyframe prompt</summary>
                    <p>{shot.keyframe_prompt}</p>
                  </details>

                  <details>
                    <summary>Motion prompt</summary>
                    <p>{shot.motion_prompt}</p>
                  </details>

                  <p className="muted">
                    Source panels: {shot.source_panels.join(', ')}
                  </p>
                </article>
              ))}
            </div>

            {production.status === 'awaiting_keyframe_review' && (
              <div className="actions">
                <button className="approve" disabled={!!busy} onClick={() => handleReview(true)}>Approve keyframes</button>
                <button className="reject" disabled={!!busy} onClick={() => handleReview(false)}>Reject keyframes</button>
              </div>
            )}
            {production.status === 'awaiting_storyboard_review' && (
              <div className="actions">
                <button
                  className="approve"
                  disabled={!!busy}
                  onClick={() => handleReview(true)}
                >
                  Approve storyboard
                </button>

                <button
                  className="reject"
                  disabled={!!busy}
                  onClick={() => handleReview(false)}
                >
                  Reject storyboard
                </button>
              </div>
            )}
          </section>
        )}
        {production?.keyframe_error && <div className="error">Keyframe generation failed: {production.keyframe_error}{production.status === 'keyframe_failed' && <div className="actions"><button disabled={!!busy} onClick={() => handleReview(true)}>Retry missing keyframes</button><button disabled={!!busy} onClick={() => handleReview(false)}>Stop</button></div>}</div>}
        {production?.keyframes_approved && production.storyboard && <>
          <AnimationWorkspace key={production.run_id} runId={production.run_id} storyboard={production.storyboard} />
          <DialogueWorkspace key={production.run_id + "-dialogue"} runId={production.run_id} series={production.series} />
          <FinishWorkspace key={production.run_id + "-finish"} runId={production.run_id} storyboard={production.storyboard} />
        </>}
      </main>
    </div>
  )
}

export default App


