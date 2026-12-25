import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { once } from 'node:events'
import { copyFileSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { createIzinaServer } from '../backend/server.js'

const imports = '/api/v1/imports'
const uploadHeaders = { 'Content-Type': 'application/octet-stream', 'X-Izina-Import': '1' }
const spelling = 'Izinaikizamini'

// Each test has its own seed, generated files, history and loopback port.
async function fixture(t) {
  const dataDir = mkdtempSync(join(tmpdir(), 'izina-import-'))
  let server, base
  async function stop() {
    if (server?.listening) await new Promise(resolve => server.close(resolve))
  }
  t.after(async () => {
    await stop()
    rmSync(dataDir, { recursive: true, force: true })
  })
  copyFileSync(new URL('../data/names.csv', import.meta.url), join(dataDir, 'names.csv'))
  execFileSync('python', ['-B', '-c', [
    'import sys',
    'from pathlib import Path',
    'from tools.dictionary import build, load_csv',
    'data = Path(sys.argv[1])',
    'build(load_csv(data / "names.csv"), data)'
  ].join('\n'), dataDir], { cwd: new URL('../', import.meta.url) })

  async function restart() {
    await stop()
    server = createIzinaServer({ dataDir })
    server.listen(0, '127.0.0.1')
    await once(server, 'listening')
    base = 'http://127.0.0.1:' + server.address().port
  }
  await restart()

  async function request(path, options, status = 200) {
    const response = await fetch(base + path, options)
    assert.equal(response.status, status, path)
    return response
  }
  return {
    restart,
    preview: async (body, params = {}, status = 200, headers = uploadHeaders) => {
      const query = new URLSearchParams({ filename: 'sample.csv', ...params })
      return (await request(imports + '/preview?' + query, { method: 'POST', body, headers }, status)).json()
    },
    confirm: async (token, status = 200, extra = {}) => {
      const headers = { 'Content-Type': 'application/json', 'X-Izina-Import': '1' }
      return (await request(imports + '/confirm', {
        method: 'POST', headers, body: JSON.stringify({ token, ...extra })
      }, status)).json()
    },
    lookup: async name => (await request('/api/v1/lookup?q=' + encodeURIComponent(name))).json(),
    download: async file => (await request('/data/' + file)).text(),
    history: async () => (await (await request(imports)).json()).history
  }
}

test('preview combines repeated spellings and weights without writing, then updates all views', async t => {
  const api = await fixture(t)
  const initial = await api.lookup('Mugisha')
  const before = initial.entry.observed
  const csv = await api.download('names.csv')
  const preview = await api.preview(
    `name,count\nMugisha,2\nmugisha,3\n${spelling},1\n${spelling},5\n`,
    { header: true, nameColumn: 0, countColumn: 1 }
  )
  assert.equal(typeof preview.token, 'string')
  assert.ok(preview.token.length)
  assert.equal(preview.newNames, 1)
  assert.equal(preview.updatedNames, 1)
  assert.equal(preview.occurrences, 11)
  assert.equal(preview.invalid, 0)
  assert.equal(preview.duplicate, null)
  assert.deepEqual(preview.changes.find(c => c.name === 'Mugisha'),
    { name: 'Mugisha', before, add: 5, after: before + 5, new: false })
  assert.deepEqual(preview.changes.find(c => c.name === spelling),
    { name: spelling, before: 0, add: 6, after: 6, new: true })
  assert.deepEqual(await api.lookup('Mugisha'), initial)
  assert.equal((await api.lookup(spelling)).known, false)
  assert.ok(await api.download('names.csv') === csv)
  assert.deepEqual(await api.history(), [])

  await api.confirm(preview.token)
  await api.confirm(preview.token, 409)
  const history = await api.history()
  assert.equal(history.length, 1)
  assert.equal(history[0].filename, 'sample.csv')
  assert.equal(history[0].occurrences, 11)
  assert.equal(history[0].weighted, true)
  assert.equal(history[0].changes, undefined)
  const rows = (await api.download('names.csv')).split(/\r?\n/)
  const entries = JSON.parse(await api.download('izina.json'))
  for (const [name, expected, reported] of [['Mugisha', before + 5, initial.entry.reported + 5], [spelling, 6, 6]]) {
    const { entry } = await api.lookup(name)
    assert.deepEqual(entry, { name, observed: expected, reported })
    assert.deepEqual(entries.filter(e => e.name === name), [entry])
    const matches = rows.filter(row => row.startsWith(name + ','))
    assert.deepEqual(matches, [[name, expected, reported].join(',')])
  }
})

test('Excel counts one selected sheet, using repeat rows or Times seen', async t => {
  const api = await fixture(t)
  const workbook = execFileSync('python', ['-B', '-c',
    "import sys; sys.path.insert(0, 'tests'); from test_parse_upload import workbook; sys.stdout.buffer.write(workbook())"
  ], { cwd: new URL('../', import.meta.url) })
  const before = (await api.lookup('Uwimana')).entry.observed
  const raw = await api.preview(workbook, { filename: 'names.xlsx' })
  assert.equal(raw.sheet, 'All names')
  assert.equal(raw.nameColumn, 1)
  assert.equal(raw.countColumn, null)
  assert.equal(raw.occurrences, 3)
  assert.equal(raw.changes.find(c => c.name === 'Uwimana').add, 2)
  const selected = await api.preview(workbook, { filename: 'names.xlsx', sheet: 'Summary' })
  assert.equal(selected.countColumn, 1)
  assert.equal(selected.occurrences, 12)
  await api.confirm(selected.token)
  assert.equal((await api.lookup('Uwimana')).entry.observed, before + 12)
  assert.equal((await api.history())[0].sheet, 'Summary')
  assert.ok((await api.preview(workbook, { filename: 'other.xlsx' })).duplicate)
})

test('renaming an imported file cannot bypass duplicate detection, even after restart', async t => {
  const api = await fixture(t)
  const body = `${spelling}\n${spelling}\n`
  const options = { header: false, nameColumn: 0, countColumn: 'none' }
  const preview = await api.preview(body, options)
  assert.equal(preview.occurrences, 2)
  await api.confirm(preview.token)
  const history = await api.history()
  assert.equal(history.length, 1)
  async function checkDuplicate() {
    const duplicate = await api.preview(body, { ...options, filename: 'renamed.csv' })
    assert.ok(duplicate.duplicate)
    assert.equal(duplicate.duplicate.filename, 'sample.csv')
    assert.equal(duplicate.token, null)
    assert.deepEqual(await api.history(), history)
    assert.equal((await api.lookup(spelling)).entry.observed, 2)
  }
  await checkDuplicate()
  await api.restart()
  await checkDuplicate()
})

test('custom columns work and confirming one preview invalidates older previews', async t => {
  const api = await fixture(t)
  const stale = await api.preview(`${spelling}\n`, { header: false, countColumn: 'none' })
  assert.ok(stale.token)
  const before = (await api.lookup('Uwimana')).entry.observed
  const current = await api.preview('ignored,weight,spelling\r\n"private, field",7,Uwimana\r\n',
    { header: true, nameColumn: 2, countColumn: 1 })
  assert.equal(current.occurrences, 7)
  await api.confirm(current.token)
  await api.confirm(stale.token, 409)
  assert.equal((await api.lookup('Uwimana')).entry.observed, before + 7)
  assert.equal((await api.lookup(spelling)).known, false)
  assert.equal((await api.history()).length, 1)
  assert.ok(!(await api.download('names.csv')).includes('private, field'))
})

test('identical totals in a different file need explicit confirmation before counting again', async t => {
  const api = await fixture(t)
  const first = await api.preview(`name,count\n${spelling},2\n`)
  await api.confirm(first.token)
  const similar = await api.preview(`name\n${spelling.toUpperCase()}\n${spelling}\n`, { filename: 'new.csv' })
  assert.equal(similar.duplicate, null)
  assert.equal(similar.similar, 'sample.csv')
  assert.ok(similar.token)
  await api.confirm(similar.token, 409)
  assert.equal((await api.lookup(spelling)).entry.observed, 2)
  await api.confirm(similar.token, 200, { allowSimilar: true })
  assert.equal((await api.lookup(spelling)).entry.observed, 4)
  assert.deepEqual((await api.history()).map(item => item.filename), ['new.csv', 'sample.csv'])
})

test('unsafe requests, unsupported formats and mixed invalid rows never authorize an import', async t => {
  const api = await fixture(t)
  const body = `name,count\n${spelling},3\n`
  await api.preview(body, {}, 403, { 'Content-Type': 'application/octet-stream' })
  await api.preview(body, { filename: 'sample.exe' }, 400)
  for (const invalid of ['Bad123,1', 'Mugisha,-2', 'Uwimana,1.5']) {
    const preview = await api.preview(body + invalid + '\n', { header: true, nameColumn: 0, countColumn: 1 })
    assert.equal(preview.invalid, 1)
    assert.equal(preview.token, null)
  }
  assert.equal((await api.lookup(spelling)).known, false)
  assert.deepEqual(await api.history(), [])
})
