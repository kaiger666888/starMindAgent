import test from 'node:test'
import assert from 'node:assert/strict'
import { wrapLabel } from '../src/components/graph/styles.js'

test('short labels stay on one line, long names keep only two lines', () => {
  const width = str => Array.from(str).length * 14
  assert.equal(wrapLabel('缩放点积', width), '缩放点积')
  assert.equal(wrapLabel('  缩放点积 \n ', width), '缩放点积')
  const rows=wrapLabel('旋转位置编码与长度外推算法的概念', width).split('\n')
  assert.equal(rows.length,2)
  assert.ok(rows[1].endsWith('…'))
  for (const line of rows) assert.ok(width(line)<=88)
})
