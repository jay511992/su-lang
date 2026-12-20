import type { Store } from './store.js'
import type { Library, Manifest } from './contracts.js'
interface Source {
  info: Library & { builtin: string }
  folder: string
  base: string
  files: string[]
}
// 源码从项目 lib 读取，独立部署包只带清单及清单明确列出的文件。
import { existsSync, readFileSync, readdirSync, createWriteStream, realpathSync, statSync } from 'node:fs'
import { mkdtemp, rm } from 'node:fs/promises'
import { join, relative, isAbsolute, sep } from 'node:path'
import { pipeline } from 'node:stream/promises'
import { ZipFile } from 'yazl'
import { validPath, limits } from './packages.js'
import { compare, validateTarget } from '../public/versions.js'

export function bundled(root: string): Source[] {
  const dir = existsSync(join(root, 'lib')) ? join(root, 'lib') : join(root, '../lib')
  const result: Source[] = []
  if (!existsSync(dir)) return result
  for (const folder of readdirSync(dir, { withFileTypes: true })) {
    if (!folder.isDirectory()) continue
    const base = join(dir, folder.name)
    for (const name of readdirSync(base).filter((s) => s.endsWith('.sulib'))) {
      const m: Manifest = JSON.parse(readFileSync(join(base, name), 'utf8'))
      validateTarget(m.id, m.version)
      const files = [...new Set([name, ...(m.files ?? [])])]
      result.push({
        info: {
          key: m.id,
          name: m.name || m.id,
          builtin: m.version,
          description: m.documentation || m.description || '',
        },
        folder: folder.name,
        base,
        files,
      })
    }
  }
  return result
}

export function declaredFiles(source: Source) {
  const base = realpathSync(source.base)
  return source.files.map((name) => {
    validPath(name)
    const path = realpathSync(join(base, name))
    const rel = relative(base, path)
    if (isAbsolute(rel) || rel.split(sep)[0] === '..' || !statSync(path).isFile()) {
      throw new Error('无效的内置库文件 ' + name)
    }
    return { name, path }
  })
}

export async function publishBuiltins(store: Store, sources: Source[]) {
  for (const source of sources) {
    const { key, builtin: version } = source.info
    // 下架状态同样属于历史记录，重启不得自动恢复或覆盖。
    if (
      store
        .history()
        .some(
          (row) =>
            row.kind === 'library' &&
            row.key.toLowerCase() === key.toLowerCase() &&
            compare(row.version, version) === 0,
        )
    )
      continue

    const dir = await mkdtemp(join(store.files, '.builtin-'))
    try {
      const entries = declaredFiles(source)
      const file = join(dir, 'library.zip')
      const zip = new ZipFile()
      const done = pipeline(zip.outputStream, createWriteStream(file))
      zip.on('error', (error) => zip.outputStream.emit('error', error))
      for (const { name, path } of entries) zip.addFile(path, name)
      zip.end()
      await done
      const size = statSync(file).size
      if (size > limits.library) throw new Error('内置库超出大小限制')
      await store.publish(file, 'library', size, { key, version }, { builtin: true })
    } catch (error) {
      console.warn('未能发布内置库', key, version, String(error))
    } finally {
      await rm(dir, { recursive: true, force: true })
    }
  }
}
