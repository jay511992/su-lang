import type { Release } from '../src/contracts.js'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { once } from 'node:events'
import { spawn } from 'node:child_process'
import { createInterface } from 'node:readline'
import { ZipFile } from 'yazl'
import { compare, validateTarget } from '../public/versions.js'
import { bundled, publishBuiltins } from '../src/builtins.js'
import { Store } from '../src/store.js'

test('数字版本比较与递增限制', () => {
  assert.ok(compare('1.10', '1.9') > 0)
  assert.equal(compare('1', '01.0.0'), 0)
  const row = { key: 'demo', name: '测试库', builtin: '1.0', highest: '2.0' }
  assert.throws(() => validateTarget('demo', '2', row))
  assert.throws(() => validateTarget('Demo', '3', row))
  validateTarget('demo', '2.1', row)
})

async function pack(version: string, id = 'demo') {
  const zip = new ZipFile()
  zip.addBuffer(
    Buffer.from(JSON.stringify({ id, version, name: '测试库', ide_version: '>=0.1' })),
    'demo.sulib',
  )
  zip.end()
  const chunks: Buffer[] = []
  for await (const chunk of zip.outputStream) chunks.push(Buffer.from(chunk))
  return Buffer.concat(chunks)
}

test('原有数据库补录清单，工单和历史包仍可读取', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'sulang-store-'))
  const db = new Store(dir, [])
  try {
    const file = join(dir, 'test.zip')
    const bytes = await pack('1.0')
    await writeFile(file, bytes)
    const item = await db.publish(file, 'library', bytes.length, { key: 'demo', version: '1.0' })
    const { ticket } = db.submit({ category: '其他', body: '测试' })
    db.db.exec('DELETE FROM library_versions')
    await db.migrate()
    assert.deepEqual(db.catalog(), [item])
    assert.equal(db.status({ ticket })?.status, '待处理')
  } finally {
    db.db.close()
    await rm(dir, { recursive: true, force: true })
  }
})

test('通过管理页发布、撤下和恢复，客户端获取版本和反馈', { timeout: 30000 }, async () => {
  const dir = await mkdtemp(join(tmpdir(), 'sulang-node-'))
  const child = spawn(process.execPath, ['server.js', '--stop-on-eof'], {
    cwd: join(import.meta.dirname, '..'),
    windowsHide: true,
    env: {
      ...process.env,
      SULANG_DATA_DIR: dir,
      SULANG_ADMIN_PORT: '0',
      SULANG_API_PORT: '0',
      SULANG_ADMIN_PASSWORD: 'testing',
    },
  })
  const exited = once(child, 'exit')
  try {
    const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
    const api = (await lines.next()).value.split(' ').at(-1) + '/api/v1'
    const web = (await lines.next()).value.split(' ').at(-1)
    async function admin(path: string, data: object, file?: Buffer) {
      const headers: Record<string, string> = {
        Authorization: 'Basic ' + Buffer.from('admin:testing').toString('base64'),
        'X-SuLang-Admin': '1',
      }
      if (file) headers['X-Release'] = Buffer.from(JSON.stringify(data)).toString('base64')
      const res = await fetch(web + path, {
        method: 'POST',
        headers,
        body: file ? new Uint8Array(file) : JSON.stringify(data),
      })
      const body = await res.json()
      assert.equal(res.status, 200, body.error)
      return body
    }
    const post = async (path: string, data: object) =>
      (
        await fetch(api + path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(data),
        })
      ).json()
    const list = async () =>
      (await (await fetch(api + '/libraries')).json()).releases.filter((row: Release) => row.key === 'demo')
    const target = { key: 'demo', version: '1.2' }
    for (const version of ['1.1', '1.2'])
      await admin('/publish/library', { ...target, version }, await pack(version))
    assert.equal((await list())[0].version, '1.2')
    await admin('/visibility', { ...target, active: false })
    assert.equal((await list())[0].version, '1.1')
    await admin('/visibility', { ...target, active: true })
    assert.equal((await list()).length, 2)
    const { ticket } = await post('/feedback', { category: '功能建议', body: '测试' })
    assert.equal((await admin('/dashboard', {})).tickets[0].ticket, ticket)
    await admin('/respond', { ticket, status: '已解决', reply: '已更新' })
    assert.equal((await post('/feedback/status', { ticket })).reply, '已更新')
  } finally {
    child.stdin.end()
    await exited
    await rm(dir, { force: true, recursive: true })
  }
})

test('已有更高版本时补发内置版本，下架后重启不重复发布', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'sulang-builtin-'))
  const source = bundled(join(import.meta.dirname, '../..')).find((row) => row.info.key === 'testlib')
  assert.ok(source)
  const db = new Store(dir, [source.info])
  try {
    const file = join(dir, 'update.zip')
    const bytes = await pack('9.0', 'testlib')
    await writeFile(file, bytes)
    await db.publish(file, 'library', bytes.length, { key: 'testlib', version: '9.0' })
    await publishBuiltins(db, [source])
    assert.deepEqual(
      db.catalog(true).map((row) => row.version),
      ['9.0', source.info.builtin],
    )
    assert.equal(db.catalog()[0].version, '9.0')
    await db.visibility({ key: 'testlib', version: source.info.builtin, active: false })
    await publishBuiltins(db, [source])
    assert.equal(db.history().length, 2)
    assert.deepEqual(
      db.catalog(true).map((row) => row.version),
      ['9.0'],
    )
  } finally {
    db.db.close()
    await rm(dir, { recursive: true, force: true })
  }
})
