-- 向野 · Windows 桌面版本地库 schema（v1）
-- 约定：金额在内存中为整数分（*_cents），落盘时敏感列以 AES-256-GCM 密文（TEXT）保存；
--      时间 *_ms 毫秒；日期 local_date 为 YYYY-MM-DD。
-- 加密列在注释中标明 [enc]，AAD 绑定 表名|列名，防止密文被搬到别的列。

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS template (
  id                 TEXT PRIMARY KEY,
  name               TEXT NOT NULL,
  habit_ids          TEXT NOT NULL DEFAULT '[]',
  focus_preset_ms    INTEGER NOT NULL DEFAULT 0,
  budget_limit_cents TEXT,             -- [enc]
  accent             TEXT,
  is_preset          INTEGER NOT NULL DEFAULT 0,
  created_at         INTEGER NOT NULL,
  updated_at         INTEGER NOT NULL,
  deleted_at         INTEGER
);

CREATE TABLE IF NOT EXISTS habit (
  id                  TEXT PRIMARY KEY,
  name                TEXT NOT NULL,
  template_id         TEXT,
  cadence             TEXT NOT NULL DEFAULT 'daily',
  target_per_week     INTEGER NOT NULL DEFAULT 7,
  default_txn_cents   TEXT,            -- [enc]
  default_category_id TEXT,
  tag_ids             TEXT NOT NULL DEFAULT '[]',
  remark              TEXT,            -- [enc]
  created_at          INTEGER NOT NULL,
  updated_at          INTEGER NOT NULL,
  archived_at         INTEGER,
  deleted_at          INTEGER
);
CREATE INDEX IF NOT EXISTS idx_habit_template ON habit(template_id);

CREATE TABLE IF NOT EXISTS checkin (
  id          TEXT PRIMARY KEY,
  habit_id    TEXT NOT NULL,
  local_date  TEXT NOT NULL,
  status      TEXT NOT NULL,
  source      TEXT NOT NULL DEFAULT 'manual',
  tag_ids     TEXT NOT NULL DEFAULT '[]',
  remark      TEXT,                    -- [enc]
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  deleted_at  INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_checkin_habit_date ON checkin(habit_id, local_date);

CREATE TABLE IF NOT EXISTS focus_session (
  id                    TEXT PRIMARY KEY,
  state                 TEXT NOT NULL,
  start_ms              INTEGER NOT NULL,
  start_elapsed_ms      INTEGER,
  paused_intervals      TEXT NOT NULL DEFAULT '[]',
  end_ms                INTEGER,
  focused_ms            INTEGER,
  last_persisted_at_ms  INTEGER NOT NULL,
  max_observed_ms       INTEGER NOT NULL DEFAULT 0,
  clock_anomaly         INTEGER NOT NULL DEFAULT 0,
  target_ms             INTEGER,
  remind_start          INTEGER,
  remind_end            INTEGER,
  template_id           TEXT,
  habit_id              TEXT,
  tag_ids               TEXT NOT NULL DEFAULT '[]',
  remark                TEXT,          -- [enc]
  created_at            INTEGER NOT NULL,
  updated_at            INTEGER NOT NULL,
  deleted_at            INTEGER
);
CREATE INDEX IF NOT EXISTS idx_session_start ON focus_session(start_ms);
CREATE INDEX IF NOT EXISTS idx_session_state ON focus_session(state);

CREATE TABLE IF NOT EXISTS txn (
  id            TEXT PRIMARY KEY,
  amount_cents  TEXT NOT NULL,         -- [enc] 整数分的密文
  type          TEXT NOT NULL,
  category_id   TEXT,
  category_name TEXT,                  -- [enc]
  is_impulse    INTEGER NOT NULL DEFAULT 0,
  impulse_side  TEXT,                  -- 'impulse' / 'clear'，成对标签的取向
  impulse_text  TEXT,                  -- [enc] 当时选中的具体文案
  occurred_at   INTEGER NOT NULL,
  local_date    TEXT NOT NULL,
  source        TEXT NOT NULL DEFAULT 'manual',
  rule_run_id   TEXT,
  goal_id       TEXT,
  template_id   TEXT,
  tag_ids       TEXT NOT NULL DEFAULT '[]',
  remark        TEXT,                  -- [enc]
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  deleted_at    INTEGER
);
CREATE INDEX IF NOT EXISTS idx_txn_date ON txn(local_date);
CREATE INDEX IF NOT EXISTS idx_txn_category ON txn(category_id, local_date);

CREATE TABLE IF NOT EXISTS rule (
  id             TEXT PRIMARY KEY,
  name           TEXT NOT NULL,
  trigger_type   TEXT NOT NULL,
  trigger_ref_id TEXT,
  action_type    TEXT NOT NULL,
  action_payload TEXT NOT NULL,        -- [enc] JSON 密文（可能含金额）
  enabled        INTEGER NOT NULL DEFAULT 1,
  created_at     INTEGER NOT NULL,
  updated_at     INTEGER NOT NULL,
  deleted_at     INTEGER
);

CREATE TABLE IF NOT EXISTS rule_run (
  id               TEXT PRIMARY KEY,
  rule_id          TEXT NOT NULL,
  trigger_event_id TEXT NOT NULL,
  result_type      TEXT NOT NULL,
  result_id        TEXT,
  status           TEXT NOT NULL DEFAULT 'applied',
  created_at       INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_rule_run ON rule_run(rule_id, trigger_event_id);

CREATE TABLE IF NOT EXISTS time_asset_entry (
  id               TEXT PRIMARY KEY,
  delta_ms         TEXT NOT NULL,      -- [enc]
  reason           TEXT NOT NULL,
  ref_id           TEXT,
  balance_after_ms TEXT NOT NULL,      -- [enc]
  created_at       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_created ON time_asset_entry(created_at);

CREATE TABLE IF NOT EXISTS savings_goal (
  id           TEXT PRIMARY KEY,
  name         TEXT NOT NULL,          -- [enc]
  target_cents TEXT NOT NULL,          -- [enc]
  deadline     TEXT,
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL,
  deleted_at   INTEGER
);

CREATE TABLE IF NOT EXISTS reminder (
  id         TEXT PRIMARY KEY,
  kind       TEXT NOT NULL,
  severity   TEXT NOT NULL,
  ref_type   TEXT NOT NULL,
  ref_id     TEXT NOT NULL,
  title      TEXT NOT NULL,            -- [enc]
  body       TEXT NOT NULL,            -- [enc]
  state      TEXT NOT NULL DEFAULT 'unread',
  period_key TEXT NOT NULL,
  due_at     INTEGER,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_reminder ON reminder(kind, ref_id, period_key);
CREATE INDEX IF NOT EXISTS idx_reminder_state ON reminder(state, severity);

CREATE TABLE IF NOT EXISTS tag (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  kind       TEXT NOT NULL,
  builtin    INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_outbox (
  id         TEXT PRIMARY KEY,
  entity     TEXT NOT NULL,
  entity_id  TEXT NOT NULL,
  op         TEXT NOT NULL,
  payload    TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  synced_at  INTEGER
);

CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- 登录账号（schema v2）：只存盐、KDF 参数与包裹后的主密钥，不存口令。
CREATE TABLE IF NOT EXISTS auth_account (
  username     TEXT PRIMARY KEY,
  provider     TEXT NOT NULL DEFAULT 'local_password',
  kdf_algo     TEXT NOT NULL DEFAULT 'pbkdf2-sha256',
  kdf_iter     INTEGER NOT NULL,
  salt         TEXT NOT NULL,
  wrapped_key  TEXT NOT NULL,
  failed_count INTEGER NOT NULL DEFAULT 0,
  locked_until INTEGER NOT NULL DEFAULT 0,
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL
);

-- 同步冲突（schema v3）：远端记录先落在这里等用户裁决，不覆盖本地。
CREATE TABLE IF NOT EXISTS sync_conflict (
  table_name     TEXT NOT NULL,
  record_id      TEXT NOT NULL,
  remote_json    TEXT NOT NULL,   -- [enc] 远端记录的明文 JSON，用本地主密钥加密
  local_updated  INTEGER NOT NULL,
  remote_updated INTEGER NOT NULL,
  created_at     INTEGER NOT NULL,
  PRIMARY KEY (table_name, record_id)
);

-- 热点源（schema v4）：P0 只有手动粘贴，内置源 P1 再落库。
CREATE TABLE IF NOT EXISTS inspiration_source (
  id            TEXT PRIMARY KEY,
  tier          INTEGER NOT NULL,
  kind          TEXT NOT NULL,
  name          TEXT NOT NULL,
  url           TEXT,                     -- [enc] 自定义源地址
  builtin       INTEGER NOT NULL DEFAULT 0,
  enabled       INTEGER NOT NULL DEFAULT 1,
  sort_order    INTEGER NOT NULL DEFAULT 0,
  options_json  TEXT NOT NULL DEFAULT '{}',
  last_ok_at    INTEGER,
  last_error    TEXT,
  last_error_at INTEGER,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  deleted_at    INTEGER
);

-- 抓取批次（仅本机，不参与同步/导出）
CREATE TABLE IF NOT EXISTS inspiration_batch (
  id          TEXT PRIMARY KEY,
  source_id   TEXT,
  tier        INTEGER NOT NULL,
  started_at  INTEGER NOT NULL,
  finished_at INTEGER,
  status      TEXT NOT NULL,
  item_count  INTEGER NOT NULL DEFAULT 0,
  error_code  TEXT
);
CREATE INDEX IF NOT EXISTS idx_batch_source ON inspiration_batch(source_id, finished_at);

-- 热点缓存条目（仅本机，不参与同步/导出）：只存标题/链接/来源/排名/时间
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
CREATE UNIQUE INDEX IF NOT EXISTS uq_item_batch_url
  ON inspiration_item(batch_id, url) WHERE url <> '';
CREATE INDEX IF NOT EXISTS idx_item_fetched ON inspiration_item(fetched_at);

-- 已存灵感（参与同步）：快照字段保证缓存清理后仍可读
CREATE TABLE IF NOT EXISTS inspiration_saved (
  id          TEXT PRIMARY KEY,
  item_id     TEXT,
  title       TEXT NOT NULL,
  url         TEXT NOT NULL,
  source_name TEXT NOT NULL,
  note        TEXT,                       -- [enc]
  tag_ids     TEXT NOT NULL DEFAULT '[]',
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  deleted_at  INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_url
  ON inspiration_saved(url) WHERE deleted_at IS NULL AND url <> '';

-- 今天做一件（参与同步）
CREATE TABLE IF NOT EXISTS inspiration_task (
  id          TEXT PRIMARY KEY,
  saved_id    TEXT,
  item_id     TEXT,
  title       TEXT NOT NULL,
  local_date  TEXT NOT NULL,
  habit_id    TEXT,
  template_id TEXT,
  state       TEXT NOT NULL DEFAULT 'pending',
  note        TEXT,                       -- [enc]
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  deleted_at  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_task_date_state ON inspiration_task(local_date, state);
CREATE INDEX IF NOT EXISTS idx_task_habit ON inspiration_task(habit_id);
