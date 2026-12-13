// Only contact origins explicitly selected in the signed desktop window.
// Profiles contain no passwords, bearer values, server responses or project data.
const fs = require('node:fs')
const path = require('node:path')
const { randomUUID } = require('node:crypto')
const { domainToASCII } = require('node:url')
const MAX = 32

function httpsRoot(value) {
  const invalid = () => {
    throw Error('请填写完整的 HTTPS 根地址，不含账号、路径、查询参数或片段。')
  }
  if (
    typeof value !== 'string' ||
    value.length > 320 ||
    /[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(value) ||
    !/^https:\/\/[^\\/?#%@\s]+\/?$/i.test(value.trim()) ||
    /:\/?$/.test(value.trim())
  )
    invalid()
  const raw = value.trim()
  let parsed
  try {
    parsed = new URL(raw)
  } catch {
    invalid()
  }
  if (
    !parsed.hostname ||
    parsed.username ||
    parsed.password ||
    parsed.protocol !== 'https:' ||
    parsed.pathname !== '/' ||
    parsed.search ||
    parsed.hash ||
    parsed.port === '0'
  )
    invalid()
  const host = parsed.hostname
  if (!host.startsWith('[')) {
    const labels = host.split('.')
    const original = raw.slice(8).replace(/\/$/, '').split(':')[0].toLowerCase()
    if (
      host.length > 253 ||
      labels.some((s) => !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(s)) ||
      host !== domainToASCII(original) ||
      (/^[0-9.]+$/.test(host) && original !== host)
    )
      invalid()
  }
  return parsed.origin
}

function clean(data) {
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw Error('连接信息无效。')
  const name = typeof data.name === 'string' ? data.name.trim() : ''
  if (
    !name ||
    name.length > 36 ||
    /[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]|[\\/@:?#]|[a-z0-9_-]{28}|rp_[\w-]{20}|bearer\s/i.test(
      name,
    )
  )
    throw Error('请填写 1 至 36 字的连接名称，勿输入账号或凭证。')
  const origin = httpsRoot(data.origin)
  return { name, origin }
}
function readProfiles(dir) {
  const file = path.join(dir, 'team-addresses.json')
  let stat
  try {
    stat = fs.lstatSync(file)
  } catch (e) {
    if (e.code === 'ENOENT') return { profiles: [], chooser: false }
    throw Error('无法读取团队地址簿。')
  }
  try {
    if (!stat.isFile() || stat.size > 65536) throw Error()
    const data = JSON.parse(fs.readFileSync(file, 'utf8'))
    if (
      data.version !== 1 ||
      !Array.isArray(data.profiles) ||
      data.profiles.length > MAX ||
      typeof data.chooser !== 'boolean'
    )
      throw Error()
    const profiles = data.profiles.map((row) => {
      if (typeof row.id !== 'string' || !/^[a-f0-9-]{36}$/.test(row.id)) throw Error()
      return { id: row.id, ...clean(row) }
    })
    for (const k of ['id', 'origin'])
      if (new Set(profiles.map((p) => p[k])).size !== profiles.length) throw Error()
    return { profiles, chooser: data.chooser }
  } catch {
    throw Error('团队地址簿格式异常，已保留原文件。请检查用户目录中的 team-addresses.json。')
  }
}

function updateProfiles(dir, op, data = {}, active = new Set()) {
  const state = readProfiles(dir)
  const profiles = state.profiles
  const pos = profiles.findIndex((p) => p.id === data?.id)
  if (op === 'chooser') {
    if (typeof data?.enabled !== 'boolean') throw Error('启动选项无效。')
    state.chooser = data.enabled
  } else if (op === 'remove' || op === 'edit' || op === 'add') {
    if (op !== 'add') {
      if (pos === -1) throw Error('连接信息已经变化，请重新载入。')
      if (active.has(profiles[pos].origin)) throw Error('请先关闭此团队窗口再修改地址簿。')
    }
    if (op === 'remove') profiles.splice(pos, 1)
    else {
      const values = clean(data)
      if (profiles.some((p, i) => (op === 'add' || i !== pos) && p.origin === values.origin))
        throw Error('该团队地址已登记。')
      if (op === 'add') {
        if (profiles.length >= MAX) throw Error('最多保存 32 个团队地址。')
        profiles.push({ id: randomUUID(), ...values })
      } else profiles[pos] = { id: profiles[pos].id, ...values }
    }
  } else throw Error('不支持此操作。')
  const file = path.join(dir, 'team-addresses.json'),
    tmp = file + '.' + randomUUID()
  try {
    fs.writeFileSync(tmp, JSON.stringify({ version: 1, ...state }), { mode: 0o600, flag: 'wx' })
    fs.renameSync(tmp, file)
  } catch {
    throw Error('无法写入团队地址簿，请检查用户目录权限。')
  } finally {
    fs.rmSync(tmp, { force: true })
  }
  return state
}

// Probe only the public login challenge. Never send a local token, cookies or customer material.
async function probeTeam(origin, request) {
  const url = httpsRoot(origin) + '/api/health'
  let result
  try {
    result = await request(url, {
      method: 'GET',
      credentials: 'omit',
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.timeout(8000),
    })
  } catch {
    throw Error('无法连接团队网关，请检查 HTTPS 地址、网络和系统信任的证书。')
  }
  // Electron's session.fetch can return an empty Response.url. The probe session also
  // pins every outgoing request to its single URL and forbids redirects.
  if (
    result.status !== 401 ||
    result.redirected ||
    (result.url !== '' && result.url !== url) ||
    !/^application\/json\b/i.test(result.headers.get('content-type') || '')
  ) {
    await result.body?.cancel().catch(() => {})
    throw Error('该地址未返回团队登录提示，请核实 HTTPS 网关和团队模式。')
  }
  const reader = result.body?.getReader()
  if (!reader) throw Error('未收到团队登录提示。')
  const chunks = []
  let bytes = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      bytes += value.byteLength
      if (bytes > 4096) throw Error()
      chunks.push(Buffer.from(value))
    }
    const response = JSON.parse(Buffer.concat(chunks).toString('utf8'))
    if (response.login !== true) throw Error()
    return { origin: httpsRoot(origin) }
  } catch {
    throw Error('团队登录响应无效，请检查服务版本与网关路径。')
  } finally {
    await reader.cancel().catch(() => {})
  }
}
module.exports = { httpsRoot, clean, readProfiles, updateProfiles, probeTeam }
