/** 工作台首页。作者：张彦龙 */
import { ArrowUp, ChevronDown, Paperclip, Sparkles, X } from 'lucide-react'
import type { RefObject } from 'react'
import { Overview } from './Project'
import { agents, inputTypes, readFile, type Attach, type Kind, type State, type Ticket, type Values } from './domain'
import { Spinner } from './common'
import type { Target } from './Worklist'
import type { Ask } from './assistant'
import { homeAttachIntent } from './homeAttach'

export function HomeDesk({
  project,
  state,
  goto,
  open,
  choose,
  flow,
  locateTarget,
  show,
  switchProject,
  actor,
  focus,
  locate,
  message,
  edit,
  outputs,
  model,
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
  sendMapping,
  sendBatch,
  planRequest,
}: {
  project: string
  state: State
  goto: (page: string) => void
  open: (id: string) => void
  choose: (k: Kind) => void
  flow: (ks: Kind[], title: string, values?: Values) => void
  locateTarget: (item: Target) => Promise<void>
  show: (key: string) => void
  switchProject: (id: string) => void
  actor: string
  focus?: Target
  locate: (item?: Target) => void
  message: (text: string) => void
  edit: (ticket: Partial<Ticket>) => void
  outputs: number
  model: boolean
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
  sendMapping: (request: { files?: File[] }) => void
  sendBatch: (request: { files?: File[] }) => void
  planRequest: { current: number }
}) {
  return (
    <Overview
      state={state}
      goto={goto}
      open={open}
      choose={choose}
      flow={flow}
      workItem={locateTarget}
      inbox={() => show('通知中心')}
      key={project}
      switchProject={switchProject}
      actor={actor}
      focus={focus?.kind === 'schedule' ? focus.id : undefined}
      dismiss={() => locate(undefined)}
      issue={(id) => locateTarget({ kind: 'case', id }).catch((e) => message(e.message))}
      customer={() => void locateTarget({ kind: 'customer', id: '' })}
      edit={edit}
      outputs={outputs}
    >
      <section className="hero">
        <div className="art" />
        <div className="hero-inner">
          <h2>
            <Sparkles size={19} /> AI 实施助手
          </h2>
          <p>{model ? '本地模型 · ' + state.model.model : '内置调度 · 13 个智能体'}</p>
          <div className="prompt">
            {files.length > 0 && (
              <div className="chips">
                {files.map((f, i) => (
                  <button
                    key={i}
                    disabled={planning || reading}
                    onClick={() => setFiles(files.filter((_, y) => y !== i))}
                  >
                    {f.name}
                    <X size={13} />
                  </button>
                ))}
              </div>
            )}
            <textarea
              ref={promptRef}
              maxLength={1800}
              disabled={planning || reading}
              placeholder={
                reading
                  ? '正在读取附件…'
                  : planning
                    ? '正在分析任务，编排智能体…'
                    : '描述任务、询问项目风险，或输入 / 选择智能体…'
              }
              value={prompt}
              onChange={(e) => {
                if (e.target.value === '/') show('选择智能体')
                else setPrompt(e.target.value)
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault()
                  void send()
                }
              }}
            />
            <div className="prompt-actions">
              <label
                className="upload"
                title="PDF 发文在本机核对。支持 DOCX、XLSX、CSV、TXT 和 Markdown"
              >
                <Paperclip size={18} />
                添加附件
                <input
                  type="file"
                  multiple
                  disabled={planning || reading}
                  accept={inputTypes + ',.pdf'}
                  onChange={async (e) => {
                    const added = Array.from(e.target.files || [])
                    const intent = homeAttachIntent(added, files.length, agent, prompt)
                    if (intent.kind === 'pdf-error' || intent.kind === 'limit') {
                      e.target.value = ''
                      return message(intent.message)
                    }
                    if (intent.kind === 'pdf') {
                      e.target.value = ''
                      readNotice({ file: added[0], fromHome: true })
                      return
                    }
                    if (intent.kind === 'mapping') {
                      e.target.value = ''
                      sendMapping({ files: added })
                      goto('ETL 开发')
                      return
                    }
                    if (intent.kind === 'batch') {
                      e.target.value = ''
                      sendBatch({ files: added })
                      goto('交付批次')
                      return
                    }
                    e.target.value = ''
                    const turn = planRequest.current
                    setReading(true)
                    try {
                      const loaded = await Promise.all(added.map(readFile))
                      if (turn === planRequest.current) setFiles([...files, ...loaded])
                    } catch (err) {
                      message((err as Error).message)
                    } finally {
                      setReading(false)
                    }
                  }}
                />
              </label>
              <i className="sep" />
              <button disabled={planning || reading} onClick={() => show('选择智能体')}>
                <Sparkles size={19} />
                {agent ? agents[agent][0] : '智能调度'}
                <ChevronDown size={15} />
              </button>
              <button
                className="primary send"
                aria-label="发送任务"
                disabled={planning || reading}
                onClick={send}
              >
                {planning ? <Spinner /> : <ArrowUp size={23} />}
              </button>
            </div>
          </div>
          <div className="as-start">
            <button disabled={planning || reading} onClick={() => brief('overview')}>
              项目研判
            </button>
            <button disabled={planning || reading} onClick={() => brief('delivery')}>
              交付缺口
            </button>
            <button disabled={planning || reading} onClick={() => brief('knowledge')}>
              经验检索
            </button>
            <button disabled={planning || reading} onClick={() => brief('tools')}>
              实施工具
            </button>
          </div>
        </div>
      </section>
    </Overview>
  )
}
