# 向野 · 本地成长记录

一个 Windows 桌面端的个人成长记录工具：把「习惯打卡」「专注计时」「记账」「目标储蓄」放进同一个本地数据库，专注结束后按你启用的规则自动入账。

不登录、不联网、不上传；数据只在这台电脑上，随时可以全量导出。

- 界面：PyQt5（桌面窗口，左侧七个页面）
- 存储：SQLite（`xiangye.db`）
- 加密：金额、分类名、备注等字段 AES-256-GCM 加密后落盘；主密钥由 Windows DPAPI 包裹（`secret.bin`）
- 平台：Windows（依赖 DPAPI）

## 它解决什么问题

1. **记录分散**：专注在 A 应用、记账在 B 应用，专注时长和消费之间没有联系。
2. **流程太长**：多数记账工具要填表、选账户、二次确认，坚持不下来。
3. **数据被锁住**：记录类工具常把数据放在云端，导出要会员或有限制。
4. **「专注值多少钱」说不清**：这里把兑换比率做成可改的设置项，专注结束后自动换算成时间资产、储蓄或预算。

## 主要功能

左侧七个页面：**今日 / 专注 / 记账 / 周报 / 收件箱 / 规则 / 设置**。

### 专注计时

- 开始、暂停、继续、结束并结算；可从「不绑定模板 / 场景模板」与「习惯」中选择。
- **净专注 = 总时长 − 暂停时长**，数字只由时间戳重算（每秒刷新只是重算，窗口切走、最小化都不会丢时间）。
- 双时钟校验：窗口重新获得焦点时对比墙上时钟与单调时钟。检测到系统时间被改动、重启或记录中断时，按保守值计算并提示。
- 中断的会话停在最后活跃时刻，进入「待确认」状态，需要你确认结束时间后手动保存，**不会自动入账**。

### 结算与规则

- 保存结算时可预览将要自动记录的内容：时间资产、目标储蓄、记一笔、收件箱提醒。
- 规则模型：**单一触发 → 单一动作**。触发：专注结束 / 完成打卡 / 记了一笔；动作：存入时间资产 / 存入目标储蓄 / 记一笔支出 / 创建收件箱提醒。
- 同一触发事件只执行一次（`rule_id@event_id` 幂等）；「记账触发记账」被禁止，避免自我放大。
- 结算后可**一键撤销这次自动记账**（写入反向流水），专注记录本身保留。
- 规则可在「规则」页随时启用/停用。

### 打卡

- 按天唯一（同一习惯同一天只能打一次），可绑定模板；打卡也可以触发规则。
- 今日页直接打卡，不需要跳页。

### 记账

- **三步完成**：输入金额 → 选分类（可留空）→ 回车保存，无二次确认。
- 可选「这一笔有点冲动」，周报会统计冲动次数。
- 账本页按「本周 / 最近 30 天 / 全部」筛选；撤销是软删除，导出里仍可追溯。

### 周报

- 四项指标：净专注、打卡率、支出（含冲动次数）、自动储蓄。
- 每天净专注柱状图、支出结构占比；可切「上一周 / 本周 / 下一周」。
- 文案与建议由固定规则生成（不接大模型），只描述趋势，不做评判。

### 收件箱

- 按「需要处理 / 本周内 / 稍后」三档分组；可「标为已读」或「处理完」。
- 不推送、不弹系统通知、没有未读红点催促。

### 设置

- 四项兑换比率：专注 1 小时 → 时间资产（倍）、目标储蓄（分/小时）、娱乐额度（分钟/小时）、消费预算（分/小时）。
- 本周支出预算、每周专注目标（0 表示不设）。
- CSV + JSON 全量导出；示例模板按需启用（学习 / 健身 / 备考冲刺 / 戒奶茶）。
- 显示当前数据目录、数据库路径与版本号。

### 加密与隐私

- 财务相关字段（金额、分类名、备注等）以 AES-256-GCM 加密落盘，附加认证数据绑定「表名 + 列名 + 版本」，字段被搬到别的列会解密失败。
- 时间戳、ID、日期等查询用字段保持明文。
- 主密钥 32 字节随机数，经 Windows DPAPI 加密后存为 `secret.bin`，只有当前 Windows 用户能解开。
- 密钥文件存在但解不开时，程序明确报错并提示数据目录，**绝不重建空库覆盖数据**。

## 安装与运行

### 方式一：直接使用（Windows，免安装）

发布产物是 **onedir** 结构：

```
Xiangye\
  Xiangye.exe
  _internal\        ← 运行库与 Qt 插件，必须和 exe 放在一起
```

- **`Xiangye.exe` 与 `_internal\` 必须保持在同一目录**。只把 exe 单独复制出去会启动失败。
- 移动或备份时请复制整个 `Xiangye` 文件夹，然后双击 `Xiangye.exe`。
- 不需要安装程序、不需要管理员权限。

> 本项目不再使用 PyInstaller onefile。onefile 每次启动都要把运行库解包到 `%TEMP%`，在临时目录受限的机器上会直接报 `Could not create temporary directory!`。

### 方式二：从源码运行

验证环境：Windows 11 + Python 3.13.5。

```powershell
python -m pip install -r requirements.txt
python run.py
```

`requirements.txt` 包含运行期依赖 `PyQt5`、`cryptography`，以及打包用的 `pyinstaller`。

### 方式三：自行打包

```powershell
python -m PyInstaller --noconfirm xiangye.spec
```

产物在 `dist\Xiangye\`（onedir）。`xiangye.spec` 已按 onedir 配置，请勿改回 onefile。

## 使用方法

### 首次启动

首次启动会自动创建数据目录、生成主密钥并建好空库；不会写入任何示例数据。想快速看到效果，到「设置 → 示例模板」点一个模板（会创建场景模板、习惯、储蓄目标与 4 条规则）。

一个完整闭环：

1. 今日页打卡（或先新建习惯）。
2. 专注页选模板/习惯 → 开始专注 → 结束后「结束并结算」。
3. 结算对话框确认结束时间，预览自动记录内容 → 保存结算。
4. 今日页看到时间资产/储蓄变化，记账页看到自动生成的流水。
5. 周报页看本周趋势；需要带走数据时到设置页导出。

### 快捷键

| 快捷键 | 作用 |
| --- | --- |
| `Ctrl+N` | 打开「记一笔」对话框 |
| `F5` | 刷新全部页面 |
| `Ctrl+E` | 导出数据（等同于设置页「导出到文件…」） |
| `Ctrl+1` ~ `Ctrl+7` | 切换到第 1~7 个页面（今日/专注/记账/周报/收件箱/规则/设置） |

### 数据目录

按以下顺序选择：`--data-dir` 显式指定时直接使用；否则从后四项里取第一个真正可写的目录。

1. 命令行 `--data-dir <路径>`
2. 环境变量 `XIANGYE_DATA_DIR`
3. `%LOCALAPPDATA%\Xiangye`
4. `%APPDATA%\Xiangye`
5. 程序所在目录下的 `userdata\`

如果 3 不可写而回退到 4 或 5，主窗口状态栏会提示实际的数据目录。目录内有两个关键文件：

- `secret.bin`：DPAPI 包裹的主密钥。
- `xiangye.db`：数据库（运行时还会有 `-wal` / `-shm`）。

用自定义目录启动：

```powershell
.\Xiangye.exe --data-dir D:\XiangyeData
```

迁移提示：主密钥绑定当前 Windows 用户，直接把 `secret.bin` 复制到别的账户/电脑无法解密（程序会报错而不是重建空库）。换机前请先导出 ZIP 备份。

### 导出

「设置 → 导出到文件…」或 `Ctrl+E`，选择保存位置后生成一个 ZIP（默认文件名形如 `xiangye-export-20261124-1830.zip`，默认位置为桌面）。

导出包是 **明文**，包含：

- `transactions.csv`、`focus_sessions.csv`、`checkins.csv`、`time_asset_ledger.csv`
- `rules.csv`、`rule_runs.csv`、`savings_goals.csv`、`reminders.csv`
- `habits.csv`、`templates.csv`
- `meta.json`：schema 版本、导出版本、导出时间、各表条数、明文提示
- `full.json`：以上数据的结构化全量副本

CSV 为 UTF-8 带 BOM（Excel 直接打开不乱码）；金额同时给出整数分（`amount_cents`）与两位小数展示值（`amount_display`）。导出没有任何会员判断或次数限制。

## 输入输出示例

### 示例 1：记一笔

输入：`Ctrl+N` → 金额 `18.50` → 点「餐饮」→ 回车。

输出：

- 账本页新增一行：`11-24 12:30 | 支出 | 餐饮 | ¥18.50 | 手动`。
- 今日页「最近记账」显示 `餐饮  ¥18.50`。
- 导出的 `transactions.csv` 中对应行（示意）：

```csv
id,local_date,occurred_at,occurred_at_iso,amount_cents,amount_display,type,category_id,category_name,is_impulse,source,rule_run_id,goal_id,template_id,tag_ids,remark,deleted_at
tx_1j8k2m3n4o001a2b3c4d,2026-11-24,1795494600000,2026-11-24T12:30:00+08:00,1850,18.50,expense,c-food,餐饮,0,manual,,,,,, 
```

### 示例 2：专注结算

输入：专注页「开始专注」，10:00 开始、11:00 结束并结算，期间无暂停，且启用了示例模板的默认规则。

输出：

- 净专注 `1:00:00`（60 分钟）。
- 结算后自动记录（默认比率 1.0 倍 / 500 分每小时）：
  - 时间资产 `+60 分钟`
  - 目标储蓄 `+¥5.00`
  - 一笔 `零支出` 流水（金额 0.00）
- 专注页下方出现「已保存 1:00:00 · 自动执行 3 条规则」，可点「撤销这次自动记账」。
- 今日页「今日净专注」与「时间资产余额」同步变化。

### 示例 3：导出结果

```text
xiangye-export-20261124-1830.zip
├─ transactions.csv
├─ focus_sessions.csv
├─ checkins.csv
├─ time_asset_ledger.csv
├─ rules.csv
├─ rule_runs.csv
├─ savings_goals.csv
├─ reminders.csv
├─ habits.csv
├─ templates.csv
├─ meta.json
└─ full.json
```

`meta.json` 片段（数值随实际数据变化）：

```json
{
  "app": "xiangye-desktop",
  "schema_version": 1,
  "app_version": "0.1.0",
  "exported_at": "2026-11-24T18:30:00+08:00",
  "counts": {
    "transactions": 2,
    "focus_sessions": 1,
    "checkins": 1,
    "habits": 3
  },
  "note": "本包为明文导出，请妥善保管。金额同时提供 amount_cents（整数分）与 amount_display（两位小数）。"
}
```

## 设计文档

实现依据都放在仓库内的 `docs\` 目录，阅读顺序建议如下：

| 文件 | 内容 |
| --- | --- |
| [docs/growth-app-design.md](docs/growth-app-design.md) | 产品设计与技术决策：问题定义、约束清单、页面与交互、数据模型、计时与规则算法、加密与导出策略 |
| [docs/wireframes.html](docs/wireframes.html) | 七个页面的线框与视觉基调（浏览器直接打开即可查看，无需服务端） |

桌面端代码按这两份文档落地；遇到「为什么这样设计」的问题，先看设计文档，再看实现。

## 当前边界（没有做的部分）

- 没有账号、登录、云同步、多端协作。
- 单账本、单币种（人民币，金额以「分」为整数存储）；不做多币种换算。
- 没有数据导入（导出是单向的），也没有跨机器迁移密钥。
- 没有系统通知、托盘常驻；提醒只出现在应用内「收件箱」。
- 周报文案是规则模板生成，不接 LLM。
- 仅支持 Windows（DPAPI 密钥保护、PyQt5 桌面界面）。
- Android 版暂未纳入本仓库：本仓库只包含 Windows 桌面端与共用的设计文档，移动端等有成果后再单独处理。

## 开发

```text
growth-app-desktop\
  run.py                 入口（正常启动 / --selftest / --data-dir）
  xiangye.spec           PyInstaller onedir 配置
  requirements.txt
  xiangye\
    core\                纯逻辑：计时、双时钟、规则引擎、提醒扫描、周报聚合、金额日期工具
    data\                SQLite、字段加密、DPAPI 密钥、仓储、服务、导出
    ui\                  主题、通用控件、对话框、主窗口与七个页面
  tests\                 单元测试（计时、规则、提醒、周报、加密、闭环）
```

运行测试：

```powershell
python -m pytest -q
```

自检（离屏渲染七个页面截图并写 `selftest.json`，开发/打包验证用）：

```powershell
python run.py --selftest
```

## 许可证

本项目采用 [MIT 许可证](LICENSE)，Copyright (c) 2026 calm-cl。
