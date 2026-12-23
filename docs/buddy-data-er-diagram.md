# Buddy data model and ER diagrams

This document maps the data that Buddy reads or writes in this repository.

The diagrams use these relationship types:

- **Database relationship**: A TypeORM relation and join column exist.
- **Logical relationship**: The application joins values, but the entity does not declare a foreign key.
- **Snapshot relationship**: Buddy copies source data into JSON. The snapshot does not retain a foreign key to every source row.
- **JSON relationship**: An identifier is stored inside JSON or a string array. MySQL does not enforce the relationship.

The schema has one central aggregate: `alan_interview_sessions`. Profile,
conversation, integrity, scoring, reporting, and review records attach to the
session.

## 1. Master relationship diagram

This diagram shows all 28 `buddy_*` tables and the platform tables that Buddy
directly reads or uses for recording and review.

```mermaid
erDiagram
    USER_LIST_V4 ||--o{ BUDDY_PROFILE_SNAPSHOTS : owns
    USER_LIST_V4 ||--o{ BUDDY_INTERVIEW_SESSIONS : participates
    USER_LIST_V4 ||--o| DEVELOPER_DETAIL : has_profile

    DV2_CHALLENGE ||--o{ DV2_CHALLENGE_SUBMIT : receives
    DV2_CHALLENGE ||--o{ DV2_TRACK_CHALLENGE : configures
    DV2_CHALLENGE ||--o{ BUDDY_BRAIN_PROMPTS : scopes
    DV2_CHALLENGE_SUBMIT ||--o{ BUDDY_INTERVIEW_SESSIONS : starts
    DV2_TRACK_CHALLENGE ||--o{ BUDDY_INTERVIEW_SESSIONS : anchors
    DV2_TRACK_CHALLENGE ||--o{ VETTING_VIDEO_RECORDING : records

    MS2_JOB ||--o| MS2_JOB_DETAILS : has_details
    MS2_JOB ||--o{ DV2_CHALLENGE_SUBMIT : requested_for

    BUDDY_PROFILE_SNAPSHOTS ||--o{ BUDDY_INTERVIEW_SESSIONS : frozen_profile

    BUDDY_INTERVIEW_SESSIONS ||--o| BUDDY_INTERVIEW_PLANS : has
    BUDDY_INTERVIEW_SESSIONS ||--o| BUDDY_INTERVIEW_STATES : has
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_INTERVIEW_TURNS : contains
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TRANSCRIPTS : contains
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TURN_EVALUATIONS : evaluates
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TURN_STATE_SNAPSHOTS : checkpoints

    BUDDY_INTERVIEW_TURNS ||--o{ BUDDY_TRANSCRIPTS : transcribes
    BUDDY_INTERVIEW_TURNS ||--o| BUDDY_TURN_EVALUATIONS : has
    BUDDY_INTERVIEW_TURNS ||--o| BUDDY_TURN_STATE_SNAPSHOTS : restores

    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_CLAIMS : extracts
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_EVIDENCE : collects
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TIMELINE_NODES : constructs
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TIMELINE_ISSUES : detects
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_CONTRADICTIONS : records

    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_LIVENESS_RESULTS : observes
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_MEDIA_ARTIFACTS : stores
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_AUDIT_LOG : audits
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_RISK_FLAGS : flags

    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TRACK_SCORES : scores
    BUDDY_INTERVIEW_SESSIONS ||--o| BUDDY_FINAL_REPORTS : reports
    BUDDY_INTERVIEW_SESSIONS ||--o| BUDDY_INTERVIEW_SUMMARIES : summarizes
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_REVIEWER_DISPOSITIONS : reviews
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_INTERVIEW_SESSION_FEEDBACK : receives_feedback

    BUDDY_AI_MODELS ||--o{ BUDDY_BRAIN_PROMPTS : selected_by
    BUDDY_AI_MODELS ||--o{ BUDDY_LLM_CALLS : invoked_by
    BUDDY_BRAIN_PROMPTS ||--o{ BUDDY_LLM_CALLS : rendered_in

    ADMIN_USER_V4 ||--o{ BUDDY_POLICY_CONFIGS : authors
    ADMIN_USER_V4 ||--o{ BUDDY_REVIEWER_DISPOSITIONS : submits

    VETTING_VIDEO_RECORDING ||--o{ VETTING_VIDEO_RECORDING_PARTICIPANT : includes
```

### Master-diagram qualifications

The master diagram includes application-level joins to show the complete Buddy
data flow. These links are logical rather than entity-declared foreign keys:

| Relationship | Join used by the application | Enforcement |
|---|---|---|
| `user_list_v4` to `developer_detail` | `user_id` | Logical; `developer_detail.user_id` is unique |
| `dv2_track_challenge` to `dv2_challenge` | `challenge_id` | Column-based logical join in the mapped entity |
| `dv2_challenge_submit` to `ms2_job` | `job_id` | Logical; `job_id` is nullable |
| `ms2_job` to `ms2_job_details` | `ms2_job.id = ms2_job_details.job_id` | Read-only logical join; job details says `job_id` is unique |
| Session to full video | Session and recording share `track_challenge_id`; recording also has `type = ALAN_INTERVIEW` | Indirect join through the track challenge |
| Video to participant | `video_recording_id` | Column exists; no TypeORM relation is declared in the participant entity |
| Session to LLM call | `session_id` | Deliberately no FK; logging is best effort |

## 2. Candidate, application, challenge, and session

```mermaid
erDiagram
    USER_LIST_V4 {
        int id PK
        varchar email
        varchar full_name
        datetime created_date
        datetime updated_date
    }

    DEVELOPER_DETAIL {
        int id PK
        int user_id UK
        varchar resume
        text parsed_resume_data
        varchar linkedin_url
        varchar github_url
        text summary
        int years_of_experience
        varchar country
    }

    DV2_CHALLENGE {
        int challenge_id PK
        varchar challenge_name
        int challenge_duration
        enum proctoring_type
        json alan_configuration
        datetime created_at
        datetime updated_at
    }

    DV2_CHALLENGE_SUBMIT {
        int submit_id PK
        int user_id
        int challenge_id FK
        int job_id
        int challenge_version_id
        datetime submit_time
        decimal grade
        boolean passed
    }

    DV2_TRACK_CHALLENGE {
        int track_challenge_id PK
        int user_id
        int challenge_id
        int submit_id
        int challenge_version_id
        boolean solution_submitted
        datetime start_at
        datetime expired_at
    }

    MS2_JOB {
        int id PK
        varchar public_title
    }

    MS2_JOB_DETAILS {
        int id PK
        int job_id UK
        longtext summarised_public_description
        text one_liner_description
        boolean is_published
        boolean enable_buddy_interview
        int buddy_interview_challenge_id
    }

    BUDDY_PROFILE_SNAPSHOTS {
        uuid id PK
        int user_id FK
        json source_types
        json raw_profile
        json claims_json
        varchar checksum
        datetime created_at
    }

    BUDDY_INTERVIEW_SESSIONS {
        uuid id PK
        int user_id FK
        uuid profile_snapshot_id FK
        int submit_id FK
        int track_challenge_id FK
        enum status
        varchar interview_type
        varchar role_applied
        boolean consent_signed
        boolean recording_consent
        boolean biometric_consent
        datetime consent_recorded_at
        varchar consent_text_version
        varchar consent_ip_address
        varchar consent_ip_location
        json browser_metadata
        json device_metadata
        varchar dyte_meeting_id
        varchar dyte_room_name
        datetime started_at
        datetime completed_at
        int duration_seconds
        enum recommended_action
        text recommendation_reason
        varchar model_version
        varchar prompt_version
        varchar scorer_prompt_version
        enum plan_generation_status
        text plan_generation_error
        int tab_switch_count
        int fullscreen_exit_count
        int external_screen_count
        boolean network_unstable
        json network_telemetry
        varchar orchestrator_version
        varchar policy_ruleset_id
        datetime created_at
        datetime updated_at
    }

    USER_LIST_V4 ||--o| DEVELOPER_DETAIL : logical_user_id
    USER_LIST_V4 ||--o{ BUDDY_PROFILE_SNAPSHOTS : user_id
    USER_LIST_V4 ||--o{ BUDDY_INTERVIEW_SESSIONS : user_id
    DV2_CHALLENGE ||--o{ DV2_CHALLENGE_SUBMIT : challenge_id
    DV2_CHALLENGE ||--o{ DV2_TRACK_CHALLENGE : logical_challenge_id
    DV2_CHALLENGE_SUBMIT ||--o{ BUDDY_INTERVIEW_SESSIONS : submit_id
    DV2_TRACK_CHALLENGE ||--o{ BUDDY_INTERVIEW_SESSIONS : track_challenge_id
    MS2_JOB ||--o{ DV2_CHALLENGE_SUBMIT : logical_job_id
    MS2_JOB ||--o| MS2_JOB_DETAILS : logical_job_id
    BUDDY_PROFILE_SNAPSHOTS ||--o{ BUDDY_INTERVIEW_SESSIONS : profile_snapshot_id
```

### Session JSON columns

#### `browser_metadata`

```json
{
  "browserTimezone": "Asia/Kolkata",
  "currentDate": "2026-10-26",
  "currentTime": "14:30"
}
```

#### `device_metadata`

```json
{
  "browser": "Chrome",
  "os": "macOS",
  "cameraAvailable": true,
  "cameraResolution": "1280x720",
  "microphoneAvailable": true,
  "screenShareAvailable": true,
  "networkQuality": "good",
  "recordedAt": "2026-10-26T09:00:00.000Z"
}
```

#### `network_telemetry`

```json
{
  "ipAddress": "server-resolved value",
  "macAddress": "browser fingerprint hash, not a real MAC address",
  "isVpnDetected": null,
  "networkType": "wifi",
  "readings": [
    {
      "timestamp": "2026-10-26T09:01:00.000Z",
      "uploadSpeed": 15000,
      "downloadSpeed": 50000,
      "ping": 32,
      "packetLoss": 0.4
    }
  ]
}
```

### Profile snapshot data

`alan_profile_snapshots` is immutable input for one or more sessions. Its
unique key is `(user_id, checksum)`. An unchanged profile can therefore be
reused without duplicating the JSON.

`raw_profile` can contain:

```json
{
  "roleApplied": "Senior Backend Engineer",
  "resumeUrl": "signed or upstream resume URL",
  "linkedinUrl": "candidate LinkedIn URL",
  "parsedResume": {
    "work_history": [],
    "education": [],
    "skills": [],
    "summary": "..."
  },
  "applicationData": {
    "fullName": "Candidate name",
    "email": "candidate@example.com",
    "summary": "Profile summary",
    "yearsOfExperience": 7,
    "githubUrl": "https://github.com/example"
  }
}
```

`claims_json` is the canonical M0 claim graph. `alan_claims` is its relational,
denormalized view.

## 3. M0 profile claims and timeline

```mermaid
erDiagram
    BUDDY_INTERVIEW_SESSIONS {
        uuid id PK
        uuid profile_snapshot_id FK
        varchar prompt_version
    }

    BUDDY_CLAIMS {
        uuid id PK
        uuid session_id FK
        varchar claim_id UK
        enum category
        varchar subtype
        text claim_text
        json normalized
        varchar source_origin
        varchar source_field
        text source_text
        enum importance
        json verification_strategy
        enum status
        int score
        decimal confidence
        json followup_questions
        boolean external_verification_recommended
        datetime created_at
        datetime updated_at
    }

    BUDDY_EVIDENCE {
        uuid id PK
        uuid session_id FK
        varchar evidence_id UK
        varchar claim_id
        varchar source_type
        varchar source_ref
        text snippet
        enum direction
        int strength
        text notes
        datetime created_at
    }

    BUDDY_TIMELINE_NODES {
        uuid id PK
        uuid session_id FK
        varchar node_id UK
        varchar type
        text label
        varchar start_date
        varchar end_date
    }

    BUDDY_TIMELINE_ISSUES {
        uuid id PK
        uuid session_id FK
        varchar issue_id UK
        varchar type
        enum severity
        text description
        json related_node_ids
    }

    BUDDY_CONTRADICTIONS {
        uuid id PK
        uuid session_id FK
        varchar contradiction_id UK
        json related_claim_ids
        varchar type
        enum severity
        text description
        json sources
        text recommended_followup
        datetime created_at
    }

    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_CLAIMS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_EVIDENCE : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TIMELINE_NODES : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TIMELINE_ISSUES : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_CONTRADICTIONS : session_id
    BUDDY_CLAIMS ||..o{ BUDDY_EVIDENCE : logical_claim_id
    BUDDY_CLAIMS ||..o{ BUDDY_CONTRADICTIONS : claim_ids_in_json
    BUDDY_TIMELINE_NODES ||..o{ BUDDY_TIMELINE_ISSUES : node_ids_in_json
```

### Important M0 keys

There are two identifiers on several M0 tables:

| Table | Database primary key | Session-local business key |
|---|---|---|
| `alan_claims` | `id` UUID | `(session_id, claim_id)` |
| `alan_evidence` | `id` UUID | `(session_id, evidence_id)` |
| `alan_timeline_nodes` | `id` UUID | `(session_id, node_id)` |
| `alan_timeline_issues` | `id` UUID | `(session_id, issue_id)` |
| `alan_contradictions` | `id` UUID | `(session_id, contradiction_id)` |

`alan_evidence.claim_id` points to `alan_claims.claim_id` within the same
session. It does not point to the claim row's UUID `id`, and no TypeORM foreign
key enforces the link.

## 4. M1 plan and live Brain state

```mermaid
erDiagram
    BUDDY_INTERVIEW_SESSIONS {
        uuid id PK
        enum plan_generation_status
        varchar prompt_version
        varchar orchestrator_version
    }

    BUDDY_INTERVIEW_PLANS {
        uuid id PK
        uuid session_id FK,UK
        json plan_json
        varchar prompt_version
        datetime generated_at
        int input_tokens
        int output_tokens
        int generation_ms
        boolean repaired
        boolean is_scaffold
        datetime created_at
    }

    BUDDY_INTERVIEW_STATES {
        uuid id PK
        uuid session_id FK,UK
        int stage_idx
        enum stage_state
        varchar pending_branch
        json followup_per_stage
        int global_followup_count
        json denied_targets
        json concerns
        json process_log
        json classification_chain
        json persistent_deflection_logged
        boolean opening_mismatch_handled
        varchar mode
        text active_question_text
        text pending_next_question_text
        boolean previous_question_answered
        int consecutive_meta_count
        int consecutive_pause_count
        int consecutive_off_topic_count
        int consecutive_protected_topic_count
        int closing_meta_turns
        boolean force_close_after_next_answer
        boolean recall_aware_ack_used
        json prior_candidate_mentions
        json covered_topics
        json tool_state
        json ack_state
        datetime created_at
        datetime updated_at
    }

    BUDDY_INTERVIEW_SESSIONS ||--o| BUDDY_INTERVIEW_PLANS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o| BUDDY_INTERVIEW_STATES : session_id
```

### `plan_json`

The plan is stored as one validated JSON document. A general plan contains
candidate and role context plus ordered stages. Each substantive stage can
contain:

```json
{
  "stage_id": "employment_0",
  "stage_label": "Employment at Acme",
  "stage_type": "substantive",
  "primary_question": "Describe your role at Acme.",
  "target_claim": "employment-0",
  "depth_budget": 2,
  "minimum_evidence": [
    "dates",
    "scope",
    "personal contribution"
  ],
  "branches": {
    "tooGeneric": "Describe one project in detail.",
    "ownershipUnclear": "Which parts did you personally own?",
    "dateConflict": "Can you clarify the dates?"
  }
}
```

Domain plans also carry application and workflow context, tool alternatives,
and the fixed domain interview stage sequence.

### Brain state purpose

`alan_interview_states` has a unique `session_id`. It is the one mutable live
state row for the interview. It lets each HTTP request reconstruct the Brain
without relying on process memory.

The JSON state columns hold:

| Column | Stored data |
|---|---|
| `followup_per_stage` | Map from stage ID to follow-up count |
| `denied_targets` | Claims or employers the candidate denied |
| `concerns` | Stage, classification, importance, text, and timestamp |
| `process_log` | Bounded internal transition log |
| `classification_chain` | Ordered M4 classifications for each stage |
| `persistent_deflection_logged` | Stage IDs that already produced a deflection concern |
| `prior_candidate_mentions` | Duplicated-free technologies, employers, and metrics |
| `covered_topics` | Topics answered or skipped |
| `tool_state` | Domain tools ruled out, replacements, and confirmed tools |
| `ack_state` | M4 acknowledgment rhythm and previously used phrases |

## 5. Turns, transcripts, M4 evaluations, and continuation

```mermaid
erDiagram
    BUDDY_INTERVIEW_SESSIONS {
        uuid id PK
        enum status
        datetime started_at
        datetime completed_at
    }

    BUDDY_INTERVIEW_TURNS {
        uuid id PK
        uuid session_id FK
        int sequence_num UK
        enum role
        varchar prompt_id
        text content_text
        varchar audio_gcs_path
        datetime utterance_start
        int total_utterance_latency_ms
        int tts_duration_ms
        varchar tts_provider
        varchar tts_model
        int gcs_upload_duration_ms
        int brain_processing_duration_ms
        datetime started_at
        datetime ended_at
        varchar tts_audio_gcs_path
        int tts_generated_ms
        datetime tts_playback_started_at
        datetime tts_playback_ended_at
        int tts_delivery_ms
        datetime candidate_response_started_at
        int response_start_latency_ms
        int answer_duration_ms
        varchar answer_classification
        json classification_payload
        int response_delay_ms
        varchar episode_label
        int episode_video_offset_ms
        datetime created_at
    }

    BUDDY_TRANSCRIPTS {
        uuid id PK
        uuid session_id FK
        uuid turn_id FK
        text text
        json word_timestamps
        varchar source
        datetime created_at
    }

    BUDDY_TURN_EVALUATIONS {
        uuid id PK
        uuid turn_id FK,UK
        uuid session_id FK
        varchar classification
        decimal confidence
        boolean needs_followup
        text followup_hint
        varchar stage_id
        varchar branch_fired
        int input_tokens
        int output_tokens
        int latency_ms
        boolean repaired
        datetime created_at
    }

    BUDDY_TURN_STATE_SNAPSHOTS {
        uuid id PK
        uuid session_id FK
        uuid candidate_turn_id FK,UK
        json state_json
        datetime created_at
    }

    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_INTERVIEW_TURNS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TRANSCRIPTS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TURN_EVALUATIONS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TURN_STATE_SNAPSHOTS : session_id
    BUDDY_INTERVIEW_TURNS ||--o{ BUDDY_TRANSCRIPTS : turn_id
    BUDDY_INTERVIEW_TURNS ||--o| BUDDY_TURN_EVALUATIONS : turn_id
    BUDDY_INTERVIEW_TURNS ||--o| BUDDY_TURN_STATE_SNAPSHOTS : candidate_turn_id
```

### Turn constraints

- `(session_id, sequence_num)` is unique.
- A turn has at most one `alan_turn_evaluations` row.
- A candidate turn has at most one `alan_turn_state_snapshots` row.
- A turn can have multiple transcript records, although the normal path often
  uses the turn text as the canonical transcript.
- `prompt_id` on `alan_interview_turns` is a string identifier. It is not a
  declared FK to either prompt table.

### Continuation data

Before Buddy advances after a candidate answer, it can store the current Brain
state in `state_json`. If the candidate resumes after an early STT turn end,
Buddy restores that snapshot, removes the premature evaluation and next turn,
merges the transcript, and evaluates the answer again.

```mermaid
flowchart LR
    S[Interview state] --> SS[Turn state snapshot]
    SS --> CT[Candidate turn part 1]
    CT --> EV[Premature M4 evaluation]
    EV --> NT[Premature next question]
    CT --> CONT[Continuation arrives]
    CONT --> RESTORE[Restore state_json]
    RESTORE --> MERGE[Merge part 1 and part 2]
    MERGE --> EV2[New M4 evaluation]
```

## 6. Liveness, media, recording, proctoring, and audit

```mermaid
erDiagram
    BUDDY_INTERVIEW_SESSIONS {
        uuid id PK
        int track_challenge_id FK
        varchar dyte_meeting_id
        varchar dyte_room_name
        int tab_switch_count
        int fullscreen_exit_count
        int external_screen_count
        json device_metadata
        json network_telemetry
    }

    BUDDY_LIVENESS_RESULTS {
        uuid id PK
        uuid session_id FK
        varchar challenge_type
        varchar prompt_id
        varchar outcome
        json raw_signal
        decimal confidence
        boolean multiple_faces_seen
        boolean virtual_background_active
        datetime created_at
    }

    BUDDY_MEDIA_ARTIFACTS {
        uuid id PK
        uuid session_id FK
        enum type
        varchar gcs_bucket
        varchar gcs_path
        varchar mime_type
        bigint size_bytes
        int duration_ms
        int sequence_num
        uuid liveness_result_id
        varchar encryption_key_id
        datetime retention_expires_at
        datetime created_at
    }

    BUDDY_AUDIT_LOG {
        uuid id PK
        uuid session_id FK
        varchar actor_type
        uuid actor_id
        varchar action
        json payload
        datetime created_at
    }

    VETTING_VIDEO_RECORDING {
        int id PK
        varchar meeting_id
        varchar recording_id
        varchar recording_url
        int video_length
        enum status
        enum type
        int reference
        int track_challenge_id FK
        datetime created_time
        datetime updated_time
        varchar extracted_audio_url
        varchar transcript_url
        text summary
    }

    VETTING_VIDEO_RECORDING_PARTICIPANT {
        int id PK
        int video_recording_id
        int participant_id
        datetime created_time
        datetime updated_time
    }

    DV2_TRACK_CHALLENGE {
        int track_challenge_id PK
    }

    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_LIVENESS_RESULTS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_MEDIA_ARTIFACTS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_AUDIT_LOG : session_id
    BUDDY_LIVENESS_RESULTS ||..o{ BUDDY_MEDIA_ARTIFACTS : logical_liveness_result_id
    DV2_TRACK_CHALLENGE ||--o{ BUDDY_INTERVIEW_SESSIONS : track_challenge_id
    DV2_TRACK_CHALLENGE ||--o{ VETTING_VIDEO_RECORDING : track_challenge_id
    VETTING_VIDEO_RECORDING ||..o{ VETTING_VIDEO_RECORDING_PARTICIPANT : logical_video_recording_id
```

### Liveness `raw_signal`

```json
{
  "clientResult": {
    "detected": true,
    "confidence": 0.93,
    "framing": "ok",
    "inFrame": true,
    "centered": true,
    "lookingAway": false
  }
}
```

The service currently stores the client result verbatim. `outcome` is
`detected` or `not_detected`. The denormalized `multiple_faces_seen` and
`virtual_background_active` columns exist for integrity scoring and historical
or alternate writers.

### Media distinction

| Data | Storage |
|---|---|
| Buddy TTS or per-turn audio | Turn GCS path and possibly `alan_media_artifacts` |
| Face snapshot | `alan_media_artifacts`, optionally linked to a liveness result |
| Full Dyte interview recording | `vetting_video_recording` |
| Recording participants | `vetting_video_recording_participant` |

The full recording is not stored in `alan_media_artifacts`. Reviewer lookup
uses `type = ALAN_INTERVIEW` and the session's `track_challenge_id` as the
recording `reference`.

### Proctoring events

There is no separate Buddy proctoring-event table. Events are appended to
`alan_audit_log`. Three event types also increment denormalized counters on the
session.

| Event | Audit log | Session counter |
|---|---:|---:|
| `tab_switch` | Yes | `tab_switch_count` |
| `fullscreen_exit` | Yes | `fullscreen_exit_count` |
| `external_screen` | Yes | `external_screen_count` |
| `connection_lost` | Yes | None |
| `camera_disabled` | Yes | None |
| `mic_disabled` | Yes | None |
| `screen_share_disabled` | Yes | None |
| `camera_device_changed` | Yes | None |
| `mic_device_changed` | Yes | None |

`actor_id` is a polymorphic string. It can identify a candidate, an admin, or
a system actor. It is not a foreign key.

## 7. M5 scores, result, report, and human review

```mermaid
erDiagram
    BUDDY_INTERVIEW_SESSIONS {
        uuid id PK
        enum recommended_action
        text recommendation_reason
        varchar scorer_prompt_version
        varchar policy_ruleset_id
    }

    BUDDY_TRACK_SCORES {
        uuid id PK
        uuid session_id FK
        enum dimension UK
        enum status
        decimal score
        decimal confidence
        text summary
        json top_evidence
        json top_concerns
        varchar label
        json reason_bullets
        text evidence_question
        datetime created_at
    }

    BUDDY_RISK_FLAGS {
        uuid id PK
        uuid session_id FK
        varchar flag
        enum severity
        text description
        datetime created_at
    }

    BUDDY_FINAL_REPORTS {
        uuid id PK
        uuid session_id FK,UK
        varchar schema_version
        json report
        datetime generated_at
    }

    BUDDY_INTERVIEW_SUMMARIES {
        uuid id PK
        uuid session_id FK,UK
        json summary_data
        datetime generated_at
        int generation_ms
    }

    BUDDY_REVIEWER_DISPOSITIONS {
        uuid id PK
        uuid session_id FK
        int reviewer_user_id FK
        enum action
        text notes
        varchar escalated_to
        datetime created_at
    }

    BUDDY_INTERVIEW_SESSION_FEEDBACK {
        uuid id PK
        uuid session_id FK
        int rating
        json tags
        text comment
        datetime created_at
    }

    ADMIN_USER_V4 {
        int id PK
        varchar user_id
        int role_id
        boolean isEnable
    }

    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_TRACK_SCORES : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_RISK_FLAGS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o| BUDDY_FINAL_REPORTS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o| BUDDY_INTERVIEW_SUMMARIES : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_REVIEWER_DISPOSITIONS : session_id
    BUDDY_INTERVIEW_SESSIONS ||--o{ BUDDY_INTERVIEW_SESSION_FEEDBACK : session_id
    ADMIN_USER_V4 ||--o{ BUDDY_REVIEWER_DISPOSITIONS : reviewer_user_id
```

### Track-score dimensions

General authenticity sessions can store:

- `identity_consistency`
- `liveness`
- `education`
- `employment`
- `timeline_consistency` for historical compatibility
- `role_credibility`
- `job_description_score`
- `communication_clarity`

Domain sessions can store:

- `application_proficiency`
- `workflow_execution`
- `systematic_decomposition`
- `output_and_verification`

The unique key is `(session_id, dimension)`. Therefore, one session has at
most one active row for each dimension.

### Result layers

```mermaid
flowchart TD
    EV[Claims, evidence, turns, liveness, events] --> TS[alan_track_scores]
    EV --> RF[alan_risk_flags]
    TS --> SR[Session recommended_action and reason]
    RF --> SR
    SR --> FR[alan_final_reports.report]
    FR --> SUM[alan_interview_summaries.summary_data]
    SR --> RD[alan_reviewer_dispositions]
    C[Candidate experience] --> FB[alan_interview_session_feedback]
```

`alan_final_reports.report` is the canonical structured report payload.
`alan_interview_summaries.summary_data` is a precomputed reviewer-facing
summary. They are separate one-to-one session records.

## 8. Prompt, model, policy, and LLM audit data

```mermaid
erDiagram
    BUDDY_AI_MODELS {
        int id PK
        varchar model_name UK
        varchar display_name
        varchar provider
        boolean is_active
        datetime created_at
        datetime updated_at
    }

    BUDDY_BRAIN_PROMPTS {
        uuid id PK
        varchar prompt_key UK
        enum category
        varchar subcategory
        varchar version UK
        int model_id FK
        int challenge_id FK
        mediumtext content
        text description
        boolean is_active
        varchar created_by
        datetime created_at
        datetime updated_at
    }

    BUDDY_LLM_CALLS {
        uuid id PK
        uuid session_id
        varchar call_type
        varchar provider
        varchar model
        int model_id FK
        uuid prompt_id FK
        json request
        json response
        int input_tokens
        int output_tokens
        int cache_read_input_tokens
        int cache_creation_input_tokens
        int latency_ms
        boolean is_error
        varchar error_name
        text error_message
        datetime created_at
    }

    DV2_CHALLENGE {
        int challenge_id PK
        json alan_configuration
    }

    BUDDY_POLICY_CONFIGS {
        uuid id PK
        varchar ruleset_id UK
        int version UK
        json rules
        text description
        int created_by FK
        boolean is_active
        datetime created_at
    }

    BUDDY_PROMPT_LIBRARY {
        uuid id PK
        varchar prompt_id UK
        int version UK
        enum claim_category
        varchar claim_subtype
        varchar interview_stage
        text goal
        text prompt_text
        json expected_signal_types
        json followup_logic
        text notes
        boolean is_active
        datetime created_at
    }

    BUDDY_CONFIG {
        uuid id PK
        varchar key UK
        json value
        text description
        datetime created_at
        datetime updated_at
    }

    ADMIN_USER_V4 {
        int id PK
        varchar user_id
    }

    BUDDY_AI_MODELS ||--o{ BUDDY_BRAIN_PROMPTS : model_id
    DV2_CHALLENGE ||--o{ BUDDY_BRAIN_PROMPTS : challenge_id
    BUDDY_AI_MODELS ||--o{ BUDDY_LLM_CALLS : model_id
    BUDDY_BRAIN_PROMPTS ||--o{ BUDDY_LLM_CALLS : prompt_id
    ADMIN_USER_V4 ||--o{ BUDDY_POLICY_CONFIGS : created_by
```

### Prompt categories

| `alan_brain_prompts.category` | Meaning |
|---|---|
| `system_prompt` | Full system prompt for an M0, M1, M4, M5, CX, evidence, or tone call |
| `stage_signal` | Expected and risk signals for one stage |
| `role_overlay` | Role-specific probes and priority claims |

The unique prompt identity is effectively:

```text
(prompt_key, challenge_id, version)
```

`challenge_id` and `model_id` are nullable. A null challenge can represent a
global prompt. A null model lets the LLM client use environment or tier-based
model resolution.

### LLM-call audit behavior

- `session_id` is indexed but deliberately has no FK.
- `model` is the literal provider model that actually ran.
- `model_id` is nullable when the literal model is not registered.
- `prompt_id` is nullable for legacy or hardcoded prompt paths.
- `request` and `response` contain full provider payloads and can contain PII.
- Token counts, cache counts, latency, and error data support cost and failure
  analysis.

### Challenge-specific Buddy configuration

`dv2_challenge.alan_configuration` can contain:

```json
{
  "embed_job_description": true,
  "domain_interview": {
    "domain": "Business Intelligence engineering",
    "application": "Apache Superset",
    "hiring_policy": {}
  }
}
```

### Configuration-table status

| Table | Role in the repository |
|---|---|
| `alan_brain_prompts` | Active Brain prompt registry |
| `alan_ai_models` | Active model registry used by prompts and call audit |
| `alan_llm_calls` | Active append-only Brain-call trace |
| `alan_policy_configs` | Admin-managed policy versions; the session stores a ruleset ID string |
| `alan_prompt_library` | Legacy or auxiliary stage prompt library and admin endpoints |
| `alan_config` | Generic key-value schema; no active Buddy service reference was found outside entity registration |

## 9. Logical and JSON references

These relationships are important to application behavior, but MySQL does not
enforce them as ordinary foreign keys in the mapped entities.

```mermaid
flowchart LR
    S[alan_interview_sessions.id] -. logical trace .-> L[alan_llm_calls.session_id]
    S2[alan_interview_sessions.policy_ruleset_id] -. ruleset string .-> P[alan_policy_configs.ruleset_id]
    C[alan_claims session_id plus claim_id] -. logical claim .-> E[alan_evidence session_id plus claim_id]
    C2[alan_claims.claim_id] -. IDs in JSON .-> X[alan_contradictions.related_claim_ids]
    N[alan_timeline_nodes.node_id] -. IDs in JSON .-> I[alan_timeline_issues.related_node_ids]
    LV[alan_liveness_results.id] -. logical ID .-> M[alan_media_artifacts.liveness_result_id]
    T[alan_interview_turns.prompt_id] -. string identifier .-> PR[Prompt configuration]
    TC[dv2_track_challenge.track_challenge_id] -. type plus reference .-> VR[vetting_video_recording.reference]
    DD[developer_detail and user_list_v4] -. copied data .-> PS[alan_profile_snapshots.raw_profile]
    PJ[alan_interview_plans.plan_json target_claim] -. claim key .-> AC[alan_claims.claim_id]
    ST[alan_interview_states JSON topic and stage keys] -. stage IDs .-> PJ
```

### Why the distinction matters

Deleting or changing a referenced business key can leave a logical reference
behind. For example, MySQL cannot automatically protect
`alan_contradictions.related_claim_ids` because it is a JSON array. Code and
data-maintenance jobs must preserve these relationships.

## 10. Complete Buddy table catalog

| Table | Cardinality per session | Purpose | Main writer |
|---|---:|---|---|
| `alan_interview_sessions` | 1 | Central attempt, lifecycle, consent, routing, integrity counters | `SessionService`, orchestrator, post-session pipeline |
| `alan_profile_snapshots` | Shared by checksum | Immutable profile and canonical M0 JSON | `SessionService`, M0 extraction |
| `alan_claims` | Many | Relational view of atomic M0 claims | Claim extraction and normalization |
| `alan_timeline_nodes` | Many | Employment and education timeline nodes | Claim extraction |
| `alan_timeline_issues` | Many | Gaps, overlaps, and chronology concerns | Timeline analysis |
| `alan_contradictions` | Many | Historical contradiction records | Contradiction and legacy scoring paths |
| `alan_evidence` | Many | Transcript or source snippets connected to claims | Evidence extraction |
| `alan_interview_plans` | 0 or 1 | Validated M1 plan JSON | Plan generator |
| `alan_interview_states` | 0 or 1 | Mutable live Brain state | Brain orchestrator |
| `alan_interview_turns` | Many | Ordered candidate and interviewer utterances with latency and TTS data | Orchestrator |
| `alan_transcripts` | Many | Transcript text and optional word timings | Transcription path |
| `alan_turn_evaluations` | 0 or 1 per turn | Structured M4 classification | Brain orchestrator |
| `alan_turn_state_snapshots` | 0 or 1 per candidate turn | Pre-advance state for answer continuation | Orchestrator continuation path |
| `alan_liveness_results` | Many | Periodic face and liveness observations | `LivenessService` |
| `alan_media_artifacts` | Many | GCS audio chunks and face snapshots | Media and face-snapshot services |
| `alan_audit_log` | Many | Append-only actions and proctoring events | `AuditLogService` |
| `alan_track_scores` | One per dimension | General or domain M5 dimensions | Scoring pipelines |
| `alan_risk_flags` | Many | Named integrity or scoring concerns | Scoring and routing |
| `alan_final_reports` | 0 or 1 | Structured final report | Report assembler or scoring pipeline |
| `alan_interview_summaries` | 0 or 1 | Precomputed review summary | Interview summary service |
| `alan_reviewer_dispositions` | Many | Human reviewer decisions and notes | Reviewer API |
| `alan_interview_session_feedback` | Many | Candidate rating, tags, and comment | Candidate feedback API |
| `alan_brain_prompts` | Not session-owned | Versioned Brain prompts | Admin prompt service |
| `alan_ai_models` | Not session-owned | Provider model registry | Admin prompt service |
| `alan_llm_calls` | Many logical traces | Full Brain request, response, tokens, latency, and errors | `BrainLlmClient` |
| `alan_policy_configs` | Not session-owned | Versioned policy JSON | Admin policy API |
| `alan_prompt_library` | Not session-owned | Legacy or auxiliary stage prompt templates | Prompt admin and selector |
| `alan_config` | Not session-owned | Generic key-value configuration schema | No active Buddy service writer found |

## 11. Data lifecycle map

```mermaid
flowchart TD
    U[user_list_v4 and developer_detail] --> PS[alan_profile_snapshots]
    CH[dv2_challenge and buddy configuration] --> S[alan_interview_sessions]
    SUB[dv2_challenge_submit and track challenge] --> S
    JOB[ms2_job_details job description] --> PLAN[alan_interview_plans]
    PS --> CLAIMS[alan_claims and timeline]
    CLAIMS --> PLAN
    S --> STATE[alan_interview_states]
    PLAN --> STATE
    STATE --> TURNS[alan_interview_turns]
    TURNS --> EVAL[alan_turn_evaluations]
    TURNS --> TRANS[alan_transcripts]
    TURNS --> SNAP[alan_turn_state_snapshots]
    S --> LIVE[alan_liveness_results]
    S --> AUDIT[alan_audit_log and counters]
    S --> MEDIA[alan_media_artifacts and Dyte video]
    CLAIMS --> EVID[alan_evidence]
    TURNS --> EVID
    EVID --> SCORE[alan_track_scores and risk flags]
    LIVE --> SCORE
    AUDIT --> SCORE
    SCORE --> RESULT[session recommended action]
    RESULT --> REPORT[final report and summary]
    REPORT --> REVIEW[reviewer disposition]
    S --> FEEDBACK[candidate feedback]
```

## 12. Source-of-truth rules

| Question | Source of truth |
|---|---|
| Who is the candidate? | `alan_interview_sessions.user_id` to `user_list_v4.id` |
| Which attempt is this? | `alan_interview_sessions.id` |
| Which application submission? | `submit_id` to `dv2_challenge_submit` |
| Which challenge attempt? | `track_challenge_id` to `dv2_track_challenge` |
| What profile did Buddy see? | `alan_profile_snapshots.raw_profile` |
| What did M0 extract? | `alan_profile_snapshots.claims_json`; claim rows are a denormalized view |
| What was Buddy supposed to ask? | `alan_interview_plans.plan_json` |
| Where is the live conversation state? | `alan_interview_states` |
| What was actually said? | `alan_interview_turns.content_text`, plus transcript rows and recordings |
| How did M4 classify an answer? | `alan_turn_evaluations` and per-turn `classification_payload` |
| What integrity signals were recorded? | Session counters, liveness results, audit log, media, and recording |
| What did M5 decide per dimension? | `alan_track_scores` |
| What route did the system choose? | Session `recommended_action` and `recommendation_reason` |
| What report did reviewers receive? | `alan_final_reports.report` and `alan_interview_summaries.summary_data` |
| What did the reviewer decide? | `alan_reviewer_dispositions` |
| Which model and prompt ran? | `alan_llm_calls`, joined to model and prompt registries when IDs exist |

## 13. Primary source files

- Buddy entities: `server/domain/entities/alan/`
- Session entity: `server/domain/entities/alan/AlanInterviewSession.ts`
- Turn entity: `server/domain/entities/alan/AlanInterviewTurn.ts`
- Brain state: `server/domain/entities/alan/AlanInterviewState.ts`
- Prompt registry: `server/domain/entities/alan/AlanBrainPrompt.ts`
- LLM audit: `server/domain/entities/alan/AlanLlmCall.ts`
- Shared enums: `server/services/alan/types/enums.ts`
- Profile snapshot construction: `server/services/alan/SessionService.ts`
- M0 and M1 preparation: `server/services/alan/ClaimExtractionService.ts`
- Live turn persistence: `server/services/alan/OrchestratorService.ts`
- M5 data access: `server/services/alan/BrainScoringPipeline.ts`
- Full recording entity: `server/domain/entities/VideoRecording.ts`

