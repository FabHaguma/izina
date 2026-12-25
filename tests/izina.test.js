import assert from 'node:assert/strict'
import { once } from 'node:events'
import { readFileSync } from 'node:fs'
import { after, before, describe, test } from 'node:test'
import { createIzinaServer } from '../backend/server.js'
import { createDictionary } from '../dictionary.js'

const entries = JSON.parse(readFileSync(new URL('../data/izina.json', import.meta.url)))
const dictionary = createDictionary(entries)

test('distinct spellings and shorter exact names stay first', () => {
  assert.equal(dictionary.size, entries.length)
  for (const name of ['Kayiranga', 'Kayirangwa', 'Nshimiyimana', 'Nshimyimana', 'Mukama']) {
    const { exact, results } = dictionary.search(' ' + name.toUpperCase() + ' ', { limit: 1 })
    assert.equal(exact.name, name)
    assert.deepEqual(results, [exact])
  }
})

test('prefixes rank by observed frequency, then name, before limiting', () => {
  const result = dictionary.search('uwi', { limit: 3 })
  const matches = entries.filter(entry => entry.name.startsWith('Uwi'))
  matches.sort((a, b) => b.observed - a.observed || a.name.localeCompare(b.name, 'en'))
  assert.equal(result.kind, 'prefix')
  assert.equal(result.total, matches.length)
  assert.deepEqual(result.results, matches.slice(0, 3))
})

test('an adjacent swap suggests a spelling without declaring an exact match', () => {
  const { kind, exact, results } = dictionary.search('Mugihsa')
  assert.equal(kind, 'similar')
  assert.equal(exact, null)
  assert.equal(results[0].name, 'Mugisha')
})

test('search tolerates missing accents and preserves the original spelling', () => {
  assert.equal(dictionary.lookup('Muneze\u0301').name, 'Munezé')
  assert.equal(dictionary.lookup('muneze'), null)
  assert.equal(dictionary.search('muneze').results[0].name, 'Munezé')
})

test('short unknown queries and invalid input do not trigger guesses', () => {
  const sample = createDictionary([{ name: 'Amah', observed: 1, reported: 1 }])
  for (const query of ['Amh', 'Ama!', '\u0301']) {
    assert.deepEqual(sample.search(query), { exact: null, kind: 'none', total: 0, results: [] })
  }
})

describe('local API', () => {
  const server = createIzinaServer()
  let base
  before(async () => {
    server.listen(0, '127.0.0.1')
    await once(server, 'listening')
    base = 'http://127.0.0.1:' + server.address().port
  })
  after(() => new Promise(resolve => server.close(resolve)))

  test('lookup distinguishes known and unlisted spellings', async () => {
    for (const q of ['mugisha', 'Mugihsa']) {
      const response = await fetch(base + '/api/v1/lookup?q=' + q)
      assert.equal(response.status, 200)
      assert.deepEqual(await response.json(), { known: q === 'mugisha', entry: dictionary.lookup(q) })
    }
  })

  test('suggestions match the local engine including the requested limit', async () => {
    const response = await fetch(base + '/api/v1/suggest?q=uwi&limit=2')
    assert.equal(response.status, 200)
    assert.deepEqual(await response.json(), dictionary.search('uwi', { limit: 2 }))
  })

  test('rejects missing or oversized queries and invalid limits', async () => {
    for (const params of ['', 'q=%20', 'q=' + 'a'.repeat(65), 'q=a&limit=0', 'q=a&limit=21', 'q=a&limit=1.5']) {
      const response = await fetch(base + '/api/v1/suggest?' + params)
      assert.equal(response.status, 400, params)
      assert.ok((await response.json()).error)
    }
  })

  test('serves only explicitly public files', async () => {
    for (const path of ['/package.json', '/backend/server.js', '/data/..%2Fpackage.json']) {
      const response = await fetch(base + path)
      assert.equal(response.status, 404, path)
      await response.body.cancel()
    }
  })

  test('refuses cross-origin access to import history and writes', async () => {
    for (const [path, method] of [['', 'GET'], ['/preview', 'POST'], ['/confirm', 'POST']]) {
      const response = await fetch(base + '/api/v1/imports' + path, {
        method, headers: { Origin: 'https://izina.myweb.rw', 'X-Izina-Import': '1' }
      })
      assert.equal(response.status, 403)
      await response.body.cancel()
    }
  })
})
