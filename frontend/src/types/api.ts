export type ErrorCode =
  | 'VALIDATION_ERROR'
  | 'NOT_FOUND'
  | 'CONFLICT'
  | 'LMS_NOT_CONNECTED'
  | 'LMS_AUTH_FAILED'
  | 'LMS_REQUEST_FAILED'
  | 'AI_PROVIDER_ERROR'
  | 'AI_KEY_MISSING'
  | 'INVALID_MOBILE_TOKEN'
  | 'PUSH_NOT_APPROVED'
  | 'INTERNAL_ERROR';

export interface ApiErrorPayload {
  code: ErrorCode | string;
  message: string;
  details?: Record<string, unknown>;
}

export interface ApiSuccessResponse<T> {
  ok: true;
  data: T;
}

export interface ApiErrorResponse {
  ok: false;
  error: ApiErrorPayload;
}

export type ApiResponse<T> = ApiSuccessResponse<T> | ApiErrorResponse;

export type AIProviderName = 'auto' | 'gemini' | 'openai';
export type AIProviderUsed = 'gemini' | 'openai';
export type AIQuality = 'fast' | 'accurate';
export type RoundingStep = 0 | 0.25 | 0.5;
export type LMSAuthMode = 'rest_token' | 'web_session' | 'hybrid';
export type DataSource = 'lms' | 'offline' | 'photo_local';
export type AssignmentCategory =
  | 'attendance'
  | 'homework'
  | 'group'
  | 'midterm'
  | 'essay_photo';
export type SubmissionType = 'file' | 'onlinetext' | 'mixed' | 'photo_essay' | 'none';
export type SubmissionStatus = 'submitted' | 'draft' | 'missing' | 'late';
export type GradeStatus = 'ungraded' | 'ai_draft' | 'approved' | 'synced';
export type MatchConfidence = 'high' | 'medium' | 'low' | 'manual';
export type PhotoBatchStatus = 'uploading' | 'matching' | 'ready' | 'grading' | 'completed';

export interface HealthStatus {
  status: 'ok' | 'degraded';
  app_version: string;
  db_ready: boolean;
  ai: {
    default_provider: AIProviderName;
    gemini_configured: boolean;
    openai_configured: boolean;
  };
}

export interface AISettings {
  default_provider: AIProviderName;
  gemini_model_fast: string;
  gemini_model_accurate: string;
  openai_model_fast: string;
  openai_model_accurate: string;
  default_rounding_step: RoundingStep;
  max_concurrency: number;
  gemini_api_key_masked: string | null;
  openai_api_key_masked: string | null;
}

export interface AISettingsUpdateRequest {
  default_provider?: AIProviderName;
  gemini_api_key?: string;
  openai_api_key?: string;
  gemini_model_fast?: string;
  gemini_model_accurate?: string;
  openai_model_fast?: string;
  openai_model_accurate?: string;
  default_rounding_step?: RoundingStep;
  max_concurrency?: number;
}

export interface LMSConnectionStatus {
  connected: boolean;
  base_url: string;
  auth_mode: LMSAuthMode | null;
  username: string | null;
  display_name: string | null;
  moodle_user_id: number | null;
  rest_enabled: boolean;
  session_enabled: boolean;
  last_verified_at: string | null;
}

export interface LMSConnectRequest {
  base_url?: string;
  auth_mode?: LMSAuthMode;
  rest_token?: string;
  username?: string;
  password?: string;
  session_cookie?: string;
}

export interface Course {
  id: number;
  moodle_course_id: number | null;
  shortname: string;
  fullname: string;
  semester: string | null;
  source: 'lms' | 'offline';
  local_dir: string | null;
  student_count?: number;
  assignment_count?: number;
  last_synced_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Student {
  id: number;
  course_id: number;
  moodle_user_id: number | null;
  mssv: string;
  first_name: string | null;
  last_name: string | null;
  full_name: string;
  normalized_name: string;
  email: string | null;
  class_group: string | null;
  created_at: string;
}

export interface RubricCriterion {
  criterion_id: string;
  title: string;
  description: string;
  max_score: number;
  sample_answer?: string | null;
}

export interface Rubric {
  id: number;
  assignment_id: number;
  name: string;
  version: number;
  rounding_step: RoundingStep;
  prompt_instructions: string | null;
  sample_answer: string | null;
  criteria: RubricCriterion[];
  created_at: string;
  updated_at: string;
}

export interface Assignment {
  id: number;
  course_id: number;
  moodle_assign_id: number | null;
  moodle_cmid: number | null;
  section_number: number | null;
  title: string;
  description_html: string | null;
  max_grade: number;
  category: AssignmentCategory;
  allow_file: boolean;
  allow_onlinetext: boolean;
  open_at: string | null;
  due_at: string | null;
  cutoff_at: string | null;
  source: DataSource;
  active_rubric_id: number | null;
  submission_stats?: {
    total_students: number;
    submitted: number;
    ai_draft: number;
    approved: number;
    synced: number;
  };
  last_synced_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SubmissionFile {
  id: number;
  submission_id: number;
  original_filename: string;
  mime_type: string | null;
  file_size: number;
  page_order: number;
  has_preprocessed: boolean;
  source_url: string | null;
  created_at: string;
}

export interface CriterionScore {
  criterion_id: string;
  title: string;
  score: number;
  max_score: number;
  reasoning: string;
}

export interface TokenUsage {
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
}

export interface AIGradeResultPayload {
  provider_used: AIProviderUsed;
  model_used: string;
  fallback_triggered: boolean;
  ocr_text: string;
  detected_student_name: string | null;
  detected_mssv: string | null;
  illegible_warnings: string[];
  criteria_scores: CriterionScore[];
  raw_total: number;
  rounded_total: number;
  confidence: number;
  feedback_vi: string;
  improvement_suggestions: string[];
  token_usage: TokenUsage;
}

export interface AIGradeResult extends AIGradeResultPayload {
  id: number;
  submission_id: number;
  rubric_id: number | null;
  is_override: boolean;
  override_note: string | null;
  created_at: string;
  updated_at: string;
}

export interface Submission {
  id: number;
  assignment_id: number;
  student_id: number | null;
  student?: Student | null;
  moodle_submission_id: number | null;
  attempt_number: number;
  submission_type: SubmissionType;
  status: SubmissionStatus;
  onlinetext_html: string | null;
  submitted_at: string | null;
  lms_current_grade: number | null;
  lms_feedback: string | null;
  final_grade: number | null;
  final_feedback: string | null;
  grade_status: GradeStatus;
  photo_batch_id: number | null;
  match_confidence: MatchConfidence | null;
  files: SubmissionFile[];
  latest_ai_result?: AIGradeResult | null;
  created_at: string;
  updated_at: string;
}

export interface PhotoBatch {
  id: number;
  course_id: number;
  assignment_id: number | null;
  title: string;
  status: PhotoBatchStatus;
  total_images: number;
  created_at: string;
  updated_at: string;
}

export interface MobileUploadSession {
  id: number;
  photo_batch_id: number;
  token: string;
  lan_url: string;
  qr_data_url?: string;
  is_active: boolean;
  expires_at: string;
  upload_count: number;
  created_at: string;
}

export interface JobStatus {
  job_id: string;
  status: 'queued' | 'running' | 'completed' | 'failed';
  total: number;
  done: number;
  failed: number;
  errors: Array<{ submission_id?: number; message: string }>;
}

export interface GradeSyncLog {
  id: number;
  assignment_id: number;
  submission_id: number;
  student_id: number;
  previous_lms_grade: number | null;
  pushed_grade: number;
  pushed_feedback: string | null;
  method: 'rest_api' | 'web_session';
  status: 'success' | 'failed' | 'skipped';
  error_message: string | null;
  pushed_at: string;
}

export interface GradePushPreviewItem {
  submission_id: number;
  student_id: number;
  mssv: string;
  full_name: string;
  previous_lms_grade: number | null;
  new_grade: number;
  feedback: string | null;
  grade_status: GradeStatus;
}

export interface GradebookRow {
  student: Student;
  scores: Record<string, number | null>;
  statuses: Record<string, GradeStatus>;
  tbdqt: number | null;
}

export interface GradebookResponse {
  course: Course;
  assignments: Assignment[];
  rows: GradebookRow[];
}
