import type { IncomingMessage } from 'node:http'
import type { AddressInfo } from 'node:net'
import type { Kind, Visibility, Reply, Publication, DashboardQuery } from './src/contracts.js'
import { existsSync } from 'node:fs'
import { createServer } from 'node:http'
import { randomBytes, timingSafeEqual } from 'node:crypto'
import { createWriteStream } from 'node:fs'
import { readFile, mkdtemp, rm } from 'node:fs/promises'
import { homedir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { pipeline } from 'node:stream/promises'
import { once } from 'node:events'

import { Store } from './src/store.js'
import { bundled, publishBuiltins } from './src/builtins.js'
import { createApi, readJson } from './src/api.js'
import { limits } from './src/packages.js'

const here = dirname(fileURLToPath(import.meta.url))
const root = existsSync(join(here, 'public/index.html')) ? here : dirname(here)
const env = process.env
const sources = bundled(root)
const store = new Store(
  env.SULANG_DATA_DIR || join(homedir(), '.sulang', 'server'),
  sources.map((source) => source.info),
)
await store.migrate()
await publishBuiltins(store, sources)
const password = env.SULANG_ADMIN_PASSWORD || randomBytes(18).toString('base64url')
const auth = Buffer.from('Basic ' + Buffer.from('admin:' + password).toString('base64'))
const assets = new Map([
  ['/versions.js', ['versions.js', 'text/javascript']],
  ['/', ['index.html', 'text/html']],
  ['/app.js', ['app.js', 'text/javascript']],
  ['/style.css', ['style.css', 'text/css']],
])
async function publish(req: IncomingMessage, kind: Kind) {
  const length = Number(req.headers['content-length'])
  if (!Number.isSafeInteger(length) || length <= 0 || length > limits[kind]) {
    throw new Error('上传文件为空或超出限制')
  }
  const meta: Publication = JSON.parse(
    Buffer.from(String(req.headers['x-release'] || ''), 'base64').toString(),
  )
  const folder = await mkdtemp(join(store.files, '.upload-'))
  try {
    const file = join(folder, 'upload.zip')
    await pipeline(req, createWriteStream(file, { flags: 'wx' }))
    return await store.publish(file, kind, length, meta)
  } finally {
    await rm(folder, { recursive: true, force: true })
  }
}

let origin: string
const server = createServer({ maxHeaderSize: 65536 }, async (req, res) => {
  res.setHeader('Cache-Control', 'no-store')
  res.setHeader(
    'Content-Security-Policy',
    "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
  )
  res.setHeader('X-Content-Type-Options', 'nosniff')
  if ('http://' + req.headers.host !== origin || (req.headers.origin && req.headers.origin !== origin)) {
    return res.writeHead(403).end()
  }
  const given = Buffer.from(req.headers.authorization || '')
  if (given.length !== auth.length || !timingSafeEqual(given, auth)) {
    return res.writeHead(401, { 'WWW-Authenticate': 'Basic realm="SuLang", charset="UTF-8"' }).end()
  }
  try {
    if (req.method === 'GET' && req.url && assets.has(req.url)) {
      const [file, mime] = assets.get(req.url)!
      const body = await readFile(join(file.endsWith('.js') ? here : root, 'public', file))
      return res.writeHead(200, { 'Content-Type': mime + '; charset=utf-8' }).end(body)
    }
    if (req.method !== 'POST' || req.headers['x-sulang-admin'] !== '1') return res.writeHead(404).end()
    res.setHeader('Content-Type', 'application/json; charset=utf-8')
    let result
    if (req.url === '/dashboard') {
      const { page, status } = await readJson<DashboardQuery>(req)
      result = store.dashboard({ page, status })
    } else if (req.url === '/visibility') {
      const { key, version, active } = await readJson<Visibility>(req)
      result = await store.visibility({ key, version, active })
    } else if (req.url === '/respond') {
      const { ticket, status, reply } = await readJson<Reply>(req)
      result = store.respond({ ticket, status, reply })
    } else if (req.url === '/publish/library' || req.url === '/publish/ide') {
      result = await publish(req, req.url === '/publish/ide' ? 'ide' : 'library')
    } else return res.writeHead(404).end()
    res.end(JSON.stringify(result))
  } catch (error) {
    res.writeHead(400).end(JSON.stringify({ error: error instanceof Error ? error.message : '管理请求失败' }))
  }
})
server.requestTimeout = 1800000
server.listen(Number(env.SULANG_ADMIN_PORT || 8766), '127.0.0.1')
await once(server, 'listening')
origin = 'http://127.0.0.1:' + (server.address() as AddressInfo).port
const api = createApi(store)
function stop() {
  for (const service of [api, server]) {
    service.close()
    service.closeAllConnections()
  }
}
process.on('SIGINT', stop)
process.on('SIGTERM', stop)
if (process.argv.includes('--stop-on-eof')) process.stdin.resume().on('end', stop)
if (!process.argv.includes('--admin-only')) {
  api.listen(Number(env.SULANG_API_PORT || 8765), '127.0.0.1')
  await once(api, 'listening')
  console.log('SuLang 服务 http://127.0.0.1:' + (api.address() as AddressInfo).port)
}
console.log('SuLang Web ' + origin)
console.log('管理员 admin' + (env.SULANG_ADMIN_PASSWORD ? '' : '   本次密码 ' + password))
