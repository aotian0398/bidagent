import { useEffect, useMemo, useRef, useState } from 'react'

const FILE_KINDS = [
  { kind: 'procurement', label: '采购文件', accept: '.docx', hint: '采购文件 .docx' },
  { kind: 'announcement', label: '采购公告', accept: '.docx', hint: '采购公告 .docx（可选）' },
  { kind: 'tech_spec', label: '技术规范书', accept: '.docx,.doc', hint: '技术规范书 .docx / .doc' },
  { kind: 'asset_db', label: '资产库 DB', accept: '.db,.sqlite,.sqlite3', hint: 'assets.db' },
  { kind: 'asset_zip', label: '资产图片目录', accept: '.zip', hint: '营业执照/证书/报告图片或 PDF 的 ZIP 包' },
  { kind: 'bid_business', label: '商务投标文件', accept: '.docx', hint: '待检查的商务投标文件 .docx' },
  { kind: 'bid_technical', label: '技术投标文件', accept: '.docx', hint: '待检查的技术投标文件 .docx' },
]

const JOB_LABEL = {
  parse: '解析采购文件',
  generate_technical: '生成技术文件',
  fill_business: '生成商务标',
  check_bid: '标书检查',
  asset_audit: '资产库审计',
}
const JOB_STATUS = {
  queued: '排队中',
  running: '执行中',
  completed: '已完成',
  failed: '失败',
}

async function api(path, { method = 'GET', token, body, form } = {}) {
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (form) {
    payload = form
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  const res = await fetch(path, { method, headers, body: payload })
  const ct = res.headers.get('content-type') || ''
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try {
      const data = await res.json()
      if (data.detail) msg = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  if (ct.includes('application/json')) return res.json()
  return res
}

function inferProviderId(baseUrl, providers) {
  const norm = (u) => String(u || '').trim().toLowerCase()
    .replace(/\/+$/, '')
    .replace(/\/chat\/completions$/, '')
    .replace(/\/v1$/, '')
  const target = norm(baseUrl)
  if (!target) return 'custom'
  const p = (providers || []).find(x => x.base_url && norm(x.base_url) === target)
  return p ? p.id : 'custom'
}

function fmtSize(n) {
  if (!n) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1048576).toFixed(1)} MB`
}

function headersToText(headers) {
  return Object.entries(headers || {}).map(([name, value]) => `${name}: ${value}`).join('\n')
}

function textToHeaders(text) {
  const out = {}
  for (const [index, line] of String(text || '').split(/\r?\n/).entries()) {
    const raw = line.trim()
    if (!raw || raw.startsWith('#')) continue
    const pos = raw.indexOf(':')
    if (pos <= 0) throw new Error(`自定义请求头第 ${index + 1} 行格式应为 Name: Value`)
    const name = raw.slice(0, pos).trim()
    const value = raw.slice(pos + 1).trim()
    if (!/^[!#$%&'*+\-.^_|~0-9A-Za-z]+$/.test(name)) throw new Error(`自定义请求头名称不合法：${name}`)
    if (/[\u0000-\u001f\u007f]/.test(value) || [...value].some(ch => ch.charCodeAt(0) > 255)) {
      throw new Error(`请求头 ${name} 的值不能包含控制字符或非 Latin-1 字符`)
    }
    const oldKey = Object.keys(out).find(k => k.toLowerCase() === name.toLowerCase())
    if (oldKey) delete out[oldKey]
    out[name] = value
  }
  return out
}

function AuthView({ onLogin }) {
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [invite, setInvite] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      let data
      if (mode === 'login') {
        data = await api('/api/auth/login', { method: 'POST', body: { email, password } })
      } else {
        data = await api('/api/auth/register', {
          method: 'POST',
          body: { email, password, name, invite_code: invite },
        })
      }
      onLogin(data.token, data.user)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="brand-mark">B</div>
        <h1>BidAgent 平台</h1>
        <p className="muted">技术规范理解 · 技术应答生成 · 资产库核验</p>
        <div className="mode-tabs">
          <button className={mode === 'login' ? 'active' : ''} onClick={() => setMode('login')}>登录</button>
          <button className={mode === 'register' ? 'active' : ''} onClick={() => setMode('register')}>邀请码注册</button>
        </div>
        <form onSubmit={submit} className="stack">
          {mode === 'register' && (
            <>
              <label>姓名<input value={name} onChange={e => setName(e.target.value)} placeholder="你的名字" /></label>
              <label>邀请码<input value={invite} onChange={e => setInvite(e.target.value)} placeholder="管理员提供的邀请码" required /></label>
            </>
          )}
          <label>邮箱<input type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="name@company.com" required /></label>
          <label>密码<input type="password" value={password} onChange={e => setPassword(e.target.value)} placeholder="至少 8 位" required /></label>
          {error && <div className="error">{error}</div>}
          <button className="primary" disabled={busy}>{busy ? '请稍候…' : mode === 'login' ? '登录' : '注册并登录'}</button>
        </form>
        <p className="hint">邀请制注册；账号配额由管理员设置。</p>
      </div>
    </div>
  )
}

function TopBar({ user, view, setView, onLogout }) {
  return (
    <header className="topbar">
      <div className="topbar-left">
        <div className="brand-mark small">B</div>
        <div>
          <div className="brand">BidAgent 平台</div>
          <div className="muted tiny">私有化 / 邀请制</div>
        </div>
      </div>
      <nav className="tabs">
        <button className={['projects', 'project', 'review'].includes(view) ? 'active' : ''} onClick={() => setView('projects')}>项目</button>
        <button className={view === 'style' ? 'active' : ''} onClick={() => setView('style')}>风格学习</button>
        <button className={view === 'model' ? 'active' : ''} onClick={() => setView('model')}>模型配置</button>
        {user.role === 'admin' && (
          <button className={view === 'admin' ? 'active' : ''} onClick={() => setView('admin')}>管理</button>
        )}
      </nav>
      <div className="topbar-right">
        <span className="quota">剩余额度 <b>{user.remaining_generations}</b> / {user.quota_generations}</span>
        <span className="user-chip">{user.name || user.email}</span>
        <button className="ghost" onClick={onLogout}>退出</button>
      </div>
    </header>
  )
}

function ProjectsView({ token, onOpen }) {
  const [projects, setProjects] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [name, setName] = useState('')
  const [pkg, setPkg] = useState('')
  const [desc, setDesc] = useState('')
  const [creating, setCreating] = useState(false)

  async function load() {
    setLoading(true)
    try {
      const data = await api('/api/projects', { token })
      setProjects(data.projects || [])
      setError('')
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { load() }, [token])

  async function create(e) {
    e.preventDefault()
    setCreating(true)
    setError('')
    try {
      const p = await api('/api/projects', { method: 'POST', token, body: { name, description: desc, package: pkg } })
      setName(''); setPkg(''); setDesc('')
      await load()
      onOpen(p.id)
    } catch (e) {
      setError(e.message)
    } finally {
      setCreating(false)
    }
  }

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h2>项目</h2>
          <p className="muted">每个项目独立保存采购文件、技术规范书、资产库和生成结果。</p>
        </div>
      </div>
      <div className="grid-2">
        <section className="card">
          <h3>新建项目</h3>
          <form onSubmit={create} className="stack">
            <label>项目名称<input value={name} onChange={e => setName(e.target.value)} placeholder="例如：某服务项目技术标" required /></label>
            <label>分标/包<input value={pkg} onChange={e => setPkg(e.target.value)} placeholder="例如：LOT-001/2" /></label>
            <label>备注<textarea value={desc} onChange={e => setDesc(e.target.value)} rows={2} placeholder="可选" /></label>
            <button className="primary" disabled={creating}>{creating ? '创建中…' : '创建项目'}</button>
          </form>
          {error && <div className="error">{error}</div>}
        </section>
        <section className="card">
          <div className="row-between">
            <h3>我的项目</h3>
            <button className="ghost" onClick={load}>刷新</button>
          </div>
          {loading ? <p className="muted">加载中…</p> : projects.length === 0 ? (
            <p className="muted">还没有项目，先在左侧创建一个。</p>
          ) : (
            <div className="project-list">
              {projects.map(p => (
                <button key={p.id} className="project-row" onClick={() => onOpen(p.id)}>
                  <div>
                    <div className="project-name">{p.name}</div>
                    <div className="muted tiny">{p.package || '未填分标/包'} · 上传 {Object.keys(p.files || {}).length} 个文件</div>
                  </div>
                  <div className="project-meta">
                    {p.latest_job ? (
                      <span className={`badge ${p.latest_job.status}`}>
                        {JOB_LABEL[p.latest_job.type] || p.latest_job.type} · {JOB_STATUS[p.latest_job.status] || p.latest_job.status}
                      </span>
                    ) : <span className="badge">未运行</span>}
                    <span className="chev">›</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>
      </div>
    </main>
  )
}

function JobPanel({ job, token, onDownload, onReview, error }) {
  if (!job) return <div className="muted">还没有运行任务。</div>
  const result = job.result || {}
  const llm = result.llm_content || {}
  const narrative = llm.narrative || {}
  const audit = result.audit || {}
  const checkSummary = result.summary || {}
  const isTechnical = job.type === 'generate_technical'
  const isBusiness = job.type === 'fill_business'
  const isCheck = job.type === 'check_bid'
  const isAudit = job.type === 'asset_audit'
  return (
    <section className="card job-card">
      <div className="row-between">
        <div>
          <h3>{JOB_LABEL[job.type] || job.type}</h3>
          <div className={`badge ${job.status}`}>{JOB_STATUS[job.status] || job.status}</div>
        </div>
        {job.status === 'completed' && (result.download_url || isTechnical) && (
          <div className="actions">
            {result.download_url && (
              <button className={isTechnical ? 'ghost' : 'primary'}
                      onClick={() => onDownload(job.id, result.download_name)}>
                {isAudit ? '下载审计报告' : isCheck ? '下载检查报告' : isBusiness ? '下载商务标' : '下载初稿'}
              </button>
            )}
            {isTechnical && result.draft_id && (
              <button className="primary" onClick={() => onReview(result.draft_id)}>进入人工复核</button>
            )}
          </div>
        )}
      </div>
      {['queued', 'running'].includes(job.status) && (
        <>
          <div className="progress"><div style={{ width: `${job.progress || 0}%` }} /></div>
          <p className="muted tiny">{job.progress || 0}% · {job.message || '执行中…'}</p>
        </>
      )}
      {job.status === 'failed' && <div className="error">{job.error || '任务失败'}</div>}
      {error && <div className="error">{error}</div>}
      {job.status === 'completed' && isTechnical && (
        <div className="job-result">
          <div className="summary-grid">
            <div><span className="muted tiny">业绩</span><b>{result.filled?.projects ?? '-'}</b></div>
            <div><span className="muted tiny">人员</span><b>{result.filled?.personnel ?? '-'}</b></div>
            <div><span className="muted tiny">待补</span><b>{result.placeholders?.length ?? 0}</b></div>
            <div><span className="muted tiny">告警</span><b>{result.warnings?.length ?? 0}</b></div>
          </div>
          {result.technical_spec?.title && (
            <p className="muted">技术规范书：{result.technical_spec.title}（{result.technical_spec.section_count} 节）</p>
          )}
          {result.style_applied && (
            <p className="muted">已应用历史技术标风格画像{result.style_source === 'llm' ? '（大模型学习）' : '（本地规则）'}</p>
          )}
          {result.llm_validation && (
            <div className="validation">
              <b>大模型应答校验</b>
              <pre>{JSON.stringify(result.llm_validation, null, 2)}</pre>
            </div>
          )}
          {Object.keys(narrative).length > 0 && (
            <details open>
              <summary>2.3～2.6 大模型正文</summary>
              {['2.3', '2.4', '2.5', '2.6'].map(k => narrative[k]?.length ? (
                <div key={k} className="narrative-block">
                  <h4>{k}</h4>
                  {narrative[k].map((p, i) => <p key={i}>{p}</p>)}
                </div>
              ) : null)}
            </details>
          )}
          {llm.clause_responses?.length > 0 && (
            <details>
              <summary>技术规范逐条应答（{llm.clause_responses.length} 条）</summary>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>章节</th><th>规范要求</th><th>我方应答</th><th>引用</th></tr></thead>
                  <tbody>
                    {llm.clause_responses.map((r, i) => (
                      <tr key={i}>
                        <td>{r.number} {r.title}</td>
                        <td>{r.requirement}</td>
                        <td>{r.response}</td>
                        <td>{(r.citations || []).join('、')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
          {llm.scoring_responses?.length > 0 && (
            <details>
              <summary>技术评分点应答（{llm.scoring_responses.length} 条）</summary>
              {llm.scoring_responses.map((r, i) => (
                <div key={i} className="narrative-block">
                  <h4>{r.item}</h4>
                  <p>{r.response}</p>
                  {r.citations?.length > 0 && <p className="muted tiny">引用：{r.citations.join('、')}</p>}
                </div>
              ))}
            </details>
          )}
          {result.warnings?.length > 0 && (
            <details>
              <summary>数据与资产库告警（{result.warnings.length}）</summary>
              <ul>{result.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
            </details>
          )}
        </div>
      )}
      {job.status === 'completed' && isBusiness && (
        <div className="job-result">
          <div className="summary-grid">
            <div><span className="muted tiny">业绩</span><b>{result.filled?.projects ?? 0}</b></div>
            <div><span className="muted tiny">证照</span><b>{result.filled?.licenses ?? 0}</b></div>
            <div><span className="muted tiny">待补</span><b>{result.placeholders?.length ?? 0}</b></div>
            <div><span className="muted tiny">告警</span><b>{result.warnings?.length ?? 0}</b></div>
          </div>
          <p className="muted">主体信息：{result.filled?.entity ? '已填充' : '缺失'} · 负责人 {result.filled?.leaders ?? 0} 人 · 财务年度 {result.filled?.finance_years ?? 0} 个 · 已插入图片 {result.inserted_images?.length ?? 0} 张{result.asset_root_used ? ' · 已使用资产图片目录' : ''}</p>
          {result.placeholders?.length > 0 && (
            <details open>
              <summary>需人工补充的材料（{result.placeholders.length}）</summary>
              <ul>{result.placeholders.map((x, i) => <li key={i}>{x}</li>)}</ul>
            </details>
          )}
          {result.confirmations?.length > 0 && (
            <details>
              <summary>需核实事项（{result.confirmations.length}）</summary>
              <ul>{result.confirmations.map((x, i) => <li key={i}>{x}</li>)}</ul>
            </details>
          )}
          {result.warnings?.length > 0 && (
            <details>
              <summary>数据告警（{result.warnings.length}）</summary>
              <ul>{result.warnings.map((x, i) => <li key={i}>{x}</li>)}</ul>
            </details>
          )}
          {result.inserted_images?.length > 0 && (
            <details>
              <summary>自动插入的图片（{result.inserted_images.length}）</summary>
              <ul>{result.inserted_images.map((x, i) => <li key={i}>{x.section}：{x.file}</li>)}</ul>
            </details>
          )}
        </div>
      )}
      {job.status === 'completed' && isCheck && (
        <div className="job-result">
          <div className="summary-grid">
            <div><span className="muted tiny">自动发现</span><b>{checkSummary.total_findings ?? 0}</b></div>
            <div><span className="muted tiny">高风险</span><b>{checkSummary.high ?? 0}</b></div>
            <div><span className="muted tiny">中风险</span><b>{checkSummary.medium ?? 0}</b></div>
            <div><span className="muted tiny">人工核验</span><b>{checkSummary.manual_checks ?? 0}</b></div>
          </div>
          {result.findings?.length > 0 ? (
            <details open>
              <summary>检查发现（{result.findings.length}）</summary>
              <div className="finding-list">
                {result.findings.map((x, i) => (
                  <div className="finding-item" key={x.id || i}>
                    <div className="finding-head">
                      <span className={`severity ${x.severity === '高' ? 'high' : x.severity === '中' ? 'medium' : 'low'}`}>{x.severity}</span>
                      <b>{x.id} {x.title}</b>
                    </div>
                    {x.detail && <p>{x.detail}</p>}
                    {x.action && <p className="muted">整改建议：{x.action}</p>}
                    {x.requirement_ref && <p className="muted tiny">依据：{x.requirement_ref}</p>}
                  </div>
                ))}
              </div>
            </details>
          ) : <p className="muted">没有自动发现项。</p>}
          {result.manual_checks?.length > 0 && (
            <details>
              <summary>人工核验清单（{result.manual_checks.length}）</summary>
              <ul>
                {result.manual_checks.map((x, i) => (
                  <li key={x.id || i}><b>{x.item}</b>{x.point ? `：${x.point}` : ''}{x.where ? `（位置：${x.where}）` : ''}</li>
                ))}
              </ul>
            </details>
          )}
          {result.input_gaps?.length > 0 && (
            <details>
              <summary>输入缺口（{result.input_gaps.length}）</summary>
              <ul>{result.input_gaps.map((x, i) => <li key={i}>{x.item || x}</li>)}</ul>
            </details>
          )}
        </div>
      )}
      {job.status === 'completed' && isAudit && (
        <div className="job-result">
          <div className="summary-grid">
            <div><span className="muted tiny">业绩</span><b>{audit.counts?.projects ?? 0}</b></div>
            <div><span className="muted tiny">人员</span><b>{audit.counts?.personnel ?? 0}</b></div>
            <div><span className="muted tiny">证照</span><b>{audit.counts?.licenses ?? 0}</b></div>
            <div><span className="muted tiny">证书</span><b>{audit.counts?.personnel_certs ?? 0}</b></div>
          </div>
          <p className="muted">
            业绩证据齐全 {audit.project_evidence?.complete ?? 0} / {audit.project_evidence?.total ?? 0} ·
            人员无证书 {audit.personnel?.missing_cert?.length ?? 0} 人 ·
            证照需关注 {audit.licenses?.attention?.length ?? 0} 条 ·
            证书需关注 {audit.certs?.attention?.length ?? 0} 条
          </p>
          {audit.project_evidence?.missing?.length > 0 && (
            <details open>
              <summary>业绩证据待补（{audit.project_evidence.missing.length}）</summary>
              <ul>{audit.project_evidence.missing.map((x, i) => <li key={i}>{x.project_id} {x.name}：缺 {(x.missing || []).join('、')}</li>)}</ul>
            </details>
          )}
          {audit.personnel?.missing_cert?.length > 0 && (
            <details>
              <summary>无证书记录人员（{audit.personnel.missing_cert.length}）</summary>
              <p>{audit.personnel.missing_cert.join('、')}</p>
            </details>
          )}
          {audit.licenses?.attention?.length > 0 && (
            <details>
              <summary>资质证照需关注（{audit.licenses.attention.length}）</summary>
              <ul>{audit.licenses.attention.map((x, i) => <li key={i}>{x.name}：{x.reason}（有效期 {x.valid_to || '未填'}）</li>)}</ul>
            </details>
          )}
          {audit.certs?.attention?.length > 0 && (
            <details>
              <summary>人员证书需关注（{audit.certs.attention.length}）</summary>
              <ul>{audit.certs.attention.map((x, i) => <li key={i}>{x.name} / {x.cert}：{x.reason}（有效期 {x.valid_to || '未填'}）</li>)}</ul>
            </details>
          )}
          {audit.orphan_evidence?.length > 0 && (
            <details><summary>孤儿证据（{audit.orphan_evidence.length}）</summary><ul>{audit.orphan_evidence.map((x, i) => <li key={i}>{x.project_id || '空'} {x.name}</li>)}</ul></details>
          )}
        </div>
      )}
      {job.status === 'completed' && result.kind === 'parse' && result.input_gaps?.length > 0 && (
        <div className="job-result">
          <details>
            <summary>输入缺口（{result.input_gaps.length}）</summary>
            <ul>{result.input_gaps.map((x, i) => <li key={i}>{x.item || x}</li>)}</ul>
          </details>
        </div>
      )}
    </section>
  )
}

function JobHistory({ jobs, currentId, onSelect }) {
  if (!jobs?.length) return null
  return (
    <section className="card job-history">
      <h3>最近任务</h3>
      <div className="job-history-list">
        {jobs.slice(0, 12).map(j => (
          <button key={j.id} className={`job-history-row ${j.id === currentId ? 'active' : ''}`}
                  onClick={() => onSelect(j.id)}>
            <span>{JOB_LABEL[j.type] || j.type}</span>
            <span className={`badge ${j.status}`}>{JOB_STATUS[j.status] || j.status}</span>
            <span className="muted tiny">{new Date(j.created_at).toLocaleString()}</span>
          </button>
        ))}
      </div>
    </section>
  )
}

function ProjectDetail({ token, projectId, onBack, onRefreshMe, onReview }) {
  const [project, setProject] = useState(null)
  const [job, setJob] = useState(null)
  const [latestDraft, setLatestDraft] = useState(null)
  const [recentJobs, setRecentJobs] = useState([])
  const [error, setError] = useState('')
  const [busyKind, setBusyKind] = useState('')
  const [pkg, setPkg] = useState('')
  const [savingPkg, setSavingPkg] = useState(false)
  const fileInputs = useRef({})

  async function loadProject(silent = false) {
    if (!silent) setProject(p => p || null)
    try {
      const p = await api(`/api/projects/${projectId}`, { token })
      setProject(p)
      setPkg(p.package || '')
      if (p.latest_job) {
        try {
          const full = await api(`/api/jobs/${p.latest_job.id}`, { token })
          setJob(full)
        } catch {
          setJob(p.latest_job)
        }
      }
      try {
        setLatestDraft(await api(`/api/projects/${projectId}/draft`, { token }))
      } catch {
        setLatestDraft(null)
      }
      try {
        const jd = await api(`/api/projects/${projectId}/jobs`, { token })
        setRecentJobs(jd.jobs || [])
      } catch {
        setRecentJobs([])
      }
      setError('')
    } catch (e) {
      setError(e.message)
    }
  }
  useEffect(() => { loadProject() }, [projectId, token])

  useEffect(() => {
    if (!job || !['queued', 'running'].includes(job.status)) return
    let stopped = false
    let timer = null
    async function poll() {
      try {
        const j = await api(`/api/jobs/${job.id}`, { token })
        if (stopped) return
        setJob(j)
        if (j.status === 'completed' || j.status === 'failed') {
          await loadProject(true)
          onRefreshMe?.()
        } else {
          timer = setTimeout(poll, 1200)
        }
      } catch (e) {
        if (!stopped) setError(e.message)
      }
    }
    timer = setTimeout(poll, 600)
    return () => { stopped = true; if (timer) clearTimeout(timer) }
  }, [job?.id, job?.status, token, projectId])

  async function upload(kind, file) {
    if (!file) return
    setBusyKind(kind)
    setError('')
    try {
      const form = new FormData()
      form.append('kind', kind)
      form.append('file', file)
      await api(`/api/projects/${projectId}/files`, { method: 'POST', token, form })
      await loadProject()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusyKind('')
    }
  }

  async function savePackage() {
    setSavingPkg(true)
    try {
      await api(`/api/projects/${projectId}`, { method: 'PATCH', token, body: { package: pkg } })
      await loadProject()
    } catch (e) {
      setError(e.message)
    } finally {
      setSavingPkg(false)
    }
  }

  async function start(kind) {
    setError('')
    try {
      const endpoints = {
        parse: 'parse',
        generate_technical: 'generate-technical',
        asset_audit: 'asset-audit',
        fill_business: 'fill-business',
        check_bid: 'check',
      }
      const endpoint = endpoints[kind]
      if (!endpoint) return
      const data = await api(`/api/projects/${projectId}/${endpoint}`, { method: 'POST', token })
      setJob({ id: data.job_id, type: kind, status: 'queued', progress: 0, message: '排队中' })
    } catch (e) {
      setError(e.message)
    }
  }

  async function download(jobId, filename) {
    try {
      const res = await fetch(`/api/jobs/${jobId}/download`, { headers: { Authorization: `Bearer ${token}` } })
      if (!res.ok) throw new Error(`下载失败：HTTP ${res.status}`)
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename || '下载文件'
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (e) {
      setError(e.message)
    }
  }

  async function selectJob(id) {
    try {
      setJob(await api(`/api/jobs/${id}`, { token }))
    } catch (e) {
      setError(e.message)
    }
  }

  if (!project) return <main className="page"><p className="muted">加载项目…</p></main>

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <button className="link" onClick={onBack}>← 返回项目列表</button>
          <h2>{project.name}</h2>
          <p className="muted">{project.description || '技术文件与规范应答'}</p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {latestDraft && (
        <div className="review-banner">
          <div>
            <b>已有复核草稿</b>
            <span className="muted tiny"> 已通过 {latestDraft.summary.approved} / {latestDraft.summary.total} 项</span>
          </div>
          <button className="primary" onClick={() => onReview(latestDraft.id)}>进入人工复核</button>
        </div>
      )}
      <div className="grid-2">
        <section className="card">
          <div className="row-between"><h3>项目文件</h3><span className="muted tiny">上传即覆盖同类型文件</span></div>
          <div className="file-list">
            {FILE_KINDS.map(fk => {
              const f = project.files?.[fk.kind]
              return (
                <div className="file-row" key={fk.kind}>
                  <div className="file-info">
                    <div className="file-kind">{fk.label}</div>
                    <div className="muted tiny">{f ? `${f.original_name} · ${fmtSize(f.size)}` : fk.hint}</div>
                  </div>
                  <input
                    ref={el => fileInputs.current[fk.kind] = el}
                    type="file"
                    accept={fk.accept}
                    style={{ display: 'none' }}
                    onChange={e => { upload(fk.kind, e.target.files?.[0]); e.target.value = '' }}
                  />
                  <button className="ghost" disabled={busyKind === fk.kind}
                          onClick={() => fileInputs.current[fk.kind]?.click()}>
                    {busyKind === fk.kind ? '上传中…' : f ? '重新上传' : '上传'}
                  </button>
                </div>
              )
            })}
          </div>
          <div className="pkg-row">
            <label>分标/包<input value={pkg} onChange={e => setPkg(e.target.value)} placeholder="LOT-001/2" /></label>
            <button className="ghost" onClick={savePackage} disabled={savingPkg}>{savingPkg ? '保存中…' : '保存'}</button>
          </div>
          <div className="actions">
            <button className="ghost" onClick={() => start('asset_audit')}>资产库审计</button>
            <button className="ghost" onClick={() => start('parse')}>解析采购文件</button>
            <button className="ghost" onClick={() => start('fill_business')}>生成商务标</button>
            <button className="ghost" onClick={() => start('check_bid')}>标书检查</button>
            <button className="primary" onClick={() => start('generate_technical')}>生成技术应答（大模型）</button>
          </div>
          <p className="hint">资产库审计需上传 assets.db；生成商务标需采购文件 + 资产库（可选资产图片 ZIP）；标书检查需上传商务/技术投标文件；技术标生成需采购文件 + 技术规范书 + 资产库。模型在“模型配置”页设置。</p>
        </section>
        <div className="stack">
          <section className="card">
            <JobPanel job={job} token={token} onDownload={download} onReview={onReview} error="" />
          </section>
          <JobHistory jobs={recentJobs} currentId={job?.id} onSelect={selectJob} />
        </div>
      </div>
    </main>
  )
}

function ModelView({ token, onRefreshMe }) {
  const [state, setState] = useState(null)
  const [providers, setProviders] = useState([])
  const [providerId, setProviderId] = useState('custom')
  const [source, setSource] = useState('platform')
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [sessionId, setSessionId] = useState('')
  const [customHeaders, setCustomHeaders] = useState('')
  const [temperature, setTemperature] = useState(0.2)
  const [maxTokens, setMaxTokens] = useState(6000)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [busy, setBusy] = useState(false)

  async function load() {
    try {
      const [s, pd] = await Promise.all([
        api('/api/me/model', { token }),
        api('/api/model-providers', { token }),
      ])
      const list = pd.providers || []
      setProviders(list)
      setState(s)
      setSource(s.source === 'user' ? 'user' : 'platform')
      setProviderId(s.provider || inferProviderId(s.base_url || '', list))
      setBaseUrl(s.base_url || '')
      setModel(s.model || '')
      setSessionId(s.source === 'user' ? (s.session_id || '') : '')
      setCustomHeaders(headersToText(s.custom_headers || {}))
      setTemperature(s.temperature ?? 0.2)
      setMaxTokens(s.max_tokens ?? 6000)
      setApiKey('')
    } catch (e) {
      setError(e.message)
    }
  }
  useEffect(() => { load() }, [token])

  const currentProvider = providers.find(p => p.id === providerId) || null

  function chooseProvider(id) {
    setProviderId(id)
    const p = providers.find(x => x.id === id)
    if (p && p.id !== 'custom') {
      setBaseUrl(p.base_url || '')
      setModel((p.models && p.models[0]) || '')
    }
  }

  async function save(e) {
    e.preventDefault()
    setBusy(true); setError(''); setSaved('')
    try {
      let body
      if (source === 'platform') {
        body = { source: 'platform' }
      } else {
        body = {
          source: 'user', base_url: baseUrl, model,
          temperature: Number(temperature), max_tokens: Number(maxTokens),
          session_id: sessionId.trim(), custom_headers: textToHeaders(customHeaders),
        }
        if (apiKey.trim()) body.api_key = apiKey.trim()
      }
      const s = await api('/api/me/model', { method: 'PUT', token, body })
      setState(s)
      setProviderId(s.provider || inferProviderId(s.base_url || '', providers))
      setSessionId(s.source === 'user' ? (s.session_id || '') : '')
      setCustomHeaders(headersToText(s.custom_headers || {}))
      setApiKey('')
      setSaved('已保存。下一次生成将使用该配置。')
      onRefreshMe?.()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="page narrow">
      <div className="page-head"><div><h2>模型配置</h2><p className="muted">支持平台统一模型和用户自有模型。选择服务商后自动填 Base URL 和默认模型，只需要填写 API Key；Key 加密存储。</p></div></div>
      {state && (
        <p className="muted">当前生效：<b>{state.source === 'user' ? '自有模型' : state.source === 'platform' ? '平台模型' : '未配置'}</b>
          {state.model ? ` · ${state.model}` : ''}{state.has_api_key ? ' · 已配置 Key' : ''}</p>
      )}
      <form className="card stack" onSubmit={save}>
        <div className="mode-tabs">
          <button type="button" className={source === 'platform' ? 'active' : ''} onClick={() => setSource('platform')}>使用平台模型</button>
          <button type="button" className={source === 'user' ? 'active' : ''} onClick={() => setSource('user')}>使用我的 API Key</button>
        </div>
        {source === 'platform' ? (
          <p className="muted">{state?.platform_configured ? '平台已配置默认模型。' : '平台尚未配置默认模型；请使用自有 API Key。'}</p>
        ) : (
          <>
            <label>服务商
              <select value={providerId} onChange={e => chooseProvider(e.target.value)}>
                {providers.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
            <p className="hint">
              {providerId === 'custom' ? '手动填写 Base URL 和模型名称。' : '选择服务商后自动填入 Base URL 和默认模型，只需要填写 API Key。'}
              {currentProvider?.key_url && (
                <> · <a href={currentProvider.key_url} target="_blank" rel="noreferrer">获取 API Key</a></>
              )}
            </p>
            <label>API Base URL<input value={baseUrl} onChange={e => setBaseUrl(e.target.value)} placeholder="https://api.deepseek.com" required /></label>
            <label>模型名称<input list="platform-model-presets" value={model} onChange={e => setModel(e.target.value)} placeholder="deepseek-flash" required /></label>
            <datalist id="platform-model-presets">
              {(currentProvider?.models || []).map(m => <option key={m} value={m} />)}
            </datalist>
            <label>API Key<input type="password" value={apiKey} onChange={e => setApiKey(e.target.value)} placeholder={state?.source === 'user' && state?.has_api_key ? '留空则保持已保存的 Key' : '本地服务可留空'} /></label>
            {providerId === 'opencodego' && (
              <p className="hint">OpenCode Go 请求需要带 <code>x-opencode-session</code> 会话头；Session ID 留空时，每次生成任务会自动生成一个 <code>ses_…</code> 并稳定复用于该任务的多次模型调用。</p>
            )}
            <label>Session ID<input value={sessionId} onChange={e => setSessionId(e.target.value)} placeholder="留空：OpenCode Go 自动生成 ses_…" /></label>
            <label>自定义请求头（每行一个 Name: Value）
              <textarea rows={3} value={customHeaders} onChange={e => setCustomHeaders(e.target.value)} placeholder={'X-Tenant: demo\nX-Trace: bidagent'} />
            </label>
            <p className="hint">自定义请求头会随该模型的 Chat / 图片请求发送；请勿在这里重复填写 API Key。</p>
            <div className="row-2">
              <label>Temperature<input type="number" step="0.1" min="0" max="2" value={temperature} onChange={e => setTemperature(e.target.value)} /></label>
              <label>Max Tokens<input type="number" min="256" max="32000" value={maxTokens} onChange={e => setMaxTokens(e.target.value)} /></label>
            </div>
          </>
        )}
        {error && <div className="error">{error}</div>}
        {saved && <div className="success">{saved}</div>}
        <button className="primary" disabled={busy}>{busy ? '保存中…' : '保存配置'}</button>
      </form>
    </main>
  )
}

function AdminView({ token }) {
  const [users, setUsers] = useState([])
  const [invites, setInvites] = useState([])
  const [maxUses, setMaxUses] = useState(1)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [newCode, setNewCode] = useState('')
  const [quotas, setQuotas] = useState({})

  async function load() {
    try {
      const [u, i] = await Promise.all([
        api('/api/admin/users', { token }),
        api('/api/admin/invites', { token }),
      ])
      setUsers(u.users || [])
      setInvites(i.invites || [])
    } catch (e) {
      setError(e.message)
    }
  }
  useEffect(() => { load() }, [token])

  async function createInvite(e) {
    e.preventDefault()
    setError('')
    try {
      const inv = await api('/api/admin/invites', { method: 'POST', token, body: { max_uses: Number(maxUses), note } })
      setNewCode(inv.code)
      setNote('')
      await load()
    } catch (e) {
      setError(e.message)
    }
  }

  async function saveQuota(u) {
    try {
      await api(`/api/admin/users/${u.id}`, { method: 'PATCH', token, body: { quota_generations: Number(quotas[u.id] ?? u.quota_generations) } })
      await load()
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <main className="page">
      <div className="page-head"><div><h2>管理</h2><p className="muted">邀请码、用户和生成配额。</p></div></div>
      {error && <div className="error">{error}</div>}
      <div className="grid-2">
        <section className="card">
          <h3>生成邀请码</h3>
          <form className="stack" onSubmit={createInvite}>
            <label>可用次数<input type="number" min="1" max="10000" value={maxUses} onChange={e => setMaxUses(e.target.value)} /></label>
            <label>备注<input value={note} onChange={e => setNote(e.target.value)} placeholder="例如：某团队" /></label>
            <button className="primary">生成</button>
          </form>
          {newCode && <div className="success">新邀请码：<b>{newCode}</b></div>}
          <div className="invite-list">
            {invites.map(inv => (
              <div key={inv.code} className="invite-row">
                <div><b>{inv.code}</b><div className="muted tiny">{inv.note || '无备注'} · {inv.used_count}/{inv.max_uses} 次</div></div>
                <span className={`badge ${inv.active ? 'completed' : 'failed'}`}>{inv.active ? '有效' : '停用'}</span>
              </div>
            ))}
          </div>
        </section>
        <section className="card">
          <div className="row-between"><h3>用户与额度</h3><button className="ghost" onClick={load}>刷新</button></div>
          <div className="user-list">
            {users.map(u => (
              <div className="user-row" key={u.id}>
                <div>
                  <b>{u.name || u.email}</b>
                  <div className="muted tiny">{u.email} · {u.role} · 已用 {u.used_generations}</div>
                </div>
                <div className="row-2 compact">
                  <input type="number" min="0" value={quotas[u.id] ?? u.quota_generations}
                         onChange={e => setQuotas({ ...quotas, [u.id]: e.target.value })} />
                  <button className="ghost" onClick={() => saveQuota(u)}>保存</button>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </main>
  )
}

function StyleView({ token, onRefreshMe }) {
  const [data, setData] = useState({ samples: [], profile: null, model_configured: false })
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const fileRef = useRef(null)

  async function load() {
    setLoading(true)
    try {
      setData(await api('/api/me/style', { token }))
      setError('')
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { load() }, [token])

  async function upload(e) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setBusy('upload'); setError(''); setNotice('')
    try {
      const form = new FormData()
      form.append('file', file)
      await api('/api/me/style/samples', { method: 'POST', token, form })
      setNotice('样本已上传。点击“学习历史标书风格”生成风格档案。')
      await load()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  async function learn() {
    setBusy('learn'); setError(''); setNotice('')
    try {
      const res = await api('/api/me/style/learn', { method: 'POST', token })
      setData(d => ({ ...d, profile: res.profile, samples: res.samples || d.samples }))
      setNotice(res.profile?.source === 'llm' ? '风格档案已由大模型学习完成。' : '已生成本地规则画像（未配置模型或大模型调用失败；消耗的额度会自动退回）。')
      onRefreshMe?.()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  async function clearAll() {
    if (!window.confirm('确定清空所有风格样本和风格档案？')) return
    setBusy('clear'); setError(''); setNotice('')
    try {
      await api('/api/me/style', { method: 'DELETE', token })
      setData({ samples: [], profile: null, model_configured: data.model_configured })
      setNotice('已清空。')
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  const fields = [
    ['tone', '整体语气'],
    ['structure_preferences', '结构偏好'],
    ['paragraph_patterns', '段落展开'],
    ['common_expressions', '常用表达'],
    ['opening_patterns', '开头模式'],
    ['avoid', '应避免'],
    ['style_rules', '写作规则'],
  ]

  function renderValue(v) {
    if (Array.isArray(v)) {
      if (v.length === 0) return <span className="muted">（无）</span>
      return <ul>{v.map((x, i) => <li key={i}>{String(x)}</li>)}</ul>
    }
    return <p>{v ? String(v) : '—'}</p>
  }

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h2>历史技术标书风格学习</h2>
          <p className="muted">上传公司历史技术标，学习章节结构、段落节奏、表达方式和写作规则；后续生成技术应答时自动应用。</p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {notice && <div className="success">{notice}</div>}
      <div className="grid-2">
        <section className="card">
          <div className="row-between"><h3>风格样本</h3><span className="muted tiny">只支持 .docx</span></div>
          <div className="style-upload">
            <button className="primary" disabled={!!busy} onClick={() => fileRef.current?.click()}>
              {busy === 'upload' ? '上传中…' : '上传历史技术标'}
            </button>
            <input ref={fileRef} type="file" accept=".docx" style={{ display: 'none' }} onChange={upload} />
            <button className="ghost" disabled={!data.samples.length || !!busy} onClick={learn}>
              {busy === 'learn' ? '大模型学习中…' : '学习历史标书风格'}
            </button>
            <button className="ghost" disabled={!data.samples.length || !!busy} onClick={clearAll}>清空</button>
          </div>
          {!data.model_configured && (
            <p className="hint">当前账号未配置大模型 Key，未接入平台默认模型：点击学习时会退化成本地规则画像。建议先在“模型配置”页配置模型。</p>
          )}
          <div className="sample-list">
            {loading ? <p className="muted">加载中…</p> : data.samples.length === 0 ? (
              <p className="muted">还没有样本。可上传历史投标的技术标书。</p>
            ) : data.samples.map(s => (
              <div className="sample-row" key={s.id}>
                <div>
                  <b>{s.original_name}</b>
                  <div className="muted tiny">{fmtSize(s.size)} · {s.created_at}</div>
                </div>
              </div>
            ))}
          </div>
          <p className="hint">风格学习只提取写作风格，不把历史标书作为新项目的业绩或事实依据。样本中的具体项目、客户、人员、金额不会被复制到新标。使用大模型学习会消耗 1 次生成额度；未配置模型时退化成本地规则画像，不消耗额度。</p>
        </section>
        <section className="card">
          <div className="row-between"><h3>当前风格档案</h3>{data.profile && <span className={`badge ${data.profile.source === 'llm' ? 'completed' : ''}`}>{data.profile.source === 'llm' ? '大模型学习' : '本地规则'}</span>}</div>
          {!data.profile ? <p className="muted">还没有风格档案。上传样本后点击“学习历史标书风格”。</p> : (
            <div className="profile">
              {fields.map(([key, label]) => (
                <div className="profile-row" key={key}>
                  <div className="profile-label">{label}</div>
                  <div className="profile-value">{renderValue(data.profile[key])}</div>
                </div>
              ))}
              {data.profile.updated_at && <p className="muted tiny">更新时间：{data.profile.updated_at} · 样本数：{data.profile.sample_count ?? data.samples.length}</p>}
            </div>
          )}
        </section>
      </div>
    </main>
  )
}

function ReviewItemCard({ item, token, onUpdated }) {
  const [content, setContent] = useState(item.content || '')
  const [citations, setCitations] = useState((item.citations || []).join('、'))
  const [comment, setComment] = useState(item.comment || '')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    setContent(item.content || '')
    setCitations((item.citations || []).join('、'))
    setComment(item.comment || '')
  }, [item.id, item.updated_at])

  const title = item.kind === 'narrative' || item.kind === 'clause'
    ? `${item.key} ${item.title}`.trim()
    : item.title

  function citationList() {
    return citations.split(/[,，、\s]+/).map(x => x.trim()).filter(Boolean)
  }

  async function patch(status) {
    setBusy(status || 'save'); setError('')
    try {
      const body = { comment }
      const changed = content !== (item.content || '') ||
        (item.kind !== 'narrative' && citations !== (item.citations || []).join('、'))
      if (changed || status) {
        body.content = content
        if (item.kind !== 'narrative') body.citations = citationList()
      }
      if (status) body.status = status
      const res = await api(`/api/draft-items/${item.id}`, { method: 'PATCH', token, body })
      onUpdated(res.draft)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="review-item">
      <div className="review-head">
        <div>
          <div className="review-title">{title}</div>
          <div className="muted tiny">{item.kind === 'narrative' ? '大模型正文' : item.kind === 'clause' ? '技术规范逐条应答' : '技术评分点应答'}</div>
        </div>
        <span className={`badge ${item.status}`}>{item.status === 'approved' ? '已通过' : item.status === 'rejected' ? '已驳回' : '待复核'}</span>
      </div>
      {item.requirement && <div className="requirement"><span className="muted tiny">规范要求：</span>{item.requirement}</div>}
      <textarea rows={item.kind === 'narrative' ? 6 : 4} value={content} onChange={e => setContent(e.target.value)} />
      {item.kind !== 'narrative' && (
        <label className="tiny">规范引用（用逗号分隔）<input value={citations} onChange={e => setCitations(e.target.value)} placeholder="2.1、2.2" /></label>
      )}
      <label className="tiny">复核备注<input value={comment} onChange={e => setComment(e.target.value)} placeholder="可选：说明修改或疑问" /></label>
      {error && <div className="error">{error}</div>}
      <div className="review-actions">
        <button className="ghost" disabled={!!busy} onClick={() => patch()}>{busy === 'save' ? '保存中…' : '保存'}</button>
        <button className="primary" disabled={!!busy} onClick={() => patch('approved')}>{busy === 'approved' ? '通过中…' : '通过'}</button>
        <button className="ghost danger" disabled={!!busy} onClick={() => patch('rejected')}>{busy === 'rejected' ? '驳回中…' : '驳回'}</button>
      </div>
    </div>
  )
}

function ReviewView({ token, projectId, initialDraftId, onBack, onRefreshMe }) {
  const [draft, setDraft] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [loading, setLoading] = useState(true)

  async function loadDraft() {
    setLoading(true)
    try {
      const url = initialDraftId ? `/api/drafts/${initialDraftId}` : `/api/projects/${projectId}/draft`
      const d = await api(url, { token })
      setDraft(d)
      setError('')
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { loadDraft() }, [token, projectId, initialDraftId])

  async function approveAll() {
    setBusy('approve'); setError('')
    try {
      const d = await api(`/api/drafts/${draft.id}/approve-all`, { method: 'POST', token })
      setDraft(d)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  async function exportDraft() {
    setBusy('export'); setError('')
    try {
      const res = await api(`/api/drafts/${draft.id}/export`, { method: 'POST', token })
      setDraft(res.draft)
      if (res.download_url) await download(res.download_url)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  async function download(url) {
    const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) throw new Error(`下载失败：HTTP ${res.status}`)
    const blob = await res.blob()
    const u = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = u
    a.download = '技术文件（复核版）.docx'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(u)
  }

  const summary = draft?.summary || { total: 5, pending: 0, approved: 0, rejected: 0 }
  const allApproved = summary.total > 0 && summary.approved === summary.total
  const groups = [
    { kind: 'narrative', label: '2.3～2.6 大模型正文' },
    { kind: 'clause', label: '技术规范逐条应答' },
    { kind: 'scoring', label: '技术评分点应答' },
  ]

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <button className="link" onClick={onBack}>← 返回项目</button>
          <h2>人工复核工作台</h2>
          <p className="muted">逐项核对大模型生成的技术应答；修改正文或引用会自动变为“待复核”。全部通过后才能导出复核版。</p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {loading ? <p className="muted">加载中…</p> : !draft ? (
        <div className="card"><p className="muted">还没有复核草稿。请先在项目页点击“生成技术应答（大模型）”。</p></div>
      ) : (
        <>
          <section className="card review-overview">
            <div className="summary-grid">
              <div><span className="muted tiny">总项</span><b>{summary.total}</b></div>
              <div><span className="muted tiny">待复核</span><b>{summary.pending}</b></div>
              <div><span className="muted tiny">已通过</span><b>{summary.approved}</b></div>
              <div><span className="muted tiny">已驳回</span><b>{summary.rejected}</b></div>
            </div>
            <div className="actions">
              <button className="ghost" disabled={busy === 'approve' || !summary.total} onClick={approveAll}>
                {busy === 'approve' ? '处理中…' : '全部通过'}
              </button>
              <button className="primary" disabled={!allApproved || busy === 'export'} onClick={exportDraft}>
                {busy === 'export' ? '导出中…' : '导出复核版技术文件'}
              </button>
              {draft.download_url && (
                <button className="ghost" onClick={() => download(draft.download_url)}>下载已复核版</button>
              )}
            </div>
            <p className="hint">“全部通过”只需一次点击，但建议逐项检查后再用。导出会把复核后的 2.3～2.6、2.7 评分点应答和附件A重新组装成技术文件。</p>
          </section>
          {groups.map(g => {
            const items = draft.items.filter(i => i.kind === g.kind)
            if (!items.length) return null
            return (
              <section key={g.kind} className="review-group">
                <h3>{g.label} <span className="muted tiny">（{items.length}）</span></h3>
                {items.map(item => (
                  <ReviewItemCard key={item.id} item={item} token={token}
                                  onUpdated={(d) => { setDraft(d); onRefreshMe?.() }} />
                ))}
              </section>
            )
          })}
        </>
      )}
    </main>
  )
}

export default function App() {
  const [token, setToken] = useState(() => localStorage.getItem('bidagent_token') || '')
  const [user, setUser] = useState(null)
  const [view, setView] = useState('projects')
  const [projectId, setProjectId] = useState(null)
  const [reviewDraftId, setReviewDraftId] = useState(null)
  const [boot, setBoot] = useState(true)

  async function refreshMe() {
    if (!token) return
    try {
      const data = await api('/api/me', { token })
      setUser(data.user)
      localStorage.setItem('bidagent_user', JSON.stringify(data.user))
    } catch {
      logout()
    }
  }

  useEffect(() => {
    if (!token) { setBoot(false); return }
    refreshMe().finally(() => setBoot(false))
  }, [token])

  function login(tok, u) {
    localStorage.setItem('bidagent_token', tok)
    setToken(tok)
    setUser(u)
    setView('projects')
  }

  function logout() {
    localStorage.removeItem('bidagent_token')
    localStorage.removeItem('bidagent_user')
    setToken('')
    setUser(null)
    setView('projects')
    setProjectId(null)
    setReviewDraftId(null)
  }

  if (boot) return <div className="splash">加载中…</div>
  if (!token || !user) return <AuthView onLogin={login} />

  return (
    <div className="app-shell">
      <TopBar user={user} view={view} setView={(v) => { setView(v); setReviewDraftId(null); if (v === 'projects') setProjectId(null) }} onLogout={logout} />
      {view === 'projects' && <ProjectsView token={token} onOpen={(id) => { setProjectId(id); setReviewDraftId(null); setView('project') }} />}
      {view === 'project' && projectId && (
        <ProjectDetail token={token} projectId={projectId}
                       onBack={() => { setView('projects'); setProjectId(null); refreshMe() }}
                       onReview={(draftId) => { setReviewDraftId(draftId); setView('review') }}
                       onRefreshMe={refreshMe} />
      )}
      {view === 'review' && projectId && (
        <ReviewView token={token} projectId={projectId} initialDraftId={reviewDraftId}
                    onBack={() => setView('project')} onRefreshMe={refreshMe} />
      )}
      {view === 'style' && <StyleView token={token} onRefreshMe={refreshMe} />}
      {view === 'model' && <ModelView token={token} onRefreshMe={refreshMe} />}
      {view === 'admin' && user.role === 'admin' && <AdminView token={token} />}
    </div>
  )
}
