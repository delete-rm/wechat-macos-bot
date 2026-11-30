#!/usr/bin/env node
/**
 * Stamp market/index.json with the commit that actually contains the plugin.
 *
 * The market pins every Git version to a full commit SHA. A placeholder would
 * install nothing, so the publisher runs this after pushing and commits the
 * stamped index (or serves it from a release branch).
 */

import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const indexPath = join(here, 'index.json')
const repoRoot = execFileSync('git', ['rev-parse', '--show-toplevel'], { cwd: here, encoding: 'utf8' }).trim()
const commit = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: repoRoot, encoding: 'utf8' }).trim()

const pluginDir = 'dsh-onebot-control'
const tracked = execFileSync('git', ['ls-files', '--', pluginDir], { cwd: repoRoot, encoding: 'utf8' })
if (!tracked.trim()) {
  throw new Error(`${pluginDir} is not tracked; commit it before stamping the market index`)
}

// A stamped commit that does not contain the browser half installs a package
// whose card never appears, and the failure surfaces only after a user installs
// it. Check the files the bundle promises, not just the directory.
const required = [
  'package.json',
  'index.js',
  'admin.js',
  'control-client.js',
  'tasks.js',
  'client.js',
  'cordis.patch.yml',
  'locale/zh.json',
]
const trackedFiles = new Set(tracked.split('\n').filter(Boolean))
const missing = required
  .map((file) => `${pluginDir}/${file}`)
  .filter((file) => !trackedFiles.has(file))
if (missing.length > 0) {
  throw new Error(`commit is missing plugin files: ${missing.join(', ')}`)
}

const index = JSON.parse(readFileSync(indexPath, 'utf8'))
let stamped = 0
for (const plugin of index.plugins) {
  for (const version of plugin.versions) {
    if (version.source?.type !== 'git') continue
    version.source.commit = commit
    stamped += 1
  }
}
writeFileSync(indexPath, `${JSON.stringify(index, null, 2)}\n`)
console.log(`stamped ${stamped} git version(s) at ${commit}`)
