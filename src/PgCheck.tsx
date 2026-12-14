import { useState } from 'react'
import {
  ArrowRight,
  Check,
  CircleCheck,
  FileJson2,
  Files,
  FileSpreadsheet,
  Fingerprint,
  TriangleAlert,
  Upload,
} from 'lucide-react'
import { digest } from './notice'
import { formatTime } from './domain'
import { Overlay, Spinner } from './common'
import { count, uploadFile } from './batch'
import { extract } from './extract'
import {
  guidance,
  outcome,
  pgVersion,
  resultLabel,
  type Envelope,
  type Preview,
  type Registered,
  type Review,
  type Submission,
} from './pgEvidence'

import { Coverage } from './PgAssembly'

export function Verdict({ review, result }: { review: Review; result?: (id: string) => void }) {
  const { summary: s, receipt: r } = review
  const blocked = s.state === 'blocked'
  const mismatch = s.status === '同源不符'
  const warn = mismatch || s.changed || r.findings.engineDifferences > 0
  const Icon = warn ? TriangleAlert : s.local ? CircleCheck : Fingerprint
  return (
    <>
      <div className={'pgr-verdict ' + (warn ? 'risk' : s.local ? 'verified' : '')}>
        <Icon size={19} />
        <div>
          <strong>{s.status}</strong>
          <p>
            {s.gap}
            {s.gap ? '已核对工程版本、附件摘要和内容，仍须人工确认来源。' : guidance[s.status]}
          </p>
          {s.demo && <p>检测到合成演练材料，结果仅供培训。</p>}
          {s.changed && <p>登记核验时客户字典已变化，请复核映射依据。</p>}
          {!!r.findings.engineDifferences && (
            <p>两个引擎有 {count(r.findings.engineDifferences)} 项检出次数不同，优先排查执行差异。</p>
          )}
        </div>
        {s.local && result && (
          <button className="link" onClick={() => result(s.local!.id)}>
            本地联调
            <ArrowRight size={14} />
          </button>
        )}
      </div>
      <div className="pgr-counts">
        {[
          ['主表读取', count(r.sources[0].rows) + ' 行'],
          ['条件排除', count(r.excluded) + ' 行'],
          [
            blocked ? '异常位置' : '逐行核验',
            count(blocked ? r.findings.sourcePositions : r.verified) + (blocked ? ' 处' : ' 行'),
          ],
          [
            blocked ? '两侧差异' : '主键列',
            blocked ? count(r.findings.engineDifferences) + ' 项' : count(s.keys.length) + ' 列',
          ],
        ].map(([label, value]) => (
          <div key={label}>
            <span>{label}</span>
            <strong>{value}</strong>
          </div>
        ))}
      </div>
      <Coverage review={review} />
    </>
  )
}

export function Proof({ review }: { review: Review }) {
  const { summary: s, receipt: r } = review
  return (
    <details className="pgr-proof">
      <summary>工程版本、来源文件与 SHA-256</summary>
      <dl>
        <dt>执行环境</dt>
        <dd>
          PostgreSQL {pgVersion(r)} · {s.sourceMode === 'views' ? '授权视图' : '源文件'} ·{' '}
          {formatTime(Date.parse(r.completed) / 1000)} 北京时间
        </dd>
        <dt>工程导出</dt>
        <dd>
          {s.issuer ? s.issuer.actor + ' · ' + formatTime(s.issuer.created) : '按项目归档重新生成并核对'} ·
          默认报告日 {s.exportDay}
        </dd>
        <dt>客户字典</dt>
        <dd>{s.metadata.map((m) => m.system + ' V' + m.version).join('、') || '无关联字典'}</dd>
        <dt>工作簿 V{s.version}</dt>
        <dd>
          <code>{r.workbook}</code>
        </dd>
        <dt>工程</dt>
        <dd>
          <code>{r.program}</code>
        </dd>
        {r.sources.map((item, i) => (
          <div key={i}>
            <dt>{item.file}</dt>
            <dd>
              {count(item.rows)} 行<code>{item.sha}</code>
            </dd>
          </div>
        ))}
        {Object.entries(r.hashes).map(([name, hash]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>
              {name !== (s.state === 'matched' ? 'output.csv' : 'triage.csv')
                ? '仅回执声明，未接收此文件'
                : s.file}
              <code>{hash}</code>
            </dd>
          </div>
        ))}
        {s.local && (
          <>
            <dt>本地联调</dt>
            <dd>
              {s.local.actor} · {formatTime(s.local.at)} ·{' '}
              {s.local.issues ? count(s.local.issues) + ' 项异常' : count(s.local.count) + ' 行结果'}
              <code>{s.local.fileSha || s.local.sha}</code>
            </dd>
          </>
        )}
        {!!s.keys.length && (
          <>
            <dt>组合主键</dt>
            <dd>{s.keys.join('、')}</dd>
          </>
        )}
        {s.state === 'blocked' && (
          <>
            <dt>两侧检出</dt>
            <dd>
              PostgreSQL {count(r.postgresIssues)} 项 · SQLite {count(r.referenceIssues)} 项 · 主键关联{' '}
              {count(r.findings.relatedKeys)} 项
            </dd>
          </>
        )}
      </dl>
    </details>
  )
}

type Props = { project: string; actor: string; close: () => void; saved: (record: Registered) => void }

export default function PgCheck({ project, actor, close, saved }: Props) {
  const [json, chooseJson] = useState<File>()
  const [csv, chooseCsv] = useState<File>()
  const [exportDay, setDay] = useState('')
  const [pass, allow] = useState(false)
  const [step, show] = useState('')
  const [review, set] = useState<Preview & { body: Submission }>()
  const [error, fail] = useState('')
  const [note, edit] = useState('')
  const busy = !!step
  function select(list: FileList | null) {
    if (busy || !list?.length) return
    fail('')
    allow(false)
    const files = Array.from(list)
    const receipt = files.filter((f) => /\.json$/i.test(f.name))
    const sheet = files.filter((f) => /\.csv$/i.test(f.name))
    if (receipt.length > 1 || sheet.length > 1 || sheet.length + receipt.length !== files.length) {
      fail('请选择一份回执 JSON 和一份对应 CSV。无需 issues.csv。')
      return
    }
    if (receipt.length) chooseJson(receipt[0])
    if (sheet.length) chooseCsv(sheet[0])
  }

  async function verify() {
    if (!json || !csv || !pass || busy) return
    fail('')
    show('核验项目与工程')
    try {
      if (!json.size || json.size > 262144) throw Error('请选择原工程输出的 receipt.json')
      const receipt = await json.text()
      const envelope = await extract<Envelope>(project, 'pgCheck', { receipt, exportDay, envelopeOnly: true })
      if (envelope.existing) {
        saved(envelope)
        return
      }
      if (!csv.size || csv.size > 128 * 1024 * 1024) throw Error('请选择非空 CSV，最大 128 MB')
      show('核对本机附件')
      if ((await digest(await csv.arrayBuffer())) !== envelope.sha)
        throw Error('附件摘要不符，请核对与回执同目录的 ' + envelope.file + '。本次未上传附件。')
      const material = await uploadFile(project, csv, (n) => show(n === 100 ? '检查附件' : '上传 ' + n + '%'))
      const body = { receipt, exportDay, material: material.id }
      show('逐行检查并匹配联调')
      const value = await extract<Preview | { existing: true; id: string }>(project, 'pgCheck', body)
      if (value.existing) {
        saved(value)
        return
      }
      set({ ...value, body })
      allow(false)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      show('')
    }
  }
  async function register() {
    if (!review || !note.trim() || !pass || busy) return
    fail('')
    show('正在登记')
    try {
      saved(
        await extract<Registered>(project, 'pgRegister', {
          ...review.body,
          token: review.token,
          actor,
          note,
          confirmed: true,
        }),
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      show('')
    }
  }
  return (
    <Overlay
      title={
        <>
          <Files size={19} />
          登记 PostgreSQL 工程回执
        </>
      }
      size="results pgr-modal"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <small className="pgr-stage">{review ? '2 / 2　核对结果' : '1 / 2　选择文件'}</small>
          <button
            className="secondary"
            disabled={busy}
            onClick={() => {
              if (!review) close()
              else {
                set(undefined)
                allow(false)
                fail('')
              }
            }}
          >
            {review ? '重新预检' : '取消'}
          </button>
          <button
            className="primary"
            disabled={busy || !pass || (review ? !note.trim() : !json || !csv)}
            onClick={review ? register : verify}
          >
            {busy ? (
              <>
                <Spinner />
                {step}
              </>
            ) : review ? (
              <>
                <Check size={15} />
                确认登记
              </>
            ) : (
              <>
                <Fingerprint size={16} />
                预检回执
              </>
            )}
          </button>
        </>
      }
    >
      <div className="pgr-check">
        {!review ? (
          <>
            <div
              className="pgr-drop"
              onDragOver={(e) => {
                e.preventDefault()
                e.dataTransfer.dropEffect = 'copy'
              }}
              onDrop={(e) => {
                e.preventDefault()
                select(e.dataTransfer.files)
              }}
            >
              <Upload size={22} />
              <b>拖入同一输出目录的两个文件</b>
              <span>通过时使用 output.csv，拦截时使用 triage.csv</span>
              <label className="secondary">
                选择文件
                <input
                  aria-label="回执与附件"
                  hidden
                  disabled={busy}
                  type="file"
                  accept=".json,.csv"
                  multiple
                  onChange={(e) => {
                    select(e.target.files)
                    e.target.value = ''
                  }}
                />
              </label>
            </div>
            <div className="pgr-inputs">
              {[
                { title: '执行回执', file: json, accept: '.json', empty: 'receipt.json', Icon: FileJson2 },
                {
                  title: '核验附件',
                  file: csv,
                  accept: '.csv',
                  empty: 'output.csv 或 triage.csv',
                  Icon: FileSpreadsheet,
                },
              ].map(({ title, file, accept, empty, Icon }) => (
                <label key={title}>
                  <Icon size={22} />
                  <div>
                    <small>{title}</small>
                    <strong title={file?.name}>{file?.name || empty}</strong>
                  </div>
                  <span className="link">{file ? '更换' : '选择'}</span>
                  <input
                    hidden
                    aria-label={title}
                    disabled={busy}
                    type="file"
                    accept={accept}
                    onChange={(e) => {
                      select(e.target.files)
                      e.target.value = ''
                    }}
                  />
                </label>
              ))}
            </div>
            <details className="pgr-legacy">
              <summary>旧版工程使用了其他报告日</summary>
              <label>
                导出时的默认报告日
                <input
                  type="date"
                  aria-label="工程默认报告日"
                  value={exportDay}
                  disabled={busy}
                  onChange={(e) => setDay(e.target.value)}
                />
              </label>
              <p>仅在旧工程无法匹配且执行时覆盖了默认日期时填写。实际报告日读取回执。</p>
            </details>
            <p>
              预检先核对项目与版本，在本机比对文件摘要。摘要匹配的 CSV
              会上传至项目材料，取消登记后可在材料中移除。
            </p>
          </>
        ) : (
          <>
            <div className="pgr-title">
              <div>
                <strong>{review.summary.target}</strong>
                <small>
                  {review.summary.scene} · 工作簿 V{review.summary.version} · 报送日 {review.summary.date}
                </small>
              </div>
              <span>
                {resultLabel(review.summary)} · {outcome(review.summary)}
              </span>
            </div>
            <Verdict review={review} />
            {review.groups.length > 0 && (
              <div className="pgr-sample">
                <b>待核查 {review.summary.groupCount} 组</b>
                {review.groups.slice(0, 4).map((g, i) => (
                  <div key={i}>
                    {g.origin} · {g.field} · {g.reason}
                    <span>{count(g.count)} 项</span>
                  </div>
                ))}
                {review.summary.groupCount > 4 && <small>登记后查看全部分组</small>}
              </div>
            )}
            <Proof review={review} />
            <label className="pgr-note">
              交接与复核说明
              <textarea
                maxLength={400}
                value={note}
                disabled={busy}
                placeholder="填写环境标识、交接来源和核查情况。请勿填写账号、地址或密钥。"
                onChange={(e) => edit(e.target.value)}
              />
            </label>
          </>
        )}
        <label className="pgr-consent">
          <input type="checkbox" checked={pass} disabled={busy} onChange={(e) => allow(e.target.checked)} />
          {review
            ? '已核实交接来源与本次核对范围，留存回执不代表报送审批通过。'
            : '已获授权在当前项目保存该回执及附件。'}
        </label>
        {error && (
          <div role="alert" className="bw-error">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
