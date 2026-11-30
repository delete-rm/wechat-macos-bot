#!/usr/bin/env node
/**
 * Serve this directory as a DSH plugin market over loopback HTTP.
 *
 * DSH rejects redirects and expects a directly reachable index URL, so a local
 * static server is the shortest path to "install from the Discover tab" before
 * the repository is public. The index still points at the published Git commit.
 */

import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { extname, join, normalize } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('.', import.meta.url))
const port = Number(process.env.WXBOT_MARKET_PORT || 36062)
const types = {
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.md': 'text/markdown; charset=utf-8',
}

const server = createServer(async (request, response) => {
  const url = new URL(request.url || '/', `http://127.0.0.1:${port}`)
  const path = normalize(decodeURIComponent(url.pathname)).replace(/^([/\\])+/, '')
  if (path.includes('..')) {
    response.writeHead(400).end('bad path')
    return
  }
  try {
    const body = await readFile(join(root, path || 'index.json'))
    response.writeHead(200, {
      'content-type': types[extname(path)] || 'application/octet-stream',
      'cache-control': 'no-store',
    })
    response.end(body)
  } catch {
    response.writeHead(404).end('not found')
  }
})

server.listen(port, '127.0.0.1', () => {
  console.log(`market index: http://127.0.0.1:${port}/index.json`)
})
