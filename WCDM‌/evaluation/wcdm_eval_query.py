"""生产库只读评估取数脚本。

纪律：
- 全程 SET TRANSACTION READ ONLY，仅 SELECT，不写不改不补全；
- 每条 SQL 与结果原样记录到 SQL_LOG，保证可追溯、可复现；
- 缺失/异常以真实 NULL/计数呈现，不做任何估算填充。
"""
import json
from datetime import datetime, timezone

import psycopg

DSN = "postgresql://postgres:postgres@192.168.0.214:5432/wcdm"
LOG_COUNT_TABLES = ("audit_log", "agent_run_event", "scale_review_audit")
SQL_LOG = []
RESULT = {}


def run(cur, name, sql, params=None):
    cur.execute(sql, params or ())
    cols = [d[0] for d in cur.description] if cur.description else []
    rows = [dict(zip(cols, r)) for r in cur.fetchall()] if cols else []
    # datetime/date 转字符串，便于 JSON 序列化
    def norm(v):
        if isinstance(v, (datetime,)):
            return v.isoformat()
        return v
    rows = [{k: norm(v) for k, v in row.items()} for row in rows]
    SQL_LOG.append({"name": name, "sql": " ".join(sql.split()), "row_count": len(rows)})
    RESULT[name] = rows
    return rows


with psycopg.connect(DSN, client_encoding="UTF8") as conn, conn.cursor() as cur:
    conn.execute("SET TRANSACTION READ ONLY")
    conn.execute("SET client_encoding TO 'UTF8'")

    # ---------- 0. 数据源身份与时间范围 ----------
    run(cur, "db_identity", """
        SELECT current_database() AS db, current_user AS usr,
               inet_server_addr() AS host, inet_server_port() AS port,
               now() AS db_now, current_setting('server_version') AS pg_ver
    """)
    run(cur, "time_range", """
        SELECT 'task' AS tbl, min(created_at) AS min_t, max(created_at) AS max_t FROM task
        UNION ALL SELECT 'task_completion', min(created_at), max(created_at) FROM task_completion
        UNION ALL SELECT 'scale_submission', min(created_at), max(created_at) FROM scale_submission
        UNION ALL SELECT 'health_plan', min(created_at), max(created_at) FROM health_plan
        UNION ALL SELECT 'audit_log', min(created_at), max(created_at) FROM audit_log
        UNION ALL SELECT 'message', min(created_at), max(created_at) FROM message
    """)

    # ---------- 1. 任务打卡依从性 ----------
    run(cur, "task_overview", """
        SELECT count(*) AS total,
               count(*) FILTER (WHERE status='DONE') AS done,
               count(*) FILTER (WHERE status='PENDING') AS pending,
               count(*) FILTER (WHERE is_must) AS must_cnt,
               count(*) FILTER (WHERE frequency LIKE %s OR frequency LIKE %s) AS daily_cnt,
               count(*) FILTER (WHERE due_at IS NULL) AS null_due
        FROM task
    """, ("%每日%", "%每天%"))
    run(cur, "task_by_patient", """
        SELECT p.id AS patient_id, p.name,
               count(t.*) AS tasks,
               count(t.*) FILTER (WHERE t.status='DONE') AS done,
               count(DISTINCT tc.id) AS completions
        FROM patient p
        LEFT JOIN task t ON t.patient_id=p.id
        LEFT JOIN task_completion tc ON tc.task_id=t.id
        GROUP BY p.id, p.name ORDER BY p.id
    """)
    run(cur, "completion_checkin_dates", """
        SELECT tc.id, tc.task_id, tc.patient_id, tc.completed_at,
               tc.feedback->>'checkin_date' AS checkin_date,
               tc.feedback->>'source' AS source,
               CASE WHEN tc.feedback ? 'inherited_from_task' THEN true ELSE false END AS inherited
        FROM task_completion tc ORDER BY tc.id
    """)
    run(cur, "completion_anomaly", """
        SELECT
          count(*) FILTER (WHERE completed_at IS NULL) AS null_completed_at,
          count(*) FILTER (WHERE feedback IS NULL) AS null_feedback,
          count(*) FILTER (WHERE feedback->>'checkin_date' IS NULL) AS null_checkin_date,
          count(*) FILTER (WHERE tc.task_id NOT IN (SELECT id FROM task)) AS orphan_task_fk
        FROM task_completion tc
    """)
    run(cur, "task_no_completion", """
        SELECT t.id, t.patient_id, t.category, left(t.title,30) AS title, t.status, t.period_key
        FROM task t
        WHERE NOT EXISTS (SELECT 1 FROM task_completion tc WHERE tc.task_id=t.id)
        ORDER BY t.patient_id, t.id
    """)
    run(cur, "daily_checkin_by_date", """
        SELECT feedback->>'checkin_date' AS d, count(*) AS cnt,
               count(DISTINCT task_id) AS tasks, count(DISTINCT patient_id) AS patients
        FROM task_completion
        WHERE feedback->>'checkin_date' IS NOT NULL
        GROUP BY 1 ORDER BY 1
    """)

    # ---------- 2. 量表评估完成情况 ----------
    run(cur, "scale_definition_cnt", "SELECT count(*) AS cnt, count(*) FILTER (WHERE is_active) AS active FROM scale_definition")
    run(cur, "scale_binding_status", """
        SELECT status, count(*) AS cnt FROM scale_binding GROUP BY status ORDER BY cnt DESC
    """)
    run(cur, "scale_binding_by_code", """
        SELECT scale_code, scale_name, count(*) AS bindings,
               count(*) FILTER (WHERE status='DONE') AS done,
               count(*) FILTER (WHERE status='PENDING') AS pending
        FROM scale_binding GROUP BY scale_code, scale_name ORDER BY bindings DESC
    """)
    run(cur, "scale_submission_detail", """
        SELECT ss.id, ss.binding_id, ss.task_id, ss.patient_id, ss.scale_id,
               ss.status, ss.total_score, ss.level, ss.submitted_at, ss.created_at
        FROM scale_submission ss ORDER BY ss.id
    """)
    run(cur, "scale_binding_no_submission", """
        SELECT sb.id, sb.patient_id, sb.scale_code, sb.scale_name, sb.status, sb.period_key
        FROM scale_binding sb
        WHERE NOT EXISTS (SELECT 1 FROM scale_submission ss WHERE ss.binding_id=sb.id)
        ORDER BY sb.patient_id, sb.id
    """)
    run(cur, "scale_submission_anomaly", """
        SELECT count(*) FILTER (WHERE submitted_at IS NULL) AS null_submitted,
               count(*) FILTER (WHERE total_score IS NULL) AS null_score,
               count(*) FILTER (WHERE level IS NULL) AS null_level
        FROM scale_submission
    """)

    # ---------- 3. 健康计划执行质量 ----------
    run(cur, "plan_status", "SELECT status, confirmation, source, count(*) AS cnt FROM health_plan GROUP BY 1,2,3 ORDER BY cnt DESC")
    run(cur, "plan_by_patient", """
        SELECT patient_id, count(*) AS plans,
               min(created_at) AS first_plan, max(created_at) AS last_plan,
               count(*) FILTER (WHERE confirmation='CONFIRMED') AS confirmed,
               count(*) FILTER (WHERE valid_from IS NULL) AS null_valid_from
        FROM health_plan GROUP BY patient_id ORDER BY patient_id
    """)
    run(cur, "plan_child_counts", """
        SELECT hp.id AS plan_id, hp.patient_id, hp.status,
          (SELECT count(*) FROM plan_goal g WHERE g.plan_id=hp.id) AS goals,
          (SELECT count(*) FROM plan_goal_target gt JOIN plan_goal g ON g.id=gt.goal_id WHERE g.plan_id=hp.id) AS targets,
          (SELECT count(*) FROM plan_baseline_metric b WHERE b.plan_id=hp.id) AS baselines,
          (SELECT count(*) FROM plan_diagnosis d WHERE d.plan_id=hp.id) AS diagnoses,
          (SELECT count(*) FROM plan_exercise e WHERE e.plan_id=hp.id) AS exercises,
          (SELECT count(*) FROM plan_nutrition_rule n WHERE n.plan_id=hp.id) AS nutrition,
          (SELECT count(*) FROM plan_lifestyle l WHERE l.plan_id=hp.id) AS lifestyle,
          (SELECT count(*) FROM plan_predictive_intervention pi WHERE pi.plan_id=hp.id) AS interventions,
          (SELECT count(*) FROM plan_revision r WHERE r.plan_id=hp.id) AS revisions
        FROM health_plan hp ORDER BY hp.id
    """)
    run(cur, "baseline_metric_missing", """
        SELECT count(*) AS total,
               count(*) FILTER (WHERE value IS NULL) AS null_value,
               count(*) FILTER (WHERE status IS NULL) AS null_status,
               count(*) FILTER (WHERE status=%s) AS unmeasured
        FROM plan_baseline_metric
    """, ("未测量",))
    run(cur, "goal_target_missing", """
        SELECT count(*) AS total,
               count(*) FILTER (WHERE value IS NULL) AS null_value,
               count(*) FILTER (WHERE operator IS NULL) AS null_operator
        FROM plan_goal_target
    """)
    run(cur, "plan_revision_detail", "SELECT id, plan_id, doctor_name, revision_no, status, published_at FROM plan_revision ORDER BY id")

    # ---------- 4. 数据完整性与审计 ----------
    run(cur, "fk_orphan_check", """
        SELECT 'task->health_plan' AS ref, count(*) AS orphan FROM task t WHERE NOT EXISTS (SELECT 1 FROM health_plan h WHERE h.id=t.plan_id)
        UNION ALL SELECT 'task_completion->task', count(*) FROM task_completion c WHERE NOT EXISTS (SELECT 1 FROM task t WHERE t.id=c.task_id)
        UNION ALL SELECT 'task_completion->patient', count(*) FROM task_completion c WHERE NOT EXISTS (SELECT 1 FROM patient p WHERE p.id=c.patient_id)
        UNION ALL SELECT 'scale_binding->task', count(*) FROM scale_binding b WHERE NOT EXISTS (SELECT 1 FROM task t WHERE t.id=b.task_id)
        UNION ALL SELECT 'scale_submission->binding', count(*) FROM scale_submission s WHERE NOT EXISTS (SELECT 1 FROM scale_binding b WHERE b.id=s.binding_id)
        UNION ALL SELECT 'plan_goal->health_plan', count(*) FROM plan_goal g WHERE NOT EXISTS (SELECT 1 FROM health_plan h WHERE h.id=g.plan_id)
        UNION ALL SELECT 'message->conversation', count(*) FROM message m WHERE NOT EXISTS (SELECT 1 FROM conversation c WHERE c.id=m.conversation_id)
        UNION ALL SELECT 'conversation->patient', count(*) FROM conversation c WHERE NOT EXISTS (SELECT 1 FROM patient p WHERE p.id=c.patient_id)
    """)
    run(cur, "patient_completeness", """
        SELECT id, ooh_patient_id,
               (name IS NULL) AS name_null, (phone IS NULL) AS phone_null,
               (open_id IS NULL) AS openid_null, (diseases IS NULL) AS diseases_null
        FROM patient ORDER BY id
    """)
    run(cur, "audit_overview", """
        SELECT hook, action, count(*) AS cnt, min(created_at) AS first_at, max(created_at) AS last_at
        FROM audit_log GROUP BY hook, action ORDER BY cnt DESC
    """)
    run(cur, "audit_trace_gap", """
        SELECT count(*) AS total,
               count(*) FILTER (WHERE trace_id IS NULL) AS null_trace,
               count(*) FILTER (WHERE patient_id IS NULL) AS null_patient,
               count(DISTINCT trace_id) AS distinct_trace
        FROM audit_log
    """)
    run(cur, "message_role_dist", """
        SELECT role, count(*) AS cnt,
               count(*) FILTER (WHERE content IS NULL) AS null_content,
               count(*) FILTER (WHERE tool_calls IS NOT NULL) AS with_tool_calls
        FROM message GROUP BY role ORDER BY cnt DESC
    """)
    run(cur, "table_rowcounts", """
        SELECT relname AS table_name, n_live_tup AS approx_rows
        FROM pg_stat_user_tables ORDER BY relname
    """)
    # 精确行数：n_live_tup 仅为统计估算，评估口径以 count(*) 实测为准
    cur.execute("SELECT relname FROM pg_stat_user_tables ORDER BY relname")
    table_names = [row[0] for row in cur.fetchall()]
    for tname in table_names:
        run(cur, f"exact_count__{tname}", f"SELECT count(*) AS exact_rows FROM {tname}")

# 这些结果保留原 PG 历史口径；MongoDB 新日志尚未合并，避免被误读为全量。
SOURCES = {
    "audit_overview": "postgresql_history_only: audit_log 未合并 MongoDB 新数据",
    "audit_trace_gap": "postgresql_history_only: audit_log 未合并 MongoDB 新数据",
    "time_range": "仅 audit_log 行为 postgresql_history_only；其余表为 PostgreSQL",
    "table_rowcounts": "PostgreSQL 统计估算；audit_log/agent_run_event/scale_review_audit 不含 MongoDB 新数据",
}
for tname in LOG_COUNT_TABLES:
    if tname in table_names:
        SOURCES[f"exact_count__{tname}"] = (
            f"postgresql_history_only: {tname} 未合并 MongoDB 新数据"
        )

out = {
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "sql_log": SQL_LOG,
    "results": RESULT,
    "sources": SOURCES,
}
with open("/tmp/wcdm_eval_data.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2, default=str)
print("SQL statements executed:", len(SQL_LOG))
print("result sections:", len(RESULT))
print("saved -> /tmp/wcdm_eval_data.json")
