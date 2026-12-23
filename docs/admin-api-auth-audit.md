# Admin API middleware audit

Audited the 168 API route files where commit `0d58d32a8` added `adminAuth`.

The page map follows imports from concrete files under `pages/admin` (including dynamically imported modules) and matches generated client calls to the route resource URLs. Placeholder IDs are shown as `:param`.

**Result:** retained `adminAuth` on 110 routes reached from a live `/admin` page and removed the added middleware from 58 routes with no live `/admin` page callsite. `auth` remains on these routes.

## Commit-added routes reached from `/admin` pages

### `/admin/account_management`

- `POST /api/admin/active_user`
- `POST /api/admin/create_action`
- `POST /api/admin/create_role`
- `POST /api/admin/create_user`
- `POST /api/admin/get_actions`
- `POST /api/admin/get_roles`
- `POST /api/admin/get_users`
- `PUT /api/admin/update_action`
- `PUT /api/admin/update_role`
- `PUT /api/admin/update_user`

### `/admin/add_new_skill`

- `POST /api/skill/create`

### `/admin/ai_vetting_prompts`

- `POST /api/admin/create_ai_vetting_prompt`
- `POST /api/admin/get_ai_vetting_prompts`
- `POST /api/admin/get_challenges_for_prompts`
- `PUT /api/admin/update_ai_vetting_prompt`

### `/admin/buddy_ai_prompts`

- `GET /api/admin/get_buddy_ai_models`
- `POST /api/admin/copy_buddy_ai_prompts`
- `POST /api/admin/create_buddy_ai_prompt`
- `POST /api/admin/get_buddy_ai_prompts`
- `POST /api/admin/get_buddy_challenges_for_prompts`
- `PUT /api/admin/update_buddy_ai_prompt`

### `/admin/autograde_rlhf`

- `POST /api/rlhf/bulk_auto_grade`

### `/admin/bug_report_list`

- `GET /api/challenge/get_challenge_list`
- `POST /api/bugs/bugs`
- `POST /api/bugs/category`
- `POST /api/bugs/csv`
- `POST /api/bugs/summarize`
- `POST /api/challenge/dashboard_metrics`

### `/admin/challenge_score`

- `GET /api/challenge/get_challenge_list`
- `POST /api/challenge_score/list`
- `POST /api/challenge_score/update_remark`

### `/admin/challenge_videos`

- `POST /api/challenge_submission/list_challenge_submission`

### `/admin/challenges`

- `POST /api/challenge/all`

### `/admin/challenges-new`

- `POST /api/challenge/get_challenge_for_edit`
- `POST /api/challenges/list`
- `PUT /api/challenge/update`

### `/admin/challenges/editor`

- `DELETE /api/tags/delete`
- `GET /api/area`
- `GET /api/challenge/get_challenge_list`
- `GET /api/tags/list`
- `POST /api/challenge/add`
- `POST /api/challenge/get_adaptive_types`
- `POST /api/challenge/get_challenge_for_edit`
- `POST /api/challenge/set_adaptive_types`
- `POST /api/challenge/update_problems`
- `POST /api/common/set_challenge_grade_categories`
- `POST /api/common/set_conditions`
- `POST /api/problem/create`
- `POST /api/problem/create_bulk_problems`
- `POST /api/problems/list`
- `POST /api/tags/create`
- `PUT /api/challenge/update`
- `PUT /api/tags/update`

### `/admin/challenges/editor/[challengeId]`

- `DELETE /api/tags/delete`
- `GET /api/area`
- `GET /api/challenge/get_challenge_list`
- `GET /api/tags/list`
- `POST /api/challenge/add`
- `POST /api/challenge/get_adaptive_types`
- `POST /api/challenge/get_challenge_for_edit`
- `POST /api/challenge/set_adaptive_types`
- `POST /api/challenge/update_problems`
- `POST /api/common/set_challenge_grade_categories`
- `POST /api/common/set_conditions`
- `POST /api/problem/create`
- `POST /api/problem/create_bulk_problems`
- `POST /api/problems/list`
- `POST /api/tags/create`
- `PUT /api/challenge/update`
- `PUT /api/tags/update`

### `/admin/challenges/reset`

- `POST /api/challenge_submission/list_by_email`
- `POST /api/challenge_submission/reset`

### `/admin/display_mcq_questions`

- `POST /api/challenge/get_challenge_for_edit`
- `PUT /api/mcq/set_display_mcq_questions`

### `/admin/external_challenge_score`

- `GET /api/challenge/get_challenge_list`
- `POST /api/challenge_score/external/list`
- `POST /api/external/challenge_score/generate_bulk_token`

### `/admin/featureFlagStatus`

- `DELETE /api/featureFlagStatus/deleteFlagStatus`
- `POST /api/featureFlagStatus/createFlagStatus`
- `POST /api/featureFlagStatus/getAllFeatureFlagStatus`

### `/admin/home`

- `POST /api/bugs/bugs`
- `POST /api/challenge/dashboard_metrics`

### `/admin/logs`

- `POST /api/logging/fetch_gcp_logs`

### `/admin/mcqAlternatives`

- `GET /api/challenge/get_all_active_mcqs`
- `POST /api/mcqAlternative/createMcqAlternative`
- `POST /api/mcqAlternative/getAllMcqAlternative`

### `/admin/mcq_category`

- `GET /api/challenge/get_all_active_mcqs`
- `GET /api/mcq_category/get_all`
- `GET /api/mcq_category_challenge/:categoryId/get_all`
- `GET /api/mcq_role_category/:roleId/get_all`
- `GET /api/mcq_role_category/:roleId/get_all_with_threshold`
- `POST /api/mcq_category/create`
- `POST /api/mcq_category/getAllCatagoryById`
- `POST /api/mcq_category_challenge/create`
- `POST /api/mcq_criteria_per_role/create`
- `POST /api/mcq_role_category/create`
- `PUT /api/mcq_category/:categoryId/delete`
- `PUT /api/mcq_category/update_category_name`
- `PUT /api/mcq_category_challenge/update_challenge_order`
- `PUT /api/mcq_role_category/update_category_order`
- `PUT /api/mcq_role_category/update_category_type`

### `/admin/mcq_copy_editor`

- `POST /api/mcq_copy/update`

### `/admin/mcq_setup_recommendation`

- `DELETE /api/demand_recommendation/:id`
- `GET /api/challenge/get_all_active_mcqs`
- `GET /api/demand_recommendation`
- `POST /api/demand_recommendation/create_or_update`

### `/admin/problems`

- `GET /api/area`
- `POST /api/problem/get_all`

### `/admin/problems-new`

- `GET /api/area`
- `GET /api/challenge/get_challenge_list`
- `POST /api/problem/create`
- `POST /api/problem/create_bulk_problems`
- `POST /api/problems/list`

### `/admin/problems/editor/[problemId]`

- `GET /api/area`
- `GET /api/problem/get_for_edit/:problemId`
- `GET /api/tags/list`
- `POST /api/area/create`
- `POST /api/company_use/create`
- `POST /api/problem/create`
- `POST /api/problem_case/create`
- `POST /api/problem_choice/create`
- `POST /api/problem_solution/create`
- `POST /api/problem_template/create`
- `POST /api/tags/create`
- `PUT /api/problem/update`
- `PUT /api/problem_case/update`
- `PUT /api/problem_choice/update`
- `PUT /api/problem_solution/update`
- `PUT /api/problem_template/update`

### `/admin/problems/preview/[problemId]`

- `GET /api/problem/get_for_edit/:problemId`

### `/admin/prompt_mappings`

- `GET /api/admin/prompt-mappings`

### `/admin/prompt_responses`

- `POST /api/admin/prompt-responses/list`
- `POST /api/admin/prompt-responses/update`

### `/admin/prompt_turns`

- `POST /api/admin/prompt-turns/list`
- `POST /api/admin/prompt-turns/update`

### `/admin/prompts`

- `GET /api/admin/prompts/:id`
- `POST /api/admin/prompts/list`
- `POST /api/admin/prompts/update`

### `/admin/prompts_unified`

- `GET /api/admin/prompts/:id`
- `POST /api/admin/prompt-responses/create`
- `POST /api/admin/prompt-responses/list`
- `POST /api/admin/prompt-responses/update`
- `POST /api/admin/prompt-turns/create`
- `POST /api/admin/prompt-turns/list`
- `POST /api/admin/prompt-turns/update`
- `POST /api/admin/prompts/create`
- `POST /api/admin/prompts/list`
- `POST /api/admin/prompts/update`

### `/admin/qaAccount`

- `DELETE /api/qaAccounts/deleteQaAccount`
- `POST /api/qaAccounts/create`
- `POST /api/qaAccounts/getAll`
- `POST /api/qaAccounts/updateQaAccount`

### `/admin/update_score`

- `POST /api/challenges/list`

### `/admin/vetting-summary`

- `GET /api/challenge/get_challenge_list`
- `POST /api/challenge/get_vetting_summary`

### `/admin/vetting_autograder_agents`

- `GET /api/problem/get_for_edit/:problemId`
- `POST /api/autograder_aggregation/:submitId/populate_agentic_scores`
- `POST /api/challenge_score/problem_submit/:problemSubmitId/trigger_agentic_scoring`
- `POST /api/problems/list`

## Routes with no live `/admin` page callsite

- `PUT /api/apt_category/:categoryId/delete` — `server/router/api/apt_category/[categoryId]/delete.ts`
- `POST /api/apt_category/create` — `server/router/api/apt_category/create_category.ts`
- `GET /api/apt_category/get_all` — `server/router/api/apt_category/get_all.ts`
- `PUT /api/apt_category/update_category_name` — `server/router/api/apt_category/update_category_name.ts`
- `GET /api/apt_category_challenge/:categoryId/get_all` — `server/router/api/apt_category_challenge/[categoryId]/get_all.ts`
- `POST /api/apt_category_challenge/create` — `server/router/api/apt_category_challenge/create.ts`
- `PUT /api/apt_category_challenge/update_challenge_order` — `server/router/api/apt_category_challenge/update_challenge_order.ts`
- `GET /api/apt_execution/:aptExecutionId/summarize_log` — `server/router/api/apt_execution/[aptExecutionId]/summarize_log.ts`
- `GET /api/apt_execution/apt_submission/:aptSubmissionId` — `server/router/api/apt_execution/apt_submission/[aptSubmissionId].ts`
- `GET /api/apt_images` — `server/router/api/apt_images/get.ts`
- `POST /api/apt_images/create_or_update` — `server/router/api/apt_images/create_or_update.ts`
- `DELETE /api/apt_images/delete` — `server/router/api/apt_images/delete.ts`
- `GET /api/apt_submission/:aptSubmissionId/get_exec_logs` — `server/router/api/apt_submission/[aptSubmissionId]/get_exec_logs.ts`
- `GET /api/apt_submission/:aptSubmissionId/get_initial_files` — `server/router/api/apt_submission/[aptSubmissionId]/get_initial_files.ts`
- `GET /api/apt_submission/:aptSubmissionId/get_status` — `server/router/api/apt_submission/[aptSubmissionId]/get_status.ts`
- `GET /api/apt_submission/:aptSubmissionId/get_submitted_files` — `server/router/api/apt_submission/[aptSubmissionId]/get_submitted_files.ts`
- `GET /api/apt_submission/:aptSubmissionId/summairze_exec_logs` — `server/router/api/apt_submission/[aptSubmissionId]/summarize_exec_logs.ts`
- `GET /api/apt_submission/problem_submit/:problemSubmitId/get_exec_logs` — `server/router/api/apt_submission/problem_submit/[problemSubmitId]/get_exec_logs.ts`
- `GET /api/apt_submission/problem_submit/:problemSubmitId/get_exec_logs_url` — `server/router/api/apt_submission/problem_submit/[problemSubmitId]/get_exec_logs_url.ts`
- `GET /api/apt_submission/problem_submit/:problemSubmitId/get_submission_gcs_url` — `server/router/api/apt_submission/problem_submit/[problemSubmitId]/get_submission_gcs_url.ts`
- `GET /api/apt_submission/problem_submit/:problemSubmitId/get_submitted_files` — `server/router/api/apt_submission/problem_submit/[problemSubmitId]/get_submitted_files.ts`
- `GET /api/apt_submission/track_challenge/:trackChallengeId/problem/:problemId/get_exec_logs` — `server/router/api/apt_submission/trackChallenge/[trackChallengeId]/problem/[problemId]/get_exec_logs.ts`
- `GET /api/apt_submission/track_challenge/:trackChallengeId/problem/:problemId/get_status` — `server/router/api/apt_submission/trackChallenge/[trackChallengeId]/problem/[problemId]/get_status.ts`
- `GET /api/apt_submission/track_challenge/:trackChallengeId/problem/:problemId/get_submitted_files` — `server/router/api/apt_submission/trackChallenge/[trackChallengeId]/problem/[problemId]/get_submitted_files.ts`
- `GET /api/audio_extraction/labelling/fetch-recording-data-for-labelling-tool` — `server/router/api/audio_extraction/labelling/fetch_recording_data_for_labelling_tool.ts`
- `POST /api/audio_extraction/labelling/update-labelling-tool-status` — `server/router/api/audio_extraction/labelling/update_labelling_tool_status.ts`
- `POST /api/backfill/new_records` — `server/router/api/backfill/new_records.ts`
- `POST /api/backfill/older_records` — `server/router/api/backfill/older_records.ts`
- `POST /api/cache/delete` — `server/router/api/cache/delete_by_key.ts`
- `GET /api/challenge/get_all_active_apts` — `server/router/api/challenge/get_all_active_apts.ts`
- `POST /api/challenge/get_with_problem` — `server/router/api/challenge/get_with_problem.ts`
- `GET /api/challenge_score/:submitId/agentic_score` — `server/router/api/challenge_score/[submitId]/agentic_score.ts`
- `POST /api/challenges/reset_challenges_in_bulk` — `server/router/api/challenges/reset_challenges_in_bulk.ts`
- `POST /api/customer_feedback/submissions` — `server/router/api/customer_feedback/get_form_submissions.ts`
- `PUT /api/customer_feedback/submissions/:submissionId` — `server/router/api/customer_feedback/update_existing_submissions.ts`
- `POST /api/dataset/task/problem/create` — `server/router/api/dataset/createTaskProblemMapping.ts`
- `POST /api/dataset/task/validate` — `server/router/api/dataset/validateTaskByDataset.ts`
- `POST /api/external/challenge_score/generate_tokens` — `server/router/api/challenge_score/generate_external_access_tokens.ts`
- `GET /api/external_access/generate_token/score_details/:submitId` — `server/router/api/external_access/generate_score_details_token.ts`
- `GET /api/feature-flags/refresh` — `server/router/api/feature-flags/refresh.ts`
- `POST /api/internal_feedback` — `server/router/api/internal_feedback/create_internal_feedback.ts`
- `POST /api/internal_feedback/retrieve` — `server/router/api/internal_feedback/get_internal_feedback.ts`
- `POST /api/jobs/execute_analytics_test_cases` — `server/router/api/jobs/analytics_test_cases.ts`
- `POST /api/jobs/ve_1668_backfill` — `server/router/api/jobs/ve_1668_backfill.ts`
- `POST /api/jobs/wes_avg_score_backfill` — `server/router/api/jobs/wes_avg_score_backfill.ts`
- `POST /api/labeling_reviews/video_qna` — `server/router/api/labeling-reviews/video_qna.ts`
- `PUT /api/mcq/backfill_submit_time` — `server/router/api/mcq/backfill_submit_time.ts`
- `POST /api/prompt/create` — `server/router/api/prompt/create.ts`
- `POST /api/rlhf/:submitId/auto_grade` — `server/router/api/rlhf/[submitId]/auto_grade.ts`
- `POST /api/rlhf/:submitId/send_submissions_to_rlhf` — `server/router/api/rlhf/[submitId]/send_submissions_to_rlhf.ts`
- `POST /api/rlhf/:trackChallengeId/auto_evaluate` — `server/router/api/rlhf/[trackChallengeId]/auto_evaluate.ts`
- `GET /api/rlhf/:trackChallengeId/get_executions` — `server/router/api/rlhf/[trackChallengeId]/get_executions.ts`
- `PUT /api/track_challenge/backfill_submit_id` — `server/router/api/track_challenge/backfill_submit_id.ts`
- `POST /api/twa/:submitId/auto_grade` — `server/router/api/twa/[submitId]/auto_grade.ts`
- `POST /api/twa/rescore_submissions` — `server/router/api/twa/rescore_submissions.ts`
- `POST /api/update_dev_percentile` — `server/router/api/mcq/update_percentile.ts`
- `PUT /api/video_qna/:submitId/score` — `server/router/api/challenge/update_score.ts`
- `POST /api/video_qna/labelling/reset-labelling-tool-status` — `server/router/api/video_qna/labelling/reset_labelling_tool_status.ts`

## Confirmed non-admin flow callers among the removed routes

- `/api/challenge/get_with_problem` — candidate challenge loading (`AutomatedCodingChallenge`, `TakeChallenge`, `TakeChallengeV2`)
- `/api/apt_submission/track_challenge/:trackChallengeId/problem/:problemId/get_status` — APT result polling (`AptChallengeWithRecording`)
- `/api/update_dev_percentile` — MCQ challenge submission (`TakeChallenge`, `TakeChallengeV2`, `TakeChallengeV3`)
- `/api/rlhf/:trackChallengeId/auto_evaluate` — candidate RLHF flow (`client/components/RLHF`)
- `/api/rlhf/:trackChallengeId/get_executions` — candidate RLHF question flow (`client/components/shared/RLHFQuestion`)

The two APT status routes now compare the requested submission owner to the authenticated user before returning status.
