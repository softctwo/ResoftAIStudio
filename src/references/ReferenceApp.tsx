import { SourceNotice } from '../SourceNotice'
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft,
  BookOpenCheck,
  Boxes,
  ChevronRight,
  Files,
  FlaskConical,
  FolderOpen,
  LibraryBig,
  LogOut,
  PanelLeft,
  RefreshCw,
  Search,
  Upload,
  Workflow,
  X,
} from 'lucide-react'
import { Spinner } from '../common'
import { logout } from '../Team'
import { useAccess } from '../Access'
import { today } from '../domain'
import {
  at,
  categories,
  client,
  delivery,
  facets,
  kinds,
  num,
  props,
  type Catalog,
  type Context,
  type Filter,
  type Kind,
  type Reader,
  type DocumentInfo,
} from './reference'
import { Documents, Find, Wiki } from './Screens'
import './reference.css'

const UploadDesk = lazy(() => import('./UploadDesk'))
const ReaderDesk = lazy(() => import('./ReaderDesk'))
type Props = {
  projects: { name: string; id: string }[]
  choose: (id: string) => void
  project: string
  name: string
  actor: string
  model: boolean
  close: () => void
}
type View = 'find' | 'wiki' | 'manage' | Kind
const views: Record<View, string> = {
  find: '资料查证',
  wiki: '主题 Wiki',
  manage: '文档管理',
  dictionary: categories.dictionary.name,
  regulation: categories.regulation.name,
  product: categories.product.name,
}
const blank = (): Filter => ({ kind: '', asof: today(), facets: {}, space: '', demo: false })

export default function ReferenceApp({ project, name, actor, close, model, projects, choose }: Props) {
  const area = useRef<HTMLDivElement>(null)
  const [view, show] = useState<View>('find')
  const [catalog, store] = useState<Catalog>()
  const [filter, change] = useState<Filter>(blank)
  const [reader, read] = useState<Reader>()
  const [upload, add] = useState<{ kind: Kind; parent?: DocumentInfo }>()
  const [error, fail] = useState('')
  const [tip, hint] = useState('')
  const [revision, bump] = useState(0)
  const [loading, wait] = useState(false)
  const [key, seed] = useState({ q: '', n: 0 })
  const [menu, toggle] = useState(false)
  const [busy, lock] = useState(false)
  const access = useAccess()
  const request = useMemo(() => client(project, actor), [project, actor])
  const download = useMemo(() => delivery(project, actor), [project, actor])
  const reload = () => bump((n) => n + 1)
  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !document.querySelector('dialog[open]')) toggle(false)
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [])
  useEffect(() => {
    let active = true
    fail('')
    wait(true)
    request<Catalog>('catalog', { asof: filter.asof })
      .then((d) => {
        if (active) store(d)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
      .finally(() => {
        if (active) wait(false)
      })
    return () => {
      active = false
    }
  }, [request, revision, filter.asof])
  useEffect(() => {
    if (!tip) return
    const t = setTimeout(() => hint(''), 3500)
    return () => clearTimeout(t)
  }, [tip])
  const docs = (catalog?.docs || []).filter(
    (d) => d.demo === filter.demo && (!filter.space || d.space === filter.space),
  )
  const available = docs.filter((d) => d.current)
  const pending = docs.filter((d) => d.state === '草稿').length
  const count = (kind: Kind) => available.filter((d) => d.kind === kind).length
  const current = filter.kind
  function visit(v: View, q = '', keep = false) {
    show(v)
    toggle(false)
    seed((s) => ({ q, n: s.n + 1 }))
    if (!keep) {
      const k = kinds.find((k) => k === v)
      change((s) => ({ ...s, kind: k || '', facets: {}, doc: undefined }))
    }
    area.current?.scrollTo(0, 0)
  }
  function scope(patch: Partial<Filter>) {
    change((s) => ({ ...s, doc: undefined, facets: {}, ...patch }))
    area.current?.scrollTo(0, 0)
  }
  async function demo() {
    lock(true)
    fail('')
    try {
      await request('sample')
      reload()
      scope({ demo: true, space: '', kind: '' })
      visit('find')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const context: Context = {
    request,
    project,
    actor,
    model,
    catalog: catalog!,
    filter,
    read,
    download,
    toast: hint,
    tip,
    updated: reload,
    ask: (q) => visit('find', q, true),
    term: (q) => visit('wiki', q, true),
  }
  const choices = (v: View, title: string, glyph: React.ReactNode, n?: number) => (
    <button key={v} aria-current={view === v ? 'page' : undefined} onClick={() => visit(v)}>
      {glyph}
      <span>{title}</span>
      {n !== undefined && <em>{num(n)}</em>}
    </button>
  )
  return (
    <main aria-label="专业知识库" className="ref-root">
      <div className="ref-layout">
        <div className="ref-top">
          <button className="ref-back" aria-label="返回交付" title="返回交付工作台" onClick={close}>
            <ArrowLeft size={16} />
            <span>交付工作台</span>
          </button>
          <div className="ref-identity">
            <LibraryBig size={21} />
            <b>专业知识库</b>
          </div>
          <label className="ref-project" title={name}>
            <FolderOpen size={15} />
            <select
              aria-label="知识库项目"
              disabled={busy || !!reader || !!upload}
              value={project}
              onChange={(e) => choose(e.target.value)}
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <span className="ref-account" title={actor}>
              {actor}
              {access.team ? ' · ' + access.label : ' · 本机'}
            </span>
          </label>
          <button
            title="更新目录"
            aria-label="更新目录"
            disabled={loading || busy}
            className="ref-icon"
            onClick={reload}
          >
            {loading ? <Spinner /> : <RefreshCw size={15} />}
          </button>
          {access.can('analysis') && (
            <button
              className="ref-primary"
              onClick={() => add({ kind: current || 'regulation' })}
              disabled={!catalog || busy}
            >
              <Upload size={15} />
              上传资料
            </button>
          )}
          {access.browser && (
            <button
              className="ref-icon"
              type="button"
              title={actor + ' · 退出团队登录'}
              aria-label="退出团队登录"
              onClick={() => logout().catch((e) => fail(e.message))}
            >
              <LogOut size={16} />
            </button>
          )}
        </div>
        {menu && <button className="ref-shade" onClick={() => toggle(false)} aria-label="收起目录" />}
        <div className={'ref-side' + (menu ? ' visible' : '')}>
          <div>
            <div className="ref-sub">知识应用</div>
            {choices('find', '资料查证', <Search size={17} />)}
            {choices('wiki', '主题 Wiki', <Workflow size={17} />)}
            <div className="ref-sub">资料分类</div>
            {kinds.map((k) => {
              const { name, icon: Icon } = categories[k]
              return choices(k, name, <Icon size={17} />, count(k))
            })}
            <div className="ref-sub">维护</div>
            {choices('manage', '文档管理', <Files size={17} />, pending || undefined)}
            <SourceNotice style="ref-source" />
          </div>
          <div className="ref-scope-panel">
            <b>
              <BookOpenCheck size={16} />
              {filter.demo ? '合成演练区' : '现场资料区'}
            </b>
            <small>{filter.demo ? '合成内容仅用于学习使用流程。' : '检索仅使用已核阅的适用版本。'}</small>
            {filter.demo ? (
              <button className="ref-link" onClick={() => scope({ demo: false })}>
                返回现场资料
              </button>
            ) : catalog?.docs.some((v) => v.demo) ? (
              <button className="ref-link" onClick={() => scope({ demo: true, space: '' })}>
                切换至合成演练
              </button>
            ) : (
              access.can('analysis') && (
                <button className="ref-link" disabled={!catalog || busy} onClick={demo}>
                  <FlaskConical size={14} />
                  载入三库演练
                </button>
              )
            )}
          </div>
        </div>
        <div className="ref-stage dialog-body" ref={area}>
          <div className="ref-inset">
            <div className="ref-heading">
              <button className="ref-icon ref-menu" onClick={() => toggle(true)} aria-label="展开知识目录">
                <PanelLeft size={18} />
              </button>
              <h1>{views[view]}</h1>
              {filter.demo && (
                <button className="ref-tag demo" title="返回现场资料" onClick={() => scope({ demo: false })}>
                  合成演练 <X size={13} />
                </button>
              )}
              <span className="ref-grow" />
              <label>
                范围
                <select
                  value={filter.space}
                  disabled={filter.demo}
                  onChange={(e) => scope({ space: e.target.value })}
                >
                  <option value="">全部可查</option>
                  <option value="project">本项目</option>
                  <option value="company">公司共享</option>
                </select>
              </label>
              <label>
                适用日期
                <input
                  aria-label="知识适用日期"
                  type="date"
                  value={filter.asof}
                  onChange={(e) => {
                    if (e.target.value) scope({ asof: e.target.value, facets: filter.facets })
                  }}
                />
              </label>
            </div>
            {error && (
              <div className="ref-error" role="alert">
                {error}
                <button onClick={reload}>刷新</button>
              </div>
            )}
            {catalog && (
              <>
                <div className="ref-filters">
                  {!kinds.includes(view as Kind) && (
                    <select
                      aria-label="限定知识库"
                      value={current}
                      onChange={(e) => scope({ kind: e.target.value as Kind | '' })}
                    >
                      <option value="">全部知识库</option>
                      {kinds.map((k) => (
                        <option key={k} value={k}>
                          {categories[k].name}
                        </option>
                      ))}
                    </select>
                  )}
                  {current &&
                    facets[current].map((field) => {
                      const choices = Array.from(
                        new Set(
                          docs
                            .filter((d) => d.kind === current)
                            .map((d) => at(d, field))
                            .filter(Boolean),
                        ),
                      )
                      if (!choices.length) return null
                      return (
                        <select
                          key={field}
                          aria-label={'按' + props[field] + '筛选'}
                          value={filter.facets[field] || ''}
                          onChange={(e) => scope({ facets: { ...filter.facets, [field]: e.target.value } })}
                        >
                          <option value="">{props[field]}</option>
                          {choices.sort().map((v) => (
                            <option key={v}>{v}</option>
                          ))}
                        </select>
                      )
                    })}
                  {Object.values(filter.facets).some(Boolean) && (
                    <button className="ref-link" onClick={() => scope({})}>
                      清空筛选
                    </button>
                  )}
                  {view !== 'manage' && (
                    <span>
                      <Boxes size={14} />
                      {num(
                        available.filter(
                          (d) =>
                            (!current || current === d.kind) &&
                            Object.entries(filter.facets).every(([k, v]) => !v || at(d, k) === v),
                        ).length,
                      )}{' '}
                      份适用原件
                    </span>
                  )}
                </div>
                {view === 'find' ? (
                  <Find
                    key={'find' + key.n}
                    c={context}
                    seed={key.q}
                    browse={(v) => visit(v)}
                    demo={demo}
                    busy={busy}
                  />
                ) : view === 'wiki' ? (
                  <Wiki key={'wiki' + key.n} c={context} seed={key.q} />
                ) : (
                  <Documents
                    key={view + String(filter.demo)}
                    c={context}
                    manage={view === 'manage'}
                    docs={docs}
                    upload={() => add({ kind: current || 'regulation' })}
                  />
                )}
              </>
            )}
            {!catalog && !error && (
              <div className="ref-center">
                <Spinner />
                正在读取目录
              </div>
            )}
            {view !== 'manage' && !!pending && (
              <button className="ref-pending" onClick={() => visit('manage')}>
                <BookOpenCheck size={16} />有 {pending} 份待核阅资料，尚未进入查证范围
                <ChevronRight size={14} />
              </button>
            )}
          </div>
        </div>
        {tip && !reader && (
          <div className="ref-toast" role="status">
            {tip}
          </div>
        )}
      </div>
      <Suspense fallback={<div className="ref-toast">正在打开资料…</div>}>
        {catalog && upload && (
          <UploadDesk
            c={context}
            initial={upload.kind}
            parent={upload.parent}
            close={() => add(undefined)}
            saved={(id, demo) => {
              add(undefined)
              reload()
              scope({ demo, space: '', kind: '' })
              visit('manage')
              read({ id })
            }}
          />
        )}
        {catalog && reader && !upload && (
          <ReaderDesk
            key={JSON.stringify(reader)}
            c={context}
            target={reader}
            close={() => read(undefined)}
            revise={(d) => add({ kind: d.kind, parent: d })}
            changed={(removed) => {
              reload()
              if (removed) read(undefined)
            }}
          />
        )}
      </Suspense>
    </main>
  )
}
