/** 工作台主区页面挂载与切换。作者：张彦龙 */
import { lazy, type ReactNode, type RefObject } from 'react'
import { Plus } from 'lucide-react'
import { ModuleDesk } from './Project'
import { HomeDesk } from './HomeDesk'
import { CaseDesk } from './Cases'
import { Library, type Publish } from './Knowledge'
import type { BatchPreset } from './batch'
import type { Target } from './Worklist'
import { Team } from './Team'
import type { Ask } from './assistant'
import type { Request as QualityRequest } from './quality'
import type { Link } from './ledgers'
import type { Origin } from './deltas'
import {
  groups,
  type Attach,
  type Kind,
  type State,
  type Task,
  type Ticket,
  type Values,
  type Job,
} from './domain'
import { Grid } from './common'

const LedgerDesk = lazy(() => import('./LedgerDesk'))
const DeltaDesk = lazy(() => import('./DeltaDesk'))
const RuleDesk = lazy(() => import('./RuleDesk'))
const MeetingDesk = lazy(() => import('./MeetingDesk'))
const ModelDesk = lazy(() => import('./ModelDesk'))
const ReleaseDesk = lazy(() => import('./ReleaseDesk'))
const Assets = lazy(async () => ({ default: (await import('./Assets')).Assets }))
const ProductDesk = lazy(async () => ({ default: (await import('./ProductDesk')).ProductDesk }))
const Batches = lazy(async () => ({ default: (await import('./Batches')).Batches }))
const Mapping = lazy(async () => ({ default: (await import('./Mapping')).Mapping }))

type MappingRequest = {
  files?: File[]
  version?: number
  extractId?: string
  interviewId?: string
  sourceDesign?: boolean
  location?: { sheet: string; row?: number }
}

type BatchRequest = {
  id?: string
  files?: File[]
  preset?: BatchPreset
  rerun?: string
}

export function WorkPages({
  project,
  state,
  page,
  error,
  modal,
  load,
  name,
  model,
  dirty,
  message,
  ledgerMounted,
  ledgerFocus,
  markLedger,
  deltaMounted,
  deltaFocus,
  markDelta,
  ruleMounted,
  ruleFocus,
  markRule,
  meetingMounted,
  meetingFocus,
  markMeeting,
  mappingMounted,
  mappingKey,
  setDirty,
  caseRefresh,
  request,
  consumedMapping,
  libraryRevision,
  focus,
  locate,
  qualityFocus,
  qualityKey,
  releaseFocus,
  batchRequest,
  consumedBatch,
  goto,
  open,
  choose,
  flow,
  locateTarget,
  show,
  switchProject,
  edit,
  share,
  repeat,
  more,
  launch,
  sendMapping,
  sendBatch,
  sendQuality,
  bumpQuality,
  beginRelease,
  updatedIssue,
  refresh,
  followAdvice,
  ledgerLink,
  deltaLink,
  ruleLink,
  standards,
  regimes,
  files,
  setFiles,
  planning,
  reading,
  setReading,
  prompt,
  setPrompt,
  promptRef,
  agent,
  send,
  brief,
  readNotice,
  planRequest,
  outputs,
  filters,
  taskCount,
  taskTable,
}: {
  project: string
  state: State
  page: string
  error: string
  modal: string
  load: (id: string) => void
  name: string
  model: boolean
  dirty: boolean
  message: (text: string) => void
  ledgerMounted: boolean
  ledgerFocus?: Link
  markLedger: (dirty: boolean) => void
  deltaMounted: boolean
  deltaFocus?: Origin
  markDelta: (dirty: boolean) => void
  ruleMounted: boolean
  ruleFocus?: { id?: string; asset?: string }
  markRule: (dirty: boolean) => void
  meetingMounted: boolean
  meetingFocus?: { id: string; brief?: boolean }
  markMeeting: (dirty: boolean) => void
  mappingMounted: boolean
  mappingKey: number
  setDirty: (dirty: boolean) => void
  caseRefresh: number
  request?: MappingRequest
  consumedMapping: () => void
  libraryRevision: number
  focus?: Target
  locate: (item?: Target) => void
  qualityFocus?: QualityRequest
  qualityKey: number
  releaseFocus: string
  batchRequest?: BatchRequest
  consumedBatch: () => void
  goto: (page: string) => void
  open: (id: string) => void
  choose: (kind: Kind) => void
  flow: (kinds: Kind[], title: string, values?: Values) => void
  locateTarget: (item: Target) => Promise<void>
  show: (key: string) => void
  switchProject: (id: string) => void
  edit: (ticket: Partial<Ticket>) => void
  share: (item: Publish) => void
  repeat: (id: string) => void
  more: (task: Task, action: string) => void
  launch: (jobs: Job[], title: string) => void
  sendMapping: (request?: MappingRequest) => void
  sendBatch: (request?: BatchRequest) => void
  sendQuality: (request?: QualityRequest) => void
  bumpQuality: (update: (value: number) => number) => void
  beginRelease: (id: string) => void
  updatedIssue: (update: (value: number) => number) => void
  refresh: () => Promise<void>
  followAdvice: (item: { kind: string; id: string }) => void
  ledgerLink: (link: Link) => void
  deltaLink: (link: Origin) => void
  ruleLink: (link: { id?: string; asset?: string }) => void
  standards: () => void
  regimes: () => void
  files: Attach[]
  setFiles: (files: Attach[]) => void
  planning: boolean
  reading: boolean
  setReading: (reading: boolean) => void
  prompt: string
  setPrompt: (prompt: string) => void
  promptRef: RefObject<HTMLTextAreaElement | null>
  agent?: Kind
  send: () => void
  brief: (scope: Ask['scope']) => void
  readNotice: (input: { file: File; fromHome?: boolean }) => void
  planRequest: { current: number }
  outputs: number
  filters: ReactNode
  taskCount: number
  taskTable: ReactNode
}) {
  const projectProps = { state, goto, open, choose, flow }
  return (
    <>
      {error && !modal && (
        <div className="form-error">
          {error}
          <button className="link" onClick={() => load(project)}>
            重新连接
          </button>
        </div>
      )}
      {ledgerMounted && (
        <div hidden={page !== '补录台账'}>
          <LedgerDesk
            project={project}
            actor={name}
            model={model}
            active={page === '补录台账'}
            focus={ledgerFocus}
            changed={markLedger}
            message={message}
            investigate={(id) => (id ? deltaLink({ id }) : goto('差异调查'))}
            batch={(preset, id) => {
              sendBatch({ id, preset })
              goto('交付批次')
            }}
            quality={(source) => {
              goto('数据测试')
              sendQuality({ source })
              bumpQuality((n) => n + 1)
            }}
          />
        </div>
      )}
      {deltaMounted && (
        <div hidden={page !== '差异调查'}>
          <DeltaDesk
            project={project}
            actor={name}
            active={page === '差异调查'}
            model={model}
            ledger={ledgerLink}
            focus={deltaFocus}
            extract={(extractId) => {
              sendMapping({ extractId })
              goto('ETL 开发')
            }}
            reuse={(kind, id) => void locateTarget({ kind, id }).catch((e) => message(e.message))}
            changed={markDelta}
            message={message}
            refresh={refresh}
            issue={(id) => void locateTarget({ kind: 'case', id }).catch((e) => message(e.message))}
            batch={(id) => {
              sendBatch(id ? { id } : undefined)
              goto('交付批次')
            }}
          />
        </div>
      )}
      {ruleMounted && (
        <div hidden={page !== '质量规则'}>
          <RuleDesk
            project={project}
            actor={name}
            active={page === '质量规则'}
            model={model}
            focus={ruleFocus}
            changed={markRule}
            message={message}
            sourceTask={(id) => void open(id)}
            openIssue={(id) => void locateTarget({ kind: 'case', id }).catch((e) => message(e.message))}
            test={(request) => {
              goto('合规校验')
              sendQuality(request)
              bumpQuality((v) => v + 1)
            }}
          />
        </div>
      )}
      {meetingMounted && (
        <div hidden={page !== '需求访谈'}>
          <MeetingDesk
            project={project}
            name={name}
            active={page === '需求访谈'}
            focus={meetingFocus}
            model={model}
            message={message}
            dirty={dirty}
            changed={markMeeting}
            refresh={refresh}
            open={(kind, id = '') => void followAdvice({ kind, id })}
          />
        </div>
      )}
      {mappingMounted && (
        <div hidden={page !== 'ETL 开发'}>
          <Mapping
            customer={() => void locateTarget({ kind: 'customer', id: '' })}
            standards={standards}
            regimes={regimes}
            key={state.project + ':' + mappingKey}
            actor={name}
            caseRefresh={caseRefresh}
            edit={edit}
            refresh={refresh}
            test={(source) => {
              goto('数据测试')
              sendQuality({ source })
              bumpQuality((v) => v + 1)
            }}
            compare={(preset) => {
              sendBatch({ preset })
              goto('交付批次')
            }}
            analyze={(mapping, dictionary) =>
              flow(['metadata'], '工作簿字段影响分析', { mapping, dictionary })
            }
            state={state}
            model={model}
            message={message}
            submit={launch}
            changed={setDirty}
            request={request}
            consumed={consumedMapping}
          />
        </div>
      )}
      {page === '工作台' ? (
        <HomeDesk
          project={project}
          state={state}
          goto={goto}
          open={open}
          choose={choose}
          flow={flow}
          locateTarget={locateTarget}
          show={show}
          switchProject={switchProject}
          actor={name}
          focus={focus}
          locate={locate}
          message={message}
          edit={edit}
          outputs={outputs}
          model={model}
          files={files}
          setFiles={setFiles}
          planning={planning}
          reading={reading}
          setReading={setReading}
          prompt={prompt}
          setPrompt={setPrompt}
          promptRef={promptRef}
          agent={agent}
          send={send}
          brief={brief}
          readNotice={readNotice}
          sendMapping={sendMapping}
          sendBatch={sendBatch}
          planRequest={planRequest}
        />
      ) : page === '团队与审计' ? (
        <Team state={state} message={message} />
      ) : page === '模型与语音' ? (
        <ModelDesk message={message} />
      ) : page === '交付批次' ? (
        <Batches
          testWire={(run) => {
            goto('数据测试')
            sendQuality({ wire: { run, side: 'left' } })
            bumpQuality((v) => v + 1)
          }}
          investigate={deltaLink}
          key={project}
          openCheck={(kind, id) => {
            goto(kind === 'test' ? '数据测试' : '合规校验')
            sendQuality({ id, matrix: kind === 'cross' })
            bumpQuality((v) => v + 1)
          }}
          openExtract={(extractId) => {
            sendMapping({ extractId })
            goto('ETL 开发')
          }}
          project={project}
          actor={name}
          message={message}
          edit={edit}
          refresh={refresh}
          model={model}
          request={batchRequest}
          consumed={consumedBatch}
          caseRefresh={caseRefresh}
        />
      ) : page === 'ETL 开发' ||
        page === '需求访谈' ||
        page === '质量规则' ||
        page === '补录台账' ||
        page === '差异调查' ? null : page === '项目资产' ? (
        <Assets
          key={libraryRevision}
          focus={focus?.kind === 'field' ? focus : undefined}
          customerProps={{
            project,
            actor: name,
            dirty,
            edit,
            refresh,
            caseRefresh,
            message,
            focus: focus?.kind === 'customer' ? focus : undefined,
            visit: (version, sheet, row) => {
              if (dirty) {
                message('请先保存工作簿修改')
                return
              }
              sendMapping({ version, location: { sheet, row } })
              goto('ETL 开发')
            },
          }}
          state={state}
          open={open}
          workbook={(version) => {
            sendMapping({ version })
            goto('ETL 开发')
          }}
          reuse={repeat}
          share={(task) => share({ task })}
        />
      ) : page === '问题台账' ? (
        <CaseDesk
          meeting={(id) => void followAdvice({ kind: 'meeting', id })}
          inquiry={deltaLink}
          key={focus?.kind === 'diagnosis' ? focus.id + libraryRevision : project}
          focus={focus?.kind === 'diagnosis' ? focus.id : undefined}
          actor={name}
          publish={share}
          message={message}
          model={model}
          revision={caseRefresh}
          changed={(s) => {
            message(s)
            void refresh()
            updatedIssue((n) => n + 1)
          }}
          pg={(id) => {
            sendMapping({ extractId: 'pg:' + id })
            goto('ETL 开发')
          }}
          policy={(ref) =>
            void locateTarget({
              kind: 'requirement',
              id: '',
              term: ref.current,
              baseline: ref.baseline,
              group: ref.group,
            })
          }
          customer={(ref) =>
            void locateTarget({
              kind: 'customer',
              id: ref.id,
              term: ref.term,
              removed: ref.status === '移除',
              collection: ref.collection,
            })
          }
          batch={(id) => {
            sendBatch({ id })
            goto('交付批次')
          }}
          state={state}
          open={open}
          edit={edit}
          reuse={repeat}
          share={(t, kind) => share({ ticket: t.id, task: t.task, kind })}
        />
      ) : page === '产品需求池' ? (
        <ProductDesk
          investigate={(id) => deltaLink({ id })}
          key={page + libraryRevision}
          initial={focus?.kind === 'product' ? focus.id : ''}
          state={state}
          message={message}
          edit={share}
          source={edit}
          open={open}
          cases={() => goto('问题台账')}
          batch={(id) => {
            sendBatch({ id })
            goto('交付批次')
          }}
        />
      ) : page === '交付经验库' ? (
        <Library
          investigate={(id) => deltaLink({ id })}
          standards={standards}
          regimes={regimes}
          initial={focus?.kind === 'knowledge' ? focus.id : ''}
          review={focus?.kind === 'review' ? focus.id : ''}
          key={page + libraryRevision}
          state={state}
          message={message}
          edit={share}
          open={open}
          source={edit}
          apply={(rules) => flow(['test'], '复用公司测试规则', { rules })}
        />
      ) : page === '全部智能体' ? (
        <>
          <div className="rp-title">
            <h1>全部智能体</h1>
          </div>
          {Object.entries(groups).map(([group, list]) => (
            <section className="agent-section" key={group}>
              <h3>{group}</h3>
              <Grid list={list} choose={choose} />
            </section>
          ))}
        </>
      ) : page === '任务中心' ? (
        <>
          <div className="rp-title">
            <h1>任务中心</h1>
            <button className="primary" onClick={() => show('新建任务')}>
              <Plus size={16} />
              新建任务
            </button>
          </div>
          <div className="rp-bar">
            {filters}
            <small>共 {taskCount} 项任务</small>
          </div>
          {taskTable}
        </>
      ) : page === '应用部署' ? (
        <ReleaseDesk
          key={project + qualityKey}
          actor={name}
          project={project}
          model={model}
          focus={releaseFocus}
          changed={() => {
            refresh().catch((e) => message(e.message))
          }}
          visit={(kind, id) => {
            locateTarget({ kind, id }).catch((e) => message(e.message))
          }}
        />
      ) : (
        <ModuleDesk
          readNotice={(file) => readNotice({ file })}
          key={project + page + (focus?.kind === 'requirement' ? libraryRevision : qualityKey)}
          dossierProps={
            page === '项目交付'
              ? {
                  project,
                  projectName: state.projects.find((item) => item.id === project)?.name || project,
                  actor: name,
                  model,
                  goto,
                  message,
                  focus: focus?.kind === 'dossier' ? focus.id : undefined,
                  register: focus?.kind === 'register' ? focus.id : undefined,
                  visit: ({ kind, id }) => {
                    switch (kind) {
                      case 'scope':
                        goto('项目交付')
                        break
                      case 'release':
                        goto('应用部署')
                        beginRelease(id)
                        break
                      case 'pg':
                      case 'extract':
                        sendMapping({ extractId: kind === 'pg' ? 'pg:' + id : id })
                        goto('ETL 开发')
                        break
                      case 'mapping':
                        goto('ETL 开发')
                        break
                      case 'test':
                      case 'cross':
                      case 'compliance':
                        goto(kind === 'test' ? '数据测试' : '合规校验')
                        sendQuality({ id, matrix: kind === 'cross' })
                        bumpQuality((v) => v + 1)
                        break
                      case 'policy':
                        void locateTarget({
                          kind: 'requirement',
                          id: id.split(':')[1] || '',
                          term: id.split(':')[0],
                        })
                        break
                      case 'dictionary':
                        void locateTarget({ kind: 'customer', id })
                        break
                      case 'report':
                        void open(id)
                        break
                      default:
                        locateTarget({ kind, id }).catch((e) => message(e.message))
                    }
                  },
                }
              : undefined
          }
          qualityProps={
            page === '数据测试' || page === '合规校验'
              ? {
                  project,
                  actor: name,
                  kind: page === '数据测试' ? 'test' : 'compliance',
                  focus: qualityFocus,
                  investigate: deltaLink,
                  showWire: (id) => {
                    sendBatch({ id })
                    goto('交付批次')
                  },
                  showRulebook: (id) => ruleLink({ id }),
                  model,
                  revision: caseRefresh,
                  open,
                  changed: () => {
                    refresh().catch((e) => message(e.message))
                  },
                  visit: (id) => {
                    locateTarget({ kind: 'case', id }).catch((e) => message(e.message))
                  },
                }
              : undefined
          }
          {...projectProps}
          page={page}
          more={more}
          traceProps={
            page === '法规与需求'
              ? {
                  project,
                  actor: name,
                  tasks: state.tasks,
                  open,
                  model,
                  designRules: (asset) => ruleLink({ asset }),
                  focus: focus?.kind === 'requirement' ? focus : undefined,
                  changed: () => {
                    refresh().catch((e) => message(e.message))
                  },
                  visit: (version, row) => {
                    if (dirty) {
                      message('请先保存工作簿修改')
                      return
                    }
                    sendMapping({ version, location: { sheet: '字段映射', row } })
                    goto('ETL 开发')
                  },
                  follow: async (kind, id) =>
                    locateTarget({
                      kind: kind === 'case' ? 'case' : kind === 'batch' ? 'batch' : 'task',
                      id,
                    }),
                }
              : undefined
          }
        />
      )}
    </>
  )
}
