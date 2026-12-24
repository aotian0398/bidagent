# BidAgent 产品化方案（桌面版 exe v0.7.1 + 私有化平台版 0.3.1）

> 平台版已开始实现，见 [platform/README.md](platform/README.md)：FastAPI + React、邀请制/配额、平台/用户模型 Key、大模型按技术规范生成技术应答。本文档保留桌面版产品化方案。

## 1. 最终形态

Windows 桌面程序，双击运行，提供：

1. **大模型配置页**：先选服务商（DeepSeek、Kimi、智谱 GLM、通义千问、OpenAI、Gemini、OpenRouter、Groq、本地 Ollama 或自定义），自动填 Base URL 和默认模型；填 API Key 后可测试连接、保存配置；可选图片模型。
2. **项目页**：选择招标公告、采购文件、技术规范书（可选）、商务/技术投标文件、资产库、资产目录（图片）；显示当前包信息。
3. **对话页**：自然语言说“帮我做包2的商务文件”“帮我做技术文件”“检查一下技术标”，agent 调用本地工具并返回文件/结论。
4. **输出**：商务文件初稿、技术文件初稿、检查报告、响应清单、填充报告；全部落本地目录。
5. **资产图片识别**：本地 RapidOCR + 可选大模型视觉分类，按内容判断证照/报告/业绩图片应放入的章节。
6. **标书预览编辑器**：读取 Word 目录形成树形导航；选中文字可 AI 扩写/缩写/改写/优化/文字成表，文字生图，插入图片/表格/图表；导出 Word 时保留原格式。

原则：工具负责确定性计算和 Word 生成，LLM 负责理解意图、组织信息、解释结果；不把关键表单和校验交给模型自由发挥。

## 2. 技术栈（已确认并实现）

- Python 3.12
- 界面：Tkinter + **TkWebUI**（现代 Web 风格主题；分标/包选择器用 `DataTable` 搜索/筛选/分页）
- 打包：PyInstaller one-dir（`build_exe.ps1` / `.bat`）
- LLM 接口：默认 **OpenAI 兼容** 的 `/v1/chat/completions`，支持自定义 Base URL。
  - 可覆盖 DeepSeek、通义千问兼容模式、OpenAI、内部网关等；
  - 使用 tool calling；不支持 tools 的模型自动退回本地意图路由/按钮操作。
- 本地文件：JSON 配置、SQLite 资产库、docx/xlsx 输出。
- 网络：只有用户主动对话/使用 AI 编辑/开启图片视觉识别时调用所配置的 LLM；默认只发送路径/结构化摘要、工具结果和用户问题；编辑时发送选中的文字和要求；视觉识别时发送图片；不发送原始标书全文。

实现模块：`run_gui.py`、`bidagent/gui.py`、`agent.py`、`llm.py`、`service.py`、`appconfig.py`、`bizfill.py`、`techfill.py`、`asset_search.py`、`docedit.py`、`editor_ai.py`、`chartgen.py`。

## 3. Agent 工具边界

| 工具 | 输入 | 输出 | 说明 |
|---|---|---|---|
| `parse_procurement` | 采购公告/采购文件 | requirements.json/md | 确定性解析，固定抽取源码 |
| `check_bid` | requirements + 商务/技术 + 资产库 | findings/report | 规则检查，不允许 LLM 编造 |
| `fill_business` | requirements + 资产库 + 资产目录 | 商务文件 docx + 报告 | 表单填充 + 图片插入，带待补标记 |
| `fill_technical` | requirements + 资产库 + 资产目录 + 已接入的技术规范书 | 技术文件 docx + 报告 | 业绩/团队/简历/评分支撑框架；2.3～2.6 段落按规范书生成 |
| `asset_audit` | 资产库 | 缺口清单 | 业绩/人员/证照 |
| `get_status` | 当前项目配置 | 路径/解析状态/输入缺口 | 给对话上下文用 |
| （后续）`list_assets` | 类型/关键词 | 资产条目 | 按需检索 |
| （后续）`draft_technical_narrative` | 技术规范书/历史标书 | 技术方案正文 | 当前只生成框架和待补提示 |

本地工具返回值必须带来源：采购文件条款、资产库字段、文件名；找不到就返回缺失，不补写事实。

## 4. 对话流程示例

用户：`我投 LOT-001 包2，先帮我做商务文件。`

Agent：
1. 调 `parse_procurement`（若还没解析）→ 提示“需求一览表/技术规范书缺，专用资格和技术方案部分不能自动覆盖”；
2. 调 `get_status` 确认包信息和资产目录；
3. 询问缺失信息（如果资产库主体信息/资产目录不全）；
4. 调 `fill_business` → 返回 docx + 填充报告 + 自动插入图片清单；
5. 告诉用户：已填充哪些、还有多少待补、财务数据校验提示（需先改资产库）；
6. 用户说“按审计报告改财务数据/补图片”，再调 `assets import` / `fill_business` 重生成；
7. 用户说“做技术文件”，调 `fill_technical`，返回团队、简历、业绩和技术评分支撑框架。

## 5. 配置与安全

- 配置文件 `llm.json` 保存 base_url/model/api_key；Windows 下 api_key 用 DPAPI 加密（仅当前用户可解密），不写入日志。源码模式下在 `bid-agent/config/`，exe 模式下在 `%LOCALAPPDATA%\BidAgent\`。
- 不默认发送完整标书原文给 LLM：解析后的结构化摘要 + 用户当前问题优先；需要时由用户明确允许发送某段文本。
- 不清空/不覆盖用户选择的原始招标文件。
- 输出目录固定到项目目录，docx 文件名带“自动生成/初稿”避免误提交。
- 可保留操作日志（不含 API key、完整价格）。

## 6. 打包与发布

```text
bid-agent/
  run_gui.py           # Tkinter 入口
  bidagent/            # 现有核心模块
  rules/
  assets/              # 模板（不放真实资产库）
  build_exe.ps1 / .bat # PyInstaller 命令
```

- PyInstaller 打包，`--onedir --windowed --name BidAgent`；
- 运行时数据目录（用户选择的项目/资产库）放在 exe 外部，升级不覆盖；
- 首次启动引导：配置 LLM、选择/新建资产库、选择采购文件；
- 发布前跑：`python -m unittest discover -s tests`；用样例项目走一遍“解析→填充→检查”。

## 7. 分阶段

| 阶段 | 内容 | 状态 |
|---|---|---|
| 1 | parse/check/资产库/商务文件填充 CLI | 已完成 |
| 2 | Tkinter 配置页 + 项目页 + 对话页 + Agent tool loop | 已完成 |
| 3 | PyInstaller 打包为 exe | 已完成（`dist/BidAgent/BidAgent.exe`，冒烟自检通过）；首次启动向导可后续补 |
| 4 | 技术文件初稿、技术规范书接入与2.3～2.6段落自动填写、资产目录图片自动插入、TkWebUI 界面 | 已完成（技术方案可按规范书生成初稿；业绩证据图片归属仍待补） |
| 5 | 报价辅助、多用户/模板库 | 后续 |

## 8. 已确认的产品决策

1. 界面：Tkinter 桌面版；
2. LLM 接口：OpenAI 兼容，用户自己配置 Base URL / API Key / Model；
3. 发送范围：允许把必要的文本片段/摘要发给用户配置的 LLM；默认不发送原始标书全文；
4. 打包方式：PyInstaller one-dir。

## 9. 后续可做

- 用真实供应商接口回归 tool calling（不同厂商的返回结构/参数差异）；
- 首次启动向导、内置空白资产库初始化；
- 技术方案正文已支持按第四章技术规范书生成2.3～2.6；后续可接历史技术标书风格、评分点扩写和大模型润色；
- 按项目名称把业绩合同/发票/验真图片自动归属到对应业绩；
- 报价辅助、多用户。
