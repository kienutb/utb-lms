import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Loader2,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { ApiClientError, apiGet, apiPost, apiPut } from '@/api/client';
import { queryKeys } from '@/api/queries';
import type {
  AIProviderName,
  AIProviderUsed,
  Assignment,
  RoundingStep,
  Rubric,
  RubricCriterion,
} from '@/types/api';

interface RubricEditorProps {
  assignment: Assignment;
  courseId: number;
  onSaved?: (rubric: Rubric) => void;
  onDirtyChange?: (dirty: boolean) => void;
}

interface EditableCriterion {
  clientId: string;
  criterion_id: string;
  title: string;
  description: string;
  max_score: string;
  sample_answer: string;
}

interface GeneratedRubricDraft {
  name: string;
  rounding_step: RoundingStep;
  prompt_instructions: string | null;
  sample_answer: string | null;
  criteria: RubricCriterion[];
  provider_used: AIProviderUsed;
  model_used: string;
  fallback_triggered: boolean;
}

interface ExactDecimal {
  intVal: bigint;
  scale: number;
}

interface SavePayload {
  name: string;
  rounding_step: RoundingStep;
  prompt_instructions: string | null;
  sample_answer: string | null;
  criteria: RubricCriterion[];
}

interface PendingRemoteRubric {
  key: string;
  rubric: Rubric | null;
}

let clientIdCounter = 0;

function createClientId(): string {
  if (typeof globalThis.crypto !== 'undefined' && typeof globalThis.crypto.randomUUID === 'function') {
    return globalThis.crypto.randomUUID();
  }
  clientIdCounter += 1;
  return `crit_${Date.now()}_${clientIdCounter}_${Math.random().toString(36).slice(2, 8)}`;
}

const ZERO_DEC: ExactDecimal = { intVal: 0n, scale: 0 };

function pow10(n: number): bigint {
  let result = 1n;
  for (let i = 0; i < n; i += 1) {
    result *= 10n;
  }
  return result;
}

/**
 * Parse a decimal string (including scientific notation) into an exact BigInt representation,
 * matching Python's `Decimal(str(float))` semantics used by backend T08 (M01).
 */
function stringToExactDecimal(raw: string): ExactDecimal | null {
  const s = raw.trim();
  const match = s.match(/^([+-]?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/);
  if (!match) return null;
  const sign = match[1] === '-' ? -1n : 1n;
  const intPart = match[2];
  const fracPart = match[3] ?? '';
  const exp = match[4] ? Number.parseInt(match[4], 10) : 0;
  if (!Number.isSafeInteger(exp) || Math.abs(exp) > 100) return null;

  let digits = `${intPart}${fracPart}`;
  let scale = fracPart.length - exp;
  if (scale < 0) {
    digits += '0'.repeat(-scale);
    scale = 0;
  }
  return { intVal: sign * BigInt(digits), scale };
}

function addExactDecimals(a: ExactDecimal, b: ExactDecimal): ExactDecimal {
  const scale = Math.max(a.scale, b.scale);
  const av = a.intVal * pow10(scale - a.scale);
  const bv = b.intVal * pow10(scale - b.scale);
  return { intVal: av + bv, scale };
}

function subExactDecimals(a: ExactDecimal, b: ExactDecimal): ExactDecimal {
  return addExactDecimals(a, { intVal: -b.intVal, scale: b.scale });
}

function formatExactDecimal(dec: ExactDecimal, abs = false): string {
  const neg = !abs && dec.intVal < 0n;
  const mag = dec.intVal < 0n ? -dec.intVal : dec.intVal;
  if (dec.scale === 0) {
    return `${neg ? '-' : ''}${mag.toString()}`;
  }
  const padded = mag.toString().padStart(dec.scale + 1, '0');
  const intPart = padded.slice(0, padded.length - dec.scale);
  const fracPart = padded.slice(padded.length - dec.scale).replace(/0+$/, '');
  if (!fracPart) {
    return `${neg ? '-' : ''}${intPart}`;
  }
  return `${neg ? '-' : ''}${intPart}.${fracPart}`;
}

function parseNonNegativeScore(raw: string): { num: number; dec: ExactDecimal } | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num) || num < 0) return null;
  // Convert via String(num) so validation matches Python Decimal(str(float)) on backend.
  const dec = stringToExactDecimal(String(num));
  if (!dec || dec.intVal < 0n) return null;
  return { num, dec };
}

function stripHtmlToPlainText(html: string | null | undefined): string {
  if (!html) return '';
  if (typeof DOMParser !== 'undefined') {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    return (doc.body.textContent ?? '').replace(/\s+/g, ' ').trim();
  }
  return html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
}

function makeStarterCriteria(maxGrade: number): EditableCriterion[] {
  const defaultScore = Number.isFinite(maxGrade) && maxGrade > 0 ? String(maxGrade) : '10';
  return [
    {
      clientId: createClientId(),
      criterion_id: 'c1',
      title: 'Nội dung & lập luận chính',
      description: 'Trình bày đúng phương pháp, các bước giải và kết quả.',
      max_score: defaultScore,
      sample_answer: '',
    },
  ];
}

function toEditable(criteria: RubricCriterion[]): EditableCriterion[] {
  return criteria.map((c) => ({
    clientId: createClientId(),
    criterion_id: c.criterion_id,
    title: c.title,
    description: c.description,
    max_score: String(c.max_score),
    sample_answer: c.sample_answer ?? '',
  }));
}

function nextCriterionId(existing: EditableCriterion[]): string {
  const used = new Set(existing.map((c) => c.criterion_id.trim()));
  let idx = existing.length + 1;
  while (used.has(`c${idx}`)) {
    idx += 1;
  }
  return `c${idx}`;
}

function rubricVersionKey(rubric: Rubric | null | undefined): string {
  return rubric ? `${rubric.id}:${rubric.version}` : 'none';
}

export function RubricEditor({ assignment, courseId, onSaved, onDirtyChange }: RubricEditorProps) {
  const queryClient = useQueryClient();

  const [name, setName] = useState(`Rubric - ${assignment.title}`);
  const [roundingStep, setRoundingStep] = useState<RoundingStep>(0.25);
  const [promptInstructions, setPromptInstructions] = useState('');
  const [sampleAnswer, setSampleAnswer] = useState('');
  const [criteria, setCriteria] = useState<EditableCriterion[]>(() =>
    makeStarterCriteria(assignment.max_grade),
  );
  const [isDirty, setIsDirty] = useState(false);

  // AI generator panel state
  const [aiProvider, setAiProvider] = useState<AIProviderName>('auto');
  const [aiDescription, setAiDescription] = useState(() =>
    stripHtmlToPlainText(assignment.description_html),
  );
  const [aiBanner, setAiBanner] = useState<{
    providerUsed: AIProviderUsed;
    modelUsed: string;
    fallbackTriggered: boolean;
  } | null>(null);

  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [conflictDetected, setConflictDetected] = useState(false);
  const [reloadingConflict, setReloadingConflict] = useState(false);
  const [pendingRemoteRubric, setPendingRemoteRubric] = useState<PendingRemoteRubric | null>(null);

  // Refs to guard dirty drafts and stale async mutation responses (M02).
  const appliedVersionKeyRef = useRef<string | null>(null);
  const isDirtyRef = useRef(false);
  const activeAssignmentIdRef = useRef(assignment.id);
  const mutationSeqRef = useRef(0);

  useEffect(() => {
    isDirtyRef.current = isDirty;
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);

  useEffect(() => {
    activeAssignmentIdRef.current = assignment.id;
    return () => {
      onDirtyChange?.(false);
    };
  }, [assignment.id, onDirtyChange]);

  const validScale = Number.isFinite(assignment.max_grade) && assignment.max_grade > 0;

  const rubricQuery = useQuery({
    queryKey: queryKeys.assignmentRubric(assignment.id),
    queryFn: async () => {
      try {
        return await apiGet<Rubric>(`/assignments/${assignment.id}/rubric`);
      } catch (err) {
        if (err instanceof ApiClientError && (err.status === 404 || err.code === 'NOT_FOUND')) {
          return null;
        }
        throw err;
      }
    },
    retry: 0,
  });

  const applyLoadedRubric = useCallback(
    (loaded: Rubric | null | undefined, versionKey: string) => {
      if (loaded) {
        setName(loaded.name);
        setRoundingStep(loaded.rounding_step);
        setPromptInstructions(loaded.prompt_instructions ?? '');
        setSampleAnswer(loaded.sample_answer ?? '');
        setCriteria(toEditable(loaded.criteria));
      } else {
        setName(`Rubric - ${assignment.title}`);
        setRoundingStep(0.25);
        setPromptInstructions('');
        setSampleAnswer('');
        setCriteria(makeStarterCriteria(assignment.max_grade));
      }
      appliedVersionKeyRef.current = versionKey;
      isDirtyRef.current = false;
      setIsDirty(false);
      setAiBanner(null);
      setConflictDetected(false);
      setPendingRemoteRubric(null);
    },
    [assignment.title, assignment.max_grade],
  );

  // M02: Never overwrite local edits when background refetch delivers a newer version.
  useEffect(() => {
    if (!rubricQuery.isSuccess) return;
    const incomingKey = rubricVersionKey(rubricQuery.data);
    if (appliedVersionKeyRef.current === null) {
      if (rubricQuery.data === null && !isDirtyRef.current) {
        // Keep the initial starter criteria & clientId so first 404 resolution never remounts inputs.
        appliedVersionKeyRef.current = incomingKey;
        return;
      }
      applyLoadedRubric(rubricQuery.data, incomingKey);
      return;
    }
    if (incomingKey === appliedVersionKeyRef.current) {
      return;
    }
    if (!isDirtyRef.current) {
      applyLoadedRubric(rubricQuery.data, incomingKey);
    } else {
      setPendingRemoteRubric({ key: incomingKey, rubric: rubricQuery.data });
    }
  }, [rubricQuery.data, rubricQuery.isSuccess, applyLoadedRubric]);

  const scoreSummary = useMemo(() => {
    let totalDec = ZERO_DEC;
    let hasInvalidScore = false;
    for (const c of criteria) {
      const parsed = parseNonNegativeScore(c.max_score);
      if (!parsed) {
        hasInvalidScore = true;
      } else {
        totalDec = addExactDecimals(totalDec, parsed.dec);
      }
    }
    const targetDec = validScale ? stringToExactDecimal(String(assignment.max_grade)) : null;
    const diffDec = targetDec ? subExactDecimals(totalDec, targetDec) : ZERO_DEC;
    return {
      totalDec,
      diffDec,
      totalText: formatExactDecimal(totalDec),
      diffText: formatExactDecimal(diffDec),
      absDiffText: formatExactDecimal(diffDec, true),
      matched: Boolean(validScale && targetDec && !hasInvalidScore && diffDec.intVal === 0n),
      hasInvalidScore,
    };
  }, [criteria, assignment.max_grade, validScale]);

  const saveMutation = useMutation({
    retry: false,
    mutationFn: (vars: { payload: SavePayload; targetAssignmentId: number; seq: number }) =>
      apiPut<Rubric>(`/assignments/${vars.targetAssignmentId}/rubric`, vars.payload),
    onSuccess: (saved, vars) => {
      if (
        activeAssignmentIdRef.current !== vars.targetAssignmentId ||
        mutationSeqRef.current !== vars.seq
      ) {
        return;
      }
      const savedKey = rubricVersionKey(saved);
      appliedVersionKeyRef.current = savedKey;
      isDirtyRef.current = false;
      setErrorMessage(null);
      setErrorCode(null);
      setConflictDetected(false);
      setPendingRemoteRubric(null);
      setAiBanner(null);
      setIsDirty(false);
      setSuccessMessage(`Đã lưu Rubric phiên bản v${saved.version}.`);
      queryClient.setQueryData(queryKeys.assignmentRubric(vars.targetAssignmentId), saved);
      void queryClient.invalidateQueries({ queryKey: queryKeys.courseAssignments(courseId) });
      onSaved?.(saved);
    },
    onError: (err, vars) => {
      if (
        activeAssignmentIdRef.current !== vars.targetAssignmentId ||
        mutationSeqRef.current !== vars.seq
      ) {
        return;
      }
      setSuccessMessage(null);
      if (err instanceof ApiClientError) {
        setErrorCode(err.code);
        setErrorMessage(`${err.message} (${err.code})`);
        if (err.status === 409 || err.code === 'CONFLICT') {
          setConflictDetected(true);
        }
      } else {
        setErrorCode(null);
        setErrorMessage('Không thể lưu Rubric.');
      }
    },
  });

  const aiGenerateMutation = useMutation({
    retry: false,
    mutationFn: (_vars: { targetAssignmentId: number; seq: number }) =>
      apiPost<GeneratedRubricDraft>('/rubrics/generate-ai', {
        title: assignment.title.trim() || name.trim(),
        description: aiDescription.trim() || stripHtmlToPlainText(assignment.description_html),
        max_grade: assignment.max_grade,
        sample_answer: sampleAnswer.trim() || null,
        provider: aiProvider,
      }),
    onSuccess: (draft, vars) => {
      if (
        activeAssignmentIdRef.current !== vars.targetAssignmentId ||
        mutationSeqRef.current !== vars.seq
      ) {
        return;
      }
      setErrorMessage(null);
      setErrorCode(null);
      setSuccessMessage(null);
      setCriteria(toEditable(draft.criteria));
      if (draft.rounding_step === 0 || draft.rounding_step === 0.25 || draft.rounding_step === 0.5) {
        setRoundingStep(draft.rounding_step);
      }
      setAiBanner({
        providerUsed: draft.provider_used,
        modelUsed: draft.model_used,
        fallbackTriggered: draft.fallback_triggered,
      });
      setIsDirty(true);
    },
    onError: (err, vars) => {
      if (
        activeAssignmentIdRef.current !== vars.targetAssignmentId ||
        mutationSeqRef.current !== vars.seq
      ) {
        return;
      }
      setAiBanner(null);
      setSuccessMessage(null);
      if (err instanceof ApiClientError) {
        setErrorCode(err.code);
        setErrorMessage(`${err.message} (${err.code})`);
      } else {
        setErrorCode(null);
        setErrorMessage('AI không thể tạo bản nháp Rubric.');
      }
    },
  });

  const isBusy = saveMutation.isPending || aiGenerateMutation.isPending || reloadingConflict;

  const updateCriterion = (clientId: string, patch: Partial<Omit<EditableCriterion, 'clientId'>>) => {
    setCriteria((prev) =>
      prev.map((item) => (item.clientId === clientId ? { ...item, ...patch } : item)),
    );
    setIsDirty(true);
    setSuccessMessage(null);
  };

  const addCriterion = () => {
    if (isBusy) return;
    setCriteria((prev) => [
      ...prev,
      {
        clientId: createClientId(),
        criterion_id: nextCriterionId(prev),
        title: '',
        description: '',
        max_score: '0',
        sample_answer: '',
      },
    ]);
    setIsDirty(true);
    setSuccessMessage(null);
  };

  const removeCriterion = (clientId: string) => {
    if (isBusy || criteria.length <= 1) return;
    setCriteria((prev) => prev.filter((item) => item.clientId !== clientId));
    setIsDirty(true);
    setSuccessMessage(null);
  };

  const moveCriterion = (index: number, delta: -1 | 1) => {
    if (isBusy) return;
    const nextIdx = index + delta;
    if (nextIdx < 0 || nextIdx >= criteria.length) return;
    setCriteria((prev) => {
      const copy = [...prev];
      const [item] = copy.splice(index, 1);
      copy.splice(nextIdx, 0, item);
      return copy;
    });
    setIsDirty(true);
    setSuccessMessage(null);
  };

  const handleGenerateAi = () => {
    if (!validScale || isBusy) return;
    if (isDirty) {
      const confirmed = window.confirm(
        'Rubric đang có thay đổi chưa lưu. Tạo nháp bằng AI sẽ thay thế danh sách tiêu chí hiện tại. Bạn có muốn tiếp tục?',
      );
      if (!confirmed) return;
    }
    const seq = ++mutationSeqRef.current;
    aiGenerateMutation.mutate({ targetAssignmentId: assignment.id, seq });
  };

  const handleReloadAfterConflict = async () => {
    if (reloadingConflict) return;
    setReloadingConflict(true);
    try {
      const [refetchResult] = await Promise.all([
        rubricQuery.refetch(),
        queryClient.invalidateQueries({ queryKey: queryKeys.courseAssignments(courseId) }),
      ]);
      // M02: only clear conflict & replace draft if refetch actually succeeded.
      if (refetchResult.isSuccess && !refetchResult.isError) {
        applyLoadedRubric(refetchResult.data, rubricVersionKey(refetchResult.data));
        setErrorMessage(null);
        setErrorCode(null);
        setConflictDetected(false);
      } else {
        setErrorCode('RELOAD_FAILED');
        setErrorMessage(
          'Không thể tải lại phiên bản mới từ máy chủ. Bản đang chỉnh sửa vẫn được giữ nguyên (CONFLICT).',
        );
        setConflictDetected(true);
      }
    } finally {
      setReloadingConflict(false);
    }
  };

  const handleApplyPendingRemote = () => {
    if (!pendingRemoteRubric) return;
    applyLoadedRubric(pendingRemoteRubric.rubric, pendingRemoteRubric.key);
    setErrorMessage(null);
    setErrorCode(null);
    setConflictDetected(false);
  };

  const handleSave = (e: FormEvent) => {
    e.preventDefault();
    if (!validScale || isBusy) return;

    const trimmedName = name.trim();
    if (!trimmedName) {
      setErrorMessage('Vui lòng nhập tên Rubric.');
      setErrorCode('VALIDATION_ERROR');
      return;
    }

    const seenIds = new Set<string>();
    const normalizedCriteria: RubricCriterion[] = [];
    for (let i = 0; i < criteria.length; i += 1) {
      const row = criteria[i];
      const cid = row.criterion_id.trim();
      const title = row.title.trim();
      const description = row.description.trim();
      const parsedScore = parseNonNegativeScore(row.max_score);

      if (!cid) {
        setErrorMessage(`Tiêu chí #${i + 1}: mã criterion_id không được để trống.`);
        setErrorCode('VALIDATION_ERROR');
        return;
      }
      if (seenIds.has(cid)) {
        setErrorMessage(`Mã criterion_id "${cid}" bị trùng lặp.`);
        setErrorCode('VALIDATION_ERROR');
        return;
      }
      seenIds.add(cid);

      if (!title || !description) {
        setErrorMessage(`Tiêu chí "${cid}": tiêu đề và mô tả không được để trống.`);
        setErrorCode('VALIDATION_ERROR');
        return;
      }
      if (!parsedScore) {
        setErrorMessage(`Tiêu chí "${cid}": điểm tối đa phải là số hữu hạn không âm hợp lệ.`);
        setErrorCode('VALIDATION_ERROR');
        return;
      }

      // H02: explicitly construct payload without clientId (backend uses extra="forbid").
      normalizedCriteria.push({
        criterion_id: cid,
        title,
        description,
        max_score: parsedScore.num,
        sample_answer: row.sample_answer.trim() || null,
      });
    }

    if (!scoreSummary.matched) {
      const deltaLabel =
        scoreSummary.diffDec.intVal > 0n
          ? `thừa ${scoreSummary.absDiffText}`
          : `thiếu ${scoreSummary.absDiffText}`;
      setErrorMessage(
        `Tổng max_score (${scoreSummary.totalText}) phải bằng thang điểm bài tập (${formatExactDecimal(
          stringToExactDecimal(String(assignment.max_grade)) ?? ZERO_DEC,
        )}) — hiện đang ${deltaLabel} điểm.`,
      );
      setErrorCode('VALIDATION_ERROR');
      return;
    }

    setErrorMessage(null);
    setErrorCode(null);
    const seq = ++mutationSeqRef.current;
    saveMutation.mutate({
      targetAssignmentId: assignment.id,
      seq,
      payload: {
        name: trimmedName,
        rounding_step: roundingStep,
        prompt_instructions: promptInstructions.trim() || null,
        sample_answer: sampleAnswer.trim() || null,
        criteria: normalizedCriteria,
      },
    });
  };

  if (rubricQuery.isLoading && appliedVersionKeyRef.current === null) {
    return (
      <div className="flex min-h-[320px] items-center justify-center rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin text-utb-600" />
          <span>Đang tải Rubric của bài tập...</span>
        </div>
      </div>
    );
  }

  if (rubricQuery.isError && appliedVersionKeyRef.current === null) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
        <div className="flex items-start gap-2">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Không thể tải Rubric</p>
            <p className="mt-1">
              {rubricQuery.error instanceof ApiClientError
                ? `${rubricQuery.error.message} (${rubricQuery.error.code})`
                : 'Lỗi kết nối backend.'}
            </p>
            <button
              type="button"
              onClick={() => void rubricQuery.refetch()}
              className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 ring-1 ring-rose-200 hover:bg-rose-100"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Thử lại</span>
            </button>
          </div>
        </div>
      </div>
    );
  }

  const savedRubric = rubricQuery.data;
  const maxGradeText = validScale
    ? formatExactDecimal(stringToExactDecimal(String(assignment.max_grade)) ?? ZERO_DEC)
    : '—';

  return (
    <form
      onSubmit={handleSave}
      className="flex flex-col rounded-2xl border border-slate-200 bg-white shadow-sm"
    >
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-6 py-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="truncate text-base font-bold text-slate-900">{assignment.title}</h2>
            {savedRubric ? (
              <span className="inline-flex items-center rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200">
                v{savedRubric.version}
              </span>
            ) : (
              <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600">
                Chưa lưu Rubric
              </span>
            )}
            {isDirty && (
              <span className="inline-flex items-center rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-700 ring-1 ring-amber-200">
                Có thay đổi chưa lưu
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Thang điểm:{' '}
            <strong className="text-slate-700">
              {validScale ? maxGradeText : 'Scale (không xác định)'}
            </strong>{' '}
            · Tuần/Phần: {assignment.section_number ?? '—'}
          </p>
        </div>

        <div
          className={[
            'inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ring-1 ring-inset',
            scoreSummary.matched
              ? 'bg-emerald-50 text-emerald-700 ring-emerald-200'
              : 'bg-rose-50 text-rose-700 ring-rose-200',
          ].join(' ')}
        >
          <span>
            Tổng: {scoreSummary.totalText} / {maxGradeText}
          </span>
          {!scoreSummary.matched && validScale && !scoreSummary.hasInvalidScore && (
            <span className="font-normal">
              (
              {scoreSummary.diffDec.intVal > 0n
                ? `thừa ${scoreSummary.absDiffText}`
                : `thiếu ${scoreSummary.absDiffText}`}
              )
            </span>
          )}
        </div>
      </div>

      <div className="space-y-5 p-6">
        {!validScale && (
          <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Bài tập đang dùng thang điểm Moodle scale (<code>max_grade &lt;= 0</code>), chưa hỗ
              trợ chấm theo Rubric số hoặc sinh nháp Rubric bằng AI.
            </span>
          </div>
        )}

        {pendingRemoteRubric && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <span>
                Máy chủ đã có phiên bản Rubric mới (
                {pendingRemoteRubric.rubric
                  ? `v${pendingRemoteRubric.rubric.version}`
                  : 'đã xóa/chưa có'}
                ). Bản đang chỉnh sửa của bạn vẫn được giữ nguyên.
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setPendingRemoteRubric(null)}
                className="rounded-lg border border-amber-300 bg-white px-2.5 py-1 font-medium text-amber-800 hover:bg-amber-100"
              >
                Giữ bản đang sửa
              </button>
              <button
                type="button"
                onClick={handleApplyPendingRemote}
                className="rounded-lg bg-amber-600 px-2.5 py-1 font-semibold text-white hover:bg-amber-700"
              >
                Tải bản mới
              </button>
            </div>
          </div>
        )}

        {/* AI Rubric Generator */}
        <div className="rounded-xl border border-utb-100 bg-utb-50/60 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-utb-900">
              <Sparkles className="h-4 w-4 text-utb-600" />
              <span>AI tạo nháp Rubric</span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={aiProvider}
                disabled={isBusy}
                onChange={(e) => setAiProvider(e.target.value as AIProviderName)}
                aria-label="Chọn AI Provider"
                className="rounded-lg border border-utb-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 outline-none focus:border-utb-500 disabled:opacity-50"
              >
                <option value="auto">Tự động (Gemini → OpenAI)</option>
                <option value="gemini">Chỉ Gemini</option>
                <option value="openai">Chỉ OpenAI</option>
              </select>
              <button
                type="button"
                disabled={!validScale || isBusy}
                onClick={handleGenerateAi}
                className="inline-flex items-center gap-1.5 rounded-lg bg-utb-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-utb-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {aiGenerateMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                <span>
                  {aiGenerateMutation.isPending ? 'Đang sinh nháp...' : 'AI tạo nháp Rubric'}
                </span>
              </button>
            </div>
          </div>

          <div className="mt-3 space-y-1.5">
            <label htmlFor="rubric-ai-desc" className="block text-xs font-medium text-slate-600">
              Nội dung đề bài gửi cho AI (có thể chỉnh trước khi bấm tạo nháp)
            </label>
            <textarea
              id="rubric-ai-desc"
              rows={2}
              disabled={isBusy}
              value={aiDescription}
              onChange={(e) => setAiDescription(e.target.value)}
              placeholder="Mô tả yêu cầu bài tập để AI chia tiêu chí chấm điểm sát hơn..."
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100 disabled:opacity-60"
            />
          </div>

          {aiBanner && (
            <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              <span>
                Đã tạo nháp bằng <strong>{aiBanner.providerUsed}</strong> ({aiBanner.modelUsed})
              </span>
              {aiBanner.fallbackTriggered && (
                <span className="rounded bg-amber-100 px-1.5 py-0.5 font-semibold text-amber-800">
                  Đã fallback sang OpenAI
                </span>
              )}
              <span className="text-emerald-700">— Vui lòng kiểm tra rồi bấm Lưu Rubric.</span>
            </div>
          )}
        </div>

        {/* Metadata */}
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="space-y-1.5 sm:col-span-2">
            <label htmlFor="rubric-name" className="block text-sm font-medium text-slate-700">
              Tên Rubric <span className="text-rose-500">*</span>
            </label>
            <input
              id="rubric-name"
              type="text"
              disabled={isBusy}
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setIsDirty(true);
                setSuccessMessage(null);
              }}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100 disabled:opacity-60"
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="rubric-rounding" className="block text-sm font-medium text-slate-700">
              Làm tròn điểm AI
            </label>
            <select
              id="rubric-rounding"
              disabled={isBusy}
              value={String(roundingStep)}
              onChange={(e) => {
                setRoundingStep(Number(e.target.value) as RoundingStep);
                setIsDirty(true);
                setSuccessMessage(null);
              }}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100 disabled:opacity-60"
            >
              <option value="0">Không làm tròn (0)</option>
              <option value="0.25">Bước 0.25 điểm</option>
              <option value="0.5">Bước 0.5 điểm</option>
            </select>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label
              htmlFor="rubric-prompt-instructions"
              className="block text-sm font-medium text-slate-700"
            >
              Hướng dẫn bổ sung cho AI (tùy chọn)
            </label>
            <textarea
              id="rubric-prompt-instructions"
              rows={2}
              disabled={isBusy}
              value={promptInstructions}
              onChange={(e) => {
                setPromptInstructions(e.target.value);
                setIsDirty(true);
                setSuccessMessage(null);
              }}
              placeholder="VD: Chấm chặt lỗi dấu, bỏ qua lỗi chính tả nhỏ..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100 disabled:opacity-60"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="rubric-sample-answer"
              className="block text-sm font-medium text-slate-700"
            >
              Đáp án mẫu toàn bài (tùy chọn)
            </label>
            <textarea
              id="rubric-sample-answer"
              rows={2}
              disabled={isBusy}
              value={sampleAnswer}
              onChange={(e) => {
                setSampleAnswer(e.target.value);
                setIsDirty(true);
                setSuccessMessage(null);
              }}
              placeholder="Nhập đáp án mẫu / công thức chuẩn để AI đối chiếu..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100 disabled:opacity-60"
            />
          </div>
        </div>

        {/* Criteria list */}
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-slate-800">
              Danh sách tiêu chí ({criteria.length})
            </h3>
            <button
              type="button"
              disabled={isBusy}
              onClick={addCriterion}
              className="inline-flex items-center gap-1 rounded-lg border border-utb-200 bg-utb-50 px-3 py-1.5 text-xs font-semibold text-utb-700 hover:bg-utb-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Thêm tiêu chí</span>
            </button>
          </div>

          <div className="space-y-3">
            {criteria.map((row, idx) => (
              <div
                key={row.clientId}
                className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-4"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    disabled={isBusy}
                    value={row.criterion_id}
                    onChange={(e) =>
                      updateCriterion(row.clientId, { criterion_id: e.target.value })
                    }
                    aria-label={`Mã tiêu chí ${idx + 1}`}
                    placeholder="c1"
                    className="w-28 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs font-semibold text-slate-800 outline-none focus:border-utb-500 disabled:opacity-60"
                  />
                  <input
                    type="text"
                    disabled={isBusy}
                    value={row.title}
                    onChange={(e) => updateCriterion(row.clientId, { title: e.target.value })}
                    aria-label={`Tiêu đề tiêu chí ${idx + 1}`}
                    placeholder="Tên tiêu chí..."
                    className="min-w-[180px] flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-900 outline-none focus:border-utb-500 disabled:opacity-60"
                  />
                  <div className="flex items-center gap-1">
                    <span className="text-xs text-slate-500">Điểm:</span>
                    <input
                      type="number"
                      min={0}
                      step="any"
                      disabled={isBusy}
                      value={row.max_score}
                      onChange={(e) => updateCriterion(row.clientId, { max_score: e.target.value })}
                      aria-label={`Điểm tối đa tiêu chí ${idx + 1}`}
                      className="w-20 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-right text-sm font-semibold text-slate-900 outline-none focus:border-utb-500 disabled:opacity-60"
                    />
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => moveCriterion(idx, -1)}
                      disabled={isBusy || idx === 0}
                      aria-label="Di chuyển lên"
                      className="rounded-lg p-1.5 text-slate-500 hover:bg-white hover:text-slate-800 disabled:opacity-30"
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => moveCriterion(idx, 1)}
                      disabled={isBusy || idx === criteria.length - 1}
                      aria-label="Di chuyển xuống"
                      className="rounded-lg p-1.5 text-slate-500 hover:bg-white hover:text-slate-800 disabled:opacity-30"
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => removeCriterion(row.clientId)}
                      disabled={isBusy || criteria.length <= 1}
                      aria-label="Xóa tiêu chí"
                      className="rounded-lg p-1.5 text-rose-500 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-30"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <textarea
                  rows={2}
                  disabled={isBusy}
                  value={row.description}
                  onChange={(e) => updateCriterion(row.clientId, { description: e.target.value })}
                  aria-label={`Mô tả tiêu chí ${idx + 1}`}
                  placeholder="Mô tả chi tiết yêu cầu đạt điểm tối đa..."
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-800 outline-none focus:border-utb-500 disabled:opacity-60"
                />

                <input
                  type="text"
                  disabled={isBusy}
                  value={row.sample_answer}
                  onChange={(e) => updateCriterion(row.clientId, { sample_answer: e.target.value })}
                  aria-label={`Đáp án mẫu tiêu chí ${idx + 1}`}
                  placeholder="Đáp án mẫu riêng cho tiêu chí này (tùy chọn)..."
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 outline-none focus:border-utb-500 disabled:opacity-60"
                />
              </div>
            ))}
          </div>
        </div>

        {/* Status messages */}
        {errorMessage && (
          <div className="flex flex-wrap items-start justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <span>{errorMessage}</span>
                {errorCode === 'AI_KEY_MISSING' && (
                  <p className="mt-1 text-xs">
                    Vui lòng cấu hình khóa Gemini/OpenAI tại{' '}
                    <Link to="/settings" className="font-semibold underline">
                      Cấu hình LMS &amp; AI
                    </Link>
                    .
                  </p>
                )}
              </div>
            </div>
            {conflictDetected && (
              <button
                type="button"
                disabled={reloadingConflict}
                onClick={() => void handleReloadAfterConflict()}
                className="inline-flex items-center gap-1 rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 ring-1 ring-rose-200 hover:bg-rose-100 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${reloadingConflict ? 'animate-spin' : ''}`} />
                <span>{reloadingConflict ? 'Đang tải lại...' : 'Tải lại bản mới'}</span>
              </button>
            )}
          </div>
        )}

        {successMessage && (
          <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{successMessage}</span>
          </div>
        )}
      </div>

      {/* Footer actions */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/70 px-6 py-4">
        <p className="text-xs text-slate-500">
          Mỗi lần lưu sẽ tạo một phiên bản Rubric mới (bảo toàn lịch sử chấm cũ).
        </p>
        <div className="flex items-center gap-2">
          {savedRubric && isDirty && (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => {
                applyLoadedRubric(savedRubric, rubricVersionKey(savedRubric));
                setErrorMessage(null);
                setErrorCode(null);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Hoàn tác
            </button>
          )}
          <button
            type="submit"
            disabled={!validScale || isBusy}
            className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {saveMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Save className="h-4 w-4" />
            )}
            <span>{saveMutation.isPending ? 'Đang lưu...' : 'Lưu Rubric'}</span>
          </button>
        </div>
      </div>
    </form>
  );
}
