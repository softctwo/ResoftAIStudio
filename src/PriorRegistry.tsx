import { useEffect, useRef, useState } from 'react'
import { ChevronRight, FileCheck2, Fingerprint, Plus } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { formatTime, today } from './domain'
import { useAccess } from './Access'
import { exportFile } from './extract'
import { askInterview } from './interview'
import {
  ProductPins,
  Coverage,
  others,
  clean,
  type Route,
  type ReleaseLane,
  type SystemPin,
} from './RecipeView'
import { Profile, blankTags, type Tags } from './PriorMatch'

type Args = { project: string; target: string; version: number; actor: string; close: () => void }
type Head = Tags & {
  id: string
  version: number
  scene: string
  actor: string
  created: number
  state: string
  token: string
}
type Index = {
  scenes: { id: string; label: string; lanes: Route[] }[]
  assets: { id: string; system: string; version: number }[]
  receipts: { id: string; number: number; received: string; reference: string }[]
  items: Head[]
  versions: number[]
}
type Preview = {
  token: string
  source: Tags & { scene: string; version: number }
  proof: { record: string; day: string; sha: string; reference: string }
  details: {
    label: string
    table: string
    origin: string
    version: number
    system: string
    total: number
    excluded: number
    condition: boolean
    practice?: boolean
    lanes?: ReleaseLane[]
    duplicates?: string
    fields: { field: string; label: string; row: number; line: number; source: string; rule: string }[]
  }
}
type Taken = Head & Preview & { events: { created: number; state: string; actor: string; note: string }[] }

function FingerprintInput({ sha, onChange }: { sha: string; onChange: (v: string) => void }) {
  const [error, fail] = useState(''),
    [busy, wait] = useState(false)
  const current = useRef(0)
  async function read(f?: File) {
    const rev = ++current.current
    onChange('')
    fail('')
    wait(!!f)
    if (!f) return
    try {
      if (!crypto.subtle) throw Error('请使用 HTTPS 或本机回环地址计算摘要')
      if (f.size <= 0 || f.size > 128 * 1024 ** 2) throw Error('请选择不超过 128 MB 且有内容的验收件')
      const hash = await crypto.subtle.digest('SHA-256', await f.arrayBuffer())
      if (current.current === rev)
        onChange(Array.from(new Uint8Array(hash), (x) => x.toString(16).padStart(2, '0')).join(''))
    } catch (e) {
      if (current.current === rev) fail((e as Error).message)
    } finally {
      if (current.current === rev) wait(false)
    }
  }
  return (
    <label>
      验收原件（仅本机计算 SHA-256）
      <input type="file" onChange={(e) => void read(e.target.files?.[0])} />
      {error && <span role="alert">{error}</span>}
      {busy && <Spinner />}
      {sha && <small>{sha}</small>}
    </label>
  )
}

function Summary({ data: { source: s, proof: p, details: d } }: { data: Preview }) {
  return (
    <>
      <div className="ed-log">
        <strong>
          {s.product}　{s.edition}　{s.topic}
        </strong>
        <p>
          {d.label} / {d.table}　V{s.version}　场景 {s.scene}
        </p>
        <p>
          来源　{d.system} / {d.origin}　字典 V{d.version}
        </p>
        <p>
          {d.practice ? '合成演练原件' : p.record ? '项目验收单' : '历史验收原件'}　{p.day}　{p.reference}
        </p>
        {p.sha && <small>SHA-256　{p.sha}</small>}
      </div>
      {d.lanes && <Coverage lanes={d.lanes} duplicates={d.duplicates || ''} />}
      <strong>
        保留 {d.fields.length} / {d.total} 项{d.lanes ? '场景' : '主表'}取法
      </strong>
      <div className="pt-table">
        <table>
          <thead>
            <tr>
              <th>目标字段</th>
              <th>字段映射行</th>
              <th>本项目源列</th>
              <th>规则</th>
            </tr>
          </thead>
          <tbody>
            {d.fields.map((v) => (
              <tr key={v.row}>
                <td>
                  {v.label}
                  <small>{v.field}</small>
                </td>
                <td>{v.row}</td>
                <td>
                  {v.source}
                  <small>{v.line ? '字典第 ' + v.line + ' 行' : '见字段组成'}</small>
                </td>
                <td>{v.rule}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <small>
        本页显示内部凭据。对外匹配只使用代号、表和字段定义的摘要、限定规则。
        {d.lanes
          ? '接收项目按自己的字典还原各路取数、主键、标准日期参数和缺失策略。原文、项目、系统名与客户记录不共享。'
          : d.condition && '本场过滤条件留在原项目。'}
        {d.excluded ? d.excluded + ' 项不适用的取法已排除。' : ''}
        接收项目只能看到自己字典中匹配的列、建议取法和项目数。
      </small>
    </>
  )
}

export default function PriorRegistry({ project, target, version, actor, close }: Args) {
  const { team, name, can } = useAccess()
  const [current, selectVersion] = useState(version),
    [record, choose] = useState('')
  const [scene, select] = useState(''),
    [asset, pick] = useState('')
  const [systems, pin] = useState<SystemPin[]>([])
  const [tags, update] = useState(blankTags),
    [external, switchTo] = useState(false)
  const [sha, hash] = useState(''),
    [day, date] = useState(''),
    [reference, index] = useState('')
  const [list, load] = useState<Index>(),
    [draft, preview] = useState<Preview>(),
    [item, view] = useState<Taken>()
  const [note, edit] = useState(''),
    [person, identify] = useState(team ? name || '' : actor)
  const [auth, allow] = useState(false),
    [accepted, confirm] = useState(false)
  const [busy, wait] = useState(false),
    [error, fail] = useState('')
  const [add, form] = useState(false),
    [epoch, reload] = useState(0)
  const [message, notify] = useState('')
  const data = item || draft
  const routes = list?.scenes.find((v) => v.id === scene)?.lanes || []
  const root = routes.find((v) => v.role === '主表')
  const enough =
    !routes.length ||
    (others(routes).length === systems.length &&
      systems.every((x) => x.asset && x.product.trim() && x.edition.trim()))
  useEffect(() => {
    let live = true
    wait(true)
    fail('')
    select('')
    pick('')
    pin([])
    askInterview<Index>(project, 'priorIndex', { target, version: current })
      .then((r) => {
        if (live) {
          load(r)
          switchTo(!r.receipts.length)
          choose('')
        }
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
      .finally(() => {
        if (live) wait(false)
      })
    return () => {
      live = false
    }
  }, [project, target, current, epoch])
  function clear() {
    confirm(false)
    allow(false)
    hash('')
    fail('')
    edit('')
    view(undefined)
    preview(undefined)
    form(false)
    notify('')
    date('')
    index('')
    choose('')
    select('')
    pick('')
    pin([])
    update(blankTags)
    identify(team ? name || '' : actor)
  }
  async function open(h: Head) {
    clear()
    wait(true)
    try {
      view(await askInterview<Taken>(project, 'priorView', { id: h.id }))
      if (!team) identify('')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const inputs = {
    ...tags,
    ...(routes.length ? { systems } : {}),
    target,
    version: current,
    asset,
    scene,
    ...(external ? { sha, day, reference } : { record }),
  }
  const reviewing = item?.state === '待复核' && can('publish')
  const stoppable = item && ['待复核', '已发布'].includes(item.state)
  const needsFile = item && reviewing && !item.proof.record
  const ready = !!(accepted && auth && (!needsFile || sha === item?.proof.sha))
  const missing = !!(busy || !person?.trim() || !note.trim())
  async function run(op: string, decision = '') {
    wait(true)
    fail('')
    notify('')
    try {
      if (op === 'priorPreview') {
        preview(await askInterview<Preview>(project, op, inputs))
        confirm(false)
        allow(false)
      } else {
        const source = item ? { id: item.id, state: item.state, sha, decision } : inputs
        const result = await askInterview<{ state: string }>(project, op, {
          ...source,
          token: data?.token,
          note,
          actor: person,
          authorized: auth,
          accepted,
        })
        clear()
        reload((k) => k + 1)
        notify('验收参考' + result.state)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const send = (op: string, title: string, decision = '', requires = true) => (
    <button
      className={requires ? 'primary' : 'secondary'}
      onClick={() => run(op, decision)}
      disabled={missing || (requires && !ready)}
    >
      {title}
    </button>
  )
  return (
    <Overlay
      title={add ? '提报已验收取法' : item ? '验收参考与复核记录' : '本项目的验收参考'}
      size="pt-panel"
      onClose={() => !busy && close()}
      footer={
        <>
          {error && <div role="alert">{error}</div>}
          {busy && <Spinner />}
          {data || add ? (
            <button className="secondary" disabled={busy} onClick={clear}>
              返回清单
            </button>
          ) : (
            <button className="secondary" onClick={close} disabled={busy}>
              完成
            </button>
          )}
          {add && !draft && (
            <button
              className="primary"
              disabled={
                busy ||
                !asset ||
                !enough ||
                !scene ||
                !Object.values(tags).every((x) => x.trim()) ||
                !(external ? sha && reference.trim() && day : record)
              }
              onClick={() => run('priorPreview')}
            >
              预览可复用取法
            </button>
          )}
          {draft && (
            <>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => {
                  preview(undefined)
                  hash('')
                  allow(false)
                  confirm(false)
                }}
              >
                修改提报
              </button>
              {send('priorSubmit', '提交独立复核')}
            </>
          )}
          {stoppable && send('priorStop', '停用参考', '', false)}
          {reviewing && (
            <>
              {send('priorDecide', '退回', '已退回', false)}
              {send('priorDecide', '复核发布', '已发布')}
            </>
          )}
        </>
      }
    >
      <div className="ed-form">
        {!add && !item && (
          <>
            <p>
              提取本项目已验收的主表取法，在同一沙箱内供其他项目核对。仅支持直取、分转元和日期转换，须经另一位复核人检查。客户签收与取数方案验收需分别核实。
            </p>
            <div className="pt-actions">
              <button
                className="secondary"
                disabled={busy}
                onClick={async () => {
                  wait(true)
                  fail('')
                  try {
                    await exportFile(project, 'priorLab', {})
                  } catch (e) {
                    fail((e as Error).message)
                  } finally {
                    wait(false)
                  }
                }}
              >
                下载跨项目练习
              </button>
              <span aria-live="polite">{message || '本项目 ' + (list?.items.length || 0) + ' 份记录'}</span>
              <button
                className="primary"
                disabled={busy || !list}
                onClick={() => {
                  clear()
                  form(true)
                }}
              >
                <Plus size={15} />
                提报已验收取法
              </button>
            </div>
            {list?.items.map((h) => (
              <button className="pt-item" key={h.id} disabled={busy} onClick={() => open(h)}>
                <FileCheck2 size={18} />
                <span>
                  <strong>
                    {h.product}　{h.edition}　{h.topic}
                  </strong>
                  <small>
                    V{h.version} / {h.scene}　{h.actor}　{formatTime(h.created)}
                  </small>
                </span>
                <b>{h.state}</b>
                <ChevronRight size={14} />
              </button>
            ))}
            {!list?.items.length && !busy && (
              <small>
                提报前准备验收工作簿、全部有关字典和签收依据。接收项目在业务分析中按主表选择验收参考。练习代号
                DEMO.LOAN 仅用于合成测试。
              </small>
            )}
          </>
        )}
        {add && !draft && list && (
          <>
            <p>
              选择同一目标表在验收时使用的场景和字典。代号须经共享授权，使用英文、数字、短横线、下划线或点。勿填机构、项目或人员身份。
            </p>
            <Profile value={tags} change={update} />
            <div className="pt-grid">
              <label>
                工作簿版本
                <select
                  disabled={busy}
                  value={current}
                  onChange={(e) => selectVersion(Number(e.target.value))}
                >
                  {list.versions.map((v) => (
                    <option value={v} key={v}>
                      V{v}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                已验收场景
                <select
                  disabled={busy}
                  value={scene}
                  onChange={(e) => {
                    select(e.target.value)
                    pin([])
                    pick('')
                  }}
                >
                  <option value="">{list.scenes.length ? '选择场景' : '该版本无此目标'}</option>
                  {list.scenes.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.id}　{v.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {root ? '主表验收时字典' : '验收时字典'}
                <select disabled={busy} value={asset} onChange={(e) => pick(e.target.value)}>
                  <option value="">选择字典</option>
                  {list.assets
                    .filter((v) => !root || clean(v.system) === clean(root.system))
                    .map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.system} V{v.version}
                      </option>
                    ))}
                </select>
              </label>
            </div>
            {root && (
              <>
                <div className="ed-log">
                  <strong>
                    出数主表　{root.system} · {root.table}
                  </strong>
                  <p>
                    上方产品代号与版本对应主表。下方需登记其他所有系统的验收版本。只传递可在对方字典核实的完整取法。带机构固定值的条件不共享。
                  </p>
                </div>
                <ProductPins assets={list.assets} routes={routes} items={systems} change={pin} />
              </>
            )}
            <label>
              验收依据
              <select
                value={external ? 'file' : 'receipt'}
                onChange={(e) => {
                  switchTo(e.target.value === 'file')
                  hash('')
                }}
              >
                <option disabled={!list.receipts.length} value="receipt">
                  本项目无条件签收的验收单（{list.receipts.length}）
                </option>
                <option value="file">平台外历史项目的验收原件</option>
              </select>
            </label>
            {external ? (
              <>
                <div className="pt-grid pt-proof">
                  <label>
                    验收日期
                    <input type="date" max={today()} value={day} onChange={(e) => date(e.target.value)} />
                  </label>
                  <label>
                    内部档案索引
                    <input maxLength={100} value={reference} onChange={(e) => index(e.target.value)} />
                  </label>
                </div>
                <FingerprintInput sha={sha} onChange={hash} />
                <small>
                  原件不上传。摘要只用于核实文件是否一致，需由两人独立检查原件的签署、适用范围和结论。
                </small>
              </>
            ) : (
              <label>
                项目验收单
                <select value={record} onChange={(e) => choose(e.target.value)}>
                  <option value="">选择验收单</option>
                  {list.receipts.map((v) => (
                    <option key={v.id} value={v.id}>
                      #{v.number}　{v.reference}　{v.received}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </>
        )}
        {data && <Summary data={data} />}
        {item && (
          <div>
            {item.events.map((e, i) => (
              <p className="pt-history" key={i}>
                {e.actor}　{e.state}　{formatTime(e.created)}
                <small>{e.note}</small>
              </p>
            ))}
          </div>
        )}
        {needsFile && (
          <>
            <FingerprintInput sha={sha} onChange={hash} />
            {sha && (
              <p className="pt-finger">
                <Fingerprint size={15} />
                {sha === item.proof.sha ? '与提报时的原件一致' : '摘要不同，不能发布'}
              </p>
            )}
          </>
        )}
        {(draft || stoppable) && (
          <>
            {!team && (
              <label>
                实际操作人
                <input maxLength={40} value={person} onChange={(e) => identify(e.target.value)} />
              </label>
            )}
            <label>
              {item ? '复核或停用原因' : '内部授权依据及验收范围'}
              <input value={note} maxLength={400} onChange={(e) => edit(e.target.value)} />
            </label>
            {(draft || reviewing) && (
              <>
                <label className="ed-tick">
                  <input type="checkbox" checked={accepted} onChange={(e) => confirm(e.target.checked)} />
                  已核验原件为正式验收通过，覆盖上述版本、场景及所列字段，未附条件。
                </label>
                <label className="ed-tick">
                  <input type="checkbox" checked={auth} onChange={(e) => allow(e.target.checked)} />
                  已核实项目授权和脱敏范围，允许同一沙箱其他项目按上述代号匹配。
                </label>
              </>
            )}
            {!team && <small>个人模式仅记录署名。正式跨项目共享请使用独立的团队账号。</small>}
            {stoppable && (
              <small>原提报人和复核岗可停用。停用后已引用的未转版草案需重新分析，已归档工作簿保留。</small>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
