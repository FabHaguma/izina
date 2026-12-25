const $ = selector => document.querySelector(selector)
const format = n => n.toLocaleString('en-US')
const dialog = $('#imports')
const submit = $('#confirmImport')
const choose = $('#incoming')
const endpoint = '/api/v1/imports'
const pageSize = 50
let file, preview, offset, saving = false
let requestId = 0

async function request(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST',
    headers: { 'X-Izina-Import': '1', 'Content-Type': typeof body === 'string' ? 'application/json' : 'application/octet-stream' },
    body
  }
  const response = await fetch(endpoint + path, options)
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || 'Could not read the file.')
  return result
}

function status(text = '', error = false) {
  const node = $('#importStatus')
  node.hidden = !text
  node.textContent = text
  node.classList.toggle('warning', error)
}

function panel(id) {
  for (const name of ['choose', 'preview', 'success', 'history']) {
    $('#' + name + 'Panel').hidden = name !== id
  }
  $('#importTitle').textContent = {
    choose: 'Import names', preview: 'Review import', success: 'Import saved', history: 'Import history'
  }[id]
  $('#historyButton').hidden = id === 'preview' || id === 'history'
  $('.import-actions').hidden = id !== 'preview'
  dialog.scrollTop = 0
  status()
}

function reset() {
  requestId++
  file = preview = null
  choose.value = ''
  $('#mapping').hidden = true
  $('#review').hidden = true
  $('#diff').replaceChildren()
  $('#retry').hidden = true
  panel('choose')
}

function renderRows() {
  const rows = preview.changes
  $('#diff').replaceChildren()
  for (const item of rows.slice(offset, offset + pageSize)) {
    const row = $('#diff').insertRow()
    const name = row.insertCell()
    name.textContent = item.name
    if (item.new) {
      const badge = document.createElement('small')
      badge.textContent = 'New'
      name.append(badge)
    }
    row.insertCell().textContent = format(item.before)
    row.insertCell().textContent = '+' + format(item.add)
    row.insertCell().textContent = format(item.after)
  }
  $('.change-list').scrollTop = 0
  $('.change-list').hidden = !rows.length
  $('.paging').hidden = rows.length <= pageSize
  $('#prevChanges').disabled = offset === 0
  $('#nextChanges').disabled = offset + pageSize >= rows.length
  $('#pageInfo').textContent = format(offset + 1) + '–' + format(Math.min(offset + pageSize, rows.length)) + ' of ' + format(rows.length)
}

function controls() {
  submit.disabled = saving || !preview?.token || (Boolean(preview.similar) && !$('#allowSimilar').checked)
  submit.textContent = saving ? 'Saving…' : 'Confirm import'
  for (const button of dialog.querySelectorAll('button.close, #replaceFile, #cancelImport, #allowSimilar')) {
    button.disabled = saving
  }
}

function showPreview(result) {
  preview = result
  if (result.duplicate) {
    $('#mapping').hidden = true
    submit.hidden = true
    status('Already counted in ' + result.duplicate.filename + '. No changes were made.', true)
    return
  }
  const { sheets, sheet, columns, nameColumn, countColumn } = result
  $('#mapping').hidden = false
  $('#sheetLabel').hidden = !sheets.length
  $('#sheet').replaceChildren(...sheets.map(s => new Option(s, s)))
  $('#sheet').value = sheet
  $('#nameCol').replaceChildren(...columns.map((s, i) => new Option(s, i)))
  $('#nameCol').value = nameColumn
  $('#countCol').replaceChildren(new Option('Count each row once', 'none'))
  columns.forEach((s, i) => {
    if (i !== nameColumn) $('#countCol').add(new Option('Use ' + s, i))
  })
  $('#countCol').value = countColumn ?? 'none'
  $('#hasHeader').checked = result.header
  $('#newCount').textContent = format(result.newNames)
  $('#updateCount').textContent = format(result.updatedNames)
  $('#addCount').textContent = '+' + format(result.occurrences)
  $('#reading').textContent = format(result.rows) + (result.rows === 1 ? ' row' : ' rows') +
    (countColumn === null ? ' · Counting repeats.' : ' · Adding values from “' + columns[countColumn] + '”.') +
    (result.multi ? ' Counting each word separately in ' + format(result.multi) + ' multi-name cells.' : '') +
    ' Both dictionary counts increase by the amount shown.'
  $('#issues').hidden = !result.invalid
  $('#issues').textContent = 'Fix ' + format(result.invalid) + ' invalid row(s) before importing.\n' + result.issues.join('\n')
  $('#similar').hidden = !result.similar
  $('#allowSimilar').checked = false
  $('#similar span').textContent = 'These totals match ' + result.similar + '. I confirm these are new observations.'
  $('#review').hidden = false
  offset = 0
  renderRows()
}

async function review(options = {}) {
  const id = ++requestId
  panel('preview')
  $('#fileLabel').textContent = file.name
  $('#review').hidden = true
  $('#mapping').disabled = true
  $('#retry').hidden = true
  preview = null
  submit.hidden = false
  controls()
  status('Reading the file and checking for duplicates…')
  try {
    const params = new URLSearchParams({ filename: file.name, ...options })
    const result = await request('/preview?' + params, file)
    if (id !== requestId) return
    status()
    showPreview(result)
  } catch (error) {
    if (id === requestId) status(error.message, true)
  } finally {
    if (id === requestId) {
      $('#mapping').disabled = false
      controls()
    }
  }
}

function remap() {
  const nameColumn = $('#nameCol').value
  const count = $('#countCol').value
  review({ sheet: $('#sheet').value, header: $('#hasHeader').checked,
    nameColumn, countColumn: count === nameColumn ? 'none' : count })
}

function openFile(chosen) {
  if (!chosen) return
  if (!/\.(csv|xlsx)$/i.test(chosen.name)) return status('Choose a CSV or XLSX file.', true)
  if (chosen.size > 10 * 1024 * 1024) return status('Choose a file up to 10 MB.', true)
  file = chosen
  review()
}

function summary(record) {
  return format(record.newNames) + ' new names · ' + format(record.updatedNames) +
    ' updated · +' + format(record.occurrences) + ' occurrences'
}

async function history() {
  panel('history')
  const element = $('#historyPanel')
  element.replaceChildren()
  const back = document.createElement('button')
  back.className = 'plain'
  back.textContent = '← Back to import'
  back.onclick = reset
  element.append(back)
  status('Loading import history…')
  const id = ++requestId
  try {
    const { history } = await request('')
    if (id !== requestId) return
    status()
    if (!history.length) status('No imports yet. Confirmed files will appear here.')
    for (const item of history) {
      const row = document.createElement('section')
      const title = document.createElement('strong')
      title.textContent = item.filename
      const detail = document.createElement('small')
      detail.textContent = [new Date(item.date).toLocaleString(), item.sheet,
        format(item.rows) + ' rows', item.weighted ? 'Frequency column' : 'Repeated names'].filter(Boolean).join(' · ')
      const counts = document.createElement('p')
      counts.textContent = summary(item)
      row.append(title, detail, counts)
      element.append(row)
    }
  } catch (error) {
    if (id === requestId) status(error.message, true)
  }
}

export function setupImports(refresh) {
  if (!['127.0.0.1', 'localhost'].includes(location.hostname)) return
  $('#openImport').hidden = false
  $('#openImport').onclick = () => { reset(); dialog.showModal() }
  dialog.onclose = reset
  dialog.oncancel = event => { if (saving) event.preventDefault() }
  dialog.addEventListener('click', event => {
    if (saving && event.target === dialog) event.stopImmediatePropagation()
  }, true)
  $('#drop').onclick = () => { choose.value = ''; choose.click() }
  choose.onchange = () => openFile(choose.files[0])
  $('#drop').ondragover = event => {
    event.preventDefault()
    $('#drop').classList.add('dragging')
  }
  $('#drop').ondragleave = () => $('#drop').classList.remove('dragging')
  $('#drop').ondrop = event => {
    event.preventDefault()
    $('#drop').classList.remove('dragging')
    if (event.dataTransfer.files.length !== 1) return status('Drop one file at a time.', true)
    openFile(event.dataTransfer.files[0])
  }
  $('#replaceFile').onclick = reset
  $('#cancelImport').onclick = $('#done').onclick = () => dialog.close()
  $('#sheet').onchange = () => review({ sheet: $('#sheet').value })
  $('#hasHeader').onchange = () => review({ sheet: $('#sheet').value, header: $('#hasHeader').checked })
  $('#retry').onclick = $('#nameCol').onchange = $('#countCol').onchange = remap
  $('#nextChanges').onclick = () => { offset += pageSize; renderRows() }
  $('#prevChanges').onclick = () => { offset -= pageSize; renderRows() }
  $('#allowSimilar').onchange = controls
  $('#historyButton').onclick = history
  submit.onclick = async () => {
    if (!preview?.token || saving) return
    saving = true
    controls()
    $('#mapping').disabled = true
    status('Saving counts and rebuilding the dictionary…')
    try {
      const result = await request('/confirm', JSON.stringify({
        token: preview.token, allowSimilar: $('#allowSimilar').checked
      }))
      preview = null
      panel('success')
      $('#savedSummary').textContent = summary(result) + '. The dictionary now contains ' + format(result.size) + ' names.'
      try { await refresh() } catch { status('Saved. Reload the page to see your changes.', true) }
    } catch (error) {
      preview = null
      status(error.message, true)
      $('#retry').hidden = false
      submit.hidden = true
    } finally {
      saving = false
      controls()
      $('#mapping').disabled = false
    }
  }
}
