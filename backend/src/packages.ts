import type { Kind, Manifest, Requirements } from './contracts.js'
import { openPromise } from 'yauzl'
import { crc32 } from 'node:zlib'
import { createReadStream } from 'node:fs'
import { createHash } from 'node:crypto'
import { parts } from '../public/versions.js'

export const limits = { library: 128 * 2 ** 20, ide: 4 * 2 ** 30 }

export async function digest(file: string) {
  const hash = createHash('sha256')
  for await (const block of createReadStream(file)) hash.update(block)
  return hash.digest('hex')
}

export function validPath(path: string) {
  if (
    typeof path !== 'string' ||
    path
      .split('/')
      .some(
        (part) =>
          !part ||
          /[\x00-\x1f\\:*?"<>|]|[ .]$/.test(part) ||
          /^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *(?:\.|$)|^\.sulang-installed$/i.test(part),
      )
  ) {
    throw new Error('支持库文件路径无效')
  }
  return path
}

function checkManifest(m: Manifest, paths: string[]): Requirements {
  parts(m.version)
  if (typeof m.id !== 'string' || (m.name !== undefined && typeof m.name !== 'string'))
    throw new Error('清单 ID 或名称无效')
  if ([m.api_version, m.manifest_version, m.ide_version].some((value) => value === null))
    throw new Error('清单版本字段不能为 null')
  const manifest_version = m.manifest_version ?? 1
  const api_version = m.api_version ?? '1.0.0'
  const ide_version = m.ide_version ?? ''
  if (!Number.isSafeInteger(manifest_version) || manifest_version < 1) throw new Error('清单版本无效')
  parts(api_version)
  if (
    typeof ide_version !== 'string' ||
    (ide_version &&
      ide_version
        .split(',')
        .some(
          (value) =>
            !/^(?:(?:>=|<=|==|!=|~=|>|<)?\s*[vV]?\d+(?:\.\d+){0,3}(?:[-+][A-Za-z0-9.-]+)?|(?:==)?\d+(?:\.\d+){0,3}\.\*)$/.test(
              value.trim(),
            ),
        ))
  ) {
    throw new Error('IDE 版本范围无效')
  }
  if (!['static', 'dynamic', 'module', 'component', 'dui_component'].includes(m.kind ?? 'dynamic'))
    throw new Error('支持库类型无效')
  const files = new Set(paths)
  const list = (key: keyof Manifest) => {
    const values = m[key] ?? []
    if (!Array.isArray(values) || new Set(values).size !== values.length)
      throw new Error(key + ' 字段格式错误或重复')
    return values.map(validPath)
  }
  const declared = new Set(list('files'))
  for (const path of declared) if (!files.has(path)) throw new Error('支持库不完整，缺少 ' + path)
  const required = [
    ...list('headers'),
    ...list('sources'),
    ...list('runtime_files'),
    ...[m.component_runtime, m.component_adapter, m.symbol_index].filter((value): value is string => !!value),
    ...list('libraries').filter((name) => /\/|\.(lib|dll|a|so|dylib)$/i.test(name)),
  ]
  for (const path of required) if (!declared.has(path)) throw new Error('files 未包含 ' + path)
  for (const dir of [...list('include_dirs'), ...list('library_dirs')]) {
    if (!paths.some((path) => path.startsWith(dir + '/'))) throw new Error('支持库不完整，缺少目录 ' + dir)
  }
  if (['component', 'dui_component'].includes(m.kind ?? '') && !m.headers?.length)
    throw new Error('组件库缺少头文件')
  return { manifest_version, api_version, ide_version }
}

// 流式校验 ZIP，不在服务器上解压或执行支持库代码。
type Inspected = { manifest: Manifest; requirements: Requirements }
type IdePackage = { manifest?: undefined; requirements?: undefined }
export function inspect(file: string, kind: 'library'): Promise<Inspected>
export function inspect(file: string, kind: Kind): Promise<Inspected | IdePackage>
export async function inspect(file: string, kind: Kind): Promise<Inspected | IdePackage> {
  const zip = await openPromise(file, { strictFileNames: true })
  const paths: string[] = [],
    seen = new Set()
  let manifest: Manifest | undefined,
    prefix = '',
    size = 0
  try {
    if (!zip.entryCount || (kind === 'library' && zip.entryCount > 10000)) throw new Error('ZIP 文件数无效')
    for await (const entry of zip.eachEntry()) {
      const name = entry.fileName
      const dir = name.endsWith('/')
      const isManifest = kind === 'library' && !dir && name.toLowerCase().endsWith('.sulib')
      size += entry.uncompressedSize
      if (kind === 'library') {
        const key = validPath(dir ? name.slice(0, -1) : name).toLowerCase()
        if (seen.has(key) || entry.externalFileAttributes >>> 28 === 10) throw new Error('存在重复路径或链接')
        seen.add(key)
        if (size > 512 * 2 ** 20 || (isManifest && entry.uncompressedSize > 2 ** 21))
          throw new Error('支持库解压大小超限')
        paths.push(name)
      }
      if (dir) continue
      let crc = 0
      const chunks: Buffer[] = []
      for await (const chunk of await zip.openReadStreamPromise(entry)) {
        crc = crc32(chunk, crc)
        if (isManifest) chunks.push(chunk)
      }
      if (crc !== entry.crc32) throw new Error('ZIP 文件 CRC 校验失败')
      if (isManifest) {
        if (manifest || name.split('/').length > 2) throw new Error('需要唯一的根目录或一级目录清单')
        manifest = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks)))
        prefix = name.slice(0, name.lastIndexOf('/') + 1)
      }
    }
  } finally {
    zip.close()
  }
  if (kind === 'ide') return {}
  if (!manifest || paths.some((path) => !path.startsWith(prefix)))
    throw new Error('需要一份 .sulib 清单及唯一的库目录')
  const requirements = checkManifest(
    manifest,
    paths.map((path) => path.slice(prefix.length)),
  )
  return { manifest, requirements }
}
