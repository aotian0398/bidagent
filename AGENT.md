# bid-agent 作业手册（给 AI/agent 用）

> 平台版（FastAPI + React，大模型按技术规范生成技术应答）见 [platform/README.md](platform/README.md)。本手册主要说明桌面版/本地核心库的作业方式。

## 目标

帮助投标团队完成以下工作：

1. 把采购公告/采购文件变成可执行的“响应清单”；
2. 用响应清单检查商务/技术投标文件，列出风险、依据、整改建议和人工核验项；
3. 维护主体/负责人/股东/财务/证照、业绩及证据、人员/证书/经历的团队资产库，让检查器能核验业绩三件套；
4. 根据响应清单 + 资产库生成商务文件初稿，并输出待补材料/待确认事项；
5. 根据响应清单 + 资产库 + 技术规范书生成技术文件初稿（技术偏差表、业绩、团队/简历、技术评分支撑框架；技术规范书存在时自动填写 2.3～2.6 段落）；
6. 在桌面“标书预览”页读取/编辑 Word，按目录导航、插入图片/表格/图表、用大模型改写选中文字并导出 Word（导出保留原格式并标记更新目录域）。

当前版本是**检查、资产库、商务/技术文件初稿与桌面标书编辑器**，不自动生成整本标书、不自动签章、不自动上传。

- 资产图片匹配：文件名 + 本地 OCR + 可选大模型视觉分类；OCR/视觉结果用于判断材料类型和放置章节，但证照号、有效期、印章仍需人工核对原件。
- 桌面编辑器：在“标书预览”页读取 Word，左侧目录树导航，右侧编辑/插入图片表格图表，选中文字可调用大模型扩写/缩写/改写/优化/文字生表/文字生图，导出时保留原格式并更新目录域。涉及人工编辑的内容需提醒复核。

## 标准作业流

1. `parse`：先解析，必须读 `requirements.md` 的“待补充输入”。
   - 如果需求一览表、技术规范书、合同条款缺失，必须在回答中明确指出哪些结论不覆盖。
   - 用户提供了技术规范书时，用 `--tech-spec` 接入；接入后技术规范书缺口会消失，2.3～2.6 可以自动生成。
   - 不要因为文件缺失就自行补写技术要求或专用资格。
2. `check`：再检查。
   - 先看 `findings.json` 的 `summary`，按“高/中/低”汇报。
   - 每个风险必须带：问题、采购文件依据、证据、整改建议。
   - 高风险项放在最前面；不要平均用力。
   - 如果有 `--assets`，还要看“资产库核验”分组；不要把“待核”说成“齐全”，也不要把资产库没收录说成“造假”。
3. 人工核验：把 `manual_checks` 原样交给复核人，不要假装已核验。
4. 报价文件：如果本次没有提供价格文件，明确说“未检查”，不要推断报价合规。
5. 资产库：遇到新业绩/新证书/证照更新，先改 `assets/资产库.xlsx`，再 `assets import` 和 `assets audit`。不要直接改 sqlite。
6. `fill-business`：用户要商务文件初稿时运行。必须把`商务文件-填充报告.md`里的待补、待确认、数据告警、自动插入图片清单一起转述，不要把带【待补充】的 docx 说成成品。
7. `fill-technical`：用户要技术文件初稿时运行。
   - 已接入技术规范书时，2.3～2.6 会按规范书自动生成；必须说明这是依据规范书整理的初稿，仍需逐段复核。
   - 未接入技术规范书时，“对项目的理解/工作规划/质量保证/服务承诺”仍是待补充框架，需要让用户补充规范书或人工补写；不要把初稿说成完整技术方案。

## 命令

在 `bid-agent` 目录下：

```bash
python -m bidagent.cli run \
  --procurement "<采购文件.docx>" \
  --announcement "<采购公告.docx>" \
  --package "<分标编号>/<包号>" \
  --tech-spec "<技术规范书.docx或doc>" \
  --biz "<商务.docx>" --tech "<技术.docx>" \
  --assets "assets/assets.db" \
  --out "out/<批次-包号>"
```

资产库：

```bash
python -m bidagent.cli assets import --excel "assets/资产库.xlsx" --db "assets/assets.db"
python -m bidagent.cli assets audit  --db "assets/assets.db"
```

商务文件初稿：

```bash
python -m bidagent.cli fill-business \
  --requirements "out/<批次-包号>/requirements.json" \
  --assets "assets/assets.db" \
  --asset-root "assets/证照与报告" \
  --out "out/<批次-包号>/business"
```

技术文件初稿：

```bash
python -m bidagent.cli fill-technical \
  --requirements "out/<批次-包号>/requirements.json" \
  --assets "assets/assets.db" \
  --asset-root "assets/证照与报告" \
  --out "out/<批次-包号>/technical"
```

桌面版：

```bash
python run_gui.py
# 无界面初始化自检
python run_gui.py --smoke-test
# 打包 exe
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

## 回答模板（检查任务）

- 结论：自动发现 N 项（高/中/低），另有 M 项人工核验。
- 最高风险（3–5 条，逐条：问题 → 依据 → 建议）。
- 其他问题按商务/技术/跨册/资产库分组。
- 资料缺口和未覆盖范围。
- 建议的整改顺序。
- 如果生成了商务/技术文件：自动填了什么、自动插入了哪些图片、还缺什么、哪些需确认、哪些数据告警。
- 生成技术文件时，必须说清 2.3～2.6 是“按技术规范书自动生成/未接入规范书仍为待补”，并提醒逐段复核。

## 红线

- 不得编造或补写业绩、证书、人员、财务、信用、业主评价；没有证据就列为“缺失/待核”。
- 不得把资产库的“待核”改成“有/有效”；除非团队提供了原件或可核验的官方查询结果。
- 不得把“自动发现高风险”说成“评审必然否决”；只能说“对应某条款、存在否决/扣分风险”。
- 不得修改采购文件/招标公告的内容，不得“优化”掉采购人的否决条款。
- 不得自动签章、自动决定报价、自动上传平台。
- 投标文件、价格、人员信息属于敏感资料：默认本地处理，不擅自外传。

## 修改工具时

- 优先改 `rules/rules.json`，不要硬编码业务关键词。
- 新增/调整检查规则后，至少跑：
  - `python -m unittest discover -s tests -v`
  - 用真实样例跑一次 `run`，对照 `findings.json` 看是否产生误报/漏报。
- 输出字段保持向下兼容：`findings[].id/severity/doc/title/detail/evidence/requirement_ref/action`。
- 扫描图片无法自动判断时，写入 `manual_checks`，不要猜。
