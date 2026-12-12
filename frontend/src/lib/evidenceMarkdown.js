// Parse only the subset produced by document_service/markdown.py. All content
// stays text, including HTML, URLs, image syntax and document-supplied IDs.
export function parseReading(source) {
  const limit = () => { throw new Error('正文排版过于复杂，请查看源文件版式。') }
  if (new TextEncoder().encode(source).length > 2 * 1024 * 1024) limit()
  const blocks = []
  const lines = []
  let count = 0
  let cells = 0
  let table = null
  const charge = (n) => { if ((count += n) > 30000) limit() }
  const addText = (value) => {
    charge(1)
    return lines.push(value.replace(/\\([\\\x60*_{}\[\]()<>#+.!|~&:@=\-])/g, '$1')) - 1
  }
  function row(line) {
    const result = []
    let start = 1
    for (let i = 1; i < line.length; i++) {
      if (line[i] === '\\') { i++; continue }
      if (line[i] !== '|') continue
      if (++cells > 10000) limit()
      result.push(addText(line.slice(start, i).trim()))
      start = i + 1
    }
    return result
  }
  // Iterate rather than splitting a document containing millions of line breaks.
  let pendingHeader = null
  let previousEnd = -1
  let lineCount = 0
  for (const match of source.matchAll(/[^\n]+/g)) {
    if (++lineCount > 30000) limit()
    if (match.index > previousEnd + 1) table = null
    previousEnd = match.index + match[0].length
    const raw = match[0].trimEnd()
    if (!raw) continue
    if (pendingHeader !== null) {
      if (/^\|(?: *--- *\|)+$/.test(raw)) {
        table = { type: 'table', header: row(pendingHeader), rows: [] }
        blocks.push(table)
        pendingHeader = null
        continue
      }
      blocks.push({ type: 'p', index: addText(pendingHeader) })
      pendingHeader = null
    }
    if (raw.startsWith('|') && raw.endsWith('|') && raw.length > 1) {
      if (table) {
        charge(1)
        const values = row(raw)
        if (values.length !== table.header.length) limit()
        table.rows.push(values)
      } else pendingHeader = raw
      continue
    }
    table = null
    const heading = /^(#{1,6}) (.+)$/.exec(raw)
    const item = /^( *)(-|\d+\.) (.+)$/.exec(raw)
    charge(1)
    if (heading) {
      blocks.push({ type: 'heading', level: heading[1].length, index: addText(heading[2]) })
    } else if (item) {
      const depth = Math.floor(item[1].length / 4)
      if (depth >= 32) limit()
      blocks.push({ type: 'item', depth, marker: item[2] === '-' ? '•' : item[2], index: addText(item[3]) })
    } else blocks.push({ type: 'p', index: addText(raw) })
  }
  if (pendingHeader !== null) blocks.push({ type: 'p', index: addText(pendingHeader) })
  if (!lines.length) throw new Error('没有可阅读的正文。')
  return { blocks, lines }
}

export function searchReading(lines, query) {
  const matches = []
  if (!query) return matches
  for (let i = 0; i < lines.length; i++) {
    let start = lines[i].indexOf(query)
    while (start >= 0) {
      matches.push({ index: i, start })
      if (matches.length === 500) return matches
      start = lines[i].indexOf(query, start + query.length)
    }
  }
  return matches
}

export function downloadName(name) {
  let safe = String(name || '').split(/[/\\]/).at(-1)
    .replace(/[\x00-\x1f\x7f<>:"|?*\u202a-\u202e\u2066-\u2069]/g, '')
    .replace(/\.[^.]+$/, '').trim().slice(0, 72).replace(/[. ]+$/, '')
  if (!safe || /^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(safe)) safe = 'material'
  return safe + '.md'
}
