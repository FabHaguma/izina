// Pure JavaScript, shared by browsers and Node. Keep spelling and search keys separate.
const spelling = text => text.trim().normalize('NFC').toLowerCase()
const key = text => spelling(text).normalize('NFD').replace(/\p{M}/gu, '')

// Optimal string alignment counts an adjacent swap as one typing mistake.
function distance(a, b, limit) {
  if (Math.abs(a.length - b.length) > limit) return limit + 1
  let previous = Array.from({ length: b.length + 1 }, (_, i) => i)
  let older
  for (let i = 1; i <= a.length; i++) {
    const row = [i]
    let best = i
    for (let j = 1; j <= b.length; j++) {
      let cost = Math.min(previous[j] + 1, row[j - 1] + 1,
        previous[j - 1] + Number(a[i - 1] !== b[j - 1]))
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) {
        cost = Math.min(cost, older[j - 2] + 1)
      }
      row.push(cost)
      best = Math.min(best, cost)
    }
    if (best > limit) return limit + 1
    older = previous
    previous = row
  }
  return previous[b.length]
}

const alphabet = new Intl.Collator('en')
const byName = (a, b) => alphabet.compare(a.name, b.name)
const byFrequency = (a, b) => b.observed - a.observed || byName(a, b)

export function createDictionary(entries) {
  const names = new Map()
  for (const { name, observed, reported } of entries) {
    const id = spelling(name)
    if (!id || names.has(id)) throw new Error('Empty or duplicate name: ' + name)
    names.set(id, Object.freeze({ name, observed, reported }))
  }
  const index = [...names.values()].sort(byFrequency).map(entry => ({
    entry, key: key(entry.name)
  }))
  const lookup = name => names.get(spelling(name)) ?? null

  // An empty query browses the collection. An unknown name is never replaced.
  function search(query = '', { sort = 'frequency', limit = index.length } = {}) {
    const prefix = key(query)
    const exact = lookup(query)
    let full = exact
    const matches = []
    if (!query.trim() || prefix) {
      for (const item of index) {
        if (!full && item.key === prefix) full = item.entry
        if (item.key.startsWith(prefix)) matches.push(item.entry)
      }
    }
    let kind = prefix ? 'prefix' : 'all'
    const compare = sort === 'az' ? byName : byFrequency
    if (matches.length) {
      if (sort === 'az') matches.sort(compare)
      if (full) matches.unshift(...matches.splice(matches.indexOf(full), 1))
    } else if (prefix.length >= 4 && prefix.length <= 64 && /^\p{L}+$/u.test(prefix)) {
      kind = 'similar'
      const max = prefix.length >= 8 ? 2 : 1
      const close = []
      for (const item of index) {
        const edits = distance(prefix, item.key, max)
        if (edits <= max) close.push({ entry: item.entry, edits })
      }
      close.sort((a, b) => a.edits - b.edits || compare(a.entry, b.entry))
      for (const item of close) matches.push(item.entry)
    }
    return {
      exact, kind: matches.length ? kind : 'none', total: matches.length,
      results: matches.slice(0, limit)
    }
  }
  return { size: names.size, lookup, search }
}
