import { createServer } from 'node:http'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
import { createDictionary } from '../dictionary.js'
import { createImporter } from './imports.js'

const root = new URL('../', import.meta.url)
const files = new Map([
  ['/', ['frontend/index.html', 'text/html']],
  ['/assets/app.js', ['frontend/assets/app.js', 'text/javascript']],
  ['/assets/imports.js', ['frontend/assets/imports.js', 'text/javascript']],
  ['/assets/imports.css', ['frontend/assets/imports.css', 'text/css']],
  ['/assets/repeated.csv', ['frontend/assets/repeated.csv', 'text/csv']],
  ['/assets/frequencies.csv', ['frontend/assets/frequencies.csv', 'text/csv']],
  ['/assets/style.css', ['frontend/assets/style.css', 'text/css']],
  ['/assets/hills.png', ['frontend/assets/hills.png', 'image/png']],
  ['/assets/izina.svg', ['frontend/assets/izina.svg', 'image/svg+xml']],
  ['/dictionary.js', ['dictionary.js', 'text/javascript']],
  ['/data/izina.json', ['data/izina.json', 'application/json']],
  ['/data/names.csv', ['data/izina.csv', 'text/csv']],
  ['/data/izina.txt', ['data/izina.txt', 'text/plain']],
  ['/data/izina.sqlite', ['data/izina.sqlite', 'application/vnd.sqlite3']],
  ['/data/izina-gboard-sample.zip', ['data/izina-gboard-sample.zip', 'application/zip']]
])

async function handle(req, res, state) {
  res.setHeader('X-Content-Type-Options', 'nosniff')
  res.setHeader('Content-Security-Policy', "default-src 'self'; frame-ancestors 'self'; base-uri 'none'; object-src 'none'")
  res.setHeader('Cache-Control', 'no-store')
  function json(status, body) {
    res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' })
    res.end(JSON.stringify(body))
  }
  const url = new URL(req.url, 'http://127.0.0.1')
  const { pathname, searchParams } = url
  if (pathname === '/api/v1/imports' || pathname.startsWith('/api/v1/imports/')) {
    return state.importFile(req, url, json)
  }
  if (!['GET', 'HEAD'].includes(req.method)) {
    res.setHeader('Allow', 'GET, HEAD')
    return json(405, { error: 'Read-only. Use GET or HEAD.' })
  }
  const { names } = state
  if (pathname === '/api/v1/lookup' || pathname === '/api/v1/suggest') {
    const q = searchParams.get('q')?.trim()
    if (!q || q.length > 64) return json(400, { error: 'Provide q with 1 to 64 characters.' })
    if (pathname === '/api/v1/lookup') {
      const entry = names.lookup(q)
      return json(200, { known: Boolean(entry), entry })
    }
    const limit = searchParams.get('limit') ?? '5'
    if (!/^([1-9]|1\d|20)$/.test(limit)) return json(400, { error: 'Limit must be 1 to 20.' })
    return json(200, names.search(q, { limit: Number(limit) }))
  }
  const file = files.get(pathname)
  if (!file) return json(404, { error: 'Not found' })
  const [path, type] = file
  const data = readFileSync(path.startsWith('data/') ? join(state.dataDir, path.slice(5)) : new URL(path, root))
  if (pathname.startsWith('/data/')) {
    res.setHeader('Content-Disposition', 'attachment; filename="' + path.slice(5) + '"')
  }
  res.writeHead(200, {
    'Content-Type': type.startsWith('text/') ? type + '; charset=utf-8' : type,
    'Content-Length': data.length
  })
  res.end(data)
}

export function createIzinaServer({ dataDir = fileURLToPath(new URL('data/', root)) } = {}) {
  const state = { dataDir }
  const reload = () => {
    state.names = createDictionary(JSON.parse(readFileSync(join(dataDir, 'izina.json'))))
  }
  reload()
  state.importFile = createImporter(dataDir, reload)
  return createServer(async (req, res) => {
    try {
      await handle(req, res, state)
    } catch (error) {
      res.writeHead(error.code === 'ERR_INVALID_URL' ? 400 : 500, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify({ error: 'Could not process this request. Check the file and try again.' }))
    }
  })
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const server = createIzinaServer()
  const host = process.env.IZINA_BIND || '127.0.0.1'
  server.listen(Number(process.env.PORT ?? 3049), host, () => {
    console.log('Izina · http://' + host + ':' + server.address().port)
  })
}
