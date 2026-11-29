# 向野 · 手机端技术调研与方案评估

> 状态：调研文档（不含实现代码）。所有结论均标注来源；未在 Android 真机上验证的部分单独标为「未验证」。
> 调研对象：`docs/growth-app-design.md`（Android 章节）、`growth-app-mvp`（RN + Expo 原型）、`growth-app-desktop`（当前 v5 桌面端）。
> 实测日期：2026-11-29。

## 0. 结论摘要

1. **推荐路线：RN + Expo（prebuild + dev client）继续用原型，做「伴侣版」先行。** 原型 `src/core` 与 `src/data` 已经用 `node:test` 真跑通 56 条测试，是四条路线里唯一能直接复用既有逻辑与数据层的方案。
2. **不是「原样复用」**：原型是 schema v1、无登录、无同步、无灵感；桌面端是 v5、字段级加密、有登录与完整的加密整包同步。手机端至少要补 7 张表、5 个列、同步包读写与冲突裁决。
3. **加密模型必须二选一**（见决策点 2）：原型是「SQLCipher 整库 + Keystore 包裹随机口令」，桌面是「字段级 AES-GCM + 登录口令包裹主密钥」。两者在磁盘上不兼容，但**同步包以明文记录为接口**，所以可以互通；不要试图互换数据库文件。
4. **不需要后台计时**：两端都以「时间戳 + 暂停区间重算」为唯一真源，不做 WakeLock / 前台服务 / 精确闹钟。国产 ROM 杀后台只影响心跳精度，不影响净专注，最坏进入 `pendingReview` 等用户确认。
5. 当前环境没有 Android SDK / 模拟器 / 真机，**原型的所有 Android 原生行为（SQLCipher 开库、Keystore、通知、SAF、16KB 对齐）都未验证**，只能用代码与设计文档判断，本文不把它们写成已验证。

## 1. 现状与差距

### 1.1 原型（`2026-11-20\growth-app-mvp`）真实状态

| 项 | 实测/实读结果 |
| --- | --- |
| 技术栈 | Expo SDK 54、React Native 0.81.4、expo-router 6、TypeScript、zustand；`newArchEnabled: true` |
| 数据库 | `@op-engineering/op-sqlite ^14`，`encryptionKey = x'<hex>'` 整库 SQLCipher；驱动抽象 `SqlDriver`，测试用 `node:sqlite` 适配 |
| schema | **v1**（`src/data/db/migrate.ts`：`SCHEMA_VERSION = 1`），13 张表：template / habit / checkin / focus_session / txn / rule / rule_run / time_asset_entry / savings_goal / reminder / tag / sync_outbox / meta |
| 加密 | 随机 32B 库口令 → Android Keystore AES-GCM 包裹（alias `xy.db.wrap.v1`，StrongBox 失败回落 TEE）→ 存 EncryptedSharedPreferences；`envelope.ts` 只做包裹体序列化与 raw key 校验 |
| 认证 | **无**。没有 `auth_account`，没有登录/锁屏/闲置锁定 |
| 同步 | **未实现**。只有 `sync_outbox` 空表；无 `sync_conflict`、无包格式、无 provider |
| 页面 | 4 个 Tab（今日 / 专注 / 账本 / 我的）+ 结算页、周报页、收件箱、快速记账 |
| 已实现模块 | 计时纯函数与状态机、双时钟、孤儿恢复、结算事务、规则引擎、提醒 sweep、周报、金额/日期、CSV+JSON+ZIP 导出（SAF）、单渠道低优先级通知（可选） |
| 测试 | `node scripts/test.mjs` 实测 **56 passed / 0 failed**（Node v24.14.1）；覆盖 T1–T12 计时、状态机恢复、规则/提醒/周报、数据层闭环（打卡→专注 47 分钟→结算→自动入账→周报→导出→撤销） |
| 原生模块 | `modules/bootclock`（elapsedRealtime / bootCount，Kotlin 约 40 行）、`modules/dbkey`（Keystore 包裹，Kotlin 约 130 行，含 StrongBox 回落） |
| 构建状态 | 仓库内**没有** `android/`，也**没有** `node_modules/`；上次没有执行 `expo prebuild`，本机无 Android SDK → 从未在设备上构建过 |
| 版本管理 | 该目录不是 Git 仓库（无 `.git`） |

原型里能直接用的资产：纯逻辑层、数据层（含迁移与仓储）、规则/提醒/周报、导出 ZIP/SAF、Android 加固插件（`allowBackup=false`、`dataExtractionRules`、`adjustResize`）、Keystore/单调时钟原生模块、`scripts/sync-schema.mjs`（schema.sql → schema.ts）。

### 1.2 桌面端（`2026-11-24\growth-app-desktop`）真实状态

| 项 | 实读结果 |
| --- | --- |
| 平台/UI | Windows + PyQt5，7 个页面（今日/专注/记账/周报/收件箱/规则/设置）+ 清单管理对话框 |
| schema | **v5**，20 张表：在上述 13 张业务表之外，加 `auth_account`（v2）、`sync_conflict`（v3）、`inspiration_source/batch/item/saved/task`（v4），v5 新增 `txn.impulse_side/impulse_text`、`focus_session.target_ms/remind_start/remind_end` |
| 迁移 | `PRAGMA user_version` + `_ensure_v5_columns()` 条件加列，v4→v5 纯增量且幂等（已在副本上验证：行数零变化、`integrity ok`、二次打开幂等） |
| 加密 | **字段级** AES-256-GCM（`FieldCipher`），密文格式 `v1.<base64url(nonce||ct||tag)>`，AAD 为 `xy|表名|列名|v1`；主密钥 32B，由登录口令 PBKDF2-SHA256（600,000 次、16B 盐）派生 KEK 后用 AES-GCM 包裹，存 `auth_account` |
| 认证 | 本地账号 + 登录口令；闲置 15 分钟锁定；错误次数递增冷却；`secret.bin`（旧 DPAPI）首次设置密码时迁移；密码错只提示、不重建库 |
| 同步 | 完整：整包 `MAGIC "XYSNC1\0"` + header(JSON, AAD) + nonce + AES-256-GCM；PBKDF2（每包随机盐，默认 600k 次）；provider 支持 local / WebDAV / S3 / memory；原子替换（tmp→replace / PUT→MOVE / PUT→CopyObject）；逐表逐记录按 `updated_at`（append-only 表用 `created_at`）合并；冲突写 `sync_conflict` 等用户裁决 |
| 同步表范围 | 13 张：template / habit / checkin / focus_session / txn / rule / savings_goal / reminder / inspiration_saved / inspiration_task / tag / rule_run / time_asset_entry；**不同步**：meta、auth_account、sync_conflict、sync_outbox、inspiration_source/batch/item |
| 规则引擎 | `core/rules/engine.py`：单触发→单动作；触发 `checkin.done / focus.committed / txn.created`；动作 `txn.create / timeAsset.deposit / savings.deposit / reminder.create`；禁止「记账触发记账」；幂等键 `rule_id@event_id`，唯一索引在 `rule_run` |
| 提醒 | `core/reminders/sweep.py` 前台扫描（断签、预算 80%、周专注目标落后），唯一键 `(kind, ref_id, period_key)`；专注开始/到目标提醒由主窗口 30s 定时器写收件箱，仅在程序运行时，不注册系统计划任务 |
| 其他 | 成对冲动标签（8 组轮换、`impulse_side/impulse_text` 加密）、专注目标时长与建议、清单管理（软删/恢复）、灵感五表与内置源、导出 CSV+JSON ZIP |
| 测试 | `pytest` 实测 **129 passed** |

### 1.3 逐项差距表

| 维度 | 原型 | 桌面端 | 结论：可复用 / 必须补 |
| --- | --- | --- | --- |
| 核心业务表（template/habit/checkin/focus_session/txn/rule/rule_run/time_asset_entry/savings_goal/reminder/tag/meta） | 有，列与桌面旧版一致 | 有 | **可复用 DDL**。已用列对比确认：原型 v1 与桌面 v4 的这些表列完全一致 |
| v5 新列 | 无 | `txn.impulse_side/impulse_text`、`focus_session.target_ms/remind_start/remind_end` | **必须补**（迁移 + 仓储/类型/UI） |
| auth_account | 无 | 有（v2） | 视定位决定：伴侣版可不实现登录，改用设备锁；完整版需补 |
| sync_conflict | 无 | 有（v3） | **必须补**（做同步就有冲突） |
| 灵感五表 | 无 | 有（v4，其中 batch/item 仅本机） | 伴侣版可整体不做；完整版需补 |
| 磁盘加密 | 整库 SQLCipher（Keystore 包裹随机口令） | 字段级 AES-GCM（登录口令包裹主密钥） | **不能互换库文件**；同步包是明文记录接口，可互通 |
| 登录/锁定 | 无 | 有（PBKDF2 600k、闲置锁定、失败冷却） | 移动端不必照搬：移动端有系统锁 + Keystore；完整版做「应用锁」即可 |
| 同步 | 无实现 | 完整整包 + 合并 + 冲突 + 三种 provider | **协议可复用，代码必须用 TS 重写**（含半包/坏包/口令错误用例） |
| 规则引擎 | TS 已实现并有测试 | Python 已实现并有测试 | 逻辑同构，**可复用 TS 版本**；需加 v5 字段与新动作的参数对齐 |
| 提醒 sweep | TS 已实现并有测试 | Python 已实现 | **可复用 TS 版本**；移动端同样前台扫描，不加后台调度 |
| 专注计时/双时钟 | TS 实现 + 原生 elapsedRealtime 桥 | Python 实现 | **可复用**；原生桥未真机验证 |
| 周报 | TS 实现 + 测试 | Python 实现 | **可复用**；注意移动端图表用 react-native-svg（原型已写） |
| 导出 | CSV+JSON+ZIP+SAF | CSV+JSON+ZIP | **可复用原型**；需补 v5 新列 |
| 灵感源抓取 | 无 | 有（RSS/JSON、静默降级） | 移动端完整版需重写；伴侣版不做 |
| 页面规模 | 4 Tab + 4 辅助页 | 7 页 + 管理对话框 | 伴侣版 4 Tab 足够；完整版接近桌面 |

**一句话结论**：原型是「桌面端去掉登录、同步、灵感后的子集」，核心算法与数据层质量可用；缺口集中在 **v5 列、auth、sync、灵感** 四块，其中前两块是硬门槛。

## 2. 路线对比

评估维度按本产品的真实难点取：跨端共享逻辑、加密与密钥、后台计时、上架与维护成本。

| 方案 | 跨端共享逻辑 | 加密与密钥 | 后台计时 | 上架与维护成本 |
| --- | --- | --- | --- | --- |
| **RN + Expo（原型）** | **最高**：`core`/`data` 已存在且 56 条测试；schema 可脚本生成 | 原型方案完整（SQLCipher + Keystore 包裹），但**真机未验**；与桌面字段级加密不同，需在同步边界转换 | 无后台 tick，靠时间戳重算；`elapsedRealtime` 桥已写（未验） | 中：需要 prebuild 维护 `android/`、两个原生模块、Expo SDK 升级回归；包体 Hermes 8–10MB 量级（设计文档估计，未实测） |
| **Flutter** | 低：Dart 重写 core/data；只能复用 schema 与测试向量 | 成熟（sqlcipher_flutter_libs + flutter_secure_storage），但包裹逻辑要重写 | 同样时间戳方案；生命周期可控 | 中：单栈、插件成熟；但形成 Python + Dart 两套实现（若 RN 原型废弃，则 TS 测试资产浪费） |
| **Kotlin + Compose** | 最低：core/data/UI 全部重写 | 最直接（Android Keystore + SQLCipher 原生） | 最好控制（但仍不需要后台） | 低（Android 内）／高（只 Android，未来 iOS 从零；三套实现） |
| **PWA / Web** | 中：可复用 TS core（若已存在） | **弱**：WebCrypto 只能口令派生，密钥落 IndexedDB/OPFS，清站点数据即失效；无硬件密钥 | 页面关闭即停；无可靠通知 | 最低（无商店），但安装/导出/后台体验弱，不适合作为财务数据主客户端 |

### 推荐与理由

**推荐 RN + Expo（prebuild + dev client），先做伴侣版。**

理由（按权重）：

1. **已验证的资产在 TS 侧**：计时、规则、提醒、周报、结算事务、导出都是真测试跑过的（56 passed）。换 Flutter/Kotlin 等于把这些重写一遍，收益只有包体与冷启动。
2. **Android 集成面很窄**：只需要 `bootclock`（读单调时钟，约 40 行）与 `dbkey`（Keystore 包裹，约 130 行），都已写好；不需要后台服务、精确闹钟、存储权限。
3. **同步是新增工作，不是框架差异**：无论选哪条路线，都要在客户端实现「读包→合并→写包→上传」。TS 侧反而能与现有 Node 测试共用 fixture。
4. **保留降级路径**：若真机验证暴露 SQLCipher/Keystore 问题，`core` 逻辑与测试仍可平移到 Kotlin/Flutter，作为移植规格。
5. **不推荐 PWA 做主客户端**：财务字段密钥与导出在 Web 上只能降级，且没有 Keystore 级别的保护。

**但必须承认**：RN 的包体、冷启动、Expo SDK 升级成本高于 Kotlin；这些是已知代价，不是被解决的问题。

## 3. 手机端定位选项

### 选项 A：伴侣版（推荐先做）

范围：**打卡 + 专注 + 记账 + 加密文件同步**，再加只读的收件箱/周报。

| 模块 | 边界 |
| --- | --- |
| 今日 | 打卡、今日净专注、最近记账、待办提醒（只读） |
| 专注 | 开始/暂停/继续/结束结算；目标时长与开始/到点提醒（仅前台）；结算预览 |
| 记账 | 快速记账三步；成对冲动标签；账本筛选；撤销（软删） |
| 同步 | 读/写整包、合并、冲突列表（采用远端 / 保留本地） |
| 不做 | 规则编辑（只执行同步来的规则）、灵感抓取与灵感库、清单管理、登录口令、系统通知（可选开） |

工作量级：**中**。原型已覆盖约 70% 的页面与 100% 的纯逻辑，主要新增是 v5 迁移 + 同步客户端 + 冲突 UI + 成对标签与专注提醒 UI。

### 选项 B：完整版

范围：桌面 7 页全部搬到手机（含规则编辑、灵感源与灵感库、清单管理、登录/应用锁），并保持双端功能对等。

工作量级：**大**。除伴侣版内容外，还要重写规则编辑、灵感抓取（RSS/JSON 解析、缓存、降级）、灵感库抽屉、清单管理，以及移动端登录/改密/锁定状态机；同步仍需实现。

### 对比

| 维度 | 伴侣版 | 完整版 |
| --- | --- | --- |
| 双端关系 | 手机负责「随手记」，桌面负责「配置与复盘」 | 任一端都能完整使用 |
| 规则 | 只读执行 | 可创建/启停/软删/恢复 |
| 灵感 | 不做 | 源设置、抓取、缓存、存灵感、今天做一件 |
| 登录 | 不做（系统锁 + Keystore） | 需独立登录口令或应用锁 |
| 同步冲突 | 需要 | 需要 |
| 维护面 | 较小：逻辑同构、UI 少 | 大：三套 UI + 两套业务参数 |
| 风险 | 功能割裂感（手机上不能改规则） | 范围膨胀，首版难以上架 |

## 4. 跨端一致性设计

### 4.1 schema：共用 v5，DDL 单一来源

- **共用 `user_version = 5`**，表名、列名、类型、默认值、索引与桌面 `schema.sql` 完全一致。移动端只把 v5 中与本地存储相关的列落库；`auth_account` 在伴侣版可以空表存在（不写记录），避免分叉 DDL。
- **单一 DDL 来源**：以 `growth-app-desktop/xiangye/data/schema.sql` 为准，复制到移动端后用 `scripts/sync-schema.mjs` 生成 `schema.ts`。原型的这个脚本已存在，可直接用。
- **迁移路径**：原型 v1 → v5 需要（已用列对比确认）：
  1. `CREATE TABLE IF NOT EXISTS` 补 7 张表：`auth_account`、`sync_conflict`、`inspiration_source`、`inspiration_batch`、`inspiration_item`、`inspiration_saved`、`inspiration_task`；
  2. `ALTER TABLE txn ADD COLUMN impulse_side TEXT / impulse_text TEXT`；
  3. `ALTER TABLE focus_session ADD COLUMN target_ms INTEGER / remind_start INTEGER / remind_end INTEGER`；
  4. `PRAGMA user_version = 5`。
  现有 13 张表的列与桌面 v4 完全一致，因此不需要重建表；迁移应幂等，并在迁移前复制 `.db` 到 `backup/`（设计文档 §8.3 的要求）。
- **加密列形态不同**：桌面 `amount_cents/category_name/...` 是密文 TEXT；移动端整库加密后同列存明文 INTEGER/TEXT。**这不妨碍同步**，因为同步包定义的是「明文记录」；但**禁止直接拷贝 `.db` 文件**跨端使用。

### 4.2 密钥与口令：两套静态密钥，一个同步口令

| | 桌面 | 移动端（原型方案） |
| --- | --- | --- |
| 静态数据密钥 | 32B 主密钥，登录口令 PBKDF2 600k 派生 KEK 包裹，存 `auth_account.wrapped_key` | 32B 随机库口令，Android Keystore AES-GCM 包裹，存 EncryptedSharedPreferences |
| 解锁方式 | 输入登录密码 | 系统已解锁即可（Keystore 直接用）；可选应用锁 |
| 同步包密钥 | 同步口令 + 每包随机盐 PBKDF2 600k → AES-256-GCM | **完全相同**（必须与桌面一致） |

要点：

1. **登录口令与同步口令继续分离**（桌面 `docs/sync-design.md` §2 的结论），移动端没有 `auth_account` 也能同步。
2. **同步口令是两端之间唯一的共同秘密**；数据主密钥/库口令**不跨端传输**，包内不含主密钥与登录口令。
3. **落盘时用本机密钥重新加密**：桌面下载包后逐记录 `FieldCipher` 加密；移动端下载包后直接写入 SQLCipher 库（库本身已加密）。这正是现有设计允许「两端登录密码不同」的原因。
4. **AAD 不影响互通**：桌面字段密文的 AAD 是 `xy|表|列|v1`；移动端不产生这种密文，只在包边界处理明文。
5. 移动端若要「应用锁」，只能锁 UI，不能改变 Keystore 包裹语义；开启生物识别时必须处理 `KeyPermanentlyInvalidatedException`（换锁屏密码/恢复出厂），并在失效时进入「无法解密」页，绝不静默建新库。

### 4.3 同步协议：1:1 复用，不新造格式

移动端必须逐字节兼容现有包：

```
MAGIC(7B "XYSNC1\0") | header_len(4B BE) | header(JSON) | nonce(12B) | AES-256-GCM 密文
```

- `header` 字段与 AAD 规则完全照搬：`v/mode/kdf/iter/salt/schema/created_at/device/body_len`；header 作为 AAD 的一部分。
- KDF：`pbkdf2-sha256`，迭代数允许 10k–5M，默认 600k；每包随机盐。
- 校验顺序：magic → header 长度 → `body_len` → 版本/模式/KDF → 解密；任何一步失败都在合并前中止。
- 合并：逐表（`TABLE_ORDER`）逐记录；可更新表用 `updated_at`，append-only（`tag/rule_run/time_asset_entry`）用 `created_at` 且只插入缺失记录；软删行（`deleted_at`）作为墓碑一起同步。
- 合并后**全量重发**（整包模式）；上传先写临时对象再原子替换（移动端若只做「本地文件夹/系统分享」，同样先写临时文件再 rename）。
- **移动端必须新增 `sync_conflict` 表**：冲突时保留本地，把远端记录（先解密后的明文）写入本地冲突表；该表不参与同步。

**测试策略**：桌面生成「golden 包」与「golden 明文快照」，移动端用同一组 fixture 断言：解密结果、合并后行数、冲突行、错误码（`wrong_passphrase/corrupt/not_package/incompatible`）。这比各自写单测更能防止协议漂移。

### 4.4 冲突裁决在移动端的表现

- 同步完成后若 `sync_conflict` 非空，在「我的 → 同步」显示「待处理冲突 N 条」，不弹窗打断。
- 列表项：表名、记录 id（可显示摘要，如 `txn` 的日期与来源）、本地/远端 `updated_at`。
- 两个动作：**采用远端**（写入远端记录并删除该冲突）、**保留本地**（仅删除冲突）。
- 不自动「取最新」；时钟不可信时宁可多问一次（与桌面一致）。

### 4.5 不在两端共享的东西

- `meta` 中的同步配置/凭据（桌面用主密钥加密存 `meta`；移动端应改用 Keystore 包裹或系统安全存储）。
- `auth_account`、`sync_conflict`、`sync_outbox`、灵感缓存表（`inspiration_batch/item`）不参与同步。
- 桌面 `inspiration_source` 也不同步：移动端即使做灵感，也要各自配置源。

## 5. 分阶段计划与风险清单

### 5.1 阶段（按可验证的出口划分，不排日历）

**P0 · 事实校准（先证明原型能在真机跑起来）**

- 升级 schema 到 v5（7 表 + 5 列），迁移幂等 + 迁移前备份；用现有 v1 fixture 跑迁移前后行数对比。
- `expo prebuild` 生成 `android/`；dev client 构建；真机打开 SQLCipher 库（`PRAGMA cipher_version`）、写读一条记录、导出一次 ZIP。
- 把 56 条 Node 测试在 CI 中跑一遍，并补 v5 迁移测试。
- 出口：真机可启动、可记账、可导出；SQLCipher/Keystore/SAF 三项有实测结论（当前均为未验证）。

**P1 · 同步闭环（伴侣版的核心增量）**

- TS 实现 `package.ts`（读/写）与 `merge.ts`（逐表逐记录 + 冲突），复用桌面语义。
- 新增 `sync_conflict` 表与冲突列表页；错误码与文案对齐桌面。
- 用桌面生成的 golden 包做跨语言测试（解密、合并、半包、错口令、schema 过高）。
- 出口：手机 ↔ 桌面双向同步一轮，行数、冲突、墓碑一致；错口令/半包不改动本地与远端。

**P2 · 伴侣版功能补齐**

- 记账成对标签（8 组轮换、`impulse_side/impulse_text`、`is_impulse` 口径不变）。
- 专注目标时长、开始/到点提醒（前台写入收件箱，不注册系统任务）、建议卡。
- 收件箱只读 + 「已处理」；导出补 v5 新列。
- 出口：伴侣版四页闭环，与桌面同一条专注记录在两端口径一致。

**P3 · 完整版（可选）**

- 规则编辑（含软删/恢复）、清单管理、灵感源与灵感库、应用锁/登录。
- 出口：双端功能对等；双端维护成本评估（是否值得长期保留两套 UI）。

### 5.2 风险清单（每条给出验证方式）

| 风险 | 真实表现（基于代码/文档） | 验证方式 |
| --- | --- | --- |
| 国产 ROM 激进杀后台（MIUI/ColorOS/EMUI/OriginOS） | 心跳丢失，运行中的会话可能停在最后心跳；净时长可用 `start_ms` + 暂停区间重算，最坏进入 `pendingReview`，不会自动入账 | 真机锁屏 5/30 分钟、开发者选项「不保留活动」、强行停止后重开；断言重算误差 ≤1s、状态为 `pendingReview`、无自动 commit |
| SQLCipher 真机未验 | `op-sqlite` 的 `encryptionKey` 与 SQLCipher/16KB 支持在本机无法验证；原型只在 `node:sqlite` 上跑过数据层 | dev client 构建后执行 `PRAGMA cipher_version`；用错误口令打开应失败；`adb pull` 数据库文件头不应是 `SQLite format 3` |
| Keystore 失效 | 换锁屏密码、删除凭据、恢复出厂、部分系统升级会让包裹密钥失效；原型已映射 `key_invalidated/decrypt_failed`，但恢复路径只有「备份密钥」概念 | 真机改锁屏密码后冷启动；断言进入「无法解密」页、不新建密钥、可用备份密钥恢复；清库需二次确认 |
| 16KB page size（targetSdk 35+） | Play 对 35+ 新应用强制；SQLCipher/`op-sqlite` 的 `.so` 是否对齐未知 | `zipalign -c -P 16 -v 4`、NDK `check_elf_alignment.sh`、Play pre-launch report、16KB 机型冒烟 |
| SAF（导出/导入） | 原型用 `StorageAccessFramework.createFileAsync` 写 ZIP；不同 Android 版本对目录授权与重名文件行为不同 | Android 11/13/15 真机各导出一次；取消授权；重名文件；>50MB 包 |
| 同步半包/坏包 | 桌面已有 `body_len` 与 header 校验；移动端实现若顺序不同，可能误报「口令错误」 | 用截断/篡改 fixture 断言错误码为 `corrupt`/`not_package`；断言本地与远端字节不变 |
| 双实现维护成本 | 桌面 Python + 移动 TS（未来可能还有 Kotlin）；规则/计时/提醒已有两套实现，靠测试各自保证 | Python 与 TS 共用一组 JSON 测试向量（结算、规则、sweep、包格式），CI 双端跑同一组；schema 只维护一份 DDL |
| 包体与冷启动 | Hermes 基线约 8–10MB（设计文档估计，未实测）；SQLCipher 与 RN 运行时会抬高冷启动 | 真机测冷启动到今日页可交互；对比 Kotlin 基线；必要时 R8/Hermes 优化 |
| 全量包体积增长 | 整包随记录量线性增长，JSON 未压缩 | 用一年量级数据造包测上传/下载时间与流量；必要时评估 gzip（需协议升版） |
| 两端时钟偏差导致误冲突 | 冲突判定以本机 `sync_last_at` 为准，偏保守 | 故意把一端时钟调快/调慢后同步，确认只多出冲突、不丢记录 |

## 6. 需要拍板的决策点

| # | 决策 | 选项 A | 选项 B | 影响 |
| --- | --- | --- | --- | --- |
| 1 | 手机端定位 | **伴侣版**：打卡+专注+记账+同步 | **完整版**：桌面功能全部搬过去 | 伴侣版工作量级中、首版可控；完整版工作量大，规则/灵感/登录都要重写，维护面翻倍 |
| 2 | 移动端加密模型 | **整库 SQLCipher + Keystore 包裹**（沿用原型） | **字段级 AES-GCM**（对齐桌面，登录口令包裹主密钥） | A 复用原型与原生模块，但真机未验；B 与桌面字段语义一致、导出即密文，但要重写加密层、加登录，且失去整库加密的简单性 |
| 3 | 移动端登录 | **不做登录**：系统锁 + Keystore，打开即用 | **做应用锁/登录**：独立口令或生物识别 | 不做登录最贴合「随手记」；做登录则要新增账号表、锁定状态机与找回边界，和桌面 `auth_account` 也不通用 |
| 4 | 同步目标 | **仅本地文件夹/系统分享**（手机端只负责把包放进用户选的位置） | **支持 WebDAV/S3 直连** | 仅本地实现量小、无需网络权限与凭据存储；直连体验好，但要实现 HTTP/SigV4、凭据加密、网络错误重试 |
| 5 | 规则与灵感 | **规则只读执行、灵感不做** | **规则可编辑、灵感完整** | 只读让伴侣版边界清晰；可编辑/灵感完整则接近完整版，需补规则 UI、RSS/JSON 抓取与缓存降级 |

## 附录 A：事实来源

- 设计文档：`growth-app-desktop/docs/growth-app-design.md` §8.1 决策摘要、§8.2 框架对比、§8.3 关键技术点与架构红线、§8.4 风险、§8.5 Android 落地细节（工程基线/密钥/计时/通知/上线清单）。
- 同步设计：`growth-app-desktop/docs/sync-design.md`（包格式、两个口令、合并/冲突/墓碑、原子替换、错误码、测试矩阵）。
- 桌面实现：`xiangye/data/schema.sql`、`xiangye/data/db.py`、`xiangye/data/crypto.py`、`xiangye/auth/kdf.py`、`xiangye/sync/package.py`、`xiangye/sync/tables.py`、`xiangye/core/rules/engine.py`、`xiangye/core/reminders/sweep.py`、`xiangye/data/services/inbox.py`、`xiangye/ui/main_window.py`（专注提醒定时器）。
- 原型实现：`src/data/db/schema.sql`、`src/data/db/migrate.ts`、`src/data/db/opSqliteDriver.ts`、`src/data/crypto/envelope.ts`、`src/data/crypto/keyStore.android.ts`、`modules/dbkey/.../DbKeyModule.kt`、`modules/bootclock/.../BootClockModule.kt`、`src/data/services/settle.ts`、`plugins/withAndroidHardening.js`、`app.config.ts`、`README.md`。
- 实测命令：原型 `node scripts/test.mjs` → 56 passed；桌面 `pytest -q` → 129 passed；副本上 v4→v5 迁移 → `user_version` 4→5、行数不变、`integrity ok`、幂等。

## 附录 B：未验证清单（不得当作已成立）

1. `@op-engineering/op-sqlite` 在 Android 真机上的 SQLCipher 开库、`encryptionKey` 传递与返回结构。
2. op-sqlite / SQLCipher 原生库的 16KB page size 对齐。
3. Android Keystore 包裹（含 StrongBox 回落、EncryptedSharedPreferences）在真机上的行为，以及失效路径。
4. `bootclock` 的 `elapsedRealtime` / `BOOT_COUNT` 在真机与多 ROM 上的一致性。
5. expo-notifications 低优先级渠道、权限拒绝回弹。
6. SAF 导出 ZIP 在各 Android 版本与目录授权下的行为。
7. RN 包体、冷启动、内存占用与低端机周报渲染性能。
8. 中国区应用商店上架要求（隐私合规、备案、权限说明），本文未做调研。
