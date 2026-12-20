import { compare, parts, validateTarget } from './versions.js'
import type { AdminRequests, AdminResults, Release, Library, Ticket, Publication } from '../src/contracts.js'
interface Controls {
  search: HTMLInputElement
  key: HTMLInputElement
  file: HTMLInputElement
  version: HTMLInputElement
  notes: HTMLTextAreaElement
  reply: HTMLTextAreaElement
  publication: HTMLSelectElement
  filter: HTMLSelectElement
  state: HTMLSelectElement
  versions: HTMLDialogElement
  editor: HTMLDialogElement
  publish: HTMLFormElement
  respond: HTMLFormElement
  prev: HTMLButtonElement
  next: HTMLButtonElement
}
function $<K extends keyof Controls>(id: K): Controls[K]
function $(id: string): HTMLElement
function $(id: string): HTMLElement {
  const control = document.getElementById(id)
  if (!control) throw new Error('找不到页面控件 ' + id)
  return control
}
function errorText(error: unknown) {
  return error instanceof Error ? error.message : '操作失败'
}

const nav = [...document.querySelectorAll<HTMLButtonElement>('nav button')]
let view = 'overview',
  page = 1,
  current: string,
  generation = 0

function element<K extends keyof HTMLElementTagNameMap>(tag: K, text: string | number, css?: string) {
  const el = document.createElement(tag)
  el.textContent = String(text)
  if (css) el.className = css
  return el
}
function notify(text: string, error = false) {
  $('message').textContent = text
  $('message').classList.toggle('error', error)
  if (error) $('message').scrollIntoView({ block: 'nearest' })
}
async function request<K extends keyof AdminRequests>(
  path: K,
  data: AdminRequests[K],
  headers: Record<string, string> = {},
): Promise<AdminResults[K]> {
  const response = await fetch('/' + path, {
    method: 'POST',
    headers: { 'X-SuLang-Admin': '1', ...headers },
    body: data instanceof File ? data : JSON.stringify(data),
  })
  if (response.status === 401) throw new Error('请刷新页面并重新登录')
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || '操作失败')
  return result
}
function table(id: string, titles: string[], rows: (string | Node)[][]) {
  const container = $(id)
  container.className = 'scroll'
  if (!rows.length) return container.replaceChildren(element('div', '暂无记录', 'empty'))
  const table = document.createElement('table')
  const heading = table.createTHead().insertRow()
  titles.forEach((title) => heading.append(element('th', title)))
  const body = table.createTBody()
  for (const values of rows) {
    const row = body.insertRow()
    for (const value of values) row.insertCell().append(value)
  }
  container.replaceChildren(table)
}
function releases(id: string, items: Release[]) {
  table(
    id,
    ['名称', '版本号', '类型', '包大小'],
    items.map((item) => {
      const detail = element('details', '')
      detail.append(
        element('summary', item.name),
        element('p', item.notes || '无更新说明'),
        element('small', item.sha256),
      )
      return [
        detail,
        item.version,
        item.kind === 'library' ? '支持库' : '软件更新',
        item.size < 1048576
          ? (item.size / 1024).toFixed(1) + ' KB'
          : (item.size / 1048576).toFixed(1) + ' MB',
      ]
    }),
  )
}
let libraryData: Library[] = []
let libraryHistory: Release[] = []
function renderLibraries() {
  const query = $('search').value.trim().toLowerCase()
  const status = $('publication').value
  const rows = libraryData.filter(
    (item) =>
      (item.name + ' ' + item.key).toLowerCase().includes(query) &&
      (!status || status === (item.published ? '已发布' : '未发布')),
  )
  $('libraryCount').textContent = rows.length + ' / ' + libraryData.length
  table(
    'libraries',
    ['名称 / ID', '内置版本', '最新发布版本', '状态', '操作'],
    rows.map((item) => {
      const name = element('div', item.name)
      name.append(element('small', item.key))
      const badge = item.published
        ? element('span', '已发布', 'badge')
        : element('span', '未发布', 'badge pending')
      const actions = element('div', '')
      const manage = element('button', '版本管理')
      manage.onclick = () => showVersions(item)
      const publish = element('button', '发布新版本')
      publish.onclick = () => startPublish(item)
      actions.append(manage, publish)
      return [name, item.builtin || '—', item.published || '—', badge, actions]
    }),
  )
}
$('search').oninput = renderLibraries
$('publication').onchange = renderLibraries
$('closeVersions').onclick = () => $('versions').close()
function startPublish(item?: Library) {
  $('versions').close()
  $('publish').reset()
  $('publishPanel').hidden = false
  $('key').value = item?.key || ''
  $('key').readOnly = !!item
  $('publishTitle').textContent = item ? '发布新版本 · ' + item.name : '发布支持库'
  $('hint').textContent =
    (item?.highest ? '历史最高 ' + item.highest + '，请递增版本。' : '') +
    'ID 和版本须与 .sulib 一致，最大 128 MiB'
  $('newLibrary').textContent = '收起发布表单'
  $('publishPanel').scrollIntoView({ block: 'nearest' })
  $(item ? 'version' : 'key').focus()
}
$('newLibrary').onclick = () => {
  if ($('publishPanel').hidden) return startPublish()
  $('publishPanel').hidden = true
  $('newLibrary').textContent = '发布支持库'
}
function showVersions(item: Library) {
  $('libraryName').textContent = item.name
  $('description').textContent = [item.key, item.description].filter(Boolean).join(' · ')
  $('versionError').textContent = ''
  $('nextVersion').onclick = () => startPublish(item)
  const versions = libraryHistory
    .filter((row) => row.key === item.key)
    .sort((a, b) => compare(b.version, a.version))
  table(
    'libraryHistory',
    ['版本 / 更新说明', 'IDE 要求', 'API / 清单', '状态', '操作'],
    versions.map((row) => {
      const detail = element('details', '')
      detail.append(
        element('summary', row.version),
        element('p', row.notes || '无更新说明'),
        element('small', 'SHA-256 ' + row.sha256),
      )
      const state = !row.active ? '已下架' : row.version === item.published ? '最新' : '已发布'
      const button = element('button', row.active ? '下架' : '恢复发布')
      button.onclick = async () => {
        if (!confirm('确认' + button.textContent + ' ' + row.key + ' ' + row.version + '？')) return
        button.disabled = true
        try {
          await request('visibility', { key: row.key, version: row.version, active: !row.active })
          await refresh()
          if ($('versions').open) showVersions(libraryData.find((lib) => lib.key === item.key) || item)
        } catch (error) {
          $('versionError').textContent = errorText(error)
        } finally {
          button.disabled = false
        }
      }
      return [
        detail,
        row.ide_version || '不限',
        (row.api_version || '—') + ' / ' + (row.manifest_version || '—'),
        element('span', state, row.active ? 'badge' : 'badge pending'),
        button,
      ]
    }),
  )
  if (!$('versions').open) $('versions').showModal()
}
function tickets(id: string, items: Ticket[]) {
  table(
    id,
    ['反馈内容', '分类', '状态', '提交时间', ''],
    items.map((item) => {
      const button = element('button', '处理')
      button.onclick = () => {
        current = item.ticket
        $('category').textContent = item.category
        $('ticketInfo').textContent = '工单号  ' + item.ticket
        $('body').textContent = item.body
        $('contact').textContent = '联系方式  ' + (item.contact || '未填写')
        $('state').value = item.status
        $('reply').value = item.reply
        $('replyError').textContent = ''
        $('editor').showModal()
      }
      const text = item.body.length > 55 ? item.body.slice(0, 55) + '…' : item.body
      const local = new Date(item.created.replace(' ', 'T') + 'Z').toLocaleString('zh-CN', { hour12: false })
      return [
        text,
        item.category,
        element('span', item.status, item.status === '待处理' ? 'badge pending' : 'badge'),
        local,
        button,
      ]
    }),
  )
}
async function refresh() {
  const revision = ++generation
  try {
    const data = await request('dashboard', { page, status: view === 'feedback' ? $('filter').value : '' })
    if (revision !== generation) return
    if (!$('state').options.length)
      for (const state of data.states) {
        $('state').add(new Option(state, state))
        $('filter').add(new Option(state, state))
      }
    page = data.page
    if (view === 'overview') {
      const stats: [string, string | number, string][] = [
        ['支持库', data.libraries.length, 'library'],
        ['最新 IDE 版本', data.latest.find((row) => row.kind === 'ide')?.version || '未发布', 'ide'],
        ['待处理反馈', data.counts['待处理'] || 0, 'feedback'],
      ]
      $('stats').replaceChildren(
        ...stats.map(([title, value, target]) => {
          const card = element('button', title, 'metric')
          card.append(element('strong', value))
          card.onclick = () => openView(target, '待处理')
          return card
        }),
      )
      releases('recent', data.releases.slice(0, 5))
      tickets('inbox', data.tickets.slice(0, 5))
    } else if (view === 'feedback') {
      tickets('tickets', data.tickets)
      $('pages').textContent = '第 ' + page + ' 页，共 ' + data.total + ' 条'
      $('prev').disabled = page <= 1
      $('next').disabled = page * 20 >= data.total
    } else if (view === 'library') {
      libraryData = data.libraries
      libraryHistory = data.releases.filter((row) => row.kind === 'library')
      renderLibraries()
    } else
      releases(
        'history',
        data.releases.filter((row) => row.kind === 'ide'),
      )
  } catch (error) {
    if (revision === generation) notify(errorText(error), true)
  }
}
function openView(target: string, status = '') {
  view = target
  page = 1
  $('filter').value = status
  notify('')
  for (const button of nav) {
    const active = button.dataset.view === view
    button.classList.toggle('active', active)
    if (active) document.querySelector('h1')!.textContent = button.textContent
  }
  $('overview').hidden = view !== 'overview'
  $('feedback').hidden = view !== 'feedback'
  $('release').hidden = !['ide', 'library'].includes(view)
  $('libraryPanel').hidden = view !== 'library'
  $('historyPanel').hidden = $('publishPanel').hidden = view !== 'ide'
  $('newLibrary').textContent = '发布支持库'
  $('search').value = $('publication').value = ''
  $('publish').reset()
  $('keyField').hidden = view !== 'library'
  $('key').required = view === 'library'
  $('key').readOnly = false
  $('version').required = true
  $('publishTitle').textContent = view === 'ide' ? '发布 IDE 更新' : '发布支持库'
  $('hint').textContent =
    view === 'ide' ? '最大 4 GiB，请核对版本号' : '最大 128 MiB，名称和版本从 .sulib 清单读取'
  refresh()
}
nav.forEach((button) => {
  button.onclick = () => openView(button.dataset.view!)
})
$('refresh').onclick = () => {
  notify('')
  refresh()
}
$('filter').onchange = () => {
  page = 1
  refresh()
}
$('prev').onclick = () => {
  page--
  refresh()
}
$('next').onclick = () => {
  page++
  refresh()
}
$('close').onclick = () => $('editor').close()
$('respond').onsubmit = async (event) => {
  event.preventDefault()
  const button = event.submitter as HTMLButtonElement
  button.disabled = true
  try {
    await request('respond', { ticket: current, status: $('state').value, reply: $('reply').value })
    $('editor').close()
    notify('工单已更新')
    await refresh()
  } catch (error) {
    $('replyError').textContent = errorText(error)
  } finally {
    button.disabled = false
  }
}
$('publish').onsubmit = async (event) => {
  event.preventDefault()
  const file = $('file').files?.[0]
  if (!file || !file.name.toLowerCase().endsWith('.zip')) return notify('请选择 ZIP 文件', true)
  const key = $('key').value.trim()
  const version = $('version').value.trim()
  try {
    if (view === 'library')
      validateTarget(
        key,
        version,
        libraryData.find((row) => row.key.toLowerCase() === key.toLowerCase()),
      )
    else parts(version)
  } catch (error) {
    return notify(errorText(error), true)
  }
  if (!confirm('确认向客户端发布 ' + key + ' ' + version + ' · ' + file.name + '？同版本发布后不能覆盖。'))
    return
  const button = event.submitter as HTMLButtonElement
  button.disabled = true
  nav.forEach((item) => {
    item.disabled = true
  })
  notify('正在上传并校验发布包，请保持页面打开…')
  try {
    const meta = JSON.stringify({ notes: $('notes').value, key, version } satisfies Publication)
    const encoded = btoa(String.fromCharCode(...new TextEncoder().encode(meta)))
    const result = await request(view === 'library' ? 'publish/library' : 'publish/ide', file, {
      'X-Release': encoded,
    })
    $('publish').reset()
    if (view === 'library') {
      $('search').value = $('publication').value = ''
      $('publishPanel').hidden = true
      $('newLibrary').textContent = '发布支持库'
    }
    notify(result.name + ' ' + result.version + ' 已发布')
    await refresh()
  } catch (error) {
    notify(errorText(error), true)
  } finally {
    button.disabled = false
    nav.forEach((item) => {
      item.disabled = false
    })
  }
}
openView('overview')
