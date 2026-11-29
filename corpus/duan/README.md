# 端朝社区共创正典库 (`corpus/duan`)

本目录存放所有通过 `simple-graph` 冲突门禁并合入主线的 **端朝（Duan Dynasty）** 社区共创章节。
所有内容均受仓库根目录 [LICENSE-CONTENT](../../LICENSE-CONTENT)（**CC BY-NC-SA 4.0**）保护。

## 目录规范

- `stories/`：社区作者与 Agent 提交合并的正式共创连载/中短篇（按作品或时间线组织，文件均使用 `.md`）。

## 必填 Frontmatter 结构

```yaml
---
work_id: jp_duan_xxx_unique_id
title: 章节或作品标题
author: 作者署名
era: 端朝
era_phase: 端中        # 端初 | 端中 | 端中后期 | 端末 | 东西端分裂期
year_hint: 端历一四二年 # 选填，用于细粒度时序排列
characters:
  - 原创角色名
locations:
  - 天启城
license: CC-BY-NC-SA-4.0
ai_disclosure: human-authored
---
```
