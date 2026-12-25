import { execFile } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const maxUpload = 10 * 1024 * 1024

function run(action, dataDir, input, options = {}) {
  const args = ['-B', '-X', 'utf8', '-m', 'tools.imports', action, dataDir, JSON.stringify(options)]
  return new Promise((resolve, reject) => {
    const child = execFile('python', args, {
      cwd: root, windowsHide: true, maxBuffer: 32 * 1024 * 1024,
      timeout: action === 'preview' ? 30000 : 0
    }, (error, output) => {
      if (error) return reject(new Error('Could not process import'))
      try { resolve(JSON.parse(output)) } catch (e) { reject(e) }
    })
    child.stdin.on('error', reject)
    child.stdin.end(input)
  })
}

async function readBody(req, limit) {
  const chunks = []
  let length = 0
  for await (const chunk of req.iterator({ destroyOnReturn: false })) {
    length += chunk.length
    if (length > limit) {
      req.resume()
      return null
    }
    chunks.push(chunk)
  }
  return Buffer.concat(chunks)
}

function parseOptions(params) {
  const filename = params.get('filename') ?? ''
  if (!/^[^/\\\x00-\x1f]{1,245}\.(csv|xlsx)$/i.test(filename)) return null
  const options = { filename }
  if (params.has('sheet')) options.sheet = params.get('sheet')
  if (params.has('header')) {
    if (!['true', 'false'].includes(params.get('header'))) return null
    options.header = params.get('header') === 'true'
  }
  for (const key of ['nameColumn', 'countColumn']) {
    const value = params.get(key)
    if (value === null) continue
    if (key === 'countColumn' && value === 'none') options[key] = null
    else if (/^\d{1,2}$/.test(value)) options[key] = Number(value)
    else return null
  }
  return options
}

export function createImporter(dataDir, reload) {
  // Keep only the grouped increments in memory. Never trust a client-supplied total.
  const pending = new Map()
  let active = 0
  return async (req, url, json) => {
    const { pathname, searchParams } = url
    const { origin, host } = req.headers
    if (!/^(localhost|127\.0\.0\.1)(:\d+)?$/i.test(host) || (origin && origin !== 'http://' + host)) {
      return json(403, { error: 'Open Izina locally to manage imports.' })
    }
    if (pathname === '/api/v1/imports' && req.method === 'GET') {
      const result = await run('history', dataDir)
      return json(result.status || 200, result)
    }
    const preview = pathname === '/api/v1/imports/preview'
    if (!preview && pathname !== '/api/v1/imports/confirm') return json(404, { error: 'Not found' })
    if (req.method !== 'POST') return json(405, { error: 'Use POST.' })
    if (req.headers['x-izina-import'] !== '1') {
      return json(403, { error: 'Open Izina locally to import names.' })
    }
    if (active >= 3) return json(429, { error: 'Another import is running. Try again shortly.' })
    const body = await readBody(req, preview ? maxUpload : 2048)
    if (!body) return json(413, { error: 'Choose a file under 10 MB.' })
    if (!body.length) return json(400, { error: 'The file is empty.' })
    for (const [key, value] of pending) {
      if (value.expires <= Date.now()) pending.delete(key)
    }
    active++
    try {
      if (preview) {
        const options = parseOptions(searchParams)
        if (!options) return json(400, { error: 'Choose a CSV or XLSX file and valid columns.' })
        const { plan, ...result } = await run('preview', dataDir, body, options)
        result.token = null
        if (plan) {
          if (pending.size >= 10) pending.delete(pending.keys().next().value)
          result.token = randomUUID()
          plan.record.changes = result.changes.map(change => [change.name, change.add])
          pending.set(result.token, { plan, similar: result.similar, expires: Date.now() + 900000 })
        }
        return json(result.status || 200, result)
      }
      let payload
      try { payload = JSON.parse(body) } catch { return json(400, { error: 'Expected JSON.' }) }
      const saved = pending.get(payload?.token)
      if (!saved) return json(409, { error: 'This preview expired. Preview the file again.' })
      if (saved.similar && payload.allowSimilar !== true) {
        return json(409, { error: 'Confirm these are new observations before importing identical totals.' })
      }
      pending.delete(payload.token)
      const result = await run('confirm', dataDir, JSON.stringify(saved.plan))
      if (!result.error) reload()
      return json(result.status || 200, result)
    } finally {
      active--
    }
  }
}
