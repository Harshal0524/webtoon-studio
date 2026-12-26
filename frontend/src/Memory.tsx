import { useState } from 'react'
import { request, type Production } from './api'
import './memory.css'

type Fact = {
  id: number; subject: string; predicate: string; object: string
  start: number; end: number | null; reviewer: string | null; source: string
}
type Story = { memory: { status: string; proposals: unknown[] } }

function citation(source: string) {
  try {
    const item = JSON.parse(source)
    if (typeof item?.quote === 'string')
      return [item.file, 'Panel ' + item.panel, item.quote].join(' · ')
  } catch { /* manual citation */ }
  return source
}

function Profile({facts}: {facts: Fact[]}) {
  const [focus, select] = useState('')
  const names = [...new Set(facts.map(f => f.subject))]
  const name = names.includes(focus) ? focus : names[0]
  const links = facts.filter(f => f.subject === name || f.object === name)
  if (!name) return <p className="muted">No approved facts for this episode.</p>
  return <div className="profile">
    <div>
      <label>Character or location
        <select value={name} onChange={e => select(e.target.value)}>
          {names.map(n => <option key={n}>{n}</option>)}
        </select>
      </label>
      {links.map(f => <p key={f.id}>
        <strong>{f.subject} · {f.predicate}</strong><br/>{f.object}
        <small>Episode {f.start} · {citation(f.source)}</small>
      </p>)}
    </div>
    <div className="map">
      <svg viewBox={'0 0 500 ' + links.length * 64} aria-label="Connections">
        {links.map((f,i) => {
          const next = f.subject === name ? f.object : f.subject
          const y = i * 64 + 32
          return <g key={f.id}>
            <path d={'M 85 '+links.length*32+' Q 160 '+y+' 345 '+y} stroke="#8065bb" fill="none"/>
            <text x="176" y={y-6}>{f.predicate.slice(0,19)} {f.subject === name ? '→' : '←'}</text>
            <foreignObject x="340" y={y-20} width="156" height="42">
              <button disabled={!names.includes(next)} title={next} onClick={() => select(next)}>{next}</button>
            </foreignObject>
          </g>
        })}
        <rect x="4" y={links.length*32-19} width="148" height="38" rx="12" fill="#693ecb"/>
        <text x="78" y={links.length*32+5} textAnchor="middle">{name.slice(0,16)}</text>
      </svg>
    </div>
  </div>
}

export default function Memory({production}: {production: Production | null}) {
  const [draft, setDraft] = useState(localStorage.getItem('memorySeries') || '')
  const [series, setSeries] = useState('')
  const [episode, setEpisode] = useState(1)
  const [reviewer, setReviewer] = useState('')
  const [rows, setRows] = useState<Fact[]>([])
  const [message, report] = useState('')
  const [busy, wait] = useState(false)
  const [files, choose] = useState<File[]>([])
  const base = '/api/memory/' + encodeURIComponent(series)
  const active = rows.filter(f => f.reviewer && f.start <= episode && (!f.end || episode < f.end))
  const pending = rows.filter(f => !f.reviewer && f.start === episode)
  const ticks = [...new Set([1, episode, ...rows.flatMap(f => [f.start, f.end || f.start])])].sort((a,b) => a-b)
  async function run(action: () => Promise<string>) {
    wait(true)
    report('')
    try { report(await action()) }
    catch (err) { report((err as Error).message) }
    finally { wait(false) }
  }
  async function load(name: string) {
    const history = await request<Fact[]>('/api/memory/'+encodeURIComponent(name)+'/dashboard')
    setRows(history)
    if (name !== series) { setEpisode(1); choose([]) }
    setSeries(name)
    localStorage.setItem('memorySeries', name)
    return ''
  }
  async function analyze() {
    const body = new FormData()
    files.forEach(file => body.append('files', file))
    const {memory} = await request<Story>('/api/agents/story/run?series='+encodeURIComponent(series)+'&episode='+episode, {method:'POST', body})
    await load(series)
    return memory.status === 'failed' ? 'Memory extraction failed. Check the backend log.' :
      memory.proposals.length + ' new proposals for episode ' + episode
  }
  async function review(id: number, discard: boolean, replaces?: number) {
    if (discard) {
      if (!confirm('Discard this pending proposal?')) return ''
      await request(base+'/pending/'+id, {method:'DELETE'})
    } else {
      await request('/api/memory/facts/'+id+'/approve', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify({reviewer:reviewer.trim(), replaces})})
    }
    return load(series)
  }
  async function download(withScenes: boolean) {
    const facts = await request<unknown[]>(base+'/episodes/'+episode)
    const data = {version:1, series, episode, facts, scenes:withScenes ? production?.screenplay?.scenes : []}
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([JSON.stringify(data,null,2)], {type:'application/json'}))
    a.download = series+'-ep'+episode+'.json'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 10000)
    return 'Episode package exported.'
  }
  return <main className="memory">
    <h1>Series memory</h1>
    <fieldset disabled={busy}>
      <form className="actions" onSubmit={e => {e.preventDefault(); void run(() => load(draft.trim()))}}>
        <input aria-label="Series" placeholder="Series name" value={draft} onChange={e => setDraft(e.target.value)}/>
        <button disabled={!draft.trim() || draft.includes('/') || ['.','..'].includes(draft.trim())}>Open or refresh</button>
      </form>
      <p role="status">{busy ? 'Working…' : message}</p>
      {series && draft.trim() === series && <>
        <section className="card">
          <h2>{series} · Episode {episode}</h2>
          <div className="actions">
            <label>Jump to <input type="number" min="1" max="99999" value={episode}
              onChange={e => {choose([]); setEpisode(Math.min(99999, Math.max(1,Math.floor(+e.target.value))))}}/></label>
            {ticks.map(t => <button key={t} aria-pressed={episode===t} onClick={() => {choose([]); setEpisode(t)}}>
              E{t}{rows.some(f => !f.reviewer && f.start===t) ? ' •' : ''}
            </button>)}
          </div>
          <p className="muted">Timeline shows changes. A dot marks pending reviews.</p>
          <Profile facts={active}/>
        </section>
        <section className="card">
          <h2>Review queue · {pending.length}</h2>
          <p className="muted">Analyze up to four panels in reading order using the Story Agent. Only approved facts enter future scripts.</p>
          <div className="actions">
            <input key={series+'-'+episode} type="file" multiple accept="image/png,image/webp,image/jpeg"
              onChange={e => choose(Array.from(e.target.files || []))}/>
            <button disabled={!files.length || files.length>4} onClick={() => run(analyze)}>Analyze panels</button>
          </div>
          {!!pending.length && <input aria-label="Reviewer" placeholder="Reviewer name" value={reviewer} onChange={e => setReviewer(e.target.value)}/>}
          {pending.map(f => {
            const old = active.find(a => a.subject===f.subject && a.predicate===f.predicate)
            return <article key={f.id}>
              <strong>{f.subject} · {f.predicate} → {f.object}</strong>
              <small>{citation(f.source)}</small>
              {old && <p>Current value: {old.object} (from episode {old.start})</p>}
              <div className="actions">
                <button disabled={!reviewer.trim() || !!old && (old.start===episode || !!old.end || !!f.end)}
                  onClick={() => run(() => review(f.id,false,old?.id))}>{old ? 'Replace from this episode' : 'Approve'}</button>
                <button onClick={() => run(() => review(f.id,true))}>Discard</button>
              </div>
            </article>
          })}
        </section>
        <section className="card">
          <h2>Blender · Episode {episode}</h2>
          <p className="muted">Export approved facts, then use File → Import → Webtoon Studio Episode in Blender.</p>
          <button onClick={() => run(() => download(false))}>Export memory</button>
          {production?.approved && production.screenplay && <>
            <p>Include “{production.screenplay.title}” only if this production belongs to {series}, episode {episode}.</p>
            <button onClick={() => run(() => download(true))}>Export with approved screenplay</button>
          </>}
        </section>
      </>}
    </fieldset>
  </main>
}
