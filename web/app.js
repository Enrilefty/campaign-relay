import icons from './icons.js'

const app = document.querySelector('#app')
const dialog = document.querySelector('#dialog')
const notice = document.querySelector('#notice')
const $ = (s) => document.querySelector(s)
const escape = (text) =>
  String(text ?? '').replace(
    /[&<>"']/g,
    (x) =>
      ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#039;',
      })[x],
  )
const icon = (name, size = 18, more = '') =>
  `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" ${more}>${icons[
    name
  ]
    .map(
      ([tag, props]) =>
        `<${tag} ${Object.entries(props)
          .map(([k, v]) => `${k}="${v}"`)
          .join(' ')}/>`,
    )
    .join('')}</svg>`
const mediaURL = (id, version = 'original') => {
  const original =
    edition()?.id ?? (run && !run.document_version && !id.startsWith('cover') ? 'legacy' : 'original')
  return `/files/${version === 'original' ? original : version}/${id}`
}
const glyph = {
  film: 'Video',
  spot: 'AudioLines',
  poster: 'Image',
  site: 'Globe',
  email: 'Mail',
  post: 'MessageCircle',
  late: 'FileImage',
}
const active = ['building', 'scanning', 'repairing', 'recovering']
const finished = ['done', 'error', 'cancelled']
const time = (t) => new Date(t * 1000).toLocaleTimeString('en-US', { hour12: false })
const duration = (t) => `${Math.floor(t / 60)}:${String(Math.round(t) % 60).padStart(2, '0')}`
const sum = (a) => a.reduce((s, n) => s + n, 0)
const nice = (n) => n.toLocaleString('en-US')
const query = new URLSearchParams(location.search)
const presenter =
  query.get('view') === 'demo' ||
  (query.get('view') !== 'client' &&
    (query.get('tab') === 'trace' || query.get('studio') === '1' || query.get('live') === '1'))
let following = presenter && query.get('follow') !== '0'
let latestId = null
let checkingLatest = false
function workspaceURL(demo = presenter, page = tab) {
  const params = new URLSearchParams({ view: demo ? 'demo' : 'client' })
  if (run) params.set('run', run.id)
  else if (generated) params.set('edition', generated.id)
  if (demo && page !== 'assets') params.set('tab', page)
  if (demo && presenter && !following) params.set('follow', '0')
  return '/?' + params.toString()
}
function saveLocation() {
  window.history.replaceState({}, '', workspaceURL())
  if (!presenter && run) localStorage.setItem('otr-last-campaign', run.id)
}
const draftKey = (job) => 'otr-brief-' + job.id + '-' + (job.review_version || 0)
const skippedKey = (job) => 'otr-skipped-' + job.id + '-' + (job.review_version || 0)
function restoreSelection(job) {
  const skipped = new Set(JSON.parse(localStorage.getItem(skippedKey(job)) || '[]'))
  return new Set(Object.keys(job.plan).filter((key) => !skipped.has(key)))
}
let campaign,
  run,
  brief,
  tab = 'assets',
  layout = 'grid',
  cloud = true,
  astra = false
let selected = new Set(),
  assetFilter = 'all',
  showBudget = false,
  toastTimer,
  lastRevision = -1
const traces = new Map()
let showingId = null
let busy = false
let generated = null,
  factor = 7,
  mode = 'number'
const edition = () => (run ? run.edition : generated)

async function api(path, body) {
  const response = await fetch('/api/' + path, {
    headers: { 'X-OTR': '1', 'Content-Type': 'application/json' },
    method: body ? 'POST' : 'GET',
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) {
    const info = await response.json().catch(() => ({}))
    throw Error(typeof info.detail === 'string' ? info.detail : 'Could not complete the request. Try again.')
  }
  return response.json()
}

function toast(message) {
  notice.textContent = message
  notice.classList.add('visible')
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => notice.classList.remove('visible'), 4500)
}

const ids = () => run?.assets ?? edition()?.keys ?? campaign.standard
const asset = (k) => {
  const ed = edition()
  const a = { ...campaign.assets[k] }
  if (k === 'email') a.name = 'Feature email'
  if (ed?.brand && k === 'spot') a.name = 'Sponsor read'
  if (ed) return { ...a, parts: ed.copy[k], times: ed.times[k] ?? [] }
  if (run && !run.document_version && a.ext === 'html') a.parts = a.parts.slice(0, 2)
  return a
}
const receipt = (k) => run?.receipts[k]
const match = (k) => run?.plan[k]
const items = () => Object.keys(run?.plan ?? {})
const unchecked = () => ids().filter((k) => !run?.checked.includes(k))
function reviewSummary() {
  const remaining = unchecked().length
  const clear = run.checked.filter((k) => !match(k)).length
  return `${items().length} flagged · ${clear} clear${remaining ? ' · ' + remaining + ' queued' : ''}`
}
const revised = () => Object.keys(run?.receipts ?? {})
const ready = () => !run || finished.includes(run.status)
const button = (action, label, graphic, css = '', extras = '') =>
  `<button class="${css}" data-do="${action}" ${extras}>${graphic ? icon(graphic, 17) : ''}${label}</button>`
const iconBtn = (action, label, graphic, css = '') =>
  button(action, '', graphic, 'iconBtn ' + css, `title="${label}" aria-label="${label}"`)
function labelFor(k) {
  if (!run || run.status === 'draft') return ''
  if (receipt(k)) return ['ok', 'Check', 'Revised']
  if (run.status === 'repairing' && run.step === 'Editing ' + asset(k).name)
    return ['work', 'LoaderCircle', 'Editing']
  if (match(k)) {
    if (
      (run.decision === 'pending' && !selected.has(k)) ||
      (run.decision === 'approve' && !run.selected.includes(k))
    )
      return ['neutral', 'Minus', 'Skipped']
    return ['alert', 'ScanLine', 'Flagged']
  }
  return run.checked.includes(k) ? ['neutral', 'ShieldCheck', 'Clear'] : ['work', 'Clock3', 'Queued']
}
function badge(k) {
  const state = labelFor(k)
  return state ? `<span class="tag ${state[0]}">${icon(state[1], 13)} ${state[2]}</span>` : ''
}

const producing = () => !!(run?.production && run.submitted == null && !finished.includes(run.status))
const building = () => producing() && run.status !== 'draft'
const budget = () => run?.production || run?.extension
const lastAddition = () => run?.review_events?.at(-1)?.asset
const creating = (key) => key !== 'late' && lastAddition() === key && !run.purchases[key]
function nextAsset(spec) {
  return {
    extra: campaign.outputs[spec.keys.length],
    increase: Math.min(spec.unit, campaign.outputs.length * spec.unit - spec.budget),
  }
}
function reviewAdditions() {
  if (run?.status !== 'review' || unchecked().length) return ''
  const spec = budget()
  const { extra, increase } = spec ? nextAsset(spec) : {}
  const paid = extra && increase > 0
    ? `<div>${button('increase_budget', `Add asset · +$${increase}`, 'Plus', 'soft', `data-id="${extra}"`)}
        <span>Create <b>${escape(asset(extra).name)}</b> · $${spec.budget + increase} demo budget</span></div>`
    : ''
  const partner = presenter && !run.assets.includes('late')
    ? `<div>${button('add', 'Add partner ad', 'FilePlus2', 'soft')}
        <span>Import a sample reseller ad · $0</span></div>`
    : ''
  if (!partner && !spec) return ''
  return `<section class="reviewAdditions" aria-label="Add to review">${paid || (spec ? `<span>All ${campaign.outputs.length} campaign formats included</span>` : '')}${partner}
    ${paid || partner ? '<span>Only the new file gets scanned.</span>' : ''}</section>`
}
const theme = () => {
  const colors = edition()?.colors
  return colors ? `style="--accent:${colors[0]};--dark:${colors[1]};--paper:${colors[2]}"` : ''
}
function spendPanel() {
  const spec = budget()
  if (!spec) return ''
  const payments = Object.values(run.purchases)
  const existing = spec.existing || 0
  const spent = existing * spec.unit + sum(payments.map((p) => p.amount))
  const firstStop = run.log.find((e) => e.kind === 'crash')?.generation || 0
  const preserved = payments.filter((p) => p.generation <= firstStop)
  const kept = sum(preserved.map((p) => p.amount))
  const recovered = run.log.filter((e) => e.kind === 'saved')
  const actual = existing * spec.unit + sum(run.log.filter((e) => e.kind === 'purchase').map((e) => e.amount))
  const pct = (100 * spent) / spec.budget
  const short = !producing() && tab !== 'trace'
  const { extra, increase } = nextAsset(spec)
  const upgrade =
    producing() && extra && increase > 0
      ? `<div class="budgetUpgrade">
          <span>Next asset <strong>${escape(asset(extra).name)}</strong> · ${spec.keys.length + 1} assets for a $${spec.budget + increase} budget</span>
          ${button('increase_budget', `Add asset · +$${increase}`, 'Plus', 'soft', `data-id="${extra}"`)}
        </div>`
      : ''
  const summary = short
    ? `<button class="budgetLine" data-do="budget" aria-expanded="${showBudget}">
    ${icon('ShieldCheck', 16)}<b>Demo budget</b> $${spent} of $${spec.budget} spent
    <span>${presenter && kept ? '$' + kept + ' kept on restart' : '$' + (spec.budget - spent) + ' left'} · $${actual - spent} duplicate charges</span>
    ${icon('ChevronRight', 15)}</button>`
    : ''
  if (short && !showBudget) return summary
  return (
    summary +
    `<div class="spend" title="Illustrative production charges only. Model usage is separate.">
   <div><small>Demo budget</small><strong>$${spec.budget}</strong></div>
   <div class="progress"><small>${existing + payments.length} of ${spec.keys.length} originals · $${spec.unit} each</small><div><i style="width:${pct}%"></i></div></div>
   <div><small>Spent</small><strong>$${spent}</strong></div>
   <div><small>Remaining</small><strong>$${spec.budget - spent}</strong></div>
   <div class="ok"><small>${kept ? 'Kept at first stop' : 'Duplicate charges'}</small><strong>$${kept || actual - spent}</strong></div>
   ${existing ? `<p>${icon('ShieldCheck', 15)} $${existing * spec.unit} carried over from the original campaign · $${spent - existing * spec.unit} added this review</p>` : ''}
   ${recovered.length ? `<p>${icon('ShieldCheck', 15)} ${escape(asset(recovered.at(-1).asset).name)} verified on retry · $0 extra · $${actual - spent} duplicate charges</p>` : ''}
   ${upgrade}
   </div>`
  )
}
function failureButton(phase) {
  if (!presenter) return ''
  const build = phase === 'production'
  const armed = build ? run.build_crash : run.edit_crash
  const count = build
    ? run.production.keys.length
    : run.decision === 'approve' ? run.approved.length : selected.size
  const saved = build ? Object.keys(run.purchases).length : revised().length
  const scanning = !build && run.status === 'scanning'
  if (!armed && !scanning && (count <= saved || (build && saved && count - saved === 1))) return ''
  const label = armed
    ? 'Cancel failure'
    : !scanning && count - saved === 1
      ? 'Fail after save'
      : `Fail with 1 ${build ? 'asset' : 'edit'} left`
  return button('stage_failure', label, 'CirclePause', 'soft stageFailure',
    `data-id="${phase}" aria-pressed="${!!armed}" title="Stop the worker after saving progress, before it confirms the save."`)
}
function progressPanel() {
  const spec = run.production
  const n = Object.keys(run.purchases).length
  const off = run.status === 'interrupted'
  if (!presenter)
    return statusBlock(
      off ? 'Creation interrupted' : run.step,
      off
        ? `${n} originals saved. Continue to finish the rest.`
        : `${n} of ${spec.keys.length} assets ready. You can close this tab. Keep the server running and this computer awake.`,
      off ? button('restart', 'Continue', 'RotateCcw', 'primary') : '',
      off ? 'CirclePause' : 'LoaderCircle',
    )
  return `<section class="statusPanel ${off ? 'interrupted' : 'building'}"><div class="statusText"><div class="statusTitle">${icon(off ? 'CirclePause' : 'LoaderCircle', 19)}
 ${off ? 'Production interrupted' : escape(run.step)}</div>
 <p>${off ? `${n} originals saved. Restart to finish the remaining ${spec.keys.length - n}.` : `${escape(spec.product)} · ${n} of ${spec.keys.length} created · Worker PID ${run.pid}`}</p></div>
 <div class="actions">${off ? button('restart', 'Restart worker', 'RotateCcw', 'primary') : failureButton('production') + button('interrupt', 'Stop now', 'Square', 'danger')}</div></section>
 <div class="runMeta"><span class="${run.build_crash ? 'scheduledFailure' : ''}">${run.build_crash ? `Failure staged after ${Math.max(1, spec.keys.length - 1)} of ${spec.keys.length} saves · $${Math.max(1, spec.keys.length - 1) * spec.unit} recorded` : off && run.stop_cause === 'lost_ack' ? 'The charge was recorded before the worker could confirm completion.' : 'Artwork, narration and rendering'}</span><button data-do="trace">${run.id} ${icon('ArrowUpRight', 13)}</button></div>`
}
function buildQueue() {
  return `<div class="sectionLine"><h2>${presenter ? 'Production queue' : 'Your assets'}</h2>${presenter ? button('trace', 'Run trace', 'Activity', 'soft') : ''}</div>
 <div class="queue">${run.assets.map((k) => `<div>${icon(glyph[k] || 'Image', 18)} ${asset(k).name}<span class="${run.purchases[k] ? 'ok' : ''}">${run.purchases[k] ? (presenter ? 'Saved · $' + run.purchases[k].amount : 'Saved') : run.step === 'Producing ' + asset(k).name ? 'Creating' : 'Waiting'}</span></div>`).join('')}</div>`
}
function brandArt(k, lines, version) {
  const ed = edition(),
    name = escape(ed.brand)
  const hero = `<img src="${mediaURL('hero')}" alt="">`
  if (k === 'spot')
    return `<div class="art radio"><div class="album"><small>${icon('AudioLines', 15)} ${name}</small><strong>On<br>Air.</strong></div><div class="wave">${waves()}</div>${playback(k, version)}</div>`
  if (k === 'site')
    return `<div class="art webMock"><div class="webBar"><i></i><i></i><i></i><span>${name}</span></div>
      <div class="productArt site ${ed.layout}"><div><b>✦ ${name}</b><strong>${lines[0]}</strong><small>Explore ↓</small></div>${hero}</div></div>`
  if (k === 'email')
    return `<div class="art letterMock"><div><div class="sender">${icon('Mail', 14)} ${name}<small>Feature spotlight</small></div>
      <strong>${lines[0]}</strong><p>${lines[1] || ''}</p>${hero}</div></div>`
  if (k === 'post')
    return `<div class="art social productPost"><div class="user"><span>✦</span><div><b>${name} ${icon('BadgeCheck', 12)}</b><small>@${name.toLowerCase()}</small></div>${icon('Ellipsis', 18)}</div><strong>${lines[0]}</strong><p>${lines[1] || ''}</p></div>`
  return `<div class="art productImg"><img src="${mediaURL(k, version)}" alt="${lines[0]}"></div>`
}
function topbar() {
  const logo =
    '<button class="brand" data-do="assets"><img alt="" src="/web/mark.svg">Campaign Relay</button>'
  if (!presenter)
    return `<header><div class="nav clientNav wrap">${logo}
      ${button('history', 'My campaigns', 'History', 'soft')}</div></header>`
  return `<header><div class="nav wrap">
    ${logo}
    <nav>${[
      ['assets', 'Campaign', 'LayoutGrid'],
      ['map', 'Impact map', 'Workflow'],
      ['trace', 'Run trace', 'Activity'],
    ]
      .map(([key, label, g]) =>
        button(key, label, g, tab === key ? 'current' : '', tab === key ? 'aria-current="page"' : ''),
      )
      .join('')}</nav>
    <div class="tools">${button('settings', `<i class="dot ${(run ? run.engine === 'Diagrid' : cloud) ? 'green' : 'amber'}"></i>${run?.engine ?? (cloud ? 'Diagrid' : 'Local')}`, '', 'connection')}
     <span class="bar"></span>${iconBtn('history', 'Run history', 'History')}${iconBtn('settings', 'Connection settings', 'Settings')}</div>
  </div></header>`
}
function titleBlock() {
  const stage = building()
    ? 'Production'
    : !run || run.status === 'draft'
      ? 'Ready to scan'
      : {
          done: 'Complete',
          review: 'Awaiting approval',
          paused: 'Paused',
          interrupted: 'Interrupted',
          error: 'Stopped',
          cancelled: 'Cancelled',
        }[run.status] || 'In progress'
  return `<div class="titleRow"><div class="campaignTitle"><h1>${escape(edition()?.brand || run?.production?.product || 'Glide')} launch</h1>
    <span class="assetCount ${run?.status || ''}">${stage}</span></div>
    <div class="actions">${presenter ? `${button('follow', following ? 'Following new runs' : 'Follow latest', 'Activity', 'soft follow', `aria-pressed="${following}" title="${following ? 'Click to stay on this run' : 'Show the newest campaign and follow new runs'}"`)}<a href="${workspaceURL(false)}" class="soft btn">Client view</a>` : ''}${run && ready() && !['error', 'cancelled'].includes(run.status) ? button('new', 'New review', 'RotateCcw', 'soft') : ''}
    ${ready() && campaign.generator ? button('generate', 'Generate campaign', 'Plus', 'soft generateBtn') : ''}
    ${run?.status === 'draft' ? `<a class="soft btn" href="/api/runs/${run.id}/export">Download originals</a>${button('cancel', 'End draft', '', 'soft')}` : ''}
    </div></div>`
}
function intake() {
  const ed = edition()
  return `<form id="request"><div class="requestText">
    <label for="brief">${icon('TextQuote', 16)} What should we remove?</label>
    <textarea id="brief" placeholder="Describe a claim to withdraw and any details to keep." maxlength="640" required rows="1" spellcheck="false" aria-label="Withdrawal request">${escape(brief)}</textarea>
  </div><div class="intakeActions">${campaign.astra && window.MediaRecorder && navigator.mediaDevices?.getUserMedia ? iconBtn('voice', 'Dictate request', 'Mic', 'voiceBtn') : ''}<button type="submit" class="primary" data-do="scan">${icon('ScanLine', 19)} Scan campaign</button></div></form>
  <div class="intakeNote">${icon('ScanSearch', 15)} <span>${presenter ? (astra ? 'Astra' : 'MiniLM') : 'We'} will flag matches for your approval before editing.</span>
  ${presenter && ed && !run ? button('original', 'Use Glide', '', 'textLink') : ''}</div>`
}

function statusBlock(summary, note, controls, symbol) {
  return `<section class="statusPanel ${run.status}"><div class="statusText" role="status"><div class="statusTitle">${icon(symbol, 19)}
      ${escape(summary)}</div><p>${escape(note)}</p></div><div class="actions">${controls}</div></section>`
}
const holding = () => run?.hold && ['paused', 'scanning'].includes(run.status)
function pauseEditor() {
  const waiting = run.status !== 'paused'
  return `<section class="editBrief">
    <div class="statusTitle">${icon('CirclePause', 19)} ${waiting ? 'Pausing after this scan' : 'Review paused'}</div>
    <p>${waiting ? 'The current scan will finish. No edits can start.' : 'The original files are saved. Change the request to scan them again, or resume with the existing results.'}</p>
    <label for="revisedBrief">Withdrawal request</label>
    <textarea id="revisedBrief" maxlength="640" rows="3">${escape(localStorage.getItem(draftKey(run)) ?? run.brief)}</textarea>
    <div class="resumeRow"><span>Draft saved in this browser</span>
      ${button('resetBrief', 'Reset', '', 'soft')}
      ${button('resume', waiting ? 'Finishing scan…' : 'Resume review', 'RotateCcw', 'primary', waiting ? 'disabled' : '')}
    </div></section>`
}
function syncResume() {
  const editor = $('#revisedBrief')
  if (!editor || run.status !== 'paused') return
  const value = editor.value.trim()
  const next = $('[data-do="resume"]')
  next.disabled = value.length < 2
  next.innerHTML =
    value === run.brief ? icon('RotateCcw', 17) + 'Resume review' : icon('ScanLine', 17) + 'Update & rescan'
}
function actionPanel() {
  if (!run || run.status === 'draft') return intake()
  if (building()) return progressPanel()
  if (holding()) return pauseEditor()
  const { status, step, id } = run
  let summary = step
  let controls = ''
  let note = ''
  const pause = button('pause', 'Pause & edit', 'CirclePause', 'soft')
  if (status === 'review' && unchecked().length) {
    summary = 'Checking new arrivals before approval'
  } else if (status === 'review') {
    summary = reviewSummary()
    const added = run.last_scan?.length === 1 && run.last_scan[0] === lastAddition() && lastAddition()
    if (added) summary = `${asset(added).name} ${match(added) ? 'flagged' : 'clear'} · ${summary}`
    controls =
      failureButton('edits') +
      pause +
      button('cancel', 'Cancel', '', 'soft') +
      button(
        'approve',
        selected.size
          ? 'Approve ' + selected.size + (selected.size === 1 ? ' edit' : ' edits')
          : 'Finish review',
        'Check',
        'primary',
      )
    note =
      presenter && run.edit_crash && selected.size
        ? `Failure staged after saving ${Math.max(1, selected.size - 1)} of ${selected.size} edits. Approve to start.`
        : selected.size
          ? 'Only selected assets will change. You can come back to approve later.'
          : 'No edits selected. The originals will stay unchanged.'
    if (added && !(presenter && run.edit_crash && selected.size))
      note = `Scanned 1 new file. Kept ${run.checked.length - 1} previous results and your selections.`
  } else if (active.includes(status)) {
    const canPause = status === 'scanning' && run.decision === 'pending'
    const canStage = !run.sealed && (canPause || (status === 'repairing' && run.decision === 'approve'))
    controls =
      (canStage ? failureButton('edits') : '') +
      (canPause ? pause : '') + (presenter ? button('interrupt', 'Stop now', 'Square', 'danger') : '')
    note = presenter
      ? `${revised().length} saved · ${Object.keys(run.checkpoints).length} steps recorded · PID ${run.pid}`
      : canPause
        ? 'You can close this tab. We’ll wait for approval before editing.'
        : 'You can close this tab and return through My campaigns.'
    if (presenter && run.edit_crash)
      note = canPause
        ? 'Failure staged for the approved edits. The scan will finish normally.'
        : `Failure staged · ${revised().length} of ${run.approved.length} edits saved`
    if (canPause && lastAddition()) {
      const key = lastAddition()
      summary = `${creating(key) ? 'Creating' : 'Scanning'} ${asset(key).name}`
      note = `Only the new file needs a scan. Your ${run.checked.length} previous results are saved.`
    }
  } else if (status === 'interrupted') {
    const incoming = run.assets.includes('late') && !run.checked.includes('late')
    summary = presenter ? 'Worker interrupted' : 'Work interrupted'
    note = presenter
      ? run.stop_cause === 'lost_ack'
        ? 'Simulated outage after saving a file, before confirmation. '
        : 'The worker stopped. '
      : ''
    note += `${revised().length} exports saved. `
    note += incoming
      ? 'The new partner ad will be checked automatically when work resumes.'
      : presenter && !run.assets.includes('late') && !run.sealed
        ? 'You can add an ad from a partner while the worker is offline.'
        : 'Continue from the last saved step.'
    controls =
      (presenter && !run.assets.includes('late') && !run.sealed
        ? button('add', 'Add partner ad', 'FilePlus2', 'soft')
        : '') + button('restart', presenter ? 'Restart worker' : 'Continue', 'RotateCcw', 'primary')
  } else if (status === 'done') {
    summary = `${revised().length} revised · ${ids().length - revised().length} preserved`
    controls =
      (presenter
        ? tab === 'trace'
          ? button('assets', 'View assets', 'LayoutGrid', 'soft')
          : button('trace', 'View proof', 'Activity', 'soft')
        : '') + `<a class="primary btn" href="/api/runs/${id}/export">${icon('Download', 17)}Download ZIP</a>`
    note = presenter
      ? `${ids().length} assets checked · ${run.log.filter((e) => e.kind === 'reuse').length} reused · ${Math.max(0, run.log.filter((e) => e.kind === 'write').length - revised().length)} duplicate exports`
      : 'Your files are ready. Open an asset to compare versions.'
  } else {
    controls = button('new', 'Start again', 'RotateCcw', 'soft')
    if (!presenter) summary = status === 'cancelled' ? 'Review cancelled' : 'Campaign stopped'
    note =
      status === 'error' && presenter
        ? 'Open Run trace to inspect the last completed action.'
        : 'Original files preserved.'
  }
  const symbol = active.includes(status)
    ? 'LoaderCircle'
    : status === 'done'
      ? 'CircleCheck'
      : status === 'interrupted'
        ? 'CirclePause'
        : 'ScanSearch'
  return (
    statusBlock(summary, note, controls, symbol) +
    (run.brief
      ? `<div class="runMeta"><button data-do="request">${icon('TextQuote', 15)}<span>${escape(run.brief)}</span></button></div>`
      : '')
  )
}

function waves() {
  return Array.from(
    { length: 70 },
    (_, i) =>
      `<b style="height:${Math.round(8 + Math.abs(Math.cos(i * 5.18) * Math.sin(i * 0.22) + Math.sin(i * 13.04) * 0.42) * 61)}%"></b>`,
  ).join('')
}
function playback(id, version) {
  const a = asset(id)
  const length = sum(a.times.filter((_, i) => version === 'original' || !match(id)?.omit.includes(i)))
  return `<span class="playback">${icon('Play', 13, 'fill="currentColor"')} ${duration(length)}</span>`
}
function artwork(k, original = false) {
  const changed = !!receipt(k) && !original
  const version = changed ? run.id : 'original'
  let lines = (changed ? receipt(k).parts : asset(k).parts).map(escape)
  if (edition()?.brand && k !== 'film') return brandArt(k, lines, version)
  const smallGlide = `<b class="smallGlide"><i>///</i> Glide</b>`
  if (k === 'film')
    return `<div class="art film"><img src="${mediaURL(!changed && edition() ? 'cover1' : 'cover0')}" alt="Launch film preview">${playback(k, version)}</div>`
  if (k === 'spot')
    return `<div class="art podcast"><div class="vinyl"></div><div class="album"><small>${icon('AudioLines', 15)} GLIDE FM</small>
    <strong>In<br>Orbit<span>.</span></strong></div><div class="wave">${waves()}</div>${playback(k, version)}</div>`
  if (k === 'poster' || k === 'late')
    return `<div class="art poster"><img src="${mediaURL(k, version)}" alt="${lines[0]}"></div>`
  if (k === 'site')
    return `<div class="art landing"><div class="tinyNav">${smallGlide}<span>Features &nbsp; &nbsp; Pricing &nbsp; &nbsp; Sign in</span></div><strong>${lines[0]}</strong><span class="fakeBtn">Get started ↗</span></div>`
  if (k === 'email')
    return `<div class="art mail"><div>${smallGlide}<strong>${lines[0]}</strong><p>${lines[1] || ''}</p></div><div class="gridTools">${['Hash', 'Mail', 'Link2', 'Boxes'].map((g) => `<i>${icon(g, 18)}</i>`).join('')}</div></div>`
  return `<div class="art social"><div class="user"><span>///</span><div><b>Glide ${icon('BadgeCheck', 12)}</b><small>@glide</small></div>${icon('Ellipsis', 18)}</div><strong>${lines[0]}</strong><p>${lines[1] || ''}</p></div>`
}

const assetNotes = {
  site: 'Product overview, features and FAQ',
  email: 'One feature, explained by email',
  film: 'Narrated launch video',
  spot: 'Audio ad for a podcast',
  poster: 'Square feed graphic',
  late: 'Sample ad from a reseller',
  post: 'Social launch copy',
}
function card(k) {
  const item = asset(k)
  if (creating(k))
    return `<article class="card"><div class="pendingArt">${icon('LoaderCircle', 22)} Creating ${escape(item.name)}</div></article>`
  const title = run && k === 'spot' ? 'Sponsor read' : item.name
  const check = run?.status === 'review' && match(k)
  const checked = check && selected.has(k)
  return `<article class="card ${k}Card ${checked ? 'selected' : ''}">
    <button class="openArt" data-do="open" data-id="${k}" aria-label="Open ${item.name}">${artwork(k)}<span class="expand">${icon('ArrowUpRight', 19)}</span></button>
    ${check ? `<button class="tick ${checked ? 'on' : ''}" data-do="select" data-id="${k}" aria-label="Select ${item.name}" aria-pressed="${!!checked}">${checked ? icon('Check', 16) : ''}</button>` : ''}
    <button class="caption" data-do="open" data-id="${k}"><span class="fileType">${icon(glyph[k] || 'Image', 18)}</span><span class="fileName">${title}</span>${run ? badge(k) : `<small>${item.ext.toUpperCase()}</small>`}</button>
    ${
      match(k)
        ? `<button class="excerpt ${receipt(k) ? 'removed' : ''}" data-do="open" data-id="${k}">${icon(receipt(k) ? 'Minus' : 'TextQuote', 14)}<span>${escape(match(k).evidence[0].text)}</span></button>`
        : `<button class="excerpt" data-do="open" data-id="${k}"><span>${escape(k === 'email' ? item.parts[0] : k === 'site' && item.parts.length < 3 ? item.parts[0] : assetNotes[k] || item.kind)}</span></button>`
    }
   </article>`
}
function assetGroups() {
  const all = ids()
  const groups = [['all', 'All', all]]
  if (!run?.checked.length && !run?.assets.includes('late')) return groups
  const categories = [
    ['changed', 'Revised', revised()],
    [
      'matches',
      'Flagged',
      all.filter((k) => match(k) && !receipt(k) && (run.decision !== 'approve' || run.selected.includes(k))),
    ],
    [
      'skipped',
      'Skipped',
      all.filter((k) => run.decision === 'approve' && match(k) && !run.selected.includes(k)),
    ],
    ['clear', 'Clear', run.checked.filter((k) => !match(k))],
    ['queued', 'Queued', unchecked()],
  ]
  return groups.concat(categories.filter(([, , keys]) => keys.length))
}
function visibleAssets() {
  return assetGroups().find(([key]) => key === assetFilter)?.[2] || ids()
}
function library() {
  if (run?.status === 'error' && run.production && !edition()?.seconds)
    return '<div class="empty"><h2>Production stopped</h2><p>See Run trace for the last step. Try a shorter product description or open a saved campaign.</p></div>'
  if (building()) return buildQueue()
  const groups = assetGroups()
  if (!groups.some(([key]) => key === assetFilter)) assetFilter = 'all'
  const filters =
    groups.length > 1
      ? `<div class="filters">${groups
          .map(([key, label, keys]) =>
            button(
              'filter',
              label + ' <span>' + keys.length + '</span>',
              '',
              '',
              `data-id="${key}" aria-pressed="${key === assetFilter}"`,
            ),
          )
          .join('')}</div>`
      : ''
  return `<section class="gallery"><div class="sectionLine"><h2>Assets${filters ? '' : ' <span>' + ids().length + '</span>'}</h2>${filters}
    <div class="layoutSwitch">${iconBtn('grid', 'Grid view', 'LayoutGrid', layout === 'grid' ? 'chosen' : '')}${iconBtn('list', 'List view', 'List', layout === 'list' ? 'chosen' : '')}</div></div>
    <div class="cards ${layout}">${visibleAssets().map(card).join('')}</div></section>`
}
function graph() {
  if (run?.status === 'error' && run.production && !edition()?.seconds) return trace()
  if (building()) return buildQueue()
  const keys = ids()
  return `<div class="sectionLine"><h2>Impact map</h2><span class="sub">${run ? items().length + ' flagged' : 'Scan to trace this claim'} · Relate by Neo4j</span></div>
    <div class="graph"><div class="rootNode">${icon('ScanSearch', 22)}<small>WITHDRAWAL</small><b>${escape(run?.topic || 'Claim under review')}</b><p>${escape(run?.brief || brief)}</p></div>
    <div class="branches">${keys
      .map(
        (k) => `<button data-do="open" data-id="${k}" ${creating(k) ? 'disabled' : ''} class="branch ${match(k) ? 'affects' : ''}">
      ${icon(glyph[k] || 'Image')}<b>${asset(k).name}</b><span>${escape(match(k)?.evidence[0]?.text || asset(k).parts[0])}</span>${badge(k)}</button>`,
      )
      .join('')}</div></div>`
}
const loading = new Set()
async function loadTrace(job) {
  if (!presenter) return
  if (!campaign.nasiko || loading.has(job.id)) return
  const prior = traces.get(job.id)
  if (prior?.revision === job.revision) return
  loading.add(job.id)
  if (!prior) traces.set(job.id, 'pending')
  try {
    traces.set(job.id, await api('runs/' + job.id + '/trace', {}))
  } catch {
    traces.set(job.id, 'offline')
  } finally {
    loading.delete(job.id)
  }
  if (run?.id !== job.id) return
  if (tab === 'trace') paint()
  if (run.revision !== job.revision) loadTrace(run)
}
function recoveryEvidence(spans) {
  const reused = spans.findLast((e) => ['reuse', 'saved'].includes(e.kind) && e.sha && e.generation > 1)
  if (!reused) return ''
  const writes = spans.filter((e) => ['write', 'purchase'].includes(e.kind) && e.asset === reused.asset)
  if (!writes.some((e) => e.sha === reused.sha && e.generation < reused.generation)) return ''
  const pids = run.log
    .filter((e) => e.kind === 'worker' && [reused.generation - 1, reused.generation].includes(e.generation))
    .map((e) => e.message.match(/PID (\d+)/)?.[1])
    .filter(Boolean)
  const attempts = run.attempts?.[(reused.kind === 'saved' ? 'produce_asset/' : 'apply_edit/') + reused.asset]
  return `<div class="recoveryEvidence">
    <strong>${icon('ShieldCheck', 17)} ${escape(asset(reused.asset).name)} · ${attempts ? attempts + ' attempts · ' : ''}${writes.length} export${writes.length === 1 ? '' : 's'}</strong>
    <code>SHA-256 ${escape(reused.sha.slice(0, 10))}… matched</code>
    ${pids.length > 1 ? `<code>Worker PID ${pids.join(' → ')}</code>` : ''}
  </div>`
}
let selectedPair = null
function traceExplanation(spans, left) {
  const failure = spans.find((e) => e.generation === left && e.kind === 'crash')
  const afterSave = /before acknowledgement|between file commit and acknowledgement/.test(
    failure?.message || '',
  )
  const pauses = spans.filter((e) => e.kind === 'pause').length
  const verified = run.status === 'done' && run.verified_files
  const message = []
  if (failure) {
    const cause = afterSave ? 'Simulated worker loss after save' : 'Worker disconnected'
    const reason = afterSave
      ? 'The file was saved, but the workflow had no confirmation. On retry, the worker checks its receipt before writing again.'
      : 'The process stopped. Completed steps stay saved. Unconfirmed work may run again.'
    message.push(`<div><strong>${cause}</strong><p>${reason}</p></div>`)
  }
  if (pauses)
    message.push(
      `<div><strong>Reviewer pause</strong><p>The workflow waited for input before editing. A changed request requires a new scan of the same originals.</p></div>`,
    )
  if (run.status === 'done' && spans.some((e) => e.tool === 'verify_exports'))
    message.push(
      `<div><strong>File verification</strong><p>${run.checked.length} assets reviewed. ${verified ? Object.keys(verified).length + ' file checksums matched the saved originals or approved exports.' : 'Revised files matched their saved checksums.'} This checks file integrity. You approve the content.</p></div>`,
    )
  return message.length ? `<div class="traceNotes">${message.join('')}</div>` : ''
}
function trace() {
  if (!run)
    return `<div class="empty">${icon('Activity', 32)}<h2>Run trace</h2><p>Scan the campaign to record model calls, edits and recovery.</p>${button('assets', 'Back to assets', 'ArrowLeft', 'soft')}</div>`
  const end = Math.max(2, run.generation)
  const left = selectedPair > 0 ? selectedPair : end - 1
  const boundary = run.production ? run.log.findIndex((e) => e.message === 'Withdrawal request recorded') : -1
  const firstReview = boundary < 0 ? Infinity : run.log[boundary].generation
  const phase = (n) => (n < firstReview ? 'production' : 'edits')
  const showPhase = run.production && boundary >= 0
  const scope = showPhase && (end > 2 || selectedPair === 1) ? phase(left) : 'workers'
  const spans =
    scope === 'workers'
      ? run.log
      : scope === 'production'
        ? run.log.slice(0, boundary)
        : run.log.slice(boundary)
  const pairButtons =
    showPhase && run.generation === 2
      ? `<div class="pairs">${button('pair', 'All steps', '', scope === 'workers' ? 'chosen' : '', 'data-id="0"')}${button('pair', firstReview === 1 ? 'Edits only' : 'Production only', '', scope !== 'workers' ? 'chosen' : '', 'data-id="1"')}</div>`
      : end > 2
        ? `<div class="pairs">${Array.from({ length: end - 1 }, (_, n) => button('pair', `Restart ${n + 1}${showPhase ? (phase(n + 1) === 'production' ? ' · Production' : ' · Edits') : ''}`, '', left === n + 1 ? 'chosen' : '', `data-id="${n + 1}"`)).join('')}</div>`
        : ''
  const verified = traces.get(run.id)
  const proof = verified?.revision === run.revision && verified?.[scope]
  const source = proof
    ? `<span class="nasiko ok">${icon('ShieldCheck', 16)} ${verified.live ? 'Nasiko live' : 'Nasiko verified'} · ${verified.spans} ${verified.spans === 1 ? 'span' : 'spans'}</span>
       <a class="mono" href="/api/runs/${run.id}/trace" target="_blank" rel="noopener">${verified.id} ${icon('ArrowUpRight', 14)}</a>`
    : verified === 'pending' || verified?.workers
      ? 'Syncing live trace with Nasiko · showing local events'
      : verified === 'offline'
        ? button('retry', 'Local log · Retry Nasiko', 'RotateCcw', 'mono')
        : 'Local event log'
  const metrics = (label, rows, remote) => {
    const model = rows.filter((r) => r.usage)
    const tokens = sum(model.map((r) => r.usage.input + r.usage.output))
    return `<div class="metric"><h3>${label}</h3>
      <div><span>Model calls <b>${remote?.calls ?? model.length}</b></span>
      <span>Tool calls <b>${remote?.tools ?? rows.filter((r) => r.tool && !r.usage && r.kind !== 'start').length}</b></span>
      <span>${run.production ? 'Model' : run.astra ? 'LLM' : 'Embedding'} tokens <b>${nice(remote?.tokens ?? tokens)}</b></span>
      <span>${run.production ? 'Files written' : 'Exports'} <b>${remote?.writes ?? rows.filter((r) => ['write', 'purchase'].includes(r.kind)).length}</b></span><span>Reused <b>${remote?.reused ?? rows.filter((r) => ['reuse', 'saved'].includes(r.kind)).length}</b></span></div></div>`
  }
  return `<div class="sectionLine"><h2>Run trace</h2><button data-do="copy" class="mono">${run.id} ${icon('Copy', 14)}</button></div>
  <div class="traceOrigin">${source}${pairButtons}</div>
  <div class="metrics ${run.generation === 1 ? 'single' : ''}">${metrics(
    run.generation === 1 ? 'Current worker' : 'Before restart · Worker ' + left,
    spans.filter((e) => e.generation === left),
    proof?.[left - 1],
  )}${
    run.generation === 1
      ? ''
      : metrics(
          'After restart · Worker ' + (left + 1),
          spans.filter((e) => e.generation === left + 1),
          proof?.[left],
        )
  }</div>
  ${recoveryEvidence(spans.filter((e) => e.generation === left || e.generation === left + 1))}
  ${traceExplanation(spans, left)}
  <div class="logHeading"><h3>Activity log</h3><span>${finished.includes(run.status) ? 'Oldest first' : 'Latest first'}</span></div>
  <div class="events">${finished.includes(run.status) ? spans.map(eventRow).join('') : [...spans].reverse().map(eventRow).join('')}</div>`
}
function eventRow(row) {
  return `<div class="event ${row.kind}"><time>${time(row.time)}</time><i></i><span>${escape(row.message)}
  ${row.usage ? `<em>${row.usage.input} in · ${row.usage.output} out</em>` : ''}</span><code>${escape(row.tool || row.kind)} ${row.sha ? '· ' + row.sha.slice(0, 10) : ''}</code></div>`
}

function paint() {
  const editing = document.activeElement?.id === 'revisedBrief' ? document.activeElement : null
  const content = { map: graph, trace, assets: library }
  app.innerHTML =
    topbar() +
    `<main class="wrap" ${theme()}>${titleBlock()}${spendPanel()}${reviewAdditions()}${actionPanel()}${content[tab]()}</main>`
  if ($('#brief')) resizeInput()
  if ($('#revisedBrief')) {
    syncResume()
    if (editing) {
      $('#revisedBrief').focus({ preventScroll: true })
      $('#revisedBrief').setSelectionRange(editing.selectionStart, editing.selectionEnd)
    }
  }
}

function modal(title, html, wide = false) {
  dialog.className = wide ? 'wide' : ''
  ;['--accent', '--dark', '--paper'].forEach((key, i) =>
    dialog.style.setProperty(key, edition()?.colors?.[i] || ''),
  )
  dialog.innerHTML = `<div class="modalHead"><h2>${title}</h2>${iconBtn('close', 'Close', 'X')}</div>${html}`
  if (!dialog.open) dialog.showModal()
}
function player(k, old) {
  const version = old ? 'original' : run.id
  const url = mediaURL(k, version)
  const item = asset(k)
  const parts = old ? item.parts : receipt(k).parts
  let media = ''
  if (k === 'film')
    media = `<video controls playsinline preload="metadata" poster="${mediaURL(old && (match(k)?.omit.includes(1) || edition()) ? 'cover1' : 'cover0')}" src="${url}"></video>`
  else if (k === 'spot')
    media = `<div class="audioPreview">${artwork(k, old)}<audio controls preload="metadata" src="${url}"></audio></div>`
  else if (item.ext === 'html') {
    const label = k === 'site' ? 'landing page' : 'email'
    media = `<iframe class="htmlPreview" sandbox title="${old ? 'Original' : 'Revised'} ${label}" data-url="${url}"></iframe>`
  } else if (item.ext === 'png') media = `<img class="previewImg" src="${url}" alt="${escape(parts[0])}">`
  const text = parts
    .map((v, i) => {
      const hit = old && match(k)?.omit.includes(i)
      const times = item.times
      const stamp = old && times.length ? `<small>${duration(sum(times.slice(0, i)))}</small>` : ''
      return `<p>${stamp}${hit ? ' <mark>' : ''}${escape(v)}${hit ? '</mark>' : ''}</p>`
    })
    .join('')
  const cut = match(k)?.omit
  const cue =
    media && item.times.length && cut?.length
      ? button('cue', old ? 'Play claim' : 'Play across cut', 'Play', 'cue', `data-id="${k}"`)
      : ''
  return `<div class="side"><div class="sideHead"><strong>${old ? 'Original' : 'Revised'}</strong>
    <a href="${url}?download=1" title="Download ${old ? 'original' : 'revision'}">${icon('Download', 15)}${item.ext === 'html' ? 'Download ' : ''}${item.ext.toUpperCase()}</a></div>
    ${media}${cue}<div class="transcript ${media ? '' : 'standalone'}">${text}</div></div>`
}
const documentMarkup = new WeakMap()
function sizePreview(frame) {
  // Keep internal links and the responsive content inside the visible pane on zoomed screens.
  const markup = documentMarkup.get(frame)
  const width = frame.closest('.comparison').clientWidth
  if (!markup || !width || width === Number(frame.dataset.width)) return
  frame.dataset.width = width
  const head = `<head><base href="about:srcdoc"><style>html{max-width:${width}px}</style>`
  frame.srcdoc = markup.replace('<head>', head)
}
async function previewHTML(frame) {
  // Keep the exported HTML isolated from the app, with plain text as a fallback.
  const transcript = frame.closest('.side').querySelector('.transcript')
  try {
    const response = await fetch(frame.dataset.url)
    if (!response.ok) throw Error('Preview unavailable')
    const markup = await response.text()
    if (!frame.isConnected) return
    documentMarkup.set(frame, markup)
    transcript.querySelectorAll('p').forEach((p) => {
      if (!p.querySelector('mark')) p.remove()
    })
    if (!transcript.childElementCount) transcript.remove()
    sizePreview(frame)
  } catch {
    frame.remove()
    transcript.classList.add('standalone')
  }
}
function showDocument(view) {
  // Keep both documents mounted so changing views preserves scroll and expanded FAQs.
  const comparison = dialog.querySelector('.comparison')
  comparison.classList.toggle('dual', view === 'compare')
  comparison.firstElementChild.hidden = view === 'new'
  comparison.lastElementChild.hidden = view === 'old'
  dialog.querySelectorAll('.views button').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.id === view))
  })
  dialog.scrollTop = 0
}
function detail(k) {
  if (creating(k)) return toast('This asset is still being created.')
  showingId = k
  const comparison = !!receipt(k)
  const finding = match(k)
  const html = asset(k).ext === 'html'
  const switchable = comparison && html
  const keys = tab === 'assets' ? visibleAssets() : ids()
  const index = keys.indexOf(k)
  const pager =
    keys.length > 1 && index >= 0
      ? `<div class="pager">
    ${iconBtn('prevAsset', 'Previous asset', 'ChevronRight')}<span>${index + 1} / ${keys.length}</span>${iconBtn('nextAsset', 'Next asset', 'ChevronRight')}</div>`
      : ''
  const views = switchable
    ? `<div class="views">${[
        ['old', 'Original'],
        ['compare', 'Compare'],
        ['new', 'Revised'],
      ]
        .map(([id, name]) =>
          button('view', name, '', '', `data-id="${id}" aria-pressed="${id === 'compare'}"`),
        )
        .join('')}</div>`
    : ''
  const retry =
    k === 'spot' && comparison && finding.omit.length === 1 && finding.omit[0] === 1
      ? `
    <details class="retry"><summary>Hear what a duplicate cut would do</summary>
    <div class="side"><p>Example only. Reapplying the same ${asset(k).times[1].toFixed(1)}-second cut to a copy of the revision removes part of the next sentence.</p>
    <audio controls preload="metadata" src="${mediaURL(k, run.id)}?duplicate=1"></audio>
    ${button('cue', 'Play broken edit', 'Play', 'cue', 'data-id="spot"')}</div></details>`
      : ''
  const info = finding
    ? finding.evidence.map((e) => escape(e.reason)).join(' · ')
    : run?.checked.includes(k)
      ? 'No match for this request. The original stays unchanged.'
      : ''
  modal(
    `${icon(glyph[k] || 'Image')} ${asset(k).name} ${badge(k)}`,
    `<div class="previewTools">${views}${pager}</div>
    ${html && asset(k).parts.length < 3 ? '<p class="legacyNotice">This campaign uses the earlier, shorter layout. New campaigns include the full design.</p>' : ''}
    <div class="comparison ${comparison ? 'dual' : ''}">${player(k, true)}${comparison ? player(k, false) : ''}</div>
    ${info ? `<p class="finding">${icon('ScanSearch')}${info}</p>` : ''}
    ${finding && !comparison && finding.replacement ? `<p class="finding">Suggested copy · ${escape(finding.replacement)}</p>` : ''}
    ${presenter ? retry : ''}${presenter && comparison ? `<p class="checksum">SHA-256 · ${receipt(k).sha.slice(0, 24)}…</p>` : ''}`,
    comparison || k === 'site',
  )
  dialog.scrollTop = 0
  dialog.classList.toggle('htmlDialog', html)
  dialog.querySelectorAll('.htmlPreview').forEach(previewHTML)
}
function settings() {
  modal(
    'Connections',
    `<div class="optionList">
    <div><strong>Workflow engine</strong><p>Diagrid saves the steps of each run. Local rehearsal uses this computer’s database.</p>
    <select id="engine" aria-label="Workflow engine"><option value="cloud" ${!campaign.diagrid ? 'disabled' : ''} ${cloud ? 'selected' : ''}>Diagrid${campaign.diagrid ? '' : ' · setup required'}</option><option value="local" ${!cloud ? 'selected' : ''}>Local rehearsal</option></select>
    <a href="/connect">Configure Diagrid ${icon('ArrowUpRight', 14)}</a></div>
    <div><strong>Review model</strong><p>MiniLM compares scripts and text layers locally. Astra sends the request, copy, audio, images and film keyframes to OpenAI.</p>
    <select id="model" aria-label="Review model"><option value="local" ${astra ? '' : 'selected'}>MiniLM · on device</option><option value="astra" ${campaign.astra ? '' : 'disabled'} ${astra ? 'selected' : ''}>GPT-6.3 Astra ${campaign.astra ? '' : '· needs key'}</option></select></div>
    <div><strong>How the workflow runs</strong>
       <p>CrewAI Flow sends the media and scripts to Astra for review. Relate by Neo4j connects the matching passages to the affected files.</p>
       <p>Diagrid stores workflow progress. The worker verifies file checksums and demo charges before retrying work. Nasiko receives live events and token counts.</p>
       <p>GPT Image makes a product visual. Kokoro synthesizes speech. FFmpeg renders the film and edited clips.</p><p>Connection changes apply to the next run.</p></div>
    ${button('saveSettings', 'Save settings', 'Check', 'primary')}</div>`,
  )
}
async function history() {
  campaign = await api('campaign')
  modal(
    presenter ? 'Run history' : 'My campaigns',
    `${presenter ? '' : `<a class="presenterLink" href="${workspaceURL(true, run ? 'trace' : 'assets')}">${icon('Activity', 15)} Presenter view</a>`}
    <div class="history">${
      campaign.runs
        .map(
          (r) => `<button data-do="load" data-id="${r.id}">
     <span><b>${escape(r.brand || 'Campaign')}</b> · ${presenter ? r.engine + ' · ' + r.id + ' · ' : ''}${new Date(r.created * 1000).toLocaleString()}<small>${escape(r.brief)}</small></span>
     <strong>${escape(r.status)}</strong>${icon('ChevronRight', 15)}</button>`,
        )
        .join('') || '<p>No reviews yet.</p>'
    }</div>`,
  )
}

function update(job) {
  const isNew = run?.id !== job.id
  if (!isNew && job.revision <= lastRevision) return
  const old = run
  if (isNew || job.generation !== old.generation) selectedPair = null
  if (isNew || old?.review_version !== job.review_version || (!old?.checked.length && job.checked.length))
    selected = restoreSelection(job)
  else if (job.decision === 'pending') {
    for (const key of Object.keys(job.plan)) if (!old.plan[key]) selected.add(key)
  }
  lastRevision = job.revision
  if (job.assets.length !== old?.assets.length) assetFilter = 'all'
  run = job
  if (job.status === 'draft' && old?.status !== 'draft') {
    if (!presenter || tab !== 'trace') tab = 'assets'
    generated = job.edition
    if (isNew || !old?.edition?.seconds) brief = job.brief
    saveLocation()
  }
  if (isNew) {
    assetFilter = 'all'
    showBudget = false
    generated = job.edition ?? null
    brief = job.brief
    saveLocation()
  }
  loadTrace(job)
  paint()
  if (showingId && dialog.open && job.receipts[showingId] && !old?.receipts[showingId]) detail(showingId)
}
// Run polling stops at completion. Keep the presenter listening for the next run.
async function checkLatest() {
  if (!following || checkingLatest || busy || dialog.open) return
  checkingLatest = true
  const current = run?.id
  try {
    const newest = (await api('campaign')).runs[0]?.id
    if (!newest || newest === latestId || !following || busy || dialog.open || current !== run?.id) return
    if (newest !== current) {
      const next = await api('runs/' + newest)
      if (!following || busy || dialog.open || current !== run?.id) return
      update(next)
      toast('Following ' + (next.edition?.brand || next.production?.product || 'Glide'))
    }
    latestId = newest
  } catch {
    // The periodic check also catches missed browser events after a disconnect.
  } finally {
    checkingLatest = false
  }
}
async function poll() {
  if (!run || busy || finished.includes(run.status)) return
  const id = run.id
  try {
    const next = await api('runs/' + id)
    if (run?.id === id && !busy) update(next)
  } catch {
    toast('Connection interrupted. Retrying…')
  }
}
async function command(action) {
  const args = action === 'approve' ? { selected: [...selected] } : {}
  if (action === 'resume') args.brief = $('#revisedBrief').value.trim()
  const next = await api('runs/' + run.id, {
    action, review_version: run.review_version || 0, asset_count: run.assets.length, ...args,
  })
  if (action === 'resume') {
    localStorage.removeItem(draftKey(run))
    assetFilter = 'all'
    brief = next.brief
  }
  update(next)
  if (action === 'pause') $('#revisedBrief')?.focus()
}
async function dispatch(action, id) {
  if (['assets', 'map', 'trace'].includes(action)) {
    tab = action
    saveLocation()
    paint()
    return
  }
  switch (action) {
    case 'stage_failure': {
      const enable = !(id === 'production' ? run.build_crash : run.edit_crash)
      update(await api('runs/' + run.id, {
        action, phase: id, auto: enable, review_version: run.review_version || 0,
      }))
      toast(enable ? 'Failure staged. You can cancel it before the save.' : 'Failure cancelled')
      break
    }
    case 'increase_budget': {
      const next = await api('runs/' + run.id, { action, asset: id })
      update(next)
      toast(`Budget increased to $${budget().budget} · ${asset(id).name} added`)
      break
    }
    case 'follow':
      following = !following
      if (following) latestId = null
      saveLocation()
      paint()
      if (following) setTimeout(checkLatest, 0)
      break
    case 'resetBrief':
      localStorage.removeItem(draftKey(run))
      $('#revisedBrief').value = run.brief
      syncResume()
      break
    case 'budget':
      showBudget = !showBudget
      paint()
      break
    case 'filter':
      assetFilter = id
      paint()
      break
    case 'view':
      showDocument(id)
      break
    case 'prevAsset':
    case 'nextAsset': {
      const keys = tab === 'assets' ? visibleAssets() : ids()
      const delta = action === 'prevAsset' ? -1 : 1
      detail(keys[(keys.indexOf(showingId) + delta + keys.length) % keys.length])
      break
    }
    case 'pair':
      selectedPair = Number(id)
      paint()
      break
    case 'generate':
      mode = astra ? 'product' : 'number'
      generatorDialog()
      break
    case 'product':
    case 'number':
    case 'custom':
      mode = action
      generatorDialog()
      break
    case 'factor':
      factor = Number(id)
      generatorDialog()
      break
    case 'produce':
      await startProduction()
      break
    case 'build':
      await buildCampaign()
      break
    case 'original':
      useEdition(null)
      break
    case 'voice':
      dictationDialog()
      break
    case 'record':
      await startVoice()
      break
    case 'stopVoice':
      stopVoice()
      break
    case 'useVoice':
      brief = $('#spoken').value.trim()
      dialog.close()
      paint()
      break
    case 'list':
    case 'grid':
      layout = action
      paint()
      break
    case 'open':
      detail(id)
      break
    case 'close':
      dialog.close()
      break
    case 'new':
      generated = run?.edition ?? null
      if (run?.edition?.brief) brief = run.edition.brief
      if (run?.production && !run.edition?.seconds && ['error', 'cancelled'].includes(run.status)) {
        generated = null
        brief = campaign.brief
      }
      run = null
      tab = 'assets'
      selected.clear()
      lastRevision = -1
      saveLocation()
      paint()
      break
    case 'retry':
      traces.delete(run.id)
      loadTrace(run)
      paint()
      break
    case 'load':
      dialog.close()
      following = false
      tab = 'assets'
      update(await api('runs/' + id))
      saveLocation()
      paint()
      break
    case 'settings':
      settings()
      break
    case 'saveSettings':
      cloud = $('#engine').value === 'cloud'
      astra = $('#model').value === 'astra'
      localStorage.setItem('otr-options', JSON.stringify({ cloud, astra }))
      dialog.close()
      paint()
      break
    case 'request':
      modal('Withdrawal request', `<p class="finding">${escape(run.brief)}</p>`)
      break
    case 'history':
      await history()
      break
    case 'select':
      selected.has(id) ? selected.delete(id) : selected.add(id)
      localStorage.setItem(skippedKey(run), JSON.stringify(items().filter((key) => !selected.has(key))))
      paint()
      break
    case 'copy':
      await navigator.clipboard.writeText(run.id)
      toast('Run ID copied')
      break
    case 'scan':
      if (!brief.trim()) throw Error('Enter a withdrawal request.')
      if (run?.status === 'draft') {
        tab = presenter ? 'trace' : 'assets'
        update(await api('runs/' + run.id, { action: 'scan', brief: brief.trim() }))
        saveLocation()
        break
      }
      update(await api('runs', { brief: brief.trim(), cloud, astra, edition_id: generated?.id ?? null }))
      break
    default:
      await command(action)
  }
}
function resizeInput() {
  const el = $('#brief')
  el.style.height = 'auto'
  el.style.height = el.scrollHeight + 'px'
}
window.addEventListener('resize', () => {
  if ($('#brief')) resizeInput()
  dialog.querySelectorAll('.htmlPreview').forEach(sizePreview)
})
document.addEventListener('click', async (e) => {
  const control = e.target.closest('[data-do]')
  if (!control || busy) return
  e.preventDefault()
  if (control.dataset.do === 'cue') {
    const k = control.dataset.id
    const target = control.closest('.side').querySelector('video,audio')
    const offset = sum(asset(k).times.slice(0, Math.min(...match(k).omit)))
    const lead = control.closest('.side').querySelector('mark')?.textContent ? 0.1 : 1.15
    target.currentTime = Math.max(0, offset - lead)
    try {
      await target.play()
    } catch {
      toast('Use the play button on the recording.')
    }
    return
  }
  busy = true
  try {
    await dispatch(control.dataset.do, control.dataset.id)
  } catch (error) {
    toast(error.message)
  } finally {
    busy = false
  }
})
document.addEventListener('input', (e) => {
  if (e.target.id === 'revisedBrief') {
    localStorage.setItem(draftKey(run), e.target.value)
    syncResume()
  }
  if (e.target.id === 'amount') budgetPreview()
  if (e.target.id === 'brief') {
    brief = e.target.value
    resizeInput()
  }
})
document.addEventListener('keydown', (e) => {
  if (showingId && dialog.open && !e.target.closest('input,textarea,video,audio,select')) {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault()
      dialog.querySelector(e.key === 'ArrowLeft' ? '[data-do="prevAsset"]' : '[data-do="nextAsset"]')?.click()
    }
  }
  if (e.target.id === 'brief' && e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    $('[data-do="scan"]').click()
  }
})
dialog.addEventListener('click', (e) => {
  if (e.target === dialog && e.target.getBoundingClientRect().top > e.clientY) dialog.close()
})
dialog.addEventListener('close', () => {
  stopVoice(true)
  if (dialog.open) return
  showingId = null
  dialog.replaceChildren()
})
document.addEventListener(
  'play',
  (e) =>
    document.querySelectorAll('audio,video').forEach((el) => {
      if (el !== e.target) el.pause()
    }),
  true,
)

async function init() {
  campaign = await api('campaign')
  brief = campaign.brief
  const prefs = JSON.parse(localStorage.getItem('otr-options') || '{}')
  cloud = campaign.diagrid && prefs.cloud !== false
  astra = campaign.astra && prefs.astra !== false
  const latest = campaign.runs[0]
  latestId = latest?.id
  const last = localStorage.getItem('otr-last-campaign')
  if (presenter && ['map', 'trace'].includes(query.get('tab'))) tab = query.get('tab')
  if (following && query.get('follow') === '1' && latest) update(await api('runs/' + latest.id))
  else if (/^otr-[0-9a-f]{12}$/.test(query.get('run'))) update(await api('runs/' + query.get('run')))
  else if (latest && !finished.includes(latest.status) && !query.has('edition') && !query.has('studio'))
    update(await api('runs/' + latest.id))
  else if (/^gen-[0-9a-f]{12}$/.test(query.get('edition')))
    useEdition(await api('editions/' + query.get('edition')))
  else if (!presenter && campaign.runs.some((r) => r.id === last)) update(await api('runs/' + last))
  else {
    paint()
    if (query.get('studio') === '1' && campaign.generator && astra) {
      mode = 'product'
      generatorDialog()
    } else if (query.get('live') === '1' && campaign.generator) generatorDialog()
  }
  setInterval(poll, 650)
  if (presenter) {
    window.addEventListener('storage', (e) => {
      if (e.key === 'otr-last-campaign') checkLatest()
    })
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) checkLatest()
    })
    setInterval(checkLatest, 2500)
  }
}
init().catch((error) => toast(error.message))

// Each generated campaign is an independent set of originals shared by its reviews.
function useEdition(ed) {
  run = null
  lastRevision = -1
  selected.clear()
  generated = ed
  brief = ed?.brief ?? campaign.brief
  tab = 'assets'
  layout = 'grid'
  saveLocation()
  if (dialog.open) dialog.close()
  paint()
}
function productionForm() {
  const options = campaign.outputs,
    rate = campaign.rate
  return `<div class="prodForm">
    <label>Product or service<input id="product" maxlength="96" placeholder="e.g. Over-ear headphones" autocomplete="off"></label>
    <p class="formHint">Pick two details or let Astra write them. The feature email will spotlight the one to keep.</p>
    <div class="splitForm"><label>Claim to withdraw <small>Optional</small><input id="newClaim" maxlength="140" placeholder="40 hours of playback"></label>
    <label>Detail to keep <small>Optional</small><input id="newKeep" maxlength="100" placeholder="40 mm drivers"></label></div>
    <div class="allocation"><label>Demo budget ($)<input id="amount" type="number" step="1" value="60" min="${rate}" max="${options.length * rate}"></label>
    <div><strong id="calculation"></strong><p id="allocated"></p></div></div>
    ${presenter ? `<label class="switch prodTest"><input type="checkbox" id="buildCrash"><i></i><span id="crashText"></span></label>` : ''}
    <p class="muted">Each asset uses $${rate} of the demo budget. OpenAI bills model usage separately.</p>
    <div id="buildError" role="status"></div>${button('produce', 'Generate campaign', 'Sparkles', 'primary')}
 </div>`
}
function budgetPreview() {
  const raw = Number($('#amount').value),
    rate = campaign.rate
  const count = Math.floor(raw / rate)
  const valid = Number.isInteger(raw) && count >= 1 && raw <= campaign.outputs.length * rate
  $('#calculation').textContent = valid
    ? `${count} asset${count === 1 ? '' : 's'} · $${raw - count * rate} left`
    : `Enter $${rate}–$${rate * campaign.outputs.length}`
  $('#allocated').innerHTML = valid
    ? campaign.outputs
        .slice(0, count)
        .map(
          (k) =>
            `<span>${icon(glyph[k] || 'Image', 13)}${k === 'spot' ? 'Audio' : k === 'email' ? 'Feature email' : campaign.assets[k].name}</span>`,
        )
        .join('')
    : 'Use whole dollars.'
  const crash = $('#buildCrash')
  if (crash) {
    crash.disabled = !valid || count < 2
    crash.closest('label').hidden = crash.disabled
    $('#crashText').textContent =
      `Simulate worker loss after saving ${count - 1} of ${count} assets ($${(count - 1) * rate} recorded)`
  }
  const start = $('[data-do="produce"]')
  start.disabled = !valid
  start.innerHTML =
    icon('Sparkles', 17) + (valid ? `Generate ${count} asset${count === 1 ? '' : 's'}` : 'Generate campaign')
}
async function startProduction() {
  const product = $('#product').value.trim()
  if (product.length < 2) {
    $('#buildError').textContent = 'Enter a product or service.'
    $('#product').focus()
    return
  }
  const payload = {
    product,
    claim: $('#newClaim').value.trim(),
    keep: $('#newKeep').value.trim(),
    budget: Number($('#amount').value),
    crash: presenter && !$('#buildCrash').disabled && $('#buildCrash').checked,
  }
  try {
    const job = await api('runs', { product: payload, cloud, astra: true })
    dialog.close()
    selected.clear()
    tab = presenter ? 'trace' : 'assets'
    update(job)
  } catch (err) {
    $('#buildError').textContent = err.message
  }
}

function generatorDialog() {
  const isNumber = mode === 'number'
  const options = [2, 3, 4, 5, 6, 7, 8, 9]
  const custom = campaign.astra && astra
  modal(
    `${icon('Sparkles', 20)} Generate campaign`,
    `<div class="builder">
    <div class="modes" ${!presenter && custom ? 'hidden' : ''}>${custom ? button('product', 'New product', '', mode === 'product' ? 'activeMode' : '') : ''}${button('number', 'Glide demo', '', isNumber ? 'activeMode' : '')}
      ${custom ? button('custom', 'Glide custom claim', '', mode === 'custom' ? 'activeMode' : '') : ''}</div>
    ${
      mode === 'product'
        ? productionForm()
        : isNumber
          ? `<p>Pick a number. Glide will promise that much more output and advertise the same number of integrations.</p>
      <div class="factors">${options.map((n) => button('factor', n, '', factor === n ? 'picked' : '', `aria-pressed="${n === factor}" data-id="${n}"`)).join('')}</div>
      <div class="previewClaim"><div><small>Productivity</small><strong>${factor}× the output</strong></div><div><small>Connections</small><strong>${factor} integrations</strong></div></div>`
          : `<label for="promise">What should Glide promise?</label><textarea id="promise" rows="2" maxlength="140" placeholder="Glide is free for life."></textarea>
      <p>Astra writes variations of this fictional claim. Use a single product promise.</p>`
    }
    ${
      mode === 'product'
        ? ''
        : `<p class="muted">${isNumber ? 'Local templates and synthetic voices' : 'Astra copy and local synthetic voices'} · Glide artwork<br>Film, podcast, graphic, landing page, email and social post.</p>
    <div id="buildError" role="status"></div>${button('build', 'Generate 6 assets', 'Sparkles', 'primary')}`
    }
    </div>`,
  )
  if (mode === 'product') {
    budgetPreview()
    $('#product').focus()
  } else if (!isNumber) $('#promise').focus()
}
async function buildCampaign() {
  const claim = mode === 'custom' ? $('#promise').value.trim() : ''
  if (mode === 'custom' && !claim) {
    $('#buildError').textContent = 'Type a short claim first.'
    return
  }
  const generationStarted = performance.now()
  const container = $('.builder')
  const jobLine = $('[data-do="build"]')
  const buttons = container.querySelectorAll('button,textarea')
  buttons.forEach((el) => (el.disabled = true))
  $('#buildError').textContent = ''
  jobLine.innerHTML = `${icon('LoaderCircle', 18)} ${claim ? 'Writing with Astra' : 'Rendering assets'}…`
  const ticker = setInterval(() => {
    jobLine.innerHTML = `${icon('LoaderCircle', 18)} Building campaign · ${Math.floor((performance.now() - generationStarted) / 1000)}s`
  }, 500)
  try {
    const next = await api('editions', { factor, claim })
    if (container.isConnected) useEdition(next)
  } catch (err) {
    if (container.isConnected) {
      $('#buildError').textContent = err.message
      buttons.forEach((el) => (el.disabled = false))
      jobLine.innerHTML = 'Try again'
    }
  } finally {
    clearInterval(ticker)
  }
}

let recording = null
function dictationDialog() {
  modal(
    `${icon('Mic')} Dictate request`,
    `<div class="builder">
    <p>Say what should change and what should stay. Up to 15 seconds of audio will go to OpenAI for transcription. Review the text before scanning.</p>
    <div id="voiceAction">${button('record', 'Start recording', 'Mic', 'primary')}</div>
    <div id="voiceStatus" role="status"></div></div>`,
  )
}
function stopVoice(cancel = false) {
  const rec = recording
  if (!rec) return
  if (cancel) rec.cancelled = true
  clearInterval(rec.clock)
  if (rec.device.state === 'recording') rec.device.stop()
  rec.device.stream.getTracks().forEach((track) => track.stop())
  if (cancel) recording = null
}
async function startVoice() {
  const target = $('#voiceAction')
  const status = $('#voiceStatus')
  let stream
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    if (!target.isConnected) {
      stream.getTracks().forEach((t) => t.stop())
      return
    }
    const rec = { device: new MediaRecorder(stream), chunks: [], cancelled: false }
    recording = rec
    rec.device.ondataavailable = (e) => {
      if (e.data.size) rec.chunks.push(e.data)
    }
    rec.device.onstop = async () => {
      if (rec.cancelled || !target.isConnected) return
      target.innerHTML = ''
      status.textContent = 'Transcribing with Astra…'
      try {
        const audio = new Blob(rec.chunks, { type: rec.device.mimeType })
        const response = await fetch('/api/dictate', {
          method: 'POST',
          headers: { 'X-OTR': '1' },
          body: audio,
        })
        const data = await response.json()
        if (!response.ok) throw Error(data.detail || 'Transcription failed.')
        if (!target.isConnected) return
        status.textContent = ''
        target.innerHTML = `<label for="spoken">Withdrawal request</label><textarea id="spoken" maxlength="640" rows="3">${escape(data.text)}</textarea>${button('useVoice', 'Use request', 'Check', 'primary')}`
      } catch (e) {
        status.textContent = e.message
        target.innerHTML = button('record', 'Try again', 'Mic', 'soft')
      } finally {
        if (recording === rec) recording = null
      }
    }
    rec.device.start()
    let remaining = 15
    target.innerHTML = button('stopVoice', 'Stop recording', 'Square', 'primary')
    status.textContent = 'Listening…'
    rec.clock = setInterval(() => {
      remaining--
      status.textContent = `Listening · ${remaining}s remaining`
      if (!remaining) stopVoice()
    }, 1000)
  } catch {
    stream?.getTracks().forEach((t) => t.stop())
    status.textContent = 'Microphone unavailable. Close this window and type your request.'
  }
}
