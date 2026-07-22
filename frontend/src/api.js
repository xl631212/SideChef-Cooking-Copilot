// Thin API client for the FastAPI backend. Same-origin relative URLs; Vite proxies to :8000.

async function get(path) {
  const r = await fetch(path)
  if (!r.ok) throw new Error(`${path} -> ${r.status}`)
  return r.json()
}

export const getHealth = () => get('/api/health')
export const getLibrary = () => get('/api/library')

export async function analyze(body) {
  const r = await fetch('/api/analyze', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!r.ok) throw new Error(`analyze -> ${r.status}: ${await r.text()}`)
  return r.json()
}
