import { useEffect, useMemo, useRef, useState } from 'react'
import { getLibrary, analyze } from './api'

const ALERT_META = {
  warn:    { label: 'WARN',    icon: '⚠️', cls: 'warn',    say: true },
  nudge:   { label: 'NUDGE',   icon: '👉', cls: 'nudge',   say: true },
  confirm: { label: 'CONFIRM', icon: '✅', cls: 'confirm', say: true },
  silent:  { label: 'SILENT',  icon: '🤫', cls: 'silent',  say: false },
  refuse:  { label: 'REFUSE',  icon: '🚫', cls: 'refuse',  say: true },
}
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`

export default function App() {
  const [library, setLibrary] = useState([])
  const [sel, setSel] = useState(null)            // selected library item
  const [source, setSource] = useState('vlm')     // 'vlm' | 'mock'
  const [scenario, setScenario] = useState('on_track')
  const [alertBackend, setAlertBackend] = useState('openrouter')
  const [nSeg, setNSeg] = useState(6)
  const [speak, setSpeak] = useState(true)

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)      // analyze response
  const [now, setNow] = useState(0)               // video currentTime

  const videoRef = useRef(null)
  const lastSpoken = useRef(-1)

  useEffect(() => {
    getLibrary().then(d => {
      setLibrary(d.library)
      if (d.library.length) setSel(d.library[0])
    }).catch(e => setError(String(e)))
  }, [])

  const timeline = result?.timeline || []
  const activeIdx = useMemo(() => {
    if (!timeline.length) return -1
    const i = timeline.findIndex(s => now >= s.t_start && now < s.t_end)
    return i === -1 && now >= timeline[timeline.length - 1].t_end ? timeline.length - 1 : i
  }, [now, timeline])
  const active = activeIdx >= 0 ? timeline[activeIdx] : null

  // speak the copilot's guidance when we enter a new, non-silent segment
  useEffect(() => {
    if (!active || !speak || activeIdx === lastSpoken.current) return
    lastSpoken.current = activeIdx
    const m = ALERT_META[active.alert.alert_type]
    const msg = active.alert.message
    if (m?.say && msg && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel()
      window.speechSynthesis.speak(new SpeechSynthesisUtterance(msg))
    }
  }, [activeIdx, active, speak])

  async function runAnalyze() {
    if (!sel) return
    setLoading(true); setError(null); setResult(null); lastSpoken.current = -1
    try {
      const body = {
        recipe_id: sel.recipe_id, source, scenario,
        alert_backend: alertBackend, n_segments: Number(nSeg),
      }
      // for the VLM path, analyze a mid-video window (skip intros)
      if (source === 'vlm' && sel.duration > 90) {
        body.t_start = Math.round(sel.duration * 0.15)
        body.t_end = Math.round(sel.duration * 0.85)
      }
      const out = await analyze(body)
      setResult(out)
      const v = videoRef.current
      if (v) { v.currentTime = out.timeline[0]?.t_start || 0 }
    } catch (e) {
      setError(String(e))
    } finally {
      setLoading(false)
    }
  }

  const recipe = result?.recipe
  const curStep = active?.current_step_idx

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo">🍳</span>
          <div>
            <h1>SideChef Cooking Copilot</h1>
            <p className="tag">First-person video → V-JEPA action triple → LLM voice guidance</p>
          </div>
        </div>
      </header>

      <main className="grid">
        {/* ---------------- left: library + controls ---------------- */}
        <aside className="panel library">
          <h2>Video library</h2>
          <p className="hint">First-person cooking clips (verified POV).</p>
          <div className="cards">
            {library.map(it => (
              <button
                key={it.recipe_id}
                className={'card' + (sel?.recipe_id === it.recipe_id ? ' active' : '')}
                onClick={() => { setSel(it); setResult(null) }}
              >
                <span className="pov-badge">POV</span>
                <div className="card-title">{it.title}</div>
                <div className="card-sub">{it.cuisine} · {fmt(it.duration)}</div>
              </button>
            ))}
          </div>

          <h2 style={{ marginTop: 18 }}>Pipeline</h2>
          <label className="ctl">
            <span>Action model</span>
            <select value={source} onChange={e => setSource(e.target.value)}>
              <option value="vlm">V-JEPA 2</option>
              <option value="mock">Simulated (scripted)</option>
            </select>
          </label>
          {source === 'mock' && (
            <label className="ctl">
              <span>Scenario</span>
              <select value={scenario} onChange={e => setScenario(e.target.value)}>
                <option value="on_track">Perfect run</option>
                <option value="skip_critical">Skips a critical step</option>
                <option value="random">Noisy predictions</option>
              </select>
            </label>
          )}
          <label className="ctl">
            <span>Alert brain</span>
            <select value={alertBackend} onChange={e => setAlertBackend(e.target.value)}>
              <option value="openrouter">LLM (OpenRouter)</option>
              <option value="reference">Rule-based (instant)</option>
            </select>
          </label>
          <label className="ctl">
            <span>Segments: {nSeg}</span>
            <input type="range" min="3" max="10" value={nSeg}
                   onChange={e => setNSeg(e.target.value)} />
          </label>
          <label className="ctl row">
            <input type="checkbox" checked={speak} onChange={e => setSpeak(e.target.checked)} />
            <span>Speak alerts aloud</span>
          </label>

          <button className="run" disabled={loading || !sel} onClick={runAnalyze}>
            {loading ? 'Analyzing…' : '▶ Analyze video'}
          </button>
          {error && <div className="err">{error}</div>}
        </aside>

        {/* ---------------- center: video + copilot + timeline ---------------- */}
        <section className="panel stage">
          <div className="video-wrap">
            {sel ? (
              <video
                ref={videoRef}
                key={sel.video_url}
                src={sel.video_url}
                controls
                onTimeUpdate={e => setNow(e.target.currentTime)}
              />
            ) : <div className="video-ph">Select a video</div>}

            {active && (
              <div className="overlay">
                <div className="triple-chip">
                  <span className="jepa">V-JEPA</span>
                  ({active.triple.verb}, {active.triple.noun})
                  <span className="conf">{Math.round(active.triple.confidence * 100)}%</span>
                </div>
              </div>
            )}
          </div>

          {/* copilot voice bubble */}
          <CopilotBubble active={active} loading={loading} hasResult={!!result} />

          {result && (
            <div className="meta-row">
              <span>action model: <b>{result.vjepa_backend}</b></span>
              <span>alert brain: <b>{result.alert_backend}</b></span>
              <span>{timeline.length} segments</span>
            </div>
          )}

          {timeline.length > 0 && (
            <div className="timeline">
              {timeline.map((s, i) => {
                const m = ALERT_META[s.alert.alert_type] || ALERT_META.silent
                return (
                  <button
                    key={i}
                    className={'seg ' + m.cls + (i === activeIdx ? ' on' : '')}
                    onClick={() => { if (videoRef.current) videoRef.current.currentTime = s.t_start + 0.05 }}
                  >
                    <div className="seg-time">{fmt(s.t_start)}</div>
                    <div className="seg-body">
                      <div className="seg-triple">
                        ({s.triple.verb}, {s.triple.noun}) · {Math.round(s.triple.confidence * 100)}%
                      </div>
                      <div className="seg-alert">
                        <span className={'pill ' + m.cls}>{m.icon} {m.label}</span>
                        {s.alert.referenced_step && <span className="cite">{s.alert.referenced_step}</span>}
                        {s.alert.message && <span className="seg-msg">{s.alert.message}</span>}
                      </div>
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </section>

        {/* ---------------- right: recipe steps ---------------- */}
        <aside className="panel steps">
          <h2>{recipe ? recipe.title : (sel?.title || 'Recipe')}</h2>
          <p className="hint">The copilot checks each action against these steps.</p>
          <ol className="step-list">
            {(recipe?.steps || []).map(st => (
              <li key={st.step_id} className={curStep === st.idx ? 'cur' : ''}>
                <span className="sidx">{st.idx}</span>
                <div>
                  <div className="stext">{st.text}</div>
                  <div className="skey">
                    ({st.key_action.verb}, {st.key_action.noun})
                    {st.critical && <span className="crit-badge">critical</span>}
                  </div>
                </div>
              </li>
            ))}
          </ol>
          {!recipe && <p className="hint">Run an analysis to see step tracking.</p>}
        </aside>
      </main>
    </div>
  )
}

function CopilotBubble({ active, loading, hasResult }) {
  if (loading) return <div className="bubble idle">🎙️ Watching the cook…</div>
  if (!hasResult) return <div className="bubble idle">🎙️ Pick a video and hit Analyze.</div>
  const type = active?.alert?.alert_type
  const m = type ? ALERT_META[type] : null
  const msg = active?.alert?.message
  if (!m || !msg) {
    return <div className="bubble silent">🤫 <span>On track — the copilot stays quiet.</span></div>
  }
  return (
    <div className={'bubble ' + m.cls}>
      <span className="bubble-icon">{m.icon}</span>
      <span>{msg}</span>
      {active.alert.referenced_step && <span className="bubble-cite">{active.alert.referenced_step}</span>}
    </div>
  )
}
