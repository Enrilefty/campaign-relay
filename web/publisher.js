import icons from '/static/icons.js'
const $ = (s) => document.querySelector(s)
const safe = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (c) =>
      ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
      })[c],
  )
function icon(name, size = 17) {
  const parts = icons[name]
    .map(
      ([tag, attrs]) =>
        '<' +
        tag +
        ' ' +
        Object.entries(attrs)
          .map(([k, v]) => k + '="' + v + '"')
          .join(' ') +
        '/>',
    )
    .join('')
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">${parts}</svg>`
}
const bufferUrl = 'https://publish.buffer.com'
const link = (url, text) => `<a href="${safe(url)}" target="_blank" rel="noreferrer">${safe(text)} ↗</a>`
const networkName = { instagram: 'Instagram', linkedin: 'LinkedIn' }
const fmtDate = (t) =>
  new Date(1000 * t).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
const modal = $('#modal')
let service = 'instagram',
  connection = { channels: [] },
  campaign,
  selected,
  submitting = false,
  timer
const choices = { instagram: '', linkedin: '' }
const inputs = { instagram: '', linkedin: '' }
const destination = () => connection.channels.find((c) => c.id === choices[service] && c.service === service)
const options = () =>
  campaign.assets.filter((a) => (service === 'instagram' ? a.kind !== 'text' : a.kind !== 'story'))
const caption = () => (selected.kind === 'story' ? '' : $('#caption').value.trim())
const mediaURL = (asset) => '/media/' + campaign.id + '/' + asset.key
const limit = () => (service === 'instagram' ? 2200 : 3000)
const label = () =>
  ({
    video: service === 'instagram' ? 'Reel' : 'Video post',
    image: 'Image post',
    text: 'Text post',
    story: 'Story',
  })[selected.kind]

async function api(path, body, method = body ? 'POST' : 'GET') {
  const response = await fetch('/api/' + path, {
    method,
    headers: { 'X-Publisher': '1', 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  const result = await response.json().catch(() => null)
  if (!response.ok || result === null)
    throw Error(
      typeof result?.detail === 'string'
        ? result.detail
        : 'Request interrupted. Check delivery history before trying again.',
    )
  return result
}
function toast(text) {
  $('#notice').textContent = text
  $('#notice').hidden = false
  clearTimeout(timer)
  timer = setTimeout(() => ($('#notice').hidden = true), 5000)
}
function warn(error) {
  const el = modal.open ? $('#modalError') : $('#error')
  el.hidden = false
  el.textContent = error.message || 'Connection failed. Check delivery history.'
  if (!modal.open && $('#compose').hidden) toast(el.textContent)
}
async function attempt(action) {
  if (submitting) return
  $('#modalError').hidden = $('#error').hidden = true
  try {
    await action()
  } catch (error) {
    warn(error)
  }
}
function dialog(title, content) {
  $('#body').innerHTML = `<h2 id="dialogTitle">${safe(title)}</h2>` + content
  $('#modalError').hidden = true
  if (!modal.open) modal.showModal()
  $('#close').focus()
}
async function busy(button, message, fn) {
  if (submitting) return
  const before = button.innerHTML
  button.textContent = message
  submitting = button.disabled = $('#close').disabled = true
  try {
    await fn()
  } finally {
    submitting = button.disabled = $('#close').disabled = false
    button.innerHTML = before
  }
}
modal.addEventListener('cancel', (event) => {
  if (submitting) event.preventDefault()
})
$('#close').innerHTML = icon('X', 19)
$('#close').onclick = () => modal.close()
$('#reload').innerHTML = icon('RotateCcw')
$('#restore').onclick = () => {
  $('#caption').value = campaign.caption
  editCaption()
}
$('#caption').oninput = editCaption
$('#run').onchange = () => attempt(loadCampaign)
$('#reload').onclick = () => attempt(loadAll)
$('#connect').onclick = setup
$('#draft').onclick = () => attempt(() => review('draft'))
$('#review').onclick = () => attempt(() => review('live'))

function setup() {
  const linked = connection.configured
  dialog(
    linked ? 'Buffer settings' : 'Connect Buffer',
    `
    <p>Connect your own Instagram and LinkedIn accounts. You confirm each draft or live post separately.</p>
    <ol>
      <li>${link(bufferUrl + '/settings/channels', 'Connect social accounts in Buffer')}. Use an Instagram Business or Creator account for automatic posts.</li>
      <li>${link(bufferUrl + '/settings/api', 'Create a Buffer API key')} with <b>account:read</b>, <b>posts:read</b>, <b>posts:write</b> and <b>assets:write</b>.</li>
    </ol>
    ${
      connection.env
        ? '<p>Using the key set in your environment.</p>'
        : `
      <label for="key">${linked ? 'Replace key (optional)' : 'Buffer API key'}</label>
      <input id="key" type="password" autocomplete="off" spellcheck="false" placeholder="${linked ? 'Leave blank to refresh' : 'Paste your key here'}">
      <p class="fine">Encrypted on this PC for your Windows user. The key stays out of the project and browser storage.</p>`
    }
    <div class="foot">
      ${linked && !connection.env ? '<button id="forget" class="outlined">Disconnect</button>' : ''}
      <button class="primary" id="save">${linked ? 'Refresh channels' : 'Connect Buffer'}</button>
    </div>`,
  )
  $('#save').onclick = () =>
    attempt(async () => {
      const key = $('#key')?.value.trim()
      if (!linked && !key) throw Error('Paste your Buffer API key first.')
      if ($('#key')) $('#key').value = ''
      await busy($('#save'), 'Checking…', async () => {
        connection = await api('connection', key ? { key } : {})
        choices.instagram = choices.linkedin = ''
        sync()
        modal.close()
        toast(
          connection.channels.length
            ? 'Buffer connected. Select a destination.'
            : 'Key verified. Add Instagram or LinkedIn in Buffer, then refresh channels.',
        )
      })
    })
  if ($('#forget'))
    $('#forget').onclick = () =>
      attempt(async () => {
        connection = await api('connection', null, 'DELETE')
        choices.instagram = choices.linkedin = ''
        sync()
        modal.close()
        toast('Local key removed. Existing Buffer posts are unchanged.')
      })
}
function sync() {
  $('#connect').innerHTML = connection.configured
    ? `<span class="dot"></span>Buffer settings`
    : icon('Link2') + 'Connect Buffer'
  if (campaign) showAccount()
}
function showAccount() {
  const list = connection.channels.filter((c) => c.service === service)
  if (!list.length) {
    const action = connection.configured ? 'Manage channels in Buffer' : 'Connect Buffer to select an account'
    $('#account').innerHTML =
      `<button class="accountLink">${icon('Plus')}${action}${icon('ChevronRight')}</button>`
    $('.accountLink').onclick = setup
  } else {
    $('#account').innerHTML =
      `<select id="channel" aria-label="Destination account"><option value="">Select account for ${networkName[service]}</option>
      ${list.map((c) => `<option value="${safe(c.id)}">${safe(c.name)} · ${safe(c.workspace)} (${safe(c.type)})</option>`).join('')}</select>
      <p id="reason" class="fine"></p>`
    $('#channel').value = choices[service]
    $('#channel').onchange = () => {
      choices[service] = $('#channel').value
      postPreview()
    }
  }
  postPreview()
}
function assetPicker(key) {
  const assets = options()
  selected = assets.find((a) => a.key === key) || assets[0]
  $('#assets').innerHTML =
    assets
      .map((a) => {
        let thumb = `<img src="${mediaURL(a)}" alt="">`
        if (a.kind === 'video')
          thumb = `<img src="/thumbnail/${campaign.id}" alt=""><span class="play">${icon('Play', 16)}</span>`
        if (a.kind === 'text') thumb = icon('TextQuote', 30)
        const active = selected === a
        return `<button aria-pressed="${active}" data-key="${a.key}"><span class="thumb">${thumb}</span>
      ${active ? `<span class="radio">${icon('Check', 15)}</span>` : ''}${safe(a.name)}</button>`
      })
      .join('') || '<p class="fine">No eligible exports for this destination. Try another campaign.</p>'
  if (selected) {
    const story = selected.kind === 'story'
    $('#caption').value = story ? '' : inputs[service]
    $('#caption').disabled = story
    $('#caption').placeholder = story
      ? 'Stories publish without a separate caption.'
      : 'Write the text for this post…'
    $('#caption').maxLength = limit()
    $('#captionLabel').textContent = selected.kind === 'text' ? 'Post text' : 'Caption'
    $('#verified').innerHTML =
      icon('ShieldCheck', 15) + (selected.revised ? 'Revised & verified' : 'Verified original')
  } else {
    $('#verified').textContent = ''
    $('#caption').value = ''
    $('#caption').disabled = true
  }
  showAccount()
}
function mediaMarkup() {
  if (selected.kind === 'text') return ''
  if (selected.kind === 'video')
    return `<video class="media" controls playsinline preload="metadata" poster="/thumbnail/${campaign.id}" src="${mediaURL(selected)}"></video>`
  return `<img class="media" src="${mediaURL(selected)}" alt="${safe(selected.name)}">`
}
function editCaption() {
  if (!selected) return
  if (selected.kind !== 'story') inputs[service] = $('#caption').value
  const story = selected.kind === 'story'
  $('#count').textContent = story ? '' : caption().length + ' / ' + limit()
  $('#restore').hidden = story || !campaign.caption || campaign.caption === caption()
  $('#hint').textContent = story
    ? 'The image contains the Story text.'
    : caption() === campaign.caption && caption()
      ? 'From your verified LinkedIn announcement'
      : 'Review your custom copy. Edits here aren’t rescanned.'
  const text = $('#previewText')
  if (text) text.textContent = caption()
}
function postPreview() {
  const ch = destination()
  const blocked =
    ch?.reason ||
    (selected?.kind === 'story' && ch && ch.type !== 'business'
      ? 'Stories require an Instagram Business account here.'
      : '')
  if ($('#reason')) $('#reason').textContent = blocked
  $('#draft').disabled = $('#review').disabled = !selected || !!blocked
  $('#safety').textContent = 'You’ll confirm before any content is sent to Buffer.'
  $('#format').textContent = selected ? networkName[service] + ' · ' + label() : ''
  $('#preview').innerHTML = ''
  $('#formatHint').textContent = ''
  if (!selected) return
  const user = ch?.name || campaign.brand
  const ig = service === 'instagram'
  const text = `<div class="copy">${ig ? `<strong>${safe(user)}</strong>  ` : ''}<span id="previewText"></span></div>`
  const actions = ig
    ? `<div class="glyphs">
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 21 3 12C-2 5 6-1 12 6 18-1 26 5 21 12Z"/></svg>
    ${icon('MessageCircle', 21)}<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M2 3H22L14 22 10 12Z M10 12 22 3"/></svg>
    <svg width="19" height="22" viewBox="0 0 20 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M2 2H18V22L10 16 2 22Z"/></svg></div>`
    : '<div class="glyphs">Like &nbsp; Comment &nbsp; Repost &nbsp; Send</div>'
  $('#preview').innerHTML = `<article class="social ${service} ${selected.kind}">
    <div class="profile"><div><span class="avatar">${safe(user.slice(0, 1).toUpperCase())}</span><span class="username">${safe(user)}</span></div>${icon('Ellipsis')}</div>
    ${ig ? '' : text}${mediaMarkup()}${selected.kind === 'story' ? '' : actions + (ig ? text : '')}</article>`
  $('#formatHint').textContent =
    ig && selected.kind === 'video'
      ? 'Landscape film. Instagram may crop it or add margins in Reels.'
      : ch
        ? 'Preview only. The platform controls final formatting.'
        : 'Preview only. No destination selected.'
  editCaption()
}
$('#assets').onclick = (e) => {
  const item = e.target.closest('button[data-key]')
  if (item) assetPicker(item.dataset.key)
}
document.querySelectorAll('[data-service]').forEach(
  (button) =>
    (button.onclick = () => {
      service = button.dataset.service
      document
        .querySelectorAll('[data-service]')
        .forEach((b) => b.setAttribute('aria-pressed', String(b === button)))
      if (campaign) assetPicker(selected?.key)
    }),
)
let revision = 0
async function loadCampaign() {
  const n = ++revision
  $('.columns').hidden = true
  campaign = null
  const data = await api('campaigns/' + $('#run').value)
  if (n !== revision) return
  campaign = data
  inputs.instagram = inputs.linkedin = campaign.caption
  assetPicker()
  $('.columns').hidden = false
}
async function loadAll() {
  const old = $('#run').value
  const list = await api('campaigns')
  $('#run').innerHTML = list
    .map(
      (r) => `<option value="${r.id}">${safe(r.brand)} · ${fmtDate(r.created)} · ${r.id.slice(-4)}</option>`,
    )
    .join('')
  if (!list.length) {
    $('.columns').hidden = true
    throw Error('Finish a campaign in Campaign Relay first, then reload this list.')
  }
  if (list.some((r) => r.id === old)) $('#run').value = old
  if (!campaign || campaign.id !== $('#run').value) await loadCampaign()
}

async function review(mode) {
  if (!selected) return
  if (!connection.configured) return setup()
  const ch = destination()
  if (!ch) {
    if (!$('#channel')) return setup()
    $('#channel').focus()
    throw Error('Select the account to receive this post.')
  }
  if (selected.kind !== 'story' && !caption()) {
    $('#caption').focus()
    throw Error('Enter text for this post.')
  }
  const post = {
    run: campaign.id,
    asset: selected.key,
    sha: selected.sha,
    channel: ch.id,
    network: service,
    mode,
    caption: caption(),
  }
  const version = revision
  const proof = await api('preview', post)
  if (
    version !== revision ||
    post.channel !== destination()?.id ||
    post.asset !== selected?.key ||
    post.caption !== caption() ||
    post.network !== service ||
    modal.open
  )
    return
  const live = mode === 'live'
  dialog(
    live ? 'Confirm live post' : 'Save a Buffer draft',
    `
    <p><strong>${networkName[service]} · ${safe(proof.account)}</strong> · ${safe(proof.workspace)}</p>
    <p>${safe(proof.brand)} · ${safe(proof.asset)} · ${label()}</p>
    ${mediaMarkup()}
    ${proof.caption ? `<div class="copy">${safe(proof.caption)}</div>` : ''}
    <p class="${live ? 'warning' : ''}">${live ? 'This sends the post for immediate publication on the selected account.' : 'This uploads the content to Buffer as a draft. It will stay unpublished until you schedule or publish it in Buffer.'}</p>
    <div class="foot"><button id="cancel" class="outlined">Go back</button>
      <button class="primary" id="send">${live ? 'Publish now' : 'Save draft'}</button></div>`,
  )
  $('#cancel').onclick = () => {
    if (!submitting) modal.close()
  }
  $('#send').onclick = () =>
    attempt(() =>
      busy($('#send'), live ? 'Sending…' : 'Saving…', async () => {
        const receipt = await api('send', { ...post, approval: proof.approval })
        modal.close()
        await showHistory()
        toast(statusText(receipt.status))
      }),
    )
}
const statusText = (s) =>
  ({
    draft: 'Draft in Buffer',
    sent: 'Published',
    scheduled: 'Scheduled',
    sending: 'Sending',
    needs_approval: 'Waiting for approval',
    error: 'Delivery failed',
    unconfirmed: 'Delivery unconfirmed',
    rejected: 'Rejected by Buffer',
    check_buffer: 'Check Buffer',
  })[s] || 'Check Buffer'
function receiptRow(row) {
  const info =
    {
      draft: 'Open Buffer to schedule, edit or publish this draft.',
      unconfirmed:
        'Buffer did not confirm the result. Check Buffer before posting again. Automatic retries are blocked.',
      check_buffer: 'Verify the delivery directly in Buffer. You may need to post manually.',
      error: 'Check the post in Buffer for delivery details.',
      rejected: 'No post was created. Check the channel and try again.',
    }[row.status] || ''
  return `<article class="record">
    <div class="byline"><h2>${networkName[row.network]} · ${safe(row.account)}</h2><b>${safe(statusText(row.status))}</b></div>
    <p>${safe(row.brand)} · ${safe(row.asset)} · ${fmtDate(row.created)} · ${safe(row.workspace)}</p>
    <div class="copy">${safe(row.caption)}</div>
    <div class="fine">${safe(info)} ${row.post_id ? 'Buffer ID ' + safe(row.post_id) : ''}</div>
    ${row.post_id ? `<button class="outlined" data-refresh="${row.fingerprint}">Check status</button>` : ''}
    ${row.url ? link(row.url, 'View post') : ''}${link(bufferUrl, 'Open Buffer')}
    </article>`
}
async function showHistory() {
  const rows = await api('deliveries')
  $('#records').innerHTML =
    rows.map(receiptRow).join('') ||
    `<div class="empty"><h2>No deliveries yet</h2><p>After you confirm a draft or post, you can check its status here.</p></div>`
  tab(true)
}
function tab(history) {
  $('#compose').hidden = history
  $('#history').hidden = !history
  $('#composeTab').setAttribute('aria-pressed', String(!history))
  $('#historyTab').setAttribute('aria-pressed', String(history))
}
$('#records').onclick = (e) => {
  const button = e.target.closest('button[data-refresh]')
  if (button)
    attempt(() =>
      busy(button, 'Checking…', async () => {
        await api('deliveries/' + button.dataset.refresh + '/refresh', {})
        await showHistory()
      }),
    )
}
$('#historyTab').onclick = $('#reloadHistory').onclick = () => attempt(showHistory)
$('#composeTab').onclick = () => tab(false)
attempt(async () => {
  connection = await api('connection')
  sync()
  await loadAll()
  if (connection.configured && !connection.channels.length) {
    connection = await api('connection', {})
    sync()
  }
})
