# BidAgent Platform（私有化/内网平台版）

面向投标团队的 Web 平台：用户上传采购文件、技术规范书、资产库后，由大模型根据规范书生成技术应答，并由本地规则/代码校验引用、覆盖范围和资产事实。

当前是 **MVP（0.1.0）**，适合私有化/内网试点，不是公网 SaaS 的最终形态。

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
- React Web 工作台；
- Swagger/OpenAPI 文档：`/docs`。

## 技术架构

- 后端：FastAPI + SQLite + 线程池异步任务；
- 前端：React 19 + Vite；
- 文档：复用仓库根目录 `bidagent/` 的 Word/Excel/资产库/检查器代码；
- 模型：OpenAI 兼容 `/chat/completions`。每次生成按 3 类任务调用模型：
  1. 2.3～2.6 叙事段落；
  2. 技术规范逐条应答（按 12 条一批）；
  3. 技术评分点应答；
- 任务与数据按用户隔离，文件保存在 `data/projects/<project_id>/`；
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
$env:BIDAGENT_PLATFORM_LLM_MODEL = "deepseek-chat"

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
- **使用我的 API Key**：填写 Base URL、模型名称、API Key。平台使用 `BIDAGENT_SECRET_KEY` 对 Key 做对称加密；接口不会返回 Key 明文。

## 平台 API 概览

- `POST /api/auth/register`：邀请码注册；
- `POST /api/auth/login`：登录；
- `GET/PUT /api/me/model`：查看/配置模型；
- `GET/POST /api/projects`：项目列表/新建；
- `GET/PATCH/DELETE /api/projects/{id}`：项目详情/修改/删除；
- `POST /api/projects/{id}/files`：上传 `kind=procurement|announcement|tech_spec|asset_db`；
- `POST /api/projects/{id}/parse`：解析采购文件/技术规范书；
- `POST /api/projects/{id}/generate-technical`：大模型生成技术应答；
- `GET /api/jobs/{job_id}`：任务状态与完整结果；
- `GET /api/jobs/{job_id}/download`：下载生成的 Word；
- `POST/GET /api/admin/invites`：管理员邀请码；
- `GET /api/admin/users`、`PATCH /api/admin/users/{id}`：管理员用户/配额。

完整接口见 `/docs`。

## 任务与配额

- 生成一次技术文件消耗 1 次生成配额；管理员可在后台调整用户额度；
- 任务在线程池中运行，进度写入 `jobs` 表；服务重启时未完成任务会标记为失败；
- 生成失败时，当前实现不自动退回配额（模型调用可能已发生）；管理员可在后台补配额；
- 解析任务不消耗生成配额。

## 当前限制

- 只支持“上传 assets.db”作为资产库来源，尚未做租户级共享资产库和资产目录图片上传；
- 技术文件中的业绩/团队/简历仍由确定性代码生成，大模型只负责 2.3～2.6、2.7 应答和附件A逐条应答；
- 没有大模型正文的逐条数字/事实审计，只校验引用章节是否存在和条款是否覆盖；需要人工复核；
- 没有在线支付、发票、邮件通知、审计日志、对象存储和分布式任务队列；
- 没有多组织/团队成员权限，当前按单个注册用户隔离数据；
- 生成正文可能复述规范书，后续可加入“历史标书风格/评分点扩写/证据引用”提示策略；
- 未做速率限制和防暴力破解；对外服务前必须加网关限流、HTTPS 和日志审计。

## 测试

```bash
# 核心库测试
cd ../.. && python -m unittest discover -s tests

# 平台 API 测试
cd platform/backend && python -m unittest discover -s tests
```

核心库中依赖私有样例的测试会自动跳过；平台测试使用临时数据库和测试用 Word 文件，不依赖真实标书。
