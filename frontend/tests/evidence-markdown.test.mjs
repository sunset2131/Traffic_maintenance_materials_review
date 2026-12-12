import assert from 'node:assert/strict'
import { parseReading, searchReading, downloadName } from '../src/lib/evidenceMarkdown.js'

const doc = parseReading(String.raw`# 原件
    - 内层
| 字段 | 备注 |
| --- | --- |
| a\|b | \<script\> |

| 另一表 |
| --- |
| https\://example\.org |`)
assert.deepEqual(doc.blocks.map(b => b.type), ['heading', 'item', 'table', 'table'])
assert.equal(doc.blocks[1].depth, 1)
assert.deepEqual(doc.lines, ['原件', '内层', '字段', '备注', 'a|b', '<script>', '另一表', 'https://example.org'])
assert.deepEqual(searchReading(doc.lines, '|'), [{ index: 4, start: 1 }])
assert.equal(searchReading(['a'.repeat(501)], 'a').length, 500)
assert.deepEqual(searchReading(doc.lines, ''), [])
assert.equal(downloadName('../path/部门\\记录.docx'), '记录.md')
assert.equal(downloadName('con.xlsx'), 'material.md')
assert.equal(downloadName('test\u202e.md.exe'), 'test.md.md')

const max = '中'.repeat(699050) + '12'
assert.equal(parseReading(max).lines[0].length, max.length)
assert.throws(() => parseReading(max + '1'), /复杂/)
const table = '| a | b |\n| --- | --- |\n' + '| a | b |\n'.repeat(4999)
assert.equal(parseReading(table).blocks[0].rows.length, 4999)
assert.throws(() => parseReading(table + '| a | b |'), /复杂/)
assert.throws(() => parseReading(' '.repeat(128) + '- entry'), /复杂/)
assert.throws(() => parseReading('p\n'.repeat(15001)), /复杂/)
console.log('Evidence Markdown rendering, limits, search and download tests passed')
