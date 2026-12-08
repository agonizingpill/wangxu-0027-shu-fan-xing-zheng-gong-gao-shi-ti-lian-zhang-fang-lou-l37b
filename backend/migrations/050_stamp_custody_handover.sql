-- 印章保管交接：交接台账（以交接自然键幂等）与章模历任保管人履历。
-- 同一枚在册章模的现任保管人始终只有 stamp_dies.custodian 一个；
-- stamp_die_custody 按任期保留历任保管人，未结束任期最多一条。

CREATE TABLE stamp_custody_handovers (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    handover_ref text NOT NULL UNIQUE,
    mode text NOT NULL CHECK (mode IN ('transfer', 'replace')),
    chapter text NOT NULL,
    from_serial text NOT NULL REFERENCES stamp_dies(serial),
    to_serial text NOT NULL REFERENCES stamp_dies(serial),
    from_custodian text NOT NULL REFERENCES users(username),
    to_custodian text NOT NULL REFERENCES users(username),
    reason text,
    actor text NOT NULL REFERENCES users(username),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE stamp_die_custody (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    serial text NOT NULL REFERENCES stamp_dies(serial),
    custodian text NOT NULL REFERENCES users(username),
    tenure_kind text NOT NULL CHECK (tenure_kind IN ('registered', 'handover', 'replacement')),
    handover_ref text REFERENCES stamp_custody_handovers(handover_ref),
    actor text NOT NULL REFERENCES users(username),
    note text,
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz
);

-- 每枚章模至多一条在任履历，保证“一名现任保管人”可由履历侧复核。
CREATE UNIQUE INDEX one_open_custody_tenure
    ON stamp_die_custody (serial) WHERE ended_at IS NULL;
CREATE INDEX stamp_die_custody_serial_started
    ON stamp_die_custody (serial, started_at, id);
CREATE INDEX stamp_custody_handovers_chapter
    ON stamp_custody_handovers (chapter, created_at);

ALTER TABLE stamp_dies
    ADD COLUMN IF NOT EXISTS registered_at timestamptz NOT NULL DEFAULT now();

-- 为迁移前已播种的章模回填初始保管人履历。
INSERT INTO stamp_die_custody (serial, custodian, tenure_kind, actor, note, started_at)
SELECT d.serial, d.custodian, 'registered', d.custodian,
       '初始登记保管人（迁移回填）', COALESCE(d.registered_at, now())
FROM stamp_dies d
WHERE NOT EXISTS (
    SELECT 1 FROM stamp_die_custody c
    WHERE c.serial = d.serial AND c.tenure_kind = 'registered'
);
