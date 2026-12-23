import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { effectScope } from '../web/vendor/vue/vue.esm-browser.js'
import { OnroadLayoutPage } from '../web/js/onroad-layout.js'

// Exercise real Vue watchers and preview feeds while controlling only the network and clock.
const timers = new Map()
const revoked = []
let timerId = 0
let nextUrl = 0
function configure(feed) {
  feed.later = (callback) => { const id = ++timerId; timers.set(id, callback); return id }
  feed.cancelTimer = (id) => timers.delete(id)
  feed.urls = { createObjectURL: () => `blob:test-${++nextUrl}`, revokeObjectURL: url => revoked.push(url) }
}
function fire(feed) {
  const id = feed.timer
  assert.notEqual(id, null, 'preview timer must be scheduled')
  const callback = timers.get(id)
  assert.equal(typeof callback, 'function')
  timers.delete(id)
  callback()
}
function bounded(promise) {
  let timer
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('Timed out waiting for preview event')), 3000)
  })
  return Promise.race([promise, deadline]).finally(() => clearTimeout(timer))
}
function requestFrom(feed, requests) {
  let notify
  const requested = new Promise(resolve => { notify = resolve })
  feed.fetcher = (url, options) => new Promise((resolve, reject) => {
    const abort = () => reject(new DOMException('Request aborted', 'AbortError'))
    options.signal.addEventListener('abort', abort, { once: true })
    requests.push({ url, options })
    notify({ resolve: value => { options.signal.removeEventListener('abort', abort); resolve(value) }, options })
  })
  return bounded(requested)
}
function updateFrom(feed, predicate) {
  const publish = feed.publish
  let notify
  const updated = new Promise(resolve => { notify = resolve })
  feed.publish = value => {
    publish(value)
    if (predicate(value)) { feed.publish = publish; notify(value) }
  }
  return bounded(updated)
}

const png = await readFile(new URL('../web/assets/galaxy-icon-180.png', import.meta.url))
const metadata = { version: 1, width: 180, height: 180,
  sprites: { conditional_mode: { x: 0, y: 0, width: 1, height: 1, visible: true } } }
const artHeader = Buffer.from(JSON.stringify(metadata)).toString('base64')
const image = () => new Response(png, { headers: { 'Content-Type': 'image/png', 'X-Widget-Art': artHeader } })
const unavailable = () => new Response('{}', { status: 503, headers: { 'Content-Type': 'application/json' } })
const document = { version: 1, layouts: { large: { current_speed: { x: 30, y: 30, enabled: true } }, compact: {} },
  palette: { text: '#FFFFFFFF' }, widgetColors: { large: {}, compact: {} } }
const data = { document, editable: true, revision: 'saved', metadata: { profiles: {
  large: { widgets: { current_speed: { kind: 'current_speed' } } }
} } }

const scope = effectScope()
const vm = scope.run(() => OnroadLayoutPage.setup({ mode: 'local', projection: false, unauthorized() {} }))
const { state, feed, artFeed, backdropFeed } = vm
configure(artFeed)
configure(backdropFeed)
const dispatch = artFeed.dispatch.bind(artFeed)
let lastDispatch
artFeed.dispatch = (...args) => { lastDispatch = dispatch(...args); return lastDispatch }
const artRequests = [], backdropRequests = []
try {
  feed.publish({ data, draft: structuredClone(document), status: 'ready' })

  // The backdrop waits for the same real preview queue while art reports a transient failure.
  const firstArt = requestFrom(artFeed, artRequests)
  fire(artFeed)
  const artFailure = await firstArt
  const firstBackdrop = requestFrom(backdropFeed, backdropRequests)
  fire(backdropFeed)
  const failedUpdate = updateFrom(artFeed, update => update.status === 'updating')
  artFailure.resolve(unavailable())
  await failedUpdate
  const backdrop = await firstBackdrop
  const backdropReady = updateFrom(backdropFeed, update => update.status === 'ready')
  backdrop.resolve(image())
  await backdropReady

  // Retry the failed art request through its real retry and dispatch timers.
  fire(artFeed)
  const retriedArt = requestFrom(artFeed, artRequests)
  fire(artFeed)
  const retry = await retriedArt
  const artReady = updateFrom(artFeed, update => update.status === 'ready')
  retry.resolve(image())
  await artReady
  assert.deepEqual(state.art.sprites, metadata)
  assert.equal(state.backdrop.status, 'ready')
  assert.notEqual(state.art.url, state.backdrop.url)

  // An edit made while dragging is rendered once after the drag ends.
  state.drag = {}
  state.draft.layouts.large.current_speed.x = 40
  assert.equal(state.art.status, 'editing')
  state.drag = null
  const editedArt = requestFrom(artFeed, artRequests)
  fire(artFeed)
  const edit = await editedArt
  const editedReady = updateFrom(artFeed, update => update.status === 'ready')
  edit.resolve(image())
  await editedReady
  assert.equal(JSON.parse(edit.options.body).document.layouts.large.current_speed.x, 40)

  // A scene change refreshes both feeds without recursively scheduling more work.
  const sceneArt = requestFrom(artFeed, artRequests)
  const sceneBackdrop = requestFrom(backdropFeed, backdropRequests)
  state.scene = 'engaged'
  fire(artFeed)
  const nextArt = await sceneArt
  fire(backdropFeed)
  const sceneArtReady = updateFrom(artFeed, update => update.status === 'ready')
  nextArt.resolve(image())
  await sceneArtReady
  const nextBackdrop = await sceneBackdrop
  const sceneBackdropReady = updateFrom(backdropFeed, update => update.status === 'ready')
  nextBackdrop.resolve(image())
  await sceneBackdropReady
  assert.equal(state.art.scene, 'engaged')
  assert.equal(state.backdrop.scene, 'engaged')
  assert.equal(artRequests.length, 4)
  assert.equal(backdropRequests.length, 2)
  assert.equal(timers.size, 0)

  // Stopping with a request in flight aborts it, releases URLs, and ignores a late response.
  const cancelledArt = requestFrom(artFeed, artRequests)
  state.scene = 'braking'
  fire(artFeed)
  const pending = await cancelledArt
  const completion = lastDispatch
  const oldArt = state.art.url, oldBackdrop = state.backdrop.url
  const aborted = new Promise(resolve => pending.options.signal.addEventListener('abort', resolve, { once: true }))
  artFeed.stop()
  await bounded(aborted)
  pending.resolve(image())
  await bounded(completion)
  backdropFeed.stop()
  assert.equal(pending.options.signal.aborted, true)
  assert.equal(state.art.url, null)
  assert.ok(revoked.includes(oldArt))
  assert.ok(revoked.includes(oldBackdrop))
  assert.equal(timers.size, 0)
} finally {
  artFeed.stop()
  backdropFeed.stop()
  feed.stop()
  scope.stop()
}
