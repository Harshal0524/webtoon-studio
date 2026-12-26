import Memory from "./Memory"
import { useState } from 'react'

import {
  startProduction,
  getProduction,
  reviewProduction,
} from './api'

import type { Production } from './api'

function App() {
  const [memory, setMemory] = useState(false)
  const [files, setFiles] = useState<File[]>([])
  const [production, setProduction] =
    useState<Production | null>(null)

  const [runId, setRunId] = useState(
    localStorage.getItem('lastRunId') || ''
  )

  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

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
      const result = await startProduction(files)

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
      approved && production.status === 'awaiting_character_review'
        ? 'Generating character artwork. This may take several minutes...'
        : 'Saving decision...'
)
    setError('')

    try {
      const result = await reviewProduction(
        production.run_id,
        approved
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
              Generate and review animation screenplays.
            </p>
          </div>
        </header>

        <section className="card">
          <h2>Upload webtoon panels</h2>
          <p className="muted">
            Select up to four images in reading order.
          </p>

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
              Run ID: {production.run_id}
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
            <h2>Character Bible</h2>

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
                      src={character.portrait_url}
                      alt={character.name}
                      loading="lazy"
                    />
                  ) : (
                    <div className="character-placeholder">
                      No artwork generated yet
                    </div>
                  )}

                  <h2>{character.name}</h2>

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
                    Approve artwork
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
        {production?.art_error && (
          <div className="error">
            Artwork generation failed: {production.art_error}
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

                  <p className="muted">
                    {shot.shot_type.replaceAll('_', ' ')} ·
                    {' '}{shot.duration_seconds} seconds
                  </p>

                  {shot.reference_images.length > 0 && (
                    <div className="shot-references">
                      {shot.reference_images.map((url, index) => (
                        <img
                          key={index}
                          src={url}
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
      </main>
    </div>
  )
}

export default App


