import type { IncomingMessage } from 'node:http'
import type { Store } from './store.js'
import { createServer } from 'node:http'
import { open } from 'node:fs/promises'
import { pipeline } from 'node:stream/promises'

export async function readJson<T>(req: IncomingMessage): Promise<T> {
  const chunks = []
  let size = 0
  for await (const chunk of req) {
    size += chunk.length
    if (size > 65536) throw new Error('请求内容过长')
    chunks.push(chunk)
  }
  return JSON.parse(Buffer.concat(chunks).toString())
}

export function createApi(store: Store) {
  return createServer(async (req, res) => {
    function json(data: unknown, code = 200) {
      res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' })
      res.end(JSON.stringify(data))
    }
    try {
      const path = (req.url ?? '').split('?')[0]
      if (req.method === 'GET') {
        if (path === '/api/v1/health') return json({ ok: true })
        if (path === '/api/v1/catalog') return json({ releases: store.catalog() })
        if (path === '/api/v1/libraries') return json({ releases: store.catalog(true) })
        const match = path.match(/^\/api\/v1\/packages\/([a-f0-9]{64})$/)
        const file = match && store.artifact(match[1])
        if (file) {
          const handle = await open(file)
          try {
            res.writeHead(200, {
              'Content-Type': 'application/zip',
              'Content-Length': (await handle.stat()).size,
            })
            await pipeline(handle.createReadStream(), res)
          } finally {
            await handle.close()
          }
          return
        }
      }
      if (req.method === 'POST') {
        if (req.headers['content-type']?.split(';')[0] !== 'application/json')
          return json({ error: '请提交 JSON' }, 415)
        if (path === '/api/v1/feedback') return json(store.submit(await readJson(req)), 201)
        if (path === '/api/v1/feedback/status') {
          const result = store.status(await readJson(req))
          if (result) return json(result)
        }
      }
      json({ error: '资源不存在' }, 404)
    } catch {
      if (!res.headersSent) json({ error: '请求无效或资源不可用' }, 400)
    }
  })
}
