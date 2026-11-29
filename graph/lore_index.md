# 九州端朝按需懒加载设定索引 (`graph/lore_index.md`)

> **强制懒加载纪律（Lazy-Load SOP）**：
> 1. 严禁任何 Agent 在开写前全量读取 `world_graph.json` 或 `extracted_index.json`（易污染弱模型上下文且浪费窗口）。
> 2. 创作前必须先看本索引，并严格按当前轮次调用 `scripts/sg.py context` 抽取最小可用设定片段（每次仅加载所需阶段）。
> 3. 本项目**零出版原文分发**，所有基线仅提供规则、禁碰名单、开放地标与原子化历史事实。

---

## 1. 按轮次懒加载 CLI 入口

```bash
# Linux / macOS / WSL
# Round 1（选时间）：列出端朝全部 5 个阶段及各阶段并发历史大事件
python3 scripts/sg.py context --list-phases

# Round 2 ~ 3（选题材/地点/身份）：仅抽取所选阶段的开放地标、开放势力、适用世界规则与禁止穿越词
python3 scripts/sg.py context --phase 端中

# Round 4（选搭档/可发展恋爱对象）或写作前预检：批量核验原创人名零碰撞（返回码 0 为通过）
python3 scripts/sg.py context --check-names <原创角色1,原创角色2>
```

```powershell
# Windows PowerShell（如使用虚拟环境请先激活，或替换为对应 python.exe）
python scripts/sg.py context --list-phases
python scripts/sg.py context --phase 端中
python scripts/sg.py context --check-names <原创角色1,原创角色2>
```

---

## 2. 按需查阅原始 YAML（仅在细扣某项规则/史实时局部读取）

| 索引主题 | 相对路径 | 核心内容 | 懒加载触发时机 |
| :--- | :--- | :--- | :--- |
| 九州宏观底层规则 | `graph/baseline/jiuzhou_core/world_rules.yaml` | 荒墟理论、十二主星、星相学、秘术、六大种族、九大州 | 需要写星相、秘术、异族文化细节时 |
| 九州公共星宿/州域 | `graph/baseline/jiuzhou_core/core_entities.yaml` | 十二主星、三陆九州、六大种族与公设势力 | 需要核对星名、州界、公共组织名称时 |
| 端朝分期与制度规则 | `graph/baseline/duan/world_rules.yaml` | 雪炽原双雄盟约、天启三城制、五公九侯、瀚州八部、后晟、镇平侯苏氏 | 涉及朝堂官制、京城布局或制度常识时 |
| 端朝事件时间锁 | `graph/baseline/duan/canonical_events.yaml` | 17 桩端朝历史大事件及其 `forbid_before_phase_order` | 需要精确核对某桩大事件发生的先后阶段时 |
| 端朝保留实体与开放底盘 | `graph/baseline/duan/reserved_entities.yaml` | 53 名 `forbid_use`、59 名 `background_fact_only`、60 项 `open_canon` | 一般用 `sg.py context --phase` 替代；仅疑难确认时局部检索 |
| 端朝不可改写原子事实 | `graph/baseline/duan/atomic_facts.yaml` | 不可在“史载/旧档”中篡改的人物结局与史实定论 | 需要引用端朝史事、确保不改写正史时 |
| 单篇故事局部设定卡 | `corpus/duan/stories/<story_id>/_story_lore.md` | 第一男主/第一女主初始及迭代设定、配角卡与私有商号器物 | 续写下一章前、或进入`3+1+1+1`【设定模式】更新设定时 |
| 单篇故事大小纲 | `corpus/duan/stories/<story_id>/_outline.md` | 卷级粗纲（`coarse`）与近期分章细纲（`detailed`） | 进入`3+1+1+1`【大纲推演模式】或续写检查大纲覆盖状态时 |
