// Runs only in the packaged address book. No IPC capability is exposed to page JS.
const { ipcRenderer } = require('electron')

if (process.isMainFrame && location.protocol === 'file:') {
  window.addEventListener('DOMContentLoaded', () => {
    const get = (id) => document.getElementById(id)
    let current = null,
      data,
      pending = false,
      removing = false
    function message(text = '', error = false) {
      get('status').textContent = text
      get('status').classList.toggle('error', error)
    }
    function synchronize() {
      document.querySelectorAll('input,button').forEach((el) => {
        el.disabled = pending || el.dataset.blocked === 'true'
      })
    }
    function item(tag, text, style) {
      const node = document.createElement(tag)
      node.textContent = text
      if (style) node.className = style
      return node
    }
    function list(next) {
      data = next
      get('chooser').checked = data.chooser
      get('count').textContent = String(data.profiles.length)
      get('empty').hidden = !!data.profiles.length
      get('profiles').replaceChildren()
      data.profiles.forEach((profile, i) => {
        const active = data.active.includes(profile.origin)
        const row = item('div', '', 'row')
        const details = item('div', '', 'fill')
        const name = item('strong', profile.name)
        const origin = item('code', profile.origin)
        name.title = profile.name
        origin.title = profile.origin
        details.append(name, origin)
        const edit = item('button', '管理', 'sub')
        edit.dataset.blocked = String(active)
        edit.title = active ? '请先关闭团队窗口' : '管理 ' + profile.name
        edit.onclick = () => editor(profile)
        const open = item('button', active ? '切回团队' : '打开团队')
        open.onclick = () => invoke('connect', { id: profile.id }, '正在核对团队服务…')
        row.append(item('span', String(i + 1).padStart(2, '0'), 'index'), details)
        if (active) row.append(item('small', '已打开'))
        row.append(edit, open)
        get('profiles').append(row)
      })
      synchronize()
    }
    async function invoke(op, values = {}, waiting = '', onSuccess) {
      if (pending) return
      pending = true
      synchronize()
      message(waiting)
      try {
        const reply = await ipcRenderer.invoke('regpilot:address-book', op, values)
        if (!reply?.ok) throw Error(reply?.error || '操作失败，请稍后再试。')
        if (reply.value.profiles) list(reply.value)
        message(reply.value.warning || '', !!reply.value.warning)
        onSuccess?.(reply.value)
      } catch (e) {
        if (data) get('chooser').checked = data.chooser
        message(e.message || '连接操作失败。', true)
      } finally {
        pending = false
        synchronize()
      }
    }
    function clearRemoval() {
      removing = false
      get('remove').textContent = '移除地址'
    }
    function editor(profile) {
      current = profile
      clearRemoval()
      message()
      get('editor').hidden = false
      get('teams').hidden = true
      get('editTitle').textContent = current ? '管理团队' : '添加团队'
      get('remove').hidden = !current
      get('name').value = current?.name || ''
      get('origin').value = current?.origin || ''
      get('name').focus()
    }
    function finish() {
      get('teams').hidden = false
      get('editor').hidden = true
      current = null
      message()
    }
    function persist() {
      const value = { id: current?.id, name: get('name').value, origin: get('origin').value }
      invoke(current ? 'edit' : 'add', value, '', () => {
        finish()
        message('地址已保存，打开团队时会再次核对服务。')
        get('profiles').scrollTop = get('profiles').scrollHeight
      })
    }
    get('cancel').onclick = finish
    get('add').onclick = () => editor(null)
    get('chooser').onchange = () =>
      invoke('chooser', { enabled: get('chooser').checked }, '', (v) =>
        message(v.chooser ? '启动时将先打开连接中心。' : '启动时将自动打开本机工作台。'),
      )
    get('openLocal').onclick = () => invoke('local', {}, '正在启动本机工作台…')
    get('test').onclick = () => {
      clearRemoval()
      invoke('test', { origin: get('origin').value }, '正在检查团队服务…', (r) =>
        message('服务可连接，已启用团队登录。 ' + r.origin),
      )
    }
    get('save').onclick = persist
    get('remove').onclick = () => {
      if (!current) return
      if (!removing) {
        message('移除后仍可重新添加，团队服务器上的项目与账户保持不变。')
        get('remove').textContent = '确认移除'
        removing = true
      } else
        invoke('remove', { id: current.id }, '', () => {
          finish()
          message('已移除本机地址记录。')
        })
    }
    for (const id of ['name', 'origin'])
      get(id).oninput = () => {
        clearRemoval()
        message()
      }
    document.addEventListener('keydown', (e) => {
      if (pending || get('editor').hidden) return
      if (e.key === 'Escape') finish()
      if (e.key === 'Enter' && !e.isComposing && e.target.tagName === 'INPUT') persist()
    })
    ipcRenderer.on('regpilot:notice', (_, error) => message(error, true))
    const refresh = () => invoke('list')
    ipcRenderer.on('regpilot:active-changed', () => {
      if (get('editor').hidden && !pending) refresh()
    })
    window.addEventListener('focus', () => {
      if (get('editor').hidden && !pending && data && !get('status').textContent) refresh()
    })
    refresh()
  })
}
