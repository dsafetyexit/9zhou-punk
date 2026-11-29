# `9zhou-punk` 技术细节说明 (`TECHNICAL_DETAIL.md`)

本文档详细介绍 `9zhou-punk` 的双层隔离架构、`simple-graph` 冲突与合规门禁引擎、Agent 懒加载共创协议、双系统 CLI 参考、目录结构以及 CI 工作流。高层理念与快速概览请见 [README.md](README.md)。

---

## 一、双层隔离架构与数据流

为遵守“思想与表达二分法”并彻底杜绝已发表商业作品原文泄露或被间接改写，仓库将外部考据、基线约束与社区原创严格隔离：

```text
  [本地私有目录: ../local_corpus/duan/]   (位于 Git 仓库外，用户自备合法文本)
                  │
                  ▼  scripts/sg.py ingest-external (原子化事实抽取 + 去表达索引 + 不可逆指纹)
                  │
  ┌───────────────┴──────────────────────────────────────────────────────────┐
  │ Layer 0: graph/baseline/jiuzhou_core/ & graph/baseline/duan/             │
  │   - world_rules.yaml        (宏观公设与端朝制度规则)                      │
  │   - reserved_entities.yaml  (原著私有角色禁碰表 & 公开可用地名/势力)     │
  │   - canonical_events.yaml   (粗粒度历史事件与阶段时间锁)                 │
  │   - atomic_facts.yaml       (不可改写的原子化人物/史实约束节点)           │
  │   - extracted_index.json    (可选：从本地已发表文本抽出的非表达索引)     │
  └───────────────┬──────────────────────────────────────────────────────────┘
                  │
  ┌───────────────┴──────────────────────────────────────────────────────────┐
  │ Layer 1: corpus/duan/                                                    │
  │   - stories/<story_id>/CHxx_<slug>.md   (社区原创共创正文 CC BY-NC-SA)   │
  │   - stories/<story_id>/_story_lore.md   (单篇局部设定，下划线开头自动跳过) │
  │   - stories/<story_id>/_outline.md      (单篇卷纲/细纲，下划线开头自动跳过)│
  └───────────────┬──────────────────────────────────────────────────────────┘
                  │
                  ▼  scripts/sg.py build-graph  ──▶  graph/compiled/world_graph.json
                  │
                  ▼  scripts/sg.py check <draft.md> [--strict]  (PR CI Gate)
```

---

## 二、Layer 0 端朝基线统计

当前编译图谱 `graph/compiled/world_graph.json` 包含 **307 个基线节点**：

| 基线类别 | 当前规模 | 约束语义 |
| :--- | ---: | :--- |
| `forbid_use` 保留角色 | 53 名 | 原著私有角色，严禁在社区原创剧情中直接出场 |
| `background_fact_only` 历史先祖/帝王 | 59 名 | 仅限“史载/先祖/追忆”等历史语境忠实提及，禁止跨代复活 |
| `open_canon` 公开底盘（地标/势力/称号） | 60 项 | 可自由作为故事舞台或历史背景引用 |
| `atomic_fact` 原子化不可改写事实 | 78 条 | 锁定人物关键出身、关系与既定结局，拦截“秘史/野史”间接篡改 |
| `canonical_event` 阶段历史大事件 | 17 桩 | 绑定 `era_phase` 顺序锁，禁止早期章节提及未来历史事件 |
| `world_rule` 宏观与端朝制度规则 | 21 条 | 约束朝代基本制度与九州共设常识 |

---

## 三、七项自动冲突与合规 Gate 机制

`scripts/sg.py check <draft.md> [--strict]` 对每一篇社区草稿执行以下 7 项检查：

| 门禁代码 | 检查维度 | 默认 / `--strict` 行为 |
| :--- | :--- | :--- |
| `FRONTMATTER_AND_SCHEMA` | 元数据与协议校验 | 缺失 `work_id` / `era_phase` / `CC-BY-NC-SA-4.0` 等必填字段即阻断 |
| `INDIRECT_CANON_RETCON` | 零原文原子化史实防篡改 | 拦截借“史载/旧档/野史”对既定历史或私有角色生平的间接改写 |
| `RESERVED_ENTITY_USE` | 原著私有角色直接同人拦截 | `forbid_use` 出场即报错；历史先祖非史载语境出场默认告警、`--strict` 阻断 |
| `TIMELINE_ANACHRONISM` | 跨期历史事件穿越检查 | 当前 `era_phase` 早于事件允许阶段且命中未来关键词即阻断 |
| `WORLD_STATE_CONFLICT` | 规则冲突与已定生死锁 | 违背核心规则或复活已合入 Layer 1 的阵亡/毁灭实体即阻断 |
| `FACTION_CONSISTENCY` | 阵营与角色声明一致性 | 校验 Frontmatter 声明人物/地名与正文实际涉及实体的一致性 |
| `COPYRIGHT_EXCERPT_LEAK` | 外部原文指纹防抄录 | 传入本地 `external_fingerprints.json` 时阻断原文片段抄录泄露 |

此外，在 `--strict` 模式下，正文若与外部索引自动识别的 `external_candidate_entity`（候选专名）碰撞，也会从 `WARNING` 升级为 `FAIL`（`EXTERNAL_CANDIDATE_COLLISION`），提醒作者更换全新原创人名。

---

## 四、Agent 工作流规范与懒加载机制

完整规则定义见 [AGENTS.md](AGENTS.md) 与 [graph/lore_index.md](graph/lore_index.md)。

1. **强制懒加载纪律（Lazy-Load SOP）**：
   - 严禁在开写前全量读取 `world_graph.json` 或 `extracted_index.json`，避免上下文污染与冗余 token 消耗；
   - 按轮次调用 `scripts/sg.py context --list-phases`、`--phase <era_phase>` 与 `--check-names <名字1,名字2>` 抽取最小可用设定片段。
2. **两种创作模式**：
   - **模式一（Lazy-Load 5 轮交互引导模式）**：固定 `N = 5` 轮、每轮 `4+1`（4 个方案 + 1 个自定义）。第 1 轮选时间与并发大事件；第 2 轮选题材与情感基调；第 3 轮选起点与第一男主 6 维初始设定（注明“仅限于写第一章”）；第 4 轮选第一女主 6 维初始设定、双人关系并跑 `--check-names`；第 5 轮定第一章引子，确认后输出 **`第一章创作之后解锁大纲模式`** 并直接成章。
   - **模式二（直接自定义模式）**：按 [AGENTS.md](AGENTS.md) 中的纯占位符 YAML 模板提交完整设想，Agent 一步运行 `--phase` 与 `--check-names` 预检并写入 `_story_lore.md` 后直接成章。
3. **防同质化与零例文洁净基线**：
   - 仓库不预置示例故事与样板角色，防止 Agent 对人物姓名、职业与剧情套路产生锚点效应；
   - 第 3、4 轮提供的 4 组候选人物身份与第 5 轮的 4 组开局冲突须覆盖不同社会阶层与行当。
4. **单章规范、精简回复与章末 `3+1+1+1` 闭环**：
   - 单章正文目标 **`3,000` 汉字**（建议 `2,800 ~ 3,500` 字），严禁网游数值黑话；
   - **正文写入 `.md` 并通过 `check --strict` 与 `build-graph` 后，对话回复只交落盘路径与校验回执、`120 ~ 200` 字剧情摘要、大纲诊断提示及章末 `3+1+1+1` 六项抉择，不在对话中复读全文**；
   - 六项抉择包含：`1` 慢火推进、`2` 整段推进、`3` 偏离亮色转折/恋爱互动情节、`4` 多视角回溯/平行切面、`5` 大纲推演模式（写入 `_outline.md`）、`6` 设定模式（更新 `_story_lore.md`）。凡以下划线 `_` 开头的局部设定与大纲文件，会被 `build-graph` 与 CI 自动跳过。

---

## 五、环境依赖与完整 CLI 命令参考

- **Python 版本**：`Python 3.10+`
- **依赖包**：`networkx`、`pyyaml`、`requests`

```bash
pip install networkx pyyaml requests
```

### Linux / macOS / WSL（`bash`）

```bash
cd 9zhou-punk

# 1. 运行全部单元测试（27 项）
python3 -m unittest discover -s tests -v

# 2. 构建并编译双层世界知识图谱 (Layer 0 + Layer 1)
python3 scripts/sg.py build-graph

# 3. 对草稿执行 7 项合规门禁校验（严格模式：0 错误 0 警告才放行）
python3 scripts/sg.py check corpus/duan/stories/<story_id>/CH01_<slug>.md --strict

# 4. 查询图谱统计或检索实体保留状态
python3 scripts/sg.py inspect --stats
python3 scripts/sg.py inspect --entity 牧云笙

# 5. 按需懒加载单阶段上下文与起名零碰撞预检
python3 scripts/sg.py context --list-phases
python3 scripts/sg.py context --phase 端中
python3 scripts/sg.py context --check-names <第一男主,第一女主>

# 6. 运行零原文防改写与试水全链路验证脚本
python3 scripts/verify_zero_rawtext_gate.py
python3 scripts/run_duan_pilot.py
```

### Windows（PowerShell）

如使用虚拟环境请先激活，或将命令中的 `python` 替换为对应解释器路径：

```powershell
cd 9zhou-punk

python -m unittest discover -s tests -v
python scripts/sg.py build-graph
python scripts/sg.py check corpus/duan/stories/<story_id>/CH01_<slug>.md --strict
python scripts/sg.py inspect --stats
python scripts/sg.py inspect --entity 牧云笙
python scripts/sg.py context --list-phases
python scripts/sg.py context --phase 端中
python scripts/sg.py context --check-names <第一男主,第一女主>
python scripts/verify_zero_rawtext_gate.py
python scripts/run_duan_pilot.py
```

---

## 六、仓库目录结构

```text
9zhou-punk/
├── .github/
│   ├── PULL_REQUEST_TEMPLATE.md       # PR 提交自检清单
│   └── workflows/canon-gate.yml       # 自动单测 + build-graph + 门禁验证 CI
├── corpus/
│   └── duan/
│       ├── README.md                  # 端朝语料库目录与 Frontmatter 规范
│       └── stories/                   # 社区共创故事目录（按 <story_id>/ 组织）
├── graph/
│   ├── lore_index.md                  # Agent 懒加载 CLI 入口与 YAML 导航表
│   ├── baseline/
│   │   ├── jiuzhou_core/              # 九州跨朝代底层公设与核心实体
│   │   └── duan/                      # 端朝规则、时间锁、保留名单、原子事实与去表达索引
│   └── compiled/
│       └── world_graph.json           # 由 sg.py build-graph 编译生成的可查询世界图谱
├── src/simple_graph/
│   ├── atomizer.py                    # 规则化原子事实抽取与间接改写比对
│   ├── checker.py                     # 7 项冲突与合规校验核心引擎
│   ├── chunker.py                     # 章节切片与 YAML Frontmatter 解析
│   ├── cli.py                         # scripts/sg.py 子命令实现
│   ├── extractor.py                   # 外部文本去表达索引与不可逆指纹生成器
│   ├── graph_store.py                 # Layer 0 + Layer 1 图谱存储与版权安全守卫
│   └── schema.py                      # 节点/边/错误码常量定义
├── scripts/
│   ├── sg.py                          # CLI 总入口
│   ├── fetch_open_lore.py             # CC BY-SA 公开百科抓取脚本（阻断受限命名空间）
│   ├── run_duan_pilot.py              # 端朝端到端 12 场景门禁自测脚本
│   └── verify_zero_rawtext_gate.py    # 仅依赖单文件 world_graph.json 的零原文防改写证明
├── tests/                             # 单元测试与 CLI 集成测试套件
├── AGENTS.md
├── CONTRIBUTING.md
├── DISCLAIMER.md
├── LICENSE-CODE
├── LICENSE-CONTENT
├── README.md
└── TECHNICAL_DETAIL.md
```

---

## 七、仓库外本地原文与公开考据接入

1. **本地已发表原文隔离**：如果你在本地合法持有端朝已发表小说或设定集，请放在**Git 仓库之外**的同级目录 `../local_corpus/duan/`。运行 `ingest-external` 后，工具链只会把不含原文的去表达索引写入 `graph/baseline/duan/extracted_index.json`，而不可逆文本指纹表则保存在仓库外的 `../local_corpus/duan/external_fingerprints.json`：

```bash
# Linux / macOS / WSL
python3 scripts/sg.py ingest-external \
  --input ../local_corpus/duan \
  --out-index graph/baseline/duan/extracted_index.json \
  --out-fingerprints ../local_corpus/duan/external_fingerprints.json
```

```powershell
# Windows PowerShell
python scripts/sg.py ingest-external `
  --input ..\local_corpus\duan `
  --out-index graph\baseline\duan\extracted_index.json `
  --out-fingerprints ..\local_corpus\duan\external_fingerprints.json
```

2. **公开百科抓取边界**：`scripts/fetch_open_lore.py` 仅抓取明确开放共享协议（如 CC BY-SA）的公开考据页面到仓库外目录，且硬编码拦截 `原文:基础设定/*` 等受限命名空间，禁止未授权转载或再加工。

---

## 八、YAML Frontmatter 规范与 GitHub Actions CI

1. **章节 Frontmatter 最小规范**：新建章节 `corpus/duan/stories/<story_id>/CH01_<slug>.md` 顶部须含完整 YAML Frontmatter：

```yaml
---
work_id: jp_duan_<story_id>_ch01
title: 第一章 <章节标题>
author: <作者署名或共创标注>
era: 端朝
era_phase: <端初 | 端中 | 端中后期 | 端末 | 东西端分裂期>
year_hint: <选填，如历史参考年号>
characters:
  - <原创角色名>
locations:
  - <公开或原创地点>
license: CC-BY-NC-SA-4.0
ai_disclosure: <human-authored | human-edited-ai | ai-assisted>
---
```

2. **自动 CI 校验**：每次向 `main` 发起 Pull Request 或 Push，[.github/workflows/canon-gate.yml](.github/workflows/canon-gate.yml) 会自动执行 `unittest`、`scripts/sg.py build-graph`、`scripts/verify_zero_rawtext_gate.py`，并对 `corpus/duan/` 下所有非下划线 `.md` 正文逐一运行 `scripts/sg.py check`（在零社区正文的洁净基线状态下同样正常通过）。
