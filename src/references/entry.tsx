import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { AccessContext, type Session } from '../Access'
import { api } from '../domain'
import { TeamLogin } from '../Team'
import { Spinner } from '../common'
import '../style.css'
import ReferenceApp from './ReferenceApp'

type Scope = {
  project: string
  projects: { id: string; name: string }[]
  session: Session
  model: { available: boolean }
}

function delivery() {
  // A link opened by the workbench may close its own tab. A bookmarked page can always navigate back.
  if (document.referrer === location.origin + '/' && history.length === 1) window.close()
  window.setTimeout(() => location.replace('/'), 60)
}

function Library() {
  const [project, choose] = useState(location.hash.slice(1))
  const [login, lock] = useState(false)
  const [data, set] = useState<Scope>()
  const [problem, error] = useState('')
  const [revision, refresh] = useState(0)
  useEffect(() => {
    function expire() {
      lock(true)
      set(undefined)
    }
    function navigate() {
      set(undefined)
      choose(location.hash.slice(1))
    }
    window.addEventListener('regpilot-login', expire)
    window.addEventListener('hashchange', navigate)
    return () => {
      window.removeEventListener('regpilot-login', expire)
      window.removeEventListener('hashchange', navigate)
    }
  }, [])
  useEffect(() => {
    let current = true
    set(undefined)
    error('')
    if (login) return
    const addr = project ? '?project=' + encodeURIComponent(project) : ''
    api<Scope>('reference-context' + addr)
      .then((value) => {
        if (!current) return
        set(value)
      })
      .catch((err) => {
        if (current) error(err.message)
      })
    return () => {
      current = false
    }
  }, [project, revision, login])
  function move(id: string) {
    if (data?.project === id) return
    history.replaceState(null, '', '/references.html' + (id ? '#' + encodeURIComponent(id) : ''))
    set(undefined)
    choose(id)
  }
  if (login) return <TeamLogin library />
  if (problem)
    return (
      <main className="ref-start">
        <h1>专业知识库</h1>
        <p role="alert">{problem}</p>
        <div>
          <button className="secondary" onClick={delivery}>
            返回交付
          </button>
          <button className="primary" onClick={() => (project ? move('') : refresh((n) => n + 1))}>
            {project ? '查看可用项目' : '重试'}
          </button>
        </div>
      </main>
    )
  if (!data)
    return (
      <div className="ref-opening" role="status">
        <Spinner />
        加载专业知识库
      </div>
    )
  if (!data.project)
    return (
      <main className="ref-start ref-pick">
        <h1>选择知识库项目</h1>
        <p>请先选择要查阅的项目。未选择时不会进入练习项目。</p>
        <div>
          {data.projects.map((item) => (
            <button key={item.id} className="secondary" onClick={() => move(item.id)}>
              {item.name}
            </button>
          ))}
        </div>
      </main>
    )
  const current = data.projects.find((p) => p.id === data.project)!
  const person = data.session.team ? data.session.name! : localStorage.getItem('displayName') || '陈明'
  const enabled = data.model.available && localStorage.getItem('model') !== 'off'
  return (
    <AccessContext.Provider value={data.session}>
      <ReferenceApp
        key={current.id}
        project={current.id}
        name={current.name}
        actor={person}
        model={enabled}
        projects={data.projects}
        choose={move}
        close={delivery}
      />
    </AccessContext.Provider>
  )
}

createRoot(document.getElementById('root')!).render(<Library />)
