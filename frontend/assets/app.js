import { createDictionary } from '/dictionary.js'
import { setupImports } from './imports.js'

const $ = selector => document.querySelector(selector)
const query = $('#query')
const list = $('#list')
const format = number => number.toLocaleString('en-US')
const pageSize = 24
let visible = pageSize
let savedOnly = false
let letter = ''
let dictionary
let selected
let saved = new Set()
let fileUrl

function loadSaved() {
  try {
    const old = JSON.parse(localStorage.getItem('izina.saved') || '[]')
    saved = new Set(old.filter(name => typeof name === 'string' && dictionary.lookup(name)?.name === name))
  } catch {
    // Browsers with storage disabled can still keep a temporary list.
  }
}

function toggleSave(name) {
  if (saved.has(name)) saved.delete(name)
  else saved.add(name)
  try {
    localStorage.setItem('izina.saved', JSON.stringify([...saved]))
  } catch {
    $('#about p:last-child').textContent = 'Storage unavailable. Bookmarks last until this page closes.'
  }
  render()
}

function showEntry(entry) {
  selected = entry
  $('#name').textContent = entry.name
  $('#observed').textContent = format(entry.observed)
  $('#reported').textContent = format(entry.reported)
  $('#copyStatus').textContent = ''
  updateSaveButton()
  $('#details').showModal()
}

function updateSaveButton() {
  if (!selected) return
  const active = saved.has(selected.name)
  $('#saveOne').setAttribute('aria-pressed', active)
  $('#saveOne span').textContent = active ? 'Saved' : 'Save'
}

function row(entry, exact) {
  const item = $('#row').content.firstElementChild.cloneNode(true)
  const { name, observed } = entry
  const first = item.querySelector('.initial')
  first.textContent = name[0]
  first.dataset.tone = (name.charCodeAt(1) + name.length) % 5
  item.querySelector('.spelling').textContent = name
  const description = item.querySelector('small')
  const count = format(observed) + (observed === 1 ? ' occurrence' : ' occurrences')
  description.textContent = exact ? 'Exact match' : observed ? count : 'Local addition'
  if (exact) description.className = 'exact'
  item.querySelector('.entry').onclick = () => showEntry(entry)
  const save = item.querySelector('.bookmark')
  const active = saved.has(name)
  save.setAttribute('aria-label', (active ? 'Unsave ' : 'Save ') + name)
  save.setAttribute('aria-pressed', active)
  save.title = active ? 'Remove from saved' : 'Save name'
  save.onclick = () => {
    const hadFocus = document.activeElement === save
    const position = [...list.children].indexOf(item)
    toggleSave(name)
    if (hadFocus) {
      const target = list.children[Math.min(position, list.childElementCount - 1)]
      const next = target?.querySelector('.bookmark') || $('#saved')
      next.focus({ preventScroll: true })
    }
  }
  return item
}

function render() {
  const term = letter || query.value.trim()
  const source = savedOnly ? createDictionary([...saved].map(dictionary.lookup)) : dictionary
  const { exact, results, kind, total } = source.search(term, { sort: $('#sort').value, limit: visible })
  $('#browse').setAttribute('aria-pressed', !savedOnly)
  $('#saved').setAttribute('aria-pressed', savedOnly)
  $('main').classList.toggle('saved-only', savedOnly)
  query.placeholder = savedOnly ? 'Search saved names…' : 'Start typing a name…'
  $('#savedCount').hidden = !saved.size
  $('#savedCount').textContent = saved.size
  $('#clear').hidden = !query.value
  $('kbd').hidden = Boolean(query.value)
  for (const button of $('.letters').children) {
    button.setAttribute('aria-pressed', button.value === letter)
  }
  let title = savedOnly ? 'Saved names' : 'All names'
  if (letter) title = (savedOnly ? 'Saved under ' : 'Names starting with ') + letter
  else if (term) title = savedOnly ? 'Saved matches' : 'Search results'
  if (kind === 'similar') title = 'Did you mean?'
  $('#heading').textContent = title
  $('#total').textContent = format(total)
  $('#note').hidden = kind !== 'similar'
  $('#note').textContent = 'No exact match for “' + term + '”. These spellings are close.'
  list.replaceChildren(...results.map(entry => row(entry, entry === exact)))
  if (!total) {
    const empty = document.createElement('p')
    empty.className = 'empty'
    if (savedOnly && !saved.size) empty.textContent = 'Use the bookmark beside a name to save it here.'
    else if (savedOnly) empty.textContent = 'No saved matches. Select Dictionary to search all names.'
    else empty.textContent = 'No matches in this collection. Try the first few letters of the name.'
    list.append(empty)
  }
  $('#more').hidden = visible >= total
  updateSaveButton()
}

function search(text, filter = '') {
  query.value = text
  letter = filter
  visible = pageSize
  render()
}

function applyEntries(entries) {
  dictionary = createDictionary(entries)
  $('#size').textContent = format(dictionary.size)
  const initials = new Set(entries.map(entry => entry.name[0]))
  $('.letters').replaceChildren()
  for (const value of ['', ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ']) {
    const button = document.createElement('button')
    button.textContent = value || 'All'
    button.value = value
    button.disabled = value && !initials.has(value)
    button.onclick = () => search('', value)
    $('.letters').append(button)
  }
}

function start(entries) {
  applyEntries(entries)
  loadSaved()
  setupImports(async () => {
    const response = await fetch('/data/izina.json')
    if (!response.ok) throw new Error('Refresh this page to see the updated dictionary.')
    applyEntries(await response.json())
    savedOnly = false
    search('')
  })
  query.oninput = () => {
    letter = ''
    visible = pageSize
    render()
  }
  query.onkeydown = event => {
    if (event.key === 'Escape') search('')
    if (event.key === 'Enter') list.querySelector('.entry')?.click()
  }
  document.onkeydown = event => {
    if (event.key === '/' && !$('dialog[open]') && document.activeElement !== query) {
      event.preventDefault()
      query.focus()
    }
  }
  $('#clear').onclick = () => { search(''); query.focus() }
  $('#sort').onchange = () => { visible = pageSize; render() }
  $('#more').onclick = () => {
    const start = visible
    visible += pageSize
    render()
    list.children[start]?.querySelector('.entry').focus({ preventScroll: true })
  }
  $('#browse').onclick = () => { savedOnly = false; search('') }
  $('#saved').onclick = () => { savedOnly = !savedOnly; search('') }
  for (const example of document.querySelectorAll('#examples button')) {
    example.onclick = () => {
      savedOnly = false
      search(example.textContent)
      query.focus()
    }
  }
  $('#saveOne').onclick = () => toggleSave(selected.name)
  $('#copy').onclick = async () => {
    try {
      await navigator.clipboard.writeText(selected.name)
      $('#copyStatus').textContent = 'Name copied.'
    } catch {
      $('#copyStatus').textContent = 'Select the name above to copy it manually.'
    }
  }
  for (const dialog of document.querySelectorAll('dialog')) {
    const close = $('#close').content.firstElementChild.cloneNode(true)
    close.onclick = () => dialog.close()
    dialog.prepend(close)
    dialog.onclick = event => {
      if (event.target !== dialog) return
      const box = dialog.getBoundingClientRect()
      if (event.clientX < box.left || event.clientX > box.right ||
          event.clientY < box.top || event.clientY > box.bottom) dialog.close()
    }
  }
  for (const control of document.querySelectorAll('[data-dialog]')) {
    control.onclick = () => {
      if (control.dataset.dialog === 'downloads') {
        if (fileUrl) URL.revokeObjectURL(fileUrl)
        $('#savedFile').hidden = !saved.size
        fileUrl = URL.createObjectURL(new Blob([[...saved].join('\n') + '\n'], { type: 'text/plain' }))
        $('#savedFile').href = fileUrl
      }
      document.getElementById(control.dataset.dialog).showModal()
    }
  }
  render()
}

try {
  const response = await fetch('/data/izina.json')
  if (!response.ok) throw new Error('Unavailable dictionary')
  start(await response.json())
} catch (error) {
  list.textContent = 'Could not load Izina. Restart npm run dev and refresh this page.'
  console.error(error)
}
