import { useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Download,
  FileSpreadsheet,
  FileUp,
  Layers3,
  LockKeyhole,
  ShieldCheck,
  UsersRound,
} from 'lucide-react'
import { useAccess } from './Access'
import { encodeFile } from './Mapping'
import { count } from './batch'
import { Choose, Tabular, Alignment } from './StandardGrid'
import {
  standard,
  exportStandard,
  scopeLabel,
  type ApplyCheck,
  type Book,
  type Detail,
  type Item,
  type Outcome,
  type Preview,
  type Scope,
} from './standard'

type Common = {
  project: string
  actor: string
  complete: (v: Outcome) => void
  back: () => void
  busy: boolean
  perform: (fn: () => Promise<void>) => void
}
export function CreateStandard({
  project,
  actor,
  book,
  base,
  complete,
  back,
  busy,
  perform,
}: Common & { book: Book; base?: Item }) {
  const access = useAccess()
  const [source, mode] = useState<'file' | 'book'>('file')
  const [scope, share] = useState<Scope>(base?.scope || 'project')
  const [code, number] = useState(base?.code || '')
  const [title, rename] = useState(base?.title || '')
  const [file, choose] = useState<File>()
  const [selected, select] = useState(new Set<string>())
  const [preview, show] = useState<Preview>()
  const [ok, setOk] = useState(false)
  const [removed, accept] = useState(false)
  const [ignored, mapIgnore] = useState(false)
  const shared = scope === 'shared'
  const reviewing = shared && access.team
  const prepared = !!(code.trim() && title.trim() && (source === 'file' ? file : selected.size))
  const deletion = preview?.difference.counts['移除'] || 0
  function submit() {
    perform(async () => {
      const input =
        source === 'file'
          ? { mode: 'file', ...(await encodeFile(file!)) }
          : { mode: 'book', version: book.version, ids: Array.from(selected) }
      const params = { source: input, code, title, scope, parent: base?.id || '', actor }
      if (!preview) {
        show(await standard<Preview>(project, 'prepare', params))
        return
      }
      complete(
        await standard<Outcome>(project, 'propose', {
          ...params,
          token: preview.token,
          confirmed: ok,
          authorized: shared && ok,
          acceptRemoved: removed,
          acceptIgnored: ignored,
        }),
      )
    })
  }
  return (
    <div className="std-stage">
      <div className="std-over">
        <button
          className="link"
          disabled={busy}
          onClick={() => {
            if (preview) {
              show(undefined)
              setOk(false)
              accept(false)
              mapIgnore(false)
            } else back()
          }}
        >
          <ArrowLeft size={15} />
          {preview ? '修改来源' : '返回标准库'}
        </button>
        <b>{base ? '修订接口 V' + (base.version + 1) : '新建标准接口'}</b>
        <small>{preview ? '2 / 2　核对定义' : '1 / 2　指定来源'}</small>
        <button
          className="secondary"
          disabled={busy}
          onClick={() => perform(() => exportStandard(project, 'example'))}
        >
          <Download size={15} />
          示例模板
        </button>
      </div>
      {preview ? (
        <div className="std-stage-body">
          <div className="std-heading">
            <div>
              <strong>
                {preview.item.title} · V{preview.item.version}
              </strong>
              <small>
                {preview.item.code}　{scopeLabel(preview.item)}　{preview.item.origin}　{preview.item.tables}{' '}
                表 · {count(preview.item.fields)} 个字段
                {preview.item.sample ? '　样例标准只读' : ''}
                {preview.item.pending ? '　物理名待定' : ''}
              </small>
            </div>
          </div>
          <Tabular
            version={preview.item.version}
            definitions={preview.definitions}
            difference={preview.difference}
          />
          <div className="std-sign">
            {preview.item.sample && (
              <p className="std-highlight">
                当前定义仍含内置样例表。保存后只作只读样例，采纳到项目前须把样例表编号改成项目接口编号。
              </p>
            )}
            {preview.item.pending && (
              <p className="std-highlight">
                当前定义含「待定」物理名，仅保留中文名。可保存和修订，补齐英文物理标识前不能采纳到项目。
              </p>
            )}
            {!!preview.ignoredColumns?.length && (
              <label>
                <input type="checkbox" checked={ignored} onChange={(e) => mapIgnore(e.target.checked)} />
                已将额外列映射为忽略：{preview.ignoredColumns.join('、')}。这些列不会写入标准。
              </label>
            )}
            {deletion > 0 && (
              <label>
                <input type="checkbox" checked={removed} onChange={(e) => accept(e.target.checked)} />
                已核对本版不再包含的 {count(deletion)} 个字段。其他项目原有字段保留。
              </label>
            )}
            <label>
              <input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} />
              {shared
                ? '已逐项核对脱敏和共享授权，所列产品接口可供其他项目使用。'
                : '已核实接口内容和版本，仅保存在当前项目。'}
            </label>
          </div>
        </div>
      ) : (
        <div className="std-compose">
          <div className="std-form">
            <h3>标准信息</h3>
            <label>
              标准编号
              <input
                disabled={!!base}
                maxLength={40}
                value={code}
                placeholder="例如 RP-ACCOUNT"
                onChange={(e) => number(e.target.value)}
              />
            </label>
            <label>
              接口名称
              <input
                maxLength={80}
                value={title}
                placeholder="例如 账户余额报送接口"
                onChange={(e) => rename(e.target.value)}
              />
            </label>
            <span>适用范围</span>
            <div className="std-options">
              <button disabled={!!base} aria-pressed={!shared} onClick={() => share('project')}>
                <LockKeyhole size={18} />
                <span>
                  仅本项目<small>其他项目不可见</small>
                </span>
              </button>
              <button disabled={!!base} aria-pressed={shared} onClick={() => share('shared')}>
                <UsersRound size={18} />
                <span>
                  公司共享<small>{access.team ? '由另一名成员复核' : '核实授权后共享'}</small>
                </span>
              </button>
            </div>
            <p>
              只提取目标表、业务名称、主题、字段、类型、主键和必填标志。请勿在这些列写入客户名称或交易样例。
            </p>
            {base && (
              <p className="std-highlight">修订按完整范围提交，请选齐仍需保留的表。旧版本仍可查询。</p>
            )}
          </div>
          <div className="std-source">
            <div className="std-toggle">
              <button aria-pressed={source === 'file'} onClick={() => mode('file')}>
                <FileSpreadsheet size={15} />
                导入接口文件
              </button>
              <button aria-pressed={source === 'book'} onClick={() => mode('book')}>
                <Layers3 size={15} />
                提取项目定义
              </button>
            </div>
            {source === 'file' ? (
              <>
                <label
                  className="std-drop"
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault()
                    if (e.dataTransfer.files.length === 1) choose(e.dataTransfer.files[0])
                  }}
                >
                  <span>
                    <FileUp size={26} />
                  </span>
                  <strong>{file?.name || '选择或拖入接口定义文件'}</strong>
                  <small>
                    {file
                      ? count(Math.ceil(file.size / 1024)) + ' KB'
                      : 'XLSX 或 CSV · 单个文件不超过 16 MiB'}
                  </small>
                  <span className="secondary">{file ? '更换文件' : '选择文件'}</span>
                  <input
                    hidden
                    aria-label="接口定义文件"
                    type="file"
                    accept=".csv,.xlsx"
                    onChange={(e) => {
                      if (e.target.files?.length) choose(e.target.files[0])
                      e.target.value = ''
                    }}
                  />
                </label>
                <div className="std-manual">
                  <b>接口模板 · 每个目标字段一行</b>
                  <p>目标表、表中文名、主题域、目标字段、中文名、数据类型、主键、必填。</p>
                  <p>
                    每表至少一列主键。每个版本最多 500 张表、10,000
                    个字段。可下载示例模板，替换合成表并改成项目接口编号后上传。
                  </p>
                </div>
              </>
            ) : book.warning || !book.tables.length ? (
              <div className="std-empty">
                <b>{book.warning || '当前没有已归档的目标表'}</b>
                <p>在 ETL 开发中保存一个工作簿版本，或从接口文件开始。</p>
              </div>
            ) : (
              <>
                <div className="std-quiet">
                  仅提取已归档的工作簿 V{book.version}，不包含其他页签和未保存的修改。
                </div>
                <Choose
                  items={book.tables}
                  identify={(t) => t.id}
                  selected={selected}
                  set={select}
                  columns={['目标表', '中文名', '字段数']}
                  render={(t) => (
                    <>
                      <td>
                        {t.table || '物理名待补'}
                        <small>{t.id}</small>
                      </td>
                      <td>{t.label}</td>
                      <td>{count(t.fields)}</td>
                    </>
                  )}
                />
              </>
            )}
          </div>
        </div>
      )}
      <div className="std-footer">
        <small>
          {shared
            ? reviewing
              ? '仅复核通过的版本可在其他项目使用。'
              : '单人模式下确认后即可跨项目使用。'
            : '仅当前项目可见。'}
        </small>
        <button className="secondary" disabled={busy} onClick={back}>
          取消
        </button>
        <button
          className="primary"
          disabled={
            busy ||
            (preview ? !ok || (!!deletion && !removed) || (!!preview.ignoredColumns?.length && !ignored) : !prepared)
          }
          onClick={submit}
        >
          {preview ? (
            <>
              <ShieldCheck size={15} />
              {reviewing ? '提交共享复核' : shared ? '确认共享' : '保存项目标准'}
            </>
          ) : (
            <>
              预览定义
              <ArrowRight size={15} />
            </>
          )}
        </button>
      </div>
    </div>
  )
}

export function AdoptStandard({
  project,
  actor,
  data,
  back,
  complete,
  busy,
  perform,
}: Common & { data: Detail }) {
  const { definitions, advice, item } = data
  const [selected, select] = useState(new Set<string>())
  const [bindings, set] = useState<Record<string, string>>({})
  const [sync, change] = useState(false)
  const [owner, assign] = useState(actor)
  const [output, show] = useState<ApplyCheck>()
  const [note, edit] = useState('')
  const [ok, accept] = useState(false)
  const [regression, allow] = useState(false)
  if (!advice) return null
  const { hints, blank, version } = advice
  const selectedIds = Array.from(selected)
  const blocked = selectedIds.some(
    (k) => hints[k].state === '物理名重复' || (hints[k].state === '待绑定' && !bindings[k]),
  )
  const pairs = Object.fromEntries(selectedIds.filter((k) => bindings[k]).map((k) => [k, bindings[k]]))
  const affected = !!output?.plan.impact.regressions.length
  function submit() {
    perform(async () => {
      const params = { id: item.id, owner, actor, base: version, tables: selectedIds, bindings: pairs, sync }
      if (!output) {
        show(await standard<ApplyCheck>(project, 'preview', params))
        return
      }
      complete(
        await standard<Outcome>(project, 'apply', {
          ...params,
          note,
          confirmed: ok,
          acceptChanges: ok && sync,
          acceptBlocked: regression,
          token: output.token,
        }),
      )
    })
  }
  return (
    <div className="std-stage">
      <div className="std-over">
        <button
          className="link"
          disabled={busy}
          onClick={() => {
            if (output) {
              show(undefined)
              accept(false)
              allow(false)
            } else back()
          }}
        >
          <ArrowLeft size={15} />
          {output ? '调整范围' : '返回标准库'}
        </button>
        <b>
          {item.title} · V{item.version}
        </b>
        <small>
          {output ? '2 / 2　核对变化' : '1 / 2　选择目标表'} ·{' '}
          {version ? '项目基线 V' + version : '空白工作簿'}
        </small>
      </div>
      {output ? (
        <div className="std-stage-body">
          <Alignment plan={output.plan} />
          <div className="std-sign">
            <input
              aria-label="采纳依据"
              maxLength={400}
              placeholder="填写本次采纳依据、适用要求或已核对的差异"
              value={note}
              onChange={(e) => edit(e.target.value)}
            />
            {affected && (
              <label>
                <input type="checkbox" checked={regression} onChange={(e) => allow(e.target.checked)} />
                已核对受到影响的可联调场景，后续补齐映射并重新联调。
              </label>
            )}
            <label>
              <input type="checkbox" checked={ok} onChange={(e) => accept(e.target.checked)} />
              {sync
                ? '已复核所选表的类型、主键和必填变化，允许按标准修订项目定义。'
                : '已核对所选表、保留差异和受影响场景。'}
            </label>
          </div>
        </div>
      ) : (
        <div className="std-stage-body">
          <div className="std-preferences">
            <label>
              新增表与场景责任人
              <input
                value={owner}
                placeholder="可稍后分派"
                maxLength={40}
                onChange={(e) => assign(e.target.value)}
              />
            </label>
            <label>
              已有项目定义
              <select value={sync ? 'sync' : 'keep'} onChange={(e) => change(e.target.value === 'sync')}>
                <option value="keep">仅新增和补空，保留差异</option>
                <option value="sync">按标准修订已有定义</option>
              </select>
            </label>
          </div>
          <div className="std-quiet">
            新增字段会在每个相关场景建立待补映射。保留项目特有字段、源表、加工逻辑和访谈纪要。缺少物理名的表需要手动确认对应关系。
          </div>
          <Choose
            items={definitions}
            identify={(t) => t.table}
            selected={selected}
            set={select}
            columns={['标准目标表', '主题域', '字段数', '当前项目', '写入方式']}
            render={(t) => {
              const k = t.table,
                h = hints[k]
              const existing = h.state === '已存在',
                duplicate = h.state === '物理名重复'
              return (
                <>
                  <td>
                    <b>{k}</b>
                    <small>{t.label}</small>
                  </td>
                  <td>{t.domain || '—'}</td>
                  <td>{t.fields.length}</td>
                  <td>
                    <span className={'std-tag ' + (h.state === '待绑定' || duplicate ? 'risk' : '')}>
                      {h.state}
                    </span>
                  </td>
                  <td>
                    {duplicate ? (
                      '请先核对项目物理表重名'
                    ) : existing ? (
                      sync ? (
                        '修订已匹配定义'
                      ) : (
                        '保留非空差异'
                      )
                    ) : !blank.length ? (
                      '新增目标表'
                    ) : (
                      <>
                        <select
                          aria-label={'目标绑定 ' + k}
                          value={bindings[k] || ''}
                          onChange={(e) => set({ ...bindings, [k]: e.target.value })}
                        >
                          <option value="">{h.state === '待绑定' ? '选择对应表' : '默认新增'}</option>
                          <option value="+">新建独立目标表</option>
                          {blank.map((r) => (
                            <option key={r.id} value={r.id}>
                              {r.id} · {r.label || '未命名'} · {r.fields} 字段
                            </option>
                          ))}
                        </select>
                        {h.candidates.slice(0, 2).map((r) => (
                          <small key={r.id}>
                            {r.id} · {r.reason} · {r.overlap} 字段重合
                          </small>
                        ))}
                      </>
                    )}
                  </td>
                </>
              )
            }}
          />
        </div>
      )}
      <div className="std-footer">
        <small>
          {output
            ? output.plan.modified
              ? '确认后生成工作簿 V' + (version + 1) + '，此前版本仍可查询。'
              : '仅登记当前版本的核对依据，无需改写工作簿。'
            : blocked
              ? '请先确认待绑定或重名的目标表。'
              : '预检不会改写工作簿。'}
        </small>
        <button className="secondary" disabled={busy} onClick={back}>
          取消
        </button>
        <button
          className="primary"
          disabled={
            busy || (output ? !note.trim() || !ok || (affected && !regression) : blocked || !selected.size)
          }
          onClick={submit}
        >
          {output ? (
            <>
              <Check size={15} />
              {output.plan.modified ? '确认采纳' : '登记核对依据'}
            </>
          ) : (
            '预检所选 ' + selected.size + ' 张表'
          )}
        </button>
      </div>
    </div>
  )
}
