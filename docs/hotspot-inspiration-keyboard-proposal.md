# 热点聚合 · 每日灵感 · 键盘效率 · 交互与数据结构提案

> 状态：**已确认；P0 与 P1 已实现，P2 未开始**。本文描述交互、数据与实现分期。
> 现有约束：七个页面、本地优先、无后端账号；同步为可选的加密整包。
> 确认结果：灵感卡放统计下方；灵感库用抽屉；P0 只做手动粘贴、不接内置源；不支持带 token 的私有源；`inspiration_saved` / `inspiration_task` 随加密同步与软删墓碑，缓存表不参与同步与导出。
> P1 落地：内置源全部为官方 API 或站点 RSS（无 HTML 爬取）；默认开启少数派与 Solidot，V2EX 与 Hacker News 可选；后台线程抓取、主线程写库；失败静默沿用缓存。

## 0. 结论摘要

| 决策 | 提案 |
| --- | --- |
| 是否新增第八个导航页 | **不新增**。热点详情与灵感库放在「今日」页的展开区与悬浮抽屉里，保持 Ctrl+1..7 不变 |
| 今日页位置 | 标题与控制卡之间放一张**折叠态约 72px 的「今日灵感」卡**，折叠时 3 条，点开最多 10 条，再点「查看全部」开灵感库 |
| 数据源分层 | L1 内置公开 API/RSS → L2 用户自定义 RSS/API → L3 手动粘贴（仅在用户主动操作时出现）→ 最差显示上次缓存 |
| 抓取范围 | 只取标题、链接、来源、排名、抓取时间；不抓正文、不抓图片、不自动打开外链 |
| 与今日安排的关系 | 「存为灵感」进入灵感库；「今天做一件」生成当天任务，可挂到习惯或场景模板 |
| 同步边界 | 只同步 `inspiration_saved` 与 `inspiration_task`；缓存、源配置、抓取批次**只在本机** |
| 键盘 | 保留现有快捷键；新增 Ctrl+R、F1、Ctrl+Enter、Alt+S/T/O；Enter 提交加输入法组词保护 |
| 失败表现 | 不弹窗、不红点、不无限翻页；状态行显示「离线 · 显示 09:20 缓存」 |

## 1. 目标与非目标

目标：

- 用一张轻量卡片把「外面发生了什么」带进今天，但**不制造信息压力**。
- 看到一条内容可以立刻变成行动：存下来，或今天做一件。
- 抓取失败时安静降级，最差展示上次缓存，不影响打卡、专注、记账。
- 键盘路径完整：不用鼠标也能完成「刷新 → 选一条 → 存/今天做 → 创建」。
- 数据结构与现有 Tag、Template、Habit 对齐，且不破坏 SQLite 字段加密与同步模型。

非目标（本版不做）：

- 不做推荐算法、不做无限流、不做热度曲线、不做正文阅读器。
- 不登录任何第三方账号，不携带 cookie/token/OAuth。
- 不做后台常驻轮询；只在打开今日页、手动刷新或跨天时抓取。
- 不做云端热点服务与运营位。

## 2. 信息架构与页面落点

### 2.1 导航与页面

左侧仍是七页。新增内容的落点：

| 位置 | 内容 |
| --- | --- |
| 今日页顶部 | 「今日灵感」折叠卡（3 条）→ 展开（10 条 + 查看全部） |
| 今日页灵感卡展开区 | 今日已安排的「从灵感来的事」列表（最多 3 条） |
| 灵感库抽屉（QDialog） | 已存灵感：搜索、标签筛选、再次安排、打开链接 |
| 设置页新增卡片 | 「热点与灵感」：源开关、优先级、刷新间隔、缓存大小、手动粘贴入口 |
| 收件箱 | 只展示**今天到期/已过期未完成**的灵感任务，不新增红点 |

抽屉而不是新页面的理由：不破坏 `Ctrl+1..7`，不增加一个需要维护的空状态页面；灵感库是低频检索入口，用宽 760px 的抽屉足够。

### 2.2 今日页结构（自上而下）

```text
今日（标题 + 副标题）
[今日灵感卡]                 ← 新增，折叠 72px
[今日净专注][时间资产][本周支出]
[习惯打卡]
[最近记账][目标储蓄]
```

折叠态显示：`今日灵感` + 3 条标题（单行省略）+ 来源徽标 + `更新于 09:20`（或 `离线 · 缓存`）+ `展开`。
展开态：10 条排名列表，每行 `排名 · 标题 · 来源`，右侧两个轻按钮「存为灵感」「今天做一件」；底部 `查看全部` / `手动粘贴`。

## 3. 关键交互与空状态

### 3.1 今日灵感卡

- 首次进入：先渲染本地缓存（同步读库，不等待网络）；缓存过期才在后台刷新。
- 折叠/展开：点击标题行或按 `Space`（卡片聚焦时）切换；`Esc` 收起。
- 刷新：`Ctrl+R` 或卡片右上角「刷新」；刷新中按钮禁用并显示「正在获取…」，不弹窗。
- 全部源失败但有缓存：列表上方一行小字 `离线 · 显示 11-26 09:20 的缓存`，不改变卡片高度。
- 全部失败且无缓存：`暂时取不到热点，不影响今天` + 「手动粘贴」；不显示错误弹窗。
- 「不无限流」：展开区最多 10 条；灵感库最多 200 条；没有滚动加载更多。

### 3.2 存为灵感

点击后立即写入本地（无需确认弹窗），按钮变为「已存」并禁用；状态栏提示「已存入灵感库」。
若同一链接已存在，提示「这条已经在灵感库里」，不新增重复记录。
已存条目可在灵感库补充备注与标签（备注加密存储）。

### 3.3 今天做一件

打开一个小对话框：

```text
标题（可编辑，默认取热点标题）
挂到：○ 不挂  ○ 习惯（下拉）  ○ 场景模板（下拉）
日期：今天（可改）
[取消] [加入今天]
```

- 保存后写入 `inspiration_task`，今日页展开区出现一条待办，状态栏提示。
- 只允许选一个习惯或一个模板（与现有「单一触发 → 单一动作」保持一致）。
- 完成后在今日页勾选；未完成的过期任务在收件箱「需要处理」中出现，但**不计数、不红点**。

### 3.4 手动粘贴兜底

入口：灵感卡空态、展开区底部、设置页。形式：多行文本框，一行一条，支持两种格式：

```text
标题 | https://example.com/a
只有标题也可以（链接留空）
```

- 提交时做 URL 校验（仅 http/https）；非法行就地标红，不整批失败。
- 空输入时「加入灵感」按钮禁用。
- 手动条目 `tier=3`，不写入 `inspiration_source`，直接生成一个批次。

### 3.5 源配置

设置页「热点与灵感」：

- 内置源列表（名称、层级、开关、最近成功时间）。
- 自定义源：名称 + URL + 类型（RSS / JSON），支持排序与启停。
- 刷新间隔：15 / 30 / 60 分钟（默认 30；0 = 只在手动刷新时抓取）。
- 缓存：显示条数与占用，提供「清空缓存」（不影响已存灵感）。
- 不展示任何 token 输入框；URL 中出现 `user:pass@` 或疑似 token 参数时拒绝保存并说明原因。

### 3.6 空状态清单

| 界面 | 空状态文案 | 主操作 |
| --- | --- | --- |
| 今日灵感卡（无源/无缓存） | 还没有可展示的热点 | 手动粘贴 / 去设置源 |
| 今日灵感卡（抓取失败有缓存） | 离线 · 显示 09:20 的缓存 | 刷新 |
| 灵感库 | 看到想留下的，点「存为灵感」 | 去今日页 |
| 灵感库筛选无结果 | 这个标签下还没有内容 | 清除筛选 |
| 今日任务 | 今天还没有从灵感里挑事情 | 展开热点 |
| 源设置无自定义源 | 只用内置源也能工作 | 添加自定义源 |

## 4. 数据模型

schema 从 v3 升到 **v4**，新增 5 张表。缓存类表只在本机，不参与同步与导出。

### 4.1 表结构草案（SQLite）

```sql
-- 源配置（内置源也落库，便于启停与记录状态）
CREATE TABLE IF NOT EXISTS inspiration_source (
  id            TEXT PRIMARY KEY,
  tier          INTEGER NOT NULL,              -- 1 内置 / 2 自定义
  kind          TEXT NOT NULL,                 -- 'builtin_api' | 'rss'
  name          TEXT NOT NULL,
  url           TEXT,                          -- [enc] 自定义源地址（可能含私有 feed token）
  builtin       INTEGER NOT NULL DEFAULT 0,
  enabled       INTEGER NOT NULL DEFAULT 1,
  sort_order    INTEGER NOT NULL DEFAULT 0,
  options_json  TEXT NOT NULL DEFAULT '{}',    -- json_path / 条目上限等，不含凭据
  last_ok_at    INTEGER,
  last_error    TEXT,                          -- 只存错误码，不存 URL/响应
  last_error_at INTEGER,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  deleted_at    INTEGER
);

-- 每次抓取批次：降级与「上次缓存」判断的依据
CREATE TABLE IF NOT EXISTS inspiration_batch (
  id          TEXT PRIMARY KEY,
  source_id   TEXT,
  tier        INTEGER NOT NULL,
  started_at  INTEGER NOT NULL,
  finished_at INTEGER,
  status      TEXT NOT NULL,                   -- ok / failed
  item_count  INTEGER NOT NULL DEFAULT 0,
  error_code  TEXT
);
CREATE INDEX IF NOT EXISTS idx_batch_source ON inspiration_batch(source_id, finished_at);

-- 缓存条目：只存标题/链接/来源/排名/抓取时间
CREATE TABLE IF NOT EXISTS inspiration_item (
  id          TEXT PRIMARY KEY,
  batch_id    TEXT NOT NULL,
  source_id   TEXT,
  source_name TEXT NOT NULL,
  tier        INTEGER NOT NULL,
  title       TEXT NOT NULL,
  url         TEXT NOT NULL,
  rank        INTEGER NOT NULL,
  fetched_at  INTEGER NOT NULL,
  created_at  INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_item_batch_url ON inspiration_item(batch_id, url);
CREATE INDEX IF NOT EXISTS idx_item_fetched ON inspiration_item(fetched_at);

-- 已存灵感：快照字段保证缓存被清后仍可读；参与同步
CREATE TABLE IF NOT EXISTS inspiration_saved (
  id          TEXT PRIMARY KEY,
  item_id     TEXT,
  title       TEXT NOT NULL,
  url         TEXT NOT NULL,
  source_name TEXT NOT NULL,
  note        TEXT,                            -- [enc]
  tag_ids     TEXT NOT NULL DEFAULT '[]',
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  deleted_at  INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_url
  ON inspiration_saved(url) WHERE deleted_at IS NULL;

-- 今天做一件：参与同步
CREATE TABLE IF NOT EXISTS inspiration_task (
  id          TEXT PRIMARY KEY,
  saved_id    TEXT,
  item_id     TEXT,
  title       TEXT NOT NULL,
  local_date  TEXT NOT NULL,
  habit_id    TEXT,
  template_id TEXT,
  state       TEXT NOT NULL DEFAULT 'pending', -- pending / done / skipped
  note        TEXT,                            -- [enc]
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  deleted_at  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_task_date_state ON inspiration_task(local_date, state);
CREATE INDEX IF NOT EXISTS idx_task_habit ON inspiration_task(habit_id);
```

### 4.2 加密与索引约定

- `inspiration_source.url`、`inspiration_saved.note`、`inspiration_task.note` 用现有 `FieldCipher` 加密，AAD 按「表名|列名|v1」。
- 标题、链接、来源名保持明文：它们是公开内容，需要搜索与直接打开；不把公开信息加密成不可检索。
- 错误只存错误码（`timeout` / `http_500` / `parse_error`），不存 URL、响应体或异常原文。
- 缓存表不设 `deleted_at`：过期直接硬删除，避免同步与导出膨胀。

### 4.3 与现有 Tag / Template / Habit 的关系

| 现对象 | 关系 | 说明 |
| --- | --- | --- |
| `tag` + `tag_ids` | `inspiration_saved.tag_ids` | 与 habit/txn/session 一致，存 JSON 数组；不改 tag 表结构 |
| `template` | `inspiration_task.template_id` | 逻辑外键；「今天做一件」可挂场景模板 |
| `habit` | `inspiration_task.habit_id` | 逻辑外键；与模板二选一 |
| `checkin` | 不自动写入 | 灵感任务完成**不自动打卡**，避免把「看了一条热点」算成习惯完成 |
| `reminder` / 收件箱 | 只读派生 | 过期未完成的 `inspiration_task` 在收件箱聚合展示，不写入 reminder 表 |

### 4.4 导出与同步边界

- 导出：新增 `inspirations_saved.csv`、`inspiration_tasks.csv`；缓存、源配置、批次**不导出**（避免把私有 feed 地址写进明文 ZIP）。
- 同步：把 `inspiration_saved`、`inspiration_task` 加入 `xiangye/sync/tables.py` 的 `SPECS`，按 `updated_at` 合并，软删作为墓碑；缓存与源配置不同步。
- 这样两台设备的「存下来的灵感」与「今天要做的事」一致，但各自可以配置不同的热点源。

## 5. 源配置与刷新 / 缓存 / 降级

### 5.1 分层与优先级

| 层级 | 内容 | 触发 |
| --- | --- | --- |
| L1 | 内置公开 API / RSS（代码内置地址） | 自动 |
| L2 | 用户自定义 RSS / 公开 JSON API | 自动（L1 全部失败后） |
| L3 | 手动粘贴 | 仅用户主动 |
| 缓存 | 最近一次成功批次 | 前三层都失败时 |

- 同一层内多个源并发抓取，单个源失败不影响同层其他源。
- 只要 L1 有任何一条成功，就不再请求 L2（避免重复与额外网络）。
- L2 只使用用户显式启用的源；从不自动发现。
- L3 永远不作为自动兜底，避免把「空」伪装成「有内容」。

### 5.2 刷新时机与线程模型

- 打开今日页：先读缓存渲染；若 `now - newest_fetched_at > 间隔`，后台刷新。
- 手动刷新：`Ctrl+R` 或按钮，忽略间隔。
- 跨天：今日页刷新时一并检查，不额外起定时器。
- 抓取放在 `QThreadPool` 的 `QRunnable` 中，**工作线程不碰 SQLite**；只返回纯数据列表，主线程负责写批次、写条目、刷新卡片。
- 关闭窗口或离开今日页时置取消位；每个源开始前检查，已完成的批次保留。
- 不做后台常驻轮询，不做启动阻塞式抓取。

### 5.3 超时、重试与上限

- 单源连接/读取超时 6 秒；总预算 15 秒。
- 只对超时与 5xx 重试一次（0.5 秒退避），4xx 不重试。
- 响应体上限 512KB；单源最多 50 条；整卡最多 200 条。
- 重定向最多 2 次；只允许 http/https。
- 解析失败按 `parse_error` 记一次，不抛到界面。

### 5.4 缓存与淘汰

- 保留最近 7 天、最多 500 条缓存；超出按 `fetched_at` 从旧到新删除。
- 卡片展示取「最近一次成功批次」；若该批次失败但有旧批次，展示旧批次并标 `离线 · 缓存`。
- 「清空缓存」只删 `inspiration_item` / `inspiration_batch`，不动已存灵感与任务。

### 5.5 错误态文案

| 场景 | 显示 |
| --- | --- |
| 单源失败、其他成功 | 不显示（只在设置页源状态里看到） |
| 全部失败、有缓存 | 离线 · 显示 09:20 的缓存 |
| 全部失败、无缓存 | 暂时取不到热点，不影响今天 |
| 解析失败 | 源设置里标「解析失败」，卡片沿用缓存 |
| 离线/断网 | 同上，不弹窗、不重试循环 |

## 6. 网络与隐私边界

- 只发 GET；只访问用户在设置里启用的源地址与内置源；不发 POST、不上传任何本地数据。
- **不携带凭据**：不读系统 cookie，不复用浏览器会话；不带 Authorization、Cookie、Referer；不把用户名/口令拼进 URL。
- 自定义源地址拒绝 `user:pass@`；含 `token=`、`key=`、`sign=` 等查询参数的地址在设置页提示风险并拒绝保存（本版不支持私有鉴权源）。
- 请求头最小化：`User-Agent: Xiangye/0.1`、`Accept`、`Accept-Encoding`。
- TLS 默认校验证书；允许 http 但设置页标「明文传输」提示。
- 不抓正文、不抓图片、不执行远端脚本；外链只在用户点击时用系统浏览器打开。
- 日志/状态栏只出现源名称与错误码，不出现完整 URL、响应体或异常堆栈。
- 所有内容留在本机 SQLite；不接入任何热点云服务。

## 7. 快捷键与键盘效率

### 7.1 现有快捷键盘点（不可变）

| 快捷键 | 作用 |
| --- | --- |
| `Ctrl+1..7` | 切换七个页面 |
| `Ctrl+N` | 打开「记一笔」 |
| `Ctrl+E` | 导出数据 |
| `Ctrl+L` | 立即锁定 |
| `F5` | 刷新全部页面 |
| `Enter` | 快速记账保存（金额框内） |

### 7.2 新增快捷键与冲突检查

| 快捷键 | 作用 | 作用域 | 冲突检查 |
| --- | --- | --- | --- |
| `Ctrl+R` | 刷新热点 | 主窗口 | 现未使用；与浏览器刷新习惯一致 |
| `F1` | 快捷键清单 | 主窗口 | 现未使用；无帮助菜单 |
| `Ctrl+Enter` | 创建 / 保存 | 各新建对话框 | 不与 Enter 冲突；弹窗内注册 |
| `Esc` | 关闭对话框 / 收起灵感卡 | 对话框、今日页 | 与现有对话框一致 |
| `Alt+S` | 存为灵感 | 灵感卡聚焦时 | 无菜单栏，不占用系统 Alt 菜单 |
| `Alt+T` | 今天做一件 | 灵感卡聚焦时 | 同上 |
| `Alt+O` | 在浏览器打开 | 灵感卡聚焦时 | 同上 |
| `↑ / ↓` | 列表内移动 | 灵感卡/灵感库 | 不注册为全局 |
| `Space` | 展开/收起卡片 | 卡片聚焦且非输入态 | 不与按钮默认动作冲突 |

不使用单字母（S/T/O）作为快捷键：中文输入法下极易误触；列表项也不注册全局字母键。

### 7.3 Enter 与中文输入法组词

问题：拼音输入时按 Enter 是「上屏候选词」，不是「提交表单」。

方案（两条路径同时存在）：

1. **默认提交走 `QLineEdit.returnPressed`**：Qt 在输入法组词期间不会把它当作普通回车；这是第一道保护。
2. **显式组词守卫**：在创建对话框上装 `eventFilter`，跟踪 `QEvent.InputMethod` 的 `preeditString()`；非空即视为组词中，此时忽略无修饰 Enter。
3. **`Ctrl+Enter` 永远可提交**：用 `QShortcut`（`WidgetWithChildrenShortcut`）注册，绕过组词守卫；即使输入法候选框还开着也能创建。
4. **空值禁用**：去空格后为空时，提交按钮禁用，`Enter` 与 `Ctrl+Enter` 都不动作，并在按钮 tooltip 说明。
5. **多行备注框**：普通 Enter 只换行，只有 `Ctrl+Enter` 提交，从根上避免歧义。

验收用例：模拟「输入拼音 → 未上屏按 Enter → 不创建」「上屏后按 Enter → 创建」「组词中按 Ctrl+Enter → 创建」「空白 + Enter → 按钮禁用且无请求」。

### 7.4 焦点与创建后的行为

- 打开任何创建对话框：焦点落在第一个输入框（标题/金额），并全选占位内容（如有）。
- Tab 顺序固定为「标题 → 关联对象 → 日期 → 取消 → 创建」，不出现焦点跳到背景页面。
- 创建成功后：关闭对话框、列表重排、**选中新创建的条目**并滚动到可见；焦点回到列表而不是丢失。
- 创建失败（校验不通过）：焦点回到出错字段，就地显示错误，不关对话框。
- 今日灵感卡展开时，不主动抢焦点；只有用户点击卡片后才进入键盘导航。

### 7.5 Tooltip 与 F1 清单

- 每个可点击按钮的 tooltip 统一格式：`动作说明（快捷键）`，例如 `存为灵感（Alt+S）`、`刷新热点（Ctrl+R）`。
- `F1` 打开「快捷键」对话框，按「全局 / 今日 / 记账 / 灵感 / 对话框」分组，内容由一个快捷键注册表生成，避免文档与实现不一致。
- 设置页「关于」区域放一行 `F1 查看全部快捷键`。

## 8. 实现分期建议

### P0 · 本地闭环（不联网）

- schema v4：5 张表 + 迁移测试（v3 → v4 保留原数据）。
- 手动粘贴 → 缓存条目 → 今日灵感卡折叠/展开。
- 存为灵感、今天做一件、灵感库抽屉、今日任务勾选。
- 快捷键基础设施：注册表、F1 清单、Ctrl+Enter、输入法守卫、焦点与选中。
- 同步与导出接入 saved/task。
- 测试：手动条目、去重、空状态、IME 模拟、迁移、同步墓碑。

### P1 · 内置源与降级

- 实际内置：少数派 RSS（默认）、Solidot RSS（默认）、V2EX 热门官方 API、Hacker News 官方 Firebase API；全部无 HTML 解析。
- 内置公开源适配（JSON / RSS，`xml.etree` + `requests`，不新增依赖）。
- 后台抓取、超时/重试/上限、批次与缓存淘汰、离线态。
- 设置页源列表与刷新间隔。
- 测试用本地 fixture（文件/内存）模拟成功、超时、5xx、坏 JSON，不依赖外网。

### P2 · 自定义源与打磨

- 自定义 RSS/JSON 源、解析提示、URL 安全校验。
- 灵感库搜索与标签筛选、已存灵感的备注编辑。
- tooltip 全量审计、键盘可达性、空状态文案统一。
- 导出 CSV 增补与 README/设计文档更新。

## 9. 测试与验收

| 类别 | 用例 |
| --- | --- |
| 迁移 | v3 库升级到 v4，旧表数据与加密字段可读 |
| 输入法 | 组词中 Enter 不创建；上屏后 Enter 创建；组词中 Ctrl+Enter 创建；空白禁用 |
| 焦点 | 打开即聚焦首字段；创建后新项选中；Esc 关闭 |
| 降级 | L1 失败 → L2；L1/L2 失败 → 缓存；无缓存 → 空状态；全程无弹窗 |
| 缓存 | 过期才刷新；失败不覆盖旧批次；清空缓存不影响已存灵感 |
| 网络 | 超时/5xx 只重试一次；4xx 不重试；超过上限截断；拒绝带凭据 URL |
| 去重 | 同一 URL 不重复存；不同来源同标题可共存 |
| 同步 | saved/task 往返、冲突、软删墓碑；缓存不进入同步包 |
| 导出 | 含 saved/task，不含缓存与源地址 |
| 键盘 | 新增快捷键与现有 Ctrl+1..7 / Ctrl+N / Ctrl+E / F5 / Ctrl+L 无冲突 |

## 10. 已确认的取舍

1. 「今日灵感」卡放在三项统计**上方**（更显眼）还是**下方**（更克制）？提案默认上方、折叠 72px。
2. 灵感库用**抽屉**（不新增导航）是否可接受？如需独立页，需要重排 Ctrl+1..7。
3. 内置源清单与默认开关：默认只开 1–2 个通用源，还是首次进入时让用户选择？
4. 自定义源是否允许私有 token（本提案为安全起见禁止；若要支持，需改为「凭据加密存储 + 明确提示」）。
5. `inspiration_saved` / `inspiration_task` 是否随现有加密同步走（提案建议走）。
