import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { version } from '../web/vendor/vue/vue.esm-browser.js'

const directory = new URL('../web/vendor/vue/', import.meta.url)
const pin = JSON.parse(await readFile(new URL('VENDOR.json', directory), 'utf8'))
const bundle = await readFile(new URL('vue.esm-browser.js', directory))

assert.equal(version, pin.version)
assert.equal(createHash('sha256').update(bundle).digest('hex'), pin.sha256)
assert.equal(createHash('sha1').update(`blob ${bundle.length}\0`).update(bundle).digest('hex'), pin.upstream_blob)
