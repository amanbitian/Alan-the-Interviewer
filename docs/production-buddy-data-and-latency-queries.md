# Production Buddy: where data lives, and read-only queries

This is for checking production Buddy (vetting_engine MySQL): latency, models, cost, transcripts.
Table and column names come from the TypeORM entities in
`vetting_engine/server/domain/entities/alan/` and from `BuddyMonitoringService`.

**Run these on a read replica with a read-only user.** Every query is a `SELECT`. The queries
return aggregates only; none of them select transcript text, resumes or LLM payloads, because
those columns contain candidate personal data. They use MySQL 8 window functions.

---

## 1. Where things are stored

| What you want | Table | Key columns |
|---|---|---|
| Interviews (one row each) | `alan_interview_sessions` | `id`, `user_id`, `status`, `interview_type`, `started_at`, `completed_at`, `duration_seconds`, `recommended_action`, `prompt_version`, `scorer_prompt_version`, `plan_generation_status`, `network_unstable`, `network_telemetry` (JSON), `tab_switch_count`, `fullscreen_exit_count` |
| **Transcript** (one row per spoken turn) | `alan_interview_turns` | `session_id`, `sequence_num`, `role` (`interviewer` / `candidate`), `content_text`, `answer_classification`, `audio_gcs_path` |
| **Turn timings** | `alan_interview_turns` | see §2 |
| Every LLM call (latency, tokens, cache, errors) | `alan_llm_calls` | `session_id`, `call_type`, `provider`, `model`, `prompt_id`, `latency_ms`, `input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`, `is_error`, `error_name`, `error_message`, `request` / `response` (JSON, contains personal data) |
| M4 per-turn evaluation | `alan_turn_evaluations` | `turn_id`, `session_id`, `classification`, `confidence`, `needs_followup`, `stage_id`, `branch_fired`, `latency_ms`, `input_tokens`, `output_tokens`, `repaired` |
| **Which models are configured** | `alan_brain_prompts` + `alan_ai_models` | `prompt_key`, `challenge_id`, `version`, `is_active`, `model_id` → `alan_ai_models.model_name`, `provider` |
| Production system prompts | `alan_brain_prompts` | `content` (export these to load into the local Buddy with `scripts/import_prompts.py`) |
| Interview plan | `alan_interview_plans` | per session |
| Brain state / per-turn snapshots | `alan_interview_states`, `alan_turn_state_snapshots` | `state_json` |
| Scores, report, routing | `alan_track_scores`, `alan_final_reports`, `alan_risk_flags`, `alan_interview_summaries` | per session |
| Claims, evidence, chronology | `alan_claims`, `alan_evidence`, `alan_timeline_nodes`, `alan_timeline_issues`, `alan_contradictions` | per session |
| Audio, face snapshots | `alan_media_artifacts` | `type`, `gcs_path`, `size_bytes`, `duration_ms` |
| Full video recording | `vetting_video_recording` | `track_challenge_id`, `type = 'ALAN_INTERVIEW'`, `recording_url`, `video_length`, `status` |
| Reviewer decisions | `alan_reviewer_dispositions` | `session_id`, `action`, `notes` |
| Candidate feedback | `alan_interview_session_feedback` | `rating`, `tags`, `comment` |
| Audit trail | `alan_audit_log` | `session_id`, `actor_type`, `action`, `payload` |
| Liveness | `alan_liveness_results` | per session |
| Unused | `alan_transcripts` | Defined but never written; read transcripts from `alan_interview_turns` |

---

## 2. What the turn timing columns mean (`alan_interview_turns`)

| Column | On which row | Meaning |
|---|---|---|
| `started_at` / `ended_at` | candidate | Start and end of the candidate's speech for that answer |
| `candidate_response_started_at` | candidate | When the candidate started answering |
| `answer_duration_ms` | candidate | `ended_at − candidate_response_started_at` (how long they spoke) |
| `response_start_latency_ms` | candidate | **Candidate's thinking time**: Buddy's speech ended → candidate started. *Not* Buddy's latency |
| `brain_processing_duration_ms` | candidate | **Server time inside the brain** for this turn (M4 + any follow-up + decision) |
| `tts_playback_started_at` / `tts_playback_ended_at` | interviewer | When Buddy's audio started and stopped playing in the browser |
| `tts_delivery_ms` | interviewer | How long Buddy's audio played (`playback_ended − playback_started`), *not* time to first audio |
| `tts_generated_ms`, `tts_provider`, `tts_model` | interviewer | Speech-synthesis generation time and which provider produced it |
| **Buddy's turn latency** (computed) | join | Candidate `ended_at` → next interviewer row's `tts_playback_started_at` (`sequence_num + 1`). This is what the Monitoring page calls "Human → AI" |
| `total_utterance_latency_ms`, `gcs_upload_duration_ms`, `tts_duration_ms`, `response_delay_ms` | — | Not written by the current orchestrator code; expect them to be mostly NULL |

---

## 3. Queries

### 3.1 Interview volume

```sql
SELECT DATE_FORMAT(created_at, '%Y-%m') AS month, status, interview_type, COUNT(*) AS sessions
FROM alan_interview_sessions
GROUP BY month, status, interview_type
ORDER BY month DESC, sessions DESC;
```

### 3.2 Buddy's turn latency (candidate stops → Buddy's audio starts): p50 / p95 / p99

The join and filters are exactly what the Monitoring page's "Human → AI" metric uses
(`BuddyMonitoringService`): pair each turn with the previous one in the same session, and keep
gaps between 0 and 60 s. The only additions are the per-month split and p50/p99.

```sql
WITH pairs AS (
  SELECT TIMESTAMPDIFF(MICROSECOND, prev.ended_at, cur.tts_playback_started_at) / 1000.0 AS ms,
         DATE_FORMAT(s.created_at, '%Y-%m') AS month
  FROM alan_interview_turns cur
  JOIN alan_interview_turns prev
    ON prev.session_id = cur.session_id AND prev.sequence_num = cur.sequence_num - 1
  JOIN alan_interview_sessions s ON s.id = cur.session_id
  WHERE prev.ended_at IS NOT NULL AND cur.tts_playback_started_at IS NOT NULL
    AND TIMESTAMPDIFF(MICROSECOND, prev.ended_at, cur.tts_playback_started_at) BETWEEN 0 AND 60000000
    AND s.created_at >= NOW() - INTERVAL 90 DAY
),
ranked AS (
  SELECT month, ms,
         ROW_NUMBER() OVER (PARTITION BY month ORDER BY ms) AS rn,
         COUNT(*)     OVER (PARTITION BY month)             AS n
  FROM pairs
)
SELECT month, MAX(n) AS turns,
       MAX(CASE WHEN rn = CEIL(0.50 * n) THEN ms END) AS p50_ms,
       MAX(CASE WHEN rn = CEIL(0.95 * n) THEN ms END) AS p95_ms,
       MAX(CASE WHEN rn = CEIL(0.99 * n) THEN ms END) AS p99_ms
FROM ranked GROUP BY month ORDER BY month DESC;
```

### 3.3 Server-side brain time per turn (excludes network, speech-to-text and text-to-speech)

```sql
WITH t AS (
  SELECT brain_processing_duration_ms AS ms,
         ROW_NUMBER() OVER (ORDER BY brain_processing_duration_ms) AS rn,
         COUNT(*) OVER () AS n
  FROM alan_interview_turns
  WHERE role = 'candidate' AND brain_processing_duration_ms IS NOT NULL
    AND created_at >= NOW() - INTERVAL 30 DAY
)
SELECT MAX(n) AS turns,
       MAX(CASE WHEN rn = CEIL(0.50 * n) THEN ms END) AS p50_ms,
       MAX(CASE WHEN rn = CEIL(0.95 * n) THEN ms END) AS p95_ms,
       MAX(CASE WHEN rn = CEIL(0.99 * n) THEN ms END) AS p99_ms
FROM t;
```

### 3.4 LLM latency, errors and output size by step and model

```sql
WITH c AS (
  SELECT call_type, provider, model, latency_ms, is_error, output_tokens,
         ROW_NUMBER() OVER (PARTITION BY call_type, model ORDER BY latency_ms) AS rn,
         COUNT(*)     OVER (PARTITION BY call_type, model)                    AS n
  FROM alan_llm_calls
  WHERE created_at >= NOW() - INTERVAL 30 DAY
)
SELECT call_type, provider, model, MAX(n) AS calls,
       ROUND(100 * AVG(is_error), 2)                     AS error_pct,
       MAX(CASE WHEN rn = CEIL(0.50 * n) THEN latency_ms END) AS p50_ms,
       MAX(CASE WHEN rn = CEIL(0.95 * n) THEN latency_ms END) AS p95_ms,
       MAX(CASE WHEN rn = CEIL(0.99 * n) THEN latency_ms END) AS p99_ms,
       ROUND(AVG(output_tokens))                          AS avg_output_tokens
FROM c GROUP BY call_type, provider, model
ORDER BY call_type, calls DESC;
```

### 3.5 Prompt-cache hit rate (is the static prompt prefix actually cached?)

```sql
SELECT call_type, model,
       SUM(input_tokens)                     AS input_tokens,
       SUM(COALESCE(cache_read_input_tokens, 0)) AS cached_tokens,
       ROUND(100 * SUM(COALESCE(cache_read_input_tokens, 0)) / NULLIF(SUM(input_tokens), 0), 1) AS cache_hit_pct
FROM alan_llm_calls
WHERE created_at >= NOW() - INTERVAL 30 DAY AND is_error = 0
GROUP BY call_type, model ORDER BY input_tokens DESC;
```

Note: for Anthropic, `input_tokens` excludes cached tokens, so the percentage above understates the
hit rate there. Compare `cached_tokens` against `input_tokens + cached_tokens` for Claude rows.

### 3.6 Errors by type (timeouts, rate limits, provider failures)

```sql
SELECT DATE(created_at) AS day, provider, call_type, error_name, COUNT(*) AS errors
FROM alan_llm_calls
WHERE is_error = 1 AND created_at >= NOW() - INTERVAL 14 DAY
GROUP BY day, provider, call_type, error_name
ORDER BY day DESC, errors DESC;
```

### 3.7 Which model each step is configured to use

```sql
SELECT p.prompt_key, p.challenge_id, p.version, m.model_name, m.provider, p.updated_at
FROM alan_brain_prompts p
LEFT JOIN alan_ai_models m ON m.id = p.model_id
WHERE p.is_active = 1 AND p.category = 'system_prompt'
ORDER BY p.prompt_key, p.challenge_id;
```

### 3.8 Which models were actually called (includes fallbacks)

```sql
SELECT call_type, provider, model, COUNT(*) AS calls
FROM alan_llm_calls
WHERE created_at >= NOW() - INTERVAL 30 DAY
GROUP BY call_type, provider, model
ORDER BY call_type, calls DESC;
```

If a step shows calls on a model that 3.7 doesn't configure for it, those are fallback calls.

### 3.9 Tokens per interview (for the cost estimate)

```sql
WITH per_session AS (
  SELECT session_id, model,
         SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
         SUM(COALESCE(cache_read_input_tokens, 0)) AS cached_tokens, COUNT(*) AS calls
  FROM alan_llm_calls
  WHERE session_id IS NOT NULL AND created_at >= NOW() - INTERVAL 30 DAY
  GROUP BY session_id, model
)
SELECT model, COUNT(DISTINCT session_id) AS sessions,
       ROUND(AVG(calls)) AS avg_calls, ROUND(AVG(input_tokens)) AS avg_input,
       ROUND(AVG(cached_tokens)) AS avg_cached, ROUND(AVG(output_tokens)) AS avg_output
FROM per_session GROUP BY model ORDER BY sessions DESC;
```

### 3.10 Interview shape: duration, turns, spoken minutes

```sql
SELECT COUNT(*) AS completed_sessions,
       ROUND(AVG(s.duration_seconds) / 60, 1) AS avg_minutes,
       ROUND(AVG(t.turns), 1)                 AS avg_candidate_turns,
       ROUND(AVG(t.answer_ms) / 60000, 1)     AS avg_candidate_speaking_minutes
FROM alan_interview_sessions s
JOIN (SELECT session_id, COUNT(*) AS turns, SUM(answer_duration_ms) AS answer_ms
      FROM alan_interview_turns WHERE role = 'candidate' GROUP BY session_id) t
  ON t.session_id = s.id
WHERE s.status = 'completed' AND s.created_at >= NOW() - INTERVAL 30 DAY;
```

### 3.11 M4 evaluator: latency, JSON repairs, follow-up rate

```sql
SELECT DATE_FORMAT(created_at, '%Y-%m') AS month, COUNT(*) AS evals,
       ROUND(AVG(latency_ms))            AS avg_ms,
       ROUND(100 * AVG(repaired), 2)     AS repaired_pct,
       ROUND(100 * AVG(needs_followup), 1) AS followup_pct
FROM alan_turn_evaluations
GROUP BY month ORDER BY month DESC;
```

### 3.12 Speech synthesis by provider

```sql
SELECT tts_provider, tts_model, COUNT(*) AS turns,
       ROUND(AVG(tts_generated_ms)) AS avg_generate_ms,
       ROUND(AVG(CHAR_LENGTH(content_text))) AS avg_chars
FROM alan_interview_turns
WHERE role = 'interviewer' AND tts_provider IS NOT NULL
  AND created_at >= NOW() - INTERVAL 30 DAY
GROUP BY tts_provider, tts_model;
```

### 3.13 One session's transcript (for a specific session you're allowed to view)

```sql
SELECT sequence_num, role, content_text, answer_classification,
       brain_processing_duration_ms, response_start_latency_ms
FROM alan_interview_turns
WHERE session_id = '<session-uuid>'
ORDER BY sequence_num;
```

---

## 4. Already built into the admin UI

Before running SQL, check the **Buddy Monitoring** admin page (`/admin/buddy/monitoring`,
`POST /api/admin/buddy/monitoring/overview`). It already computes:
- funnel and tiles
- cost breakdown and trend, and cost per job
- LLM latency by model and call type, and token usage
- voice latency: Human→AI and AI→Human p95, TTS by provider, answer-length buckets
- operational issues and feedback

The queries above give the same numbers broken down further, with p99 and per-month splits.
