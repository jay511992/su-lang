import type {
  Release,
  Library,
  Kind,
  Publication,
  Visibility,
  Feedback,
  Reply,
  Ticket,
  Dashboard,
  DashboardQuery,
} from './contracts.js'
import { DatabaseSync } from 'node:sqlite'
import { randomUUID } from 'node:crypto'
import { existsSync, mkdirSync, renameSync } from 'node:fs'
import { join } from 'node:path'
import { digest, inspect } from './packages.js'
import { compare, parts, validateTarget } from '../public/versions.js'

const states = ['待处理', '处理中', '已解决', '已关闭']
const categories = ['问题报告', '功能建议', '支持库问题', '其他']
function text(value: unknown, max: number, optional = false) {
  if (
    typeof value !== 'string' ||
    value.includes('\0') ||
    [...value].length > max ||
    (!optional && !value.trim())
  ) {
    throw new Error('文本无效，最多 ' + max + ' 个字符')
  }
  return value.trim()
}

export class Store {
  readonly db: DatabaseSync
  readonly files: string
  readonly builtins: Library[]
  constructor(dir: string, builtins: Library[]) {
    this.files = join(dir, 'packages')
    this.builtins = builtins
    mkdirSync(this.files, { recursive: true })
    this.db = new DatabaseSync(join(dir, 'service.sqlite3'))
    this.db.exec(
      'PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS releases(kind TEXT,key TEXT COLLATE NOCASE,name TEXT,version TEXT,notes TEXT,sha256 TEXT,size INTEGER,PRIMARY KEY(kind,key,version));' +
        'CREATE TABLE IF NOT EXISTS library_versions(sha256 TEXT PRIMARY KEY,requirements TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1);' +
        "CREATE TABLE IF NOT EXISTS tickets(ticket TEXT PRIMARY KEY,category TEXT,body TEXT,contact TEXT,status TEXT,reply TEXT DEFAULT '',created TEXT DEFAULT CURRENT_TIMESTAMP,updated TEXT DEFAULT CURRENT_TIMESTAMP);",
    )
  }

  // 原有发布记录按包摘要补录兼容性，异常包保留历史但暂停提供下载。
  async migrate() {
    const missing = this.db
      .prepare(
        "SELECT r.* FROM releases r LEFT JOIN library_versions v USING(sha256) WHERE kind='library' AND v.sha256 IS NULL",
      )
      .all() as unknown as Release[]
    for (const row of missing) {
      let requirements = null
      try {
        requirements = await this.verify(row)
      } catch (error) {
        console.warn('暂停分发', row.key, row.version, String(error))
      }
      this.db
        .prepare('INSERT OR IGNORE INTO library_versions VALUES(?,?,?)')
        .run(row.sha256, JSON.stringify(requirements), Number(!!requirements))
    }
  }

  async verify(row: Release) {
    const file = join(this.files, row.sha256)
    if ((await digest(file)) !== row.sha256) throw new Error('包摘要不一致')
    const { manifest, requirements } = await inspect(file, 'library')
    if (
      manifest.id !== row.key ||
      manifest.version !== row.version ||
      (manifest.name ?? manifest.id) !== row.name
    )
      throw new Error('清单与发布记录不一致')
    return requirements
  }

  history(): Release[] {
    const rows = this.db
      .prepare(
        "SELECT r.*,v.requirements,v.active FROM releases r LEFT JOIN library_versions v ON r.kind='library' AND v.sha256=r.sha256 ORDER BY r.rowid DESC",
      )
      .all() as unknown as (Omit<Release, 'active'> & {
      requirements: string | null
      active: number | null
    })[]
    return rows.map(({ requirements, active, ...row }) =>
      row.kind === 'ide' ? row : { ...row, ...JSON.parse(requirements ?? '{}'), active: !!active },
    )
  }

  catalog(allLibraries = false, history = this.history()) {
    const rows = history
      .filter((row) => row.active || (!allLibraries && row.kind === 'ide'))
      .sort((a, b) => compare(b.version, a.version))
      .map(({ active, ...item }) => item)
    if (allLibraries) return rows
    const latest = new Map<string, Release>()
    for (const row of rows) {
      const key = row.kind + '/' + row.key.toLowerCase()
      if (!latest.has(key)) latest.set(key, row)
    }
    return [...latest.values()]
  }

  libraries(history: Release[]) {
    const result = new Map(this.builtins.map((row) => [row.key.toLowerCase(), { ...row }]))
    for (const item of history
      .filter((row) => row.kind === 'library')
      .sort((a, b) => compare(b.version, a.version))) {
      const id = item.key.toLowerCase()
      if (!result.has(id)) result.set(id, { key: item.key, name: item.name })
      const row = result.get(id)!
      row.highest ??= item.version
      if (item.active && !row.published) Object.assign(row, { published: item.version, name: item.name })
    }
    return [...result.values()]
  }

  async publish(file: string, kind: Kind, size: number, meta: Publication, { builtin = false } = {}) {
    parts(meta.version)
    if (kind === 'library') validateTarget(meta.key, meta.version)
    const { manifest, requirements } = await inspect(file, kind)
    let key = 'sulang-ide',
      name = 'SuLang IDE'
    if (kind === 'library') {
      if (!manifest || manifest.id !== meta.key) throw new Error('清单 ID 与所选支持库不一致')
      if (manifest.version !== meta.version)
        throw new Error('填写版本与清单版本 ' + manifest.version + ' 不一致')
      key = manifest.id
      name = text(manifest.name ?? key, 100)
      if (manifest.name && name !== manifest.name) throw new Error('库名不能带有首尾空格')
    }
    const version = meta.version
    const notes = text(
      meta.notes || String(manifest?.documentation || manifest?.description || '').slice(0, 4000),
      4000,
      true,
    )
    const sha256 = await digest(file)
    // 不在事务中等待文件上传或解压，提交前使用最新历史重新核对版本。
    this.db.exec('BEGIN IMMEDIATE')
    try {
      if (kind === 'library') {
        const row = this.libraries(this.history()).find(
          (item) => item.key.toLowerCase() === key.toLowerCase(),
        )
        if (builtin) {
          // 允许将本机版本补入已有更高版本的库，不能改变最新版本或覆盖同版。
          if (row?.key !== key || row.builtin !== version) throw new Error('内置版本与清单不符')
          if (
            this.history().some(
              (item) => item.kind === 'library' && item.key === key && compare(item.version, version) === 0,
            )
          ) {
            this.db.exec('ROLLBACK')
            return
          }
        } else validateTarget(key, version, row)
        this.db
          .prepare('INSERT INTO library_versions VALUES(?,?,1)')
          .run(sha256, JSON.stringify(requirements))
      }
      this.db
        .prepare('INSERT INTO releases VALUES(?,?,?,?,?,?,?)')
        .run(kind, key, name, version, notes, sha256, size)
      const target = join(this.files, sha256)
      if (!existsSync(target)) renameSync(file, target)
      this.db.exec('COMMIT')
      return { kind, key, name, version, notes, sha256, size, ...requirements }
    } catch (error) {
      this.db.exec('ROLLBACK')
      throw error
    }
  }

  async visibility({ key, version, active }: Visibility) {
    const row = this.db
      .prepare("SELECT * FROM releases WHERE kind='library' AND key=? COLLATE BINARY AND version=?")
      .get(key, version) as unknown as Release | undefined
    if (!row || typeof active !== 'boolean') throw new Error('支持库版本或状态无效')
    if (active) {
      const meta = await this.verify(row)
      this.db
        .prepare('UPDATE library_versions SET active=1,requirements=? WHERE sha256=?')
        .run(JSON.stringify(meta), row.sha256)
    } else this.db.prepare('UPDATE library_versions SET active=0 WHERE sha256=?').run(row.sha256)
    return { ok: true }
  }

  artifact(hash: string) {
    const row = this.db
      .prepare(
        "SELECT 1 FROM releases r LEFT JOIN library_versions v USING(sha256) WHERE r.sha256=? AND (r.kind='ide' OR v.active=1)",
      )
      .get(hash)
    return row ? join(this.files, hash) : null
  }

  submit({ category, body, contact = '' }: Feedback) {
    if (!categories.includes(category)) throw new Error('反馈类型无效')
    const ticket = randomUUID().replaceAll('-', '')
    this.db
      .prepare('INSERT INTO tickets(ticket,category,body,contact,status) VALUES(?,?,?,?,?)')
      .run(ticket, category, text(body, 4000), text(contact, 160, true), states[0])
    return { ticket }
  }

  status({ ticket }: Pick<Ticket, 'ticket'>) {
    return this.db.prepare('SELECT status,reply,updated FROM tickets WHERE ticket=?').get(text(ticket, 32))
  }

  respond({ ticket, status, reply }: Reply) {
    if (!states.includes(status)) throw new Error('工单状态无效')
    const result = this.db
      .prepare('UPDATE tickets SET status=?,reply=?,updated=CURRENT_TIMESTAMP WHERE ticket=?')
      .run(status, text(reply, 2000, true), text(ticket, 32))
    if (!result.changes) throw new Error('找不到工单')
    return { ok: true }
  }

  dashboard({ page = 1, status = '' }: DashboardQuery): Dashboard {
    const counts = Object.fromEntries(
      this.db
        .prepare('SELECT status,count(*) AS n FROM tickets GROUP BY status')
        .all()
        .map((row) => [String(row.status), Number(row.n)]),
    )
    const total = status ? counts[status] || 0 : Object.values(counts).reduce((a, b) => a + b, 0)
    page = Math.max(1, Math.min(Math.ceil(total / 20), Number(page) || 1))
    const tickets = this.db
      .prepare("SELECT * FROM tickets WHERE (?='' OR status=?) ORDER BY rowid DESC LIMIT 20 OFFSET ?")
      .all(status, status, (page - 1) * 20) as unknown as Ticket[]
    const releases = this.history()
    return {
      counts,
      states,
      page,
      total,
      tickets,
      releases,
      latest: this.catalog(false, releases),
      libraries: this.libraries(releases),
    }
  }
}
