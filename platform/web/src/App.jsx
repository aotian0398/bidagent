import { useEffect, useMemo, useRef, useState } from 'react'

const FILE_KINDS = [
  { kind: 'procurement', label: '采购文件', accept: '.docx', hint: '采购文件 .docx' },
  { kind: 'announcement', label: '采购公告', accept: '.docx', hint: '采购公告 .docx（可选）' },
  { kind: 'tech_spec', label: '技术规范书', accept: '.docx,.doc', hint: '技术规范书 .docx / .doc' },
  { kind: 'asset_db', label: '资产库 DB', accept: '.db,.sqlite,.sqlite3', hint: 'assets.db' },
]

const JOB_LABEL = { parse: '解析', generate_technical: '生成技术文件' }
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

function fmtSize(n) {
  if (!n) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1048576).toFixed(1)} MB`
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
        <button className={view === 'projects' || view === 'project' ? 'active' : ''} onClick={() => setView('projects')}>项目</button>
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

function JobPanel({ job, token, onDownload, error }) {
  if (!job) return <div className="muted">还没有运行任务。</div>
  const result = job.result || {}
  const llm = result.llm_content || {}
  const narrative = llm.narrative || {}
  return (
    <section className="card job-card">
      <div className="row-between">
        <div>
          <h3>{JOB_LABEL[job.type] || job.type}</h3>
          <div className={`badge ${job.status}`}>{JOB_STATUS[job.status] || job.status}</div>
        </div>
        {job.status === 'completed' && job.type === 'generate_technical' && (
          <button className="primary" onClick={() => onDownload(job.id)}>下载技术文件</button>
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
      {job.status === 'completed' && result.kind === 'generate_technical' && (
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
    </section>
  )
}

function ProjectDetail({ token, projectId, onBack, onRefreshMe }) {
  const [project, setProject] = useState(null)
  const [job, setJob] = useState(null)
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
      const endpoint = kind === 'parse' ? 'parse' : 'generate-technical'
      const data = await api(`/api/projects/${projectId}/${endpoint}`, { method: 'POST', token })
      setJob({ id: data.job_id, type: kind, status: 'queued', progress: 0, message: '排队中' })
    } catch (e) {
      setError(e.message)
    }
  }

  async function download(jobId) {
    try {
      const res = await fetch(`/api/jobs/${jobId}/download`, { headers: { Authorization: `Bearer ${token}` } })
      if (!res.ok) throw new Error(`下载失败：HTTP ${res.status}`)
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = '技术文件（自动生成）.docx'
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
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
            <button className="ghost" onClick={() => start('parse')}>解析采购文件 + 技术规范书</button>
            <button className="primary" onClick={() => start('generate_technical')}>生成技术应答（大模型）</button>
          </div>
          <p className="hint">生成前需上传采购文件、技术规范书、资产库 DB，并填写分标/包。模型在“模型配置”页设置。</p>
        </section>
        <section className="card">
          <JobPanel job={job} token={token} onDownload={download} error="" />
        </section>
      </div>
    </main>
  )
}

function ModelView({ token, onRefreshMe }) {
  const [state, setState] = useState(null)
  const [source, setSource] = useState('platform')
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [temperature, setTemperature] = useState(0.2)
  const [maxTokens, setMaxTokens] = useState(6000)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [busy, setBusy] = useState(false)

  async function load() {
    try {
      const s = await api('/api/me/model', { token })
      setState(s)
      setSource(s.source === 'user' ? 'user' : 'platform')
      setBaseUrl(s.base_url || '')
      setModel(s.model || '')
      setTemperature(s.temperature ?? 0.2)
      setMaxTokens(s.max_tokens ?? 6000)
      setApiKey('')
    } catch (e) {
      setError(e.message)
    }
  }
  useEffect(() => { load() }, [token])

  async function save(e) {
    e.preventDefault()
    setBusy(true); setError(''); setSaved('')
    try {
      let body
      if (source === 'platform') {
        body = { source: 'platform' }
      } else {
        body = { source: 'user', base_url: baseUrl, model, temperature: Number(temperature), max_tokens: Number(maxTokens) }
        if (apiKey.trim()) body.api_key = apiKey.trim()
      }
      const s = await api('/api/me/model', { method: 'PUT', token, body })
      setState(s)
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
      <div className="page-head"><div><h2>模型配置</h2><p className="muted">支持平台统一模型和用户自有 OpenAI 兼容接口。API Key 加密存储。</p></div></div>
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
            <label>API Base URL<input value={baseUrl} onChange={e => setBaseUrl(e.target.value)} placeholder="https://api.openai.com/v1 / https://api.deepseek.com" required /></label>
            <label>模型名称<input value={model} onChange={e => setModel(e.target.value)} placeholder="deepseek-chat / qwen-plus / gpt-4o-mini" required /></label>
            <label>API Key<input type="password" value={apiKey} onChange={e => setApiKey(e.target.value)} placeholder={state?.source === 'user' && state?.has_api_key ? '留空则保持已保存的 Key' : '本地服务可留空'} /></label>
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

export default function App() {
  const [token, setToken] = useState(() => localStorage.getItem('bidagent_token') || '')
  const [user, setUser] = useState(null)
  const [view, setView] = useState('projects')
  const [projectId, setProjectId] = useState(null)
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
  }

  if (boot) return <div className="splash">加载中…</div>
  if (!token || !user) return <AuthView onLogin={login} />

  return (
    <div className="app-shell">
      <TopBar user={user} view={view} setView={(v) => { setView(v); if (v === 'projects') setProjectId(null) }} onLogout={logout} />
      {view === 'projects' && <ProjectsView token={token} onOpen={(id) => { setProjectId(id); setView('project') }} />}
      {view === 'project' && projectId && (
        <ProjectDetail token={token} projectId={projectId}
                       onBack={() => { setView('projects'); setProjectId(null); refreshMe() }}
                       onRefreshMe={refreshMe} />
      )}
      {view === 'model' && <ModelView token={token} onRefreshMe={refreshMe} />}
      {view === 'admin' && user.role === 'admin' && <AdminView token={token} />}
    </div>
  )
}
