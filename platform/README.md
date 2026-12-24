# BidAgent Platform（私有化/内网平台版）

面向投标团队的 Web 平台：用户上传采购文件、技术规范书、资产库后，由大模型根据规范书生成技术应答，并由本地规则/代码校验引用、覆盖范围和资产事实。

当前是 **MVP（0.3.1）**，适合私有化/内网试点，不是公网 SaaS 的最终形态。

## 已实现

- 邀请制注册、登录、管理员邀请码；
- 每个用户有生成配额，管理员可调整；
- 项目与文件管理：采购文件、采购公告、技术规范书、资产库 DB；
- 平台默认模型（OpenAI 兼容）+ 用户自有 API Key 两种模式；
- 用户 API Key 使用服务端密钥加密存储；
- 异步任务：解析采购文件/技术规范书、生成技术文件；
- 大模型技术应答：
  - 2.3 对项目的理解 / 2.4 工作规划 / 2.5 履约能力与质量保证 / 2.6 服务承诺；
  - 技术规范逐条应答（覆盖规范中有正文的二级章节）；
  - 技术评分点应答；
  - 校验规范章节引用是否存在、条款是否漏项；
- 生成结果打包为 `技术文件（自动生成）.docx`，包含 LLM 正文、评分点应答和“附件A 技术规范逐条应答表”；
- **历史技术标书风格学习**：上传历史技术标（`.docx`），由大模型提取语气、结构、段落展开、常用表达和写作规则，保存为用户级风格档案；后续技术应答自动应用。未配置模型或模型不可用时退化为本地通用规则画像；
- **人工复核工作台**：生成后自动落成复核草稿（2.3～2.6、技术规范逐条应答、评分点应答共 N 项），支持逐项编辑正文/引用/备注、通过或驳回、全部通过；全部通过后可导出“技术文件（复核版）.docx”；
- **资产库审计**：读取已上传的 `assets.db`，检查业绩证据、人员证书、证照有效期和孤儿证据，输出审计报告；
- **标书检查**：上传商务/技术投标文件，运行规则检查，输出检查报告（Word），展示高/中/低风险发现和人工核验清单；
- **生成商务标**：结合采购文件、资产库和可选的资产图片 ZIP，生成商务标初稿及填充报告；
- **最近任务**：项目页保留最近 12 个任务入口，可回看和下载之前生成/检查的结果；
- React Web 工作台（项目、风格学习、模型配置、管理、复核工作台）；
- Swagger/OpenAPI 文档：`/docs`。

## 技术架构

- 后端：FastAPI + SQLite + 线程池异步任务；
- 前端：React 19 + Vite；
- 文档：复用仓库根目录 `bidagent/` 的 Word/Excel/资产库/检查器代码；
- 模型：OpenAI 兼容 `/chat/completions`。每次生成按 3 类任务调用模型：
  1. 2.3～2.6 叙事段落；
  2. 技术规范逐条应答（按 12 条一批）；
  3. 技术评分点应答；
- 任务与数据按用户隔离，项目文件保存在 `data/projects/<project_id>/`，风格样本保存在 `data/users/<user_id>/style/`；
- 生产环境建议在 FastAPI 前加 Nginx/Caddy 做 HTTPS。

## 本地开发

### 1. 后端

```bash
cd platform/backend
python -m pip install -r requirements.txt

# Windows PowerShell 示例
$env:BIDAGENT_DATA_DIR = "..\data"
$env:BIDAGENT_SECRET_KEY = "替换为FernetKey"
$env:BIDAGENT_ADMIN_EMAIL = "admin@example.com"
$env:BIDAGENT_ADMIN_PASSWORD = "change-me-now"
$env:BIDAGENT_PLATFORM_LLM_BASE_URL = "https://api.deepseek.com"
$env:BIDAGENT_PLATFORM_LLM_API_KEY = "你的平台Key"
$env:BIDAGENT_PLATFORM_LLM_MODEL = "deepseek-flash"

uvicorn app.main:app --host 127.0.0.1 --port 8000
```

第一次启动若没有用户，会创建管理员。未设置 `BIDAGENT_ADMIN_PASSWORD` 时会生成随机密码，并写入 `data/bootstrap_admin.txt`。

### 2. 前端

```bash
cd platform/web
pnpm install
pnpm dev
```

打开 http://localhost:5173 。Vite 会把 `/api` 代理到 8000。

### 3. 构建后由后端托管

```bash
cd platform/web
pnpm build
```

后端启动时会自动托管 `platform/web/dist`；此时直接访问 `http://127.0.0.1:8000`。

## Docker 部署

```bash
cd platform
cp .env.example .env
# 编辑 .env：至少替换 BIDAGENT_SECRET_KEY、管理员密码、平台模型配置
docker compose up -d --build
```

访问 `http://服务器IP:8000`。

注意：

- `.env` 不要提交到 Git；
- `BIDAGENT_SECRET_KEY` 必须固定保存，换掉后已保存的用户 API Key 无法解密；
- SQLite 数据在 `platform/data/platform.db`，项目文件在 `platform/data/projects/`，需要纳入备份；
- 容器是 Linux，`.doc` 技术规范书转换依赖本机 Word，**Docker 中请使用 `.docx`**；平台在 Windows 本机运行时可以通过 Word 转换 `.doc`。

## 模型 Key 配置

登录后在“模型配置”页选择：

- **使用平台模型**：使用环境变量 `BIDAGENT_PLATFORM_LLM_*`；
- **使用我的 API Key**：先从“服务商”下拉选择 DeepSeek / Kimi / 智谱 GLM / 通义千问 / OpenAI / Google Gemini / OpenRouter / Groq / 本地 Ollama / OpenCode Go / 自定义，系统会自动填入 Base URL 和默认模型；然后只需要填 API Key（模型名称仍可修改）。平台使用 `BIDAGENT_SECRET_KEY` 对 Key 做对称加密；接口不会返回 Key 明文。
- **OpenCode Go**：Base URL 为 `https://opencode.ai/inference/go/openai/v1`，调用时自动携带 `x-opencode-session` 会话头。页面可填写固定 Session ID；留空时每次技术应答任务自动生成并复用 `ses_…`。平台默认模型可用 `BIDAGENT_PLATFORM_LLM_SESSION_ID` / `BIDAGENT_PLATFORM_LLM_CUSTOM_HEADERS` 配置会话与额外请求头。
- **自定义请求头**：桌面版和平台版模型配置均可填写；平台用户模型的请求头存于 `model_configs.custom_headers_json`，自定义头值会随请求发送，请勿重复放置 API Key。请求头仅接受合法名称 / Latin-1 值，禁止换行注入及 `Host`、`Content-Length` 等传输头。

## 平台 API 概览

- `POST /api/auth/register`：邀请码注册；
- `POST /api/auth/login`：登录；
- `GET /api/model-providers`：服务商预设（Base URL、默认模型、Key 页面）；
- `GET/PUT /api/me/model`：查看/配置模型；
- `GET /api/me/style`、`POST /api/me/style/samples`、`POST /api/me/style/learn`、`DELETE /api/me/style`：
  风格样本、风格学习与清空；
- `GET /api/projects/{id}/draft`：取最新复核草稿；
- `PATCH /api/draft-items/{id}`：保存/通过/驳回某一复核项；
- `POST /api/drafts/{id}/approve-all`、`POST /api/drafts/{id}/export`、`GET /api/drafts/{id}/download`：
  全部通过、导出复核版、下载复核版；
- `GET/POST /api/projects`：项目列表/新建；
- `GET/PATCH/DELETE /api/projects/{id}`：项目详情/修改/删除；
- `POST /api/projects/{id}/files`：上传
  `kind=procurement|announcement|tech_spec|asset_db|asset_zip|bid_business|bid_technical`；
  `asset_zip` 为资产图片/PDF 的 ZIP 包（支持保留子目录，服务端安全解压）；
- `POST /api/projects/{id}/parse`：解析采购文件/技术规范书（技术规范书可选）；
- `POST /api/projects/{id}/asset-audit`：资产库审计任务；
- `POST /api/projects/{id}/fill-business`：生成商务标任务；
- `POST /api/projects/{id}/check`：标书检查任务；
- `POST /api/projects/{id}/generate-technical`：大模型生成技术应答；
- `GET /api/jobs/{job_id}`：任务状态与完整结果；
- `GET /api/jobs/{job_id}/download`：下载任务产物（技术/商务 Word、检查 Word、审计 Markdown）；
- `POST/GET /api/admin/invites`：管理员邀请码；
- `GET /api/admin/users`、`PATCH /api/admin/users/{id}`：管理员用户/配额。

完整接口见 `/docs`。

## 任务与配额

- 生成一次技术文件消耗 1 次生成配额；管理员可在后台调整用户额度；
- 配置了模型时，“学习历史标书风格”调用一次大模型，也消耗 1 次生成配额；未配置模型时用本地规则画像，不消耗额度；
- 任务在线程池中运行，进度写入 `jobs` 表；服务重启时未完成任务会标记为失败；
- 生成失败时，当前实现不自动退回配额（模型调用可能已发生）；管理员可在后台补配额；
- 资产库审计、标书检查、商务标生成、解析任务、复核编辑和复核版导出不消耗生成配额；
- 审计/检查/商务标都是确定性代码任务，不自动调用大模型。

## 当前限制

- 资产库来源仍是上传 `assets.db`，没有租户级共享资产库；资产图片目录当前通过 ZIP 上传，不支持逐文件夹选择；
- 标书检查目前基于桌面版规则检查器，检查报告为 Word；不包含人工评审替代；
- 商务标和资产库审计为确定性生成/检查，尚无“对话式解释每个问题”的交互；
- 技术文件中的业绩/团队/简历仍由确定性代码生成，大模型只负责 2.3～2.6、2.7 应答和附件A逐条应答；
- 没有大模型正文的逐条数字/事实审计，只校验引用章节是否存在和条款是否覆盖；复核工作台提供人工确认，但不能替代对原件的事实核验；
- 风格学习提取的是写作风格；大模型学习可能受样本质量影响，导出前仍建议人工复核；
- 没有在线支付、发票、邮件通知、审计日志、对象存储和分布式任务队列；
- 没有多组织/团队成员权限，当前按单个注册用户隔离数据；
- 生成正文可能复述规范书，后续可进一步加入“评分点扩写/证据片段引用/风格强度控制”；
- 未做速率限制和防暴力破解；对外服务前必须加网关限流、HTTPS 和日志审计。

## 测试

```bash
# 核心库测试
cd ../.. && python -m unittest discover -s tests

# 平台 API 测试
cd platform/backend && python -m unittest discover -s tests
```

核心库中依赖私有样例的测试会自动跳过；平台测试使用临时数据库和测试用 Word 文件，不依赖真实标书。
