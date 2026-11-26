# 向野 · 登录与本地账号设计

本文是登录能力的实现依据，覆盖：口令派生与密钥包裹、登录态状态机、跨页面守卫、
AuthProvider 抽象（本地账号已实现，手机号与第三方只做接口设计）、旧实例迁移与测试矩阵。

## 1. 目标与边界

目标：

- 一个本地账号 + 密码，解锁后整个窗口共享同一登录态，任一页面都受同一道守卫保护。
- 密码错误时**主密钥解不出来**，因此财务字段无法解密；只提示错误，不重建库、不覆盖数据。
- 已有安装（只有 `secret.bin`）在首次设置密码时平滑迁移，旧数据照常可读。
- 忘记密码 = 数据不可恢复，界面必须说清楚。

明确不做（本版）：

- 不做后端、不做账号注册服务，数据默认不出本机。跨设备只提供可选的「加密文件同步」：同步包使用**独立的同步口令**，见 [sync-design.md](sync-design.md)；登录口令不参与同步包解密。
- 不实现真实短信验证码与第三方 OAuth 回调；只给接口与流程，`available=False` 时界面不展示入口。
- 不做多设备登录与登录态服务端校验（本地优先，没有服务端可校验）。

## 2. 威胁模型与诚实边界

防什么：

- 别人拿到这台电脑、以**另一个 Windows 账户**或**拷走数据目录**的方式打开数据：没有口令解不开主密钥，密文字段不可读。
- 肩窥/临时离开：自动锁定与手动锁定会把界面挡在锁屏之后。
- 通过界面暴力猜密码：连续失败递增延迟锁定。

不防什么（写清楚，避免过度承诺）：

- 以**同一个 Windows 账户**登录的本地攻击者，可以直接改 `xiangye.db` 里的失败计数、或做离线字典攻击。
  离线的唯一成本是 PBKDF2 迭代次数；失败计数只挡界面，不是密码学防线。
- 字段级加密不是全库加密：`habit.name`、日期、分类 id、标签等非加密列仍是明文；
  账本金额、备注、储蓄目标等 `[enc]` 列才是密文。这是为避开 SQLCipher 编译链的既有取舍。
- 导出包是**明文**（CSV + JSON），导出后请自行保管。

## 3. 密钥层级

```
口令 ──PBKDF2-HMAC-SHA256(盐, 600000 次)──▶ KEK(32B)
                                              │
                                              ▼
                                  AES-256-GCM 解包 wrapped_key
                                              │
                                              ▼
                                        主密钥(32B) ──▶ FieldCipher 解字段
```

- KDF：`pbkdf2-sha256`，迭代 600,000，盐 16 字节随机，输出 32 字节。
  选它是因为标准库 `hashlib` 直接可用，不新增依赖；`kdf_algo` / `kdf_iter` 随账号落库，
  以后换 Argon2id 时可以逐账号升级（登录成功后按新算法重包裹）。
- 包裹：AES-256-GCM，AAD = `xy|auth_account|wrapped_key|v1`，密文格式 `xyk1.<base64url(nonce||ct||tag)>`。
  GCM 的认证标签保证口令错误时解包必然失败，不需要额外校验口令哈希。
- 主密钥仍是 32 字节随机数，**与旧版 `secret.bin` 里的同一把**；改密只换 KEK，不换主密钥，
  所以改密后旧密文全部照常可解。

## 4. 数据模型

账号表在主库里（schema v2），登录前也能读到：

```sql
CREATE TABLE IF NOT EXISTS auth_account (
  username     TEXT PRIMARY KEY,
  provider     TEXT NOT NULL DEFAULT 'local_password',
  kdf_algo     TEXT NOT NULL DEFAULT 'pbkdf2-sha256',
  kdf_iter     INTEGER NOT NULL,
  salt         TEXT NOT NULL,          -- base64url，16 字节
  wrapped_key  TEXT NOT NULL,          -- xyk1.<...>
  failed_count INTEGER NOT NULL DEFAULT 0,
  locked_until INTEGER NOT NULL DEFAULT 0,
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL
);
```

- 一个数据目录对应一个账号；`username` 保留为将来多账号/多 Provider 的键。
- 账号记录本身不加密（否则先有鸡还是先有蛋）；它不包含口令，只有盐、迭代次数与包裹后的主密钥。
- 相关 meta：`auth_last_user`（登录框预填）、`auth_legacy_backup`（迁移出来的旧密钥备份路径）。

## 5. 登录流程

### 5.1 首次设置密码（新装）

1. 打开库（不带 cipher），迁移 schema。
2. 无 `auth_account` 且无密文字段、无 `secret.bin` → 生成 32 字节主密钥。
3. 输账号、口令（≥8 位，不许首尾空格）、确认口令。
4. 派生 KEK，包裹主密钥，写账号记录；界面进入主窗口。

### 5.2 首次设置密码（老实例迁移）

1. 无 `auth_account`，但 `secret.bin` 存在 → 走 DPAPI 解出旧主密钥（解不开就报错退出，绝不重建）。
2. 若库中已有密文行、却既无 `secret.bin` 也无账号记录 → 拒绝设置密码，提示“缺少密钥文件，继续会新建一把钥匙，旧数据将无法解密”。
3. 用新 KEK 包裹同一把主密钥并写账号记录。
4. 把 `secret.bin` 改名为 `secret.bin.migrated`（文件保留，作为一次性回滚备份）；写 meta 记录路径。
5. 从此启动只认口令；设置页会显示旧备份并提供“删除旧密钥备份”，删掉之后 DPAPI 旁路彻底消失。

### 5.3 常规登录

1. 打开库，读账号记录。
2. 若 `locked_until > now`：直接提示剩余秒数，不进入 KDF（避免锁定期间继续试）。
3. 派生 KEK → 解包。成功：清零失败计数，返回主密钥，`db.cipher = FieldCipher(key)`。
4. 失败：`failed_count += 1`；达到阈值后写 `locked_until`，提示剩余次数或锁定时间。
5. 只改计数，不动库内业务数据；任何时候都不删除、不重建数据文件。

## 6. 登录态状态机

| 状态 | 含义 | 可进入页面的条件 |
| --- | --- | --- |
| `setup` | 还没有账号，等待首次设置密码 | 否 |
| `signed_out` | 已退出登录，等待登录 | 否 |
| `active` | 已解锁，正常使用 | 是 |
| `locked` | 手动锁定 / 启动后的登录框 | 否 |
| `expired` | 闲置超时导致会话过期 | 否（需重新输入口令） |

迁移：

```
setup ──设置成功──▶ active
signed_out ──登录成功──▶ active
active ──Ctrl+L / 设置页锁定──▶ locked
active ──15 分钟无操作──▶ expired
locked ──登录成功──▶ active
expired ──登录成功──▶ active
active / locked / expired ──退出登录──▶ signed_out
```

- `locked` 与 `expired` 的区别只在文案和进入原因，鉴权逻辑完全一致（都要重新验证口令）。
- 进入 `locked` / `expired` / `signed_out` 时：`AuthSession` 丢掉内存中的主密钥，
  `db.cipher = None`，专注页秒表暂停刷新；界面切到锁屏层。数据仍在磁盘，重新登录即可恢复。
- 活动判定：窗口内鼠标、键盘、滚轮事件会刷新 `last_active`；每 15 秒检查一次是否超时。

## 7. 错误态文案

| 场景 | 文案 |
| --- | --- |
| 口令太短 | 密码至少 8 位。 |
| 两次不一致 | 两次输入的密码不一致。 |
| 首尾空格 | 密码首尾不能有空格（中间可以）。 |
| 账号不存在 | 找不到这个本地账号。请确认用户名，或使用首次设置时填写的账号。 |
| 密码错误（未锁定） | 密码错误，还可尝试 N 次。 |
| 触发锁定 | 连续失败过多，请在 N 秒后再试。 |
| 锁定中点解锁 | 已锁定，请在 N 秒后再试。 |
| 忘记密码 | 忘记密码后数据无法恢复：主密钥只能用密码解开。程序不会重建空库，也不会删除原文件。 |
| 缺少旧密钥 | 发现已有加密数据，但密钥文件缺失。设置密码会新建一把钥匙，旧数据将无法解密；请先恢复 `secret.bin` 或数据目录备份。 |

所有错误都在登录卡片内就地显示，不弹系统对话框，不关闭登录窗口。

## 8. 改密

- 入口：设置页 →「账号与安全」→ 修改密码。需要当前密码 + 新密码 + 确认。
- 流程：验证当前密码（解包成功）→ 新盐 → 新 KEK → 用**同一把主密钥**重新包裹 → 更新账号记录、清空失败计数。
- 结果：旧密文全部可解（主密钥没变）；旧口令立即失效；`secret.bin` 不再参与。
- 失败与登录共用失败计数，不能借改密绕过锁定。

## 9. 退出、锁定与自动锁定

- 手动锁定：`Ctrl+L` 或设置页「立即锁定」。
- 自动锁定：默认 15 分钟无操作 → `expired`；解锁后回到原页面。
- 退出登录：设置页「退出登录」→ 回到登录页（`signed_out`），不删除数据、不关闭程序。
- 关闭窗口即退出进程；下次启动一律从登录/设置密码开始，不做“记住我”。

## 10. 跨页面守卫落点

守卫集中在一个方法里，所有能触达数据的入口先过它：

- `MainWindow.ensure_unlocked()`：`active` 才放行，并把活动时间刷新；否则切到锁屏层并返回 `False`。
- `MainWindow.navigate(index)`：切页前守卫（导航按钮、`Ctrl+1~7` 都走这里）。
- `MainWindow.refresh_all()`：刷新前守卫（`F5`、页面操作后的统一刷新）。
- `MainWindow.open_quick_entry()`：先 `navigate`，因此同样被拦截。
- `Ctrl+E` 导出：包一层守卫后再调用设置页导出。
- 锁定时 `db.cipher = None`：即使有遗漏的路径直接读表，解密也会抛 `CryptoError`，不会静默返回空值。
- 专注页 `QTimer` 在锁定时停止，解锁后 `reload()` 重新按时间戳续算，不会丢时长。

## 11. AuthProvider 抽象

```python
class AuthProvider:
    id: str                 # local_password | phone_sms | oauth
    label: str
    def available(self) -> bool: ...
    def begin(self, **kwargs) -> dict        # 发起挑战：返回展示信息/挑战句柄
    def complete(self, challenge, secret) -> AuthOutcome  # 校验并返回主密钥
```

所有 provider 的成功出口都必须是**同一把主密钥**（来自 `auth_account.wrapped_key` 或未来的等价记录），
因此“换一种登录方式”不会产生第二套加密数据。

### 11.1 本地账号（已实现）

`LocalPasswordProvider`：用户名 + 口令 → PBKDF2 → KEK → 解包主密钥；含失败计数与锁定。

### 11.2 手机号验证码（仅设计）

- 本版不接短信网关（本地优先、无后端）。`PhoneCodeProvider.available()` 恒为 `False`，界面不展示入口。
- 设计流程：输入手机号 → 本地生成 6 位挑战并显示（开发模式）或由未来可选服务发送 →
  校验通过后仍需**用账号口令解包主密钥**，或由用户选择“手机号 + 恢复口令”双因子。
- 绑定关系存 `auth_identity`（provider、external_id、account_username、verified_at），不存验证码明文。
- 关键约束：短信只是“身份证明”，不能单独替代主密钥的解包因子；否则服务端一被攻破就等于数据被拿走。

### 11.3 绑定手机号（仅设计）

- 入口在设置页，要求已登录 + 当前密码。
- 绑定只写 `auth_identity`，不改 `wrapped_key`；解绑同理。
- 未来可扩展为“手机号 + 独立恢复口令”找回路径，但那意味着多一份可离线尝试的口令材料，需要单独评审。

### 11.4 第三方 OAuth（仅设计）

- 桌面端用系统浏览器 + PKCE + 自定义回调（`xiangye://auth/callback`），不内嵌 WebView。
- OAuth 只证明“你是某个第三方账号”，本地仍要有一份 KEK 才能解包主密钥；
  可选方案是把 `wrapped_key` 再用第三方 token 派生密钥二次包裹（双层包裹），任一因子缺失都解不开。
- 本版 `OAuthProvider.available()` 为 `False`，仅保留接口与回调解析骨架。

## 12. 恢复码：不提供

取舍：

- 提供一次性恢复码，等于把“能解主密钥的第二把钥匙”写在纸上或文件里；
  一旦它与数据目录一起被拷走，密码保护就形同虚设。
- 若恢复码只存本地文件，那它和“把密码写在便签上”没有本质区别，还额外增加实现与误用面。
- 若不提供，忘记密码确实等于数据永久不可读——这一点在设置密码时就明确告知，并用现有导出功能作为
  “主动备份”的兜底（导出包是明文，请自行加密保管）。

结论：默认不提供恢复码；未来若提供，只能是**用户自持、离机保存**的恢复密钥，
且必须在设置时强制确认“已离机保存”，不能默认生成在数据目录里。

## 13. 迁移与兼容

- schema v1 → v2：只新增 `auth_account` 表与索引，`CREATE TABLE IF NOT EXISTS` 幂等，不动旧表。
- 启动顺序改为：打开库（无 cipher）→ 读/建账号 → 解锁 → 设置 `db.cipher` → 业务启动扫描。
- 兼容矩阵：
  - 有 `secret.bin` 无账号：迁移（6.2）。
  - 无 `secret.bin` 无账号、库内有密文：拒绝设置，提示恢复密钥文件。
  - 无 `secret.bin` 无账号、库内无密文：新建主密钥。
  - 有账号：只走口令登录，`secret.bin` 不再被读取。
- 迁移失败时账号记录不写入，`secret.bin` 保持原名；已写入但改名失败时保留原文件并记录 meta，下次启动提示。

## 14. 测试矩阵

| 用例 | 断言 |
| --- | --- |
| 首次设置 | 返回 32 字节主密钥；账号记录字段完整；库未重建 |
| 错误密码 | 抛 `wrong_password`，不返回密钥，`db.cipher` 保持 None |
| 连续失败 | 第 5 次触发 `locked_until`；锁定期内正确密码也被拒 |
| 锁定到期 | 时间推进后可登录，计数清零 |
| 改密 | 旧密文用新密码解出的主密钥仍可解密；旧密码失效 |
| 迁移 | `secret.bin` 改名为 `.migrated`；主密钥与旧密钥相同；旧密文可解 |
| 缺密钥保护 | 有密文无密钥时拒绝设置，不写账号 |
| 状态机 | `active → locked → active`、闲置触发 `expired`、退出到 `signed_out` |
| 跨页拦截 | 锁定后 `navigate/refresh_all` 被拒，当前显示锁屏，`db.cipher is None` |
| 渲染 | `--selftest` 产出首次设置、登录、错误态、锁屏截图 |

## 15. 与 Android 的关系

Android 端可复用同一套“KEK 包裹主密钥”的层级，只把 DPAPI 换成 Keystore/StrongBox；
`AuthProvider` 接口与状态机不变，本地账号先落地，生物识别作为“解锁本地 KEK”的一种 provider。
本仓库暂不包含 Android 实现。
