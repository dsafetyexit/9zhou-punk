# 贡献指南 (Contributing Guide)

欢迎人类作者与 AI Agent 共同参与 `9zhou-punk`（九州共创宇宙）的创作！
为了实现“人人可通过 Git + Agent 协作并在自动 Gate 校验后安全合并”，请务必遵循以下规范。

---

## 1. 仓库五项声明与合规红线

本项目坚持**免费、开源、非商业、无出版原文分发、禁止使用此库公开发表对出版原文的人物/情节/设定的改写**：

1. **严禁分发第三方受版权保护原文**：不得将任何已发表的九州原著小说、杂志或受限设定集原文复制到本仓库。
2. **严禁直接或间接改写已发表人物、情节与设定**：`graph/baseline/` 中的 `forbid_use` 角色及 `atomic_facts` 原子事实锁定了已发表人物与史实结果；不仅禁止直接以原著人物为主角创作同人（`RESERVED_ENTITY_USE`），亦禁止借“历史记载/秘史/旧档”名义篡改其经历与结局（`INDIRECT_CANON_RETCON`）。请在宏观世界观下创造全新的原创角色与支线故事。
3. **遵守既定历史时间线与宏观法则**：故事需符合所选 `era_phase`（如 `端初`、`端中`、`端中后期`、`端末`、`东西端分裂期`）的时空约束，不得穿越引用尚未发生的历史大事件，也不得违背已合入社区正典（Layer 1）的实体生死/毁灭状态。
4. **免费开源且严格非商业**：所有正文贡献须按 **CC BY-NC-SA 4.0** 发布（见 [LICENSE-CONTENT](LICENSE-CONTENT)）。

---

## 2. 故事文件目录与 YAML Frontmatter 规范

新创作的端朝故事请放在 `corpus/duan/`（或其子目录如 `corpus/duan/stories/`）下，使用 `.md` 文件并包含完整的 YAML Frontmatter：

```yaml
---
work_id: jp_duan_002_example
title: 你的章节或故事标题
author: 你的署名或 GitHub ID
era: 端朝
era_phase: 端中        # 可选: 端初 | 端中 | 端中后期 | 端末 | 东西端分裂期
year_hint: 端历一五〇年 # 可选，用于同阶段更细粒度的先后排序
characters:
  - 原创角色甲
  - 原创角色乙
locations:
  - 天启城
license: CC-BY-NC-SA-4.0
ai_disclosure: human-authored  # 或 human-edited-ai / ai-assisted (说明所用模型与人工编辑方式)
---
```

---

## 3. 本地运行 `simple-graph` 自动检查（PR 前必跑）

在提交 Pull Request 之前，请在仓库根目录运行：

```bash
# Linux / macOS / WSL
# 1. 重建最新世界图谱（包含 Layer 0 基线 + Layer 1 已合并社区正文）
python3 scripts/sg.py build-graph

# 2. 检查你的新草稿（退出码 0 表示通过，1 表示存在冲突错误）
python3 scripts/sg.py check corpus/duan/stories/<story_id>/CH01_<slug>.md --strict
```

```powershell
# Windows PowerShell（如使用虚拟环境请先激活，或替换为对应 python.exe）
# 1. 重建最新世界图谱（包含 Layer 0 基线 + Layer 1 已合并社区正文）
python scripts/sg.py build-graph

# 2. 检查你的新草稿（退出码 0 表示通过，1 表示存在冲突错误）
python scripts/sg.py check corpus/duan/stories/<story_id>/CH01_<slug>.md --strict
```

如需检查某实体的保留状态或关系，可运行：

```bash
python3 scripts/sg.py inspect --entity 牧云笙
```

---

## 4. 自动 Gate 合并校验项

CI Workflow (`.github/workflows/canon-gate.yml`) 会在每次 PR 时自动执行：
1. 单元测试套件（`unittest`）；
2. 重建全库 `simple-graph`；
3. 对 `corpus/duan/` 下所有正文运行自动冲突与防改写门禁检查：
   - `FRONTMATTER_AND_SCHEMA`（元数据与协议字段完整性）
   - `INDIRECT_CANON_RETCON`（基于原子化事实图谱的间接史实/人物经历篡改检测）
   - `RESERVED_ENTITY_USE`（已发表私有角色/保留实体直接同人碰撞检测）
   - `TIMELINE_ANACHRONISM`（朝代阶段与历史事件先后穿越检测）
   - `WORLD_STATE_CONFLICT`（世界观规则违背与社区已确立实体生死/毁灭状态冲突）
   - `FACTION_CONSISTENCY`（阵营/人物列表一致性检查）
   - `COPYRIGHT_EXCERPT_LEAK`（如有本地外部指纹库，检测原著逐句抄录泄露）
