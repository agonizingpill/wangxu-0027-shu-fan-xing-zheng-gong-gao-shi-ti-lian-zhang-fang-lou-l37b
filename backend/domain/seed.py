"""Populate South Ward's rehearsal stamp dies and historical route exemplars."""
PRECEDENTS = [
    (["premises", "pedestrian"], ["registry", "operations", "accessibility"]),
    (["premises", "pedestrian", "expiry"], ["registry", "operations", "accessibility"]),
    (["pedestrian", "access"], ["registry", "accessibility", "operations"]),
    (["premises", "access"], ["registry", "operations", "accessibility"]),
    (["exhibit", "expiry"], ["registry", "archive"]),
    (["exhibit", "funding"], ["registry", "archive", "finance"]),
    (["funding", "premises"], ["registry", "finance"]),
    (["expiry", "funding"], ["registry", "finance"]),
]

DIES = [
    ("DIE-SW-R", "registry", "operator"),
    ("DIE-SW-A", "accessibility", "admin"),
    ("DIE-SW-O", "operations", "operator"),
    ("DIE-SW-X", "archive", "admin"),
    ("DIE-SW-F", "finance", "admin"),
]


def seed(conn):
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO approval_precedents (code,topics,chapters) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            [(f"SW-{index:02}", topics, chapters) for index, (topics, chapters) in enumerate(PRECEDENTS, 1)],
        )
        cursor.executemany(
            "INSERT INTO stamp_dies (serial,chapter,custodian) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            DIES,
        )
        # Keep the custodian tenure history complete for seeded dies even when the
        # seed runs repeatedly; the partial unique index allows one open tenure/die.
        cursor.executemany(
            "INSERT INTO stamp_die_custody "
            "(serial,custodian,tenure_kind,actor,note) "
            "SELECT %s,%s,'registered',%s,'播种章模初始保管人' "
            "WHERE NOT EXISTS ( "
            "    SELECT 1 FROM stamp_die_custody c WHERE c.serial=%s AND c.ended_at IS NULL)",
            [(serial, custodian, custodian, serial) for serial, _chapter, custodian in DIES],
        )
