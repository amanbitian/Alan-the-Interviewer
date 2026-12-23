import React, { useEffect, useRef, useState } from 'react';
import { Alert, Button, Collapse, Input, Popconfirm, Space, Spin, Tag, Typography } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { api, errorMessage } from '@/api/client';
import type { QuestionReviewResult, ReviewPoint, ReviewQuestion } from '@/api/types';

const { Text } = Typography;

const POLL_MS = 2500;
const MAX_POINTS = 6;
const MAX_QUESTIONS = 40;

/** The role's own list as saved in `question_bank`; a bare string is a question too. */
export function readOwnQuestions(raw: unknown): ReviewQuestion[] | null {
  if (!Array.isArray(raw)) return null;
  return raw.map((item: any) =>
    typeof item === 'string'
      ? { question: item, competency: '', points: null }
      : {
          ...(item ?? {}),
          question: String(item?.question ?? ''),
          competency: String(item?.competency ?? ''),
          points: Array.isArray(item?.points)
            ? item.points.map((p: any) => ({ point: String(p?.point ?? ''), probe: String(p?.probe ?? '') }))
            : null,
          whatIf: typeof item?.whatIf === 'string' ? item.whatIf : null,
        }
  );
}

/** Back to the saved shape: no empty questions or points, and no `points` key
 * when there are none (Buddy then prepares them when the role is saved). An
 * empty "what if" is kept: it means none for this question. */
export function cleanOwnQuestions(list: ReviewQuestion[]): Record<string, unknown>[] {
  return list
    .filter((q) => q.question.trim())
    .map(({ points, whatIf, ...q }) => {
      const kept = (points ?? []).filter((p) => p.point.trim());
      return {
        ...q,
        ...(kept.length ? { points: kept } : {}),
        ...(typeof whatIf === 'string' ? { whatIf: whatIf.trim() } : {}),
      };
    });
}

/**
 * The questions Buddy will ask for this role, with the points a strong answer
 * makes and the follow-up for each. Buddy's own list is shown read-only until
 * the recruiter takes it over; from then on it is the role's fixed list. Edits
 * are saved with the form.
 */
export const QuestionReview: React.FC<{
  config: Record<string, any>;
  jobDescription: string;
  own: ReviewQuestion[] | null;
  onOwn: (list: ReviewQuestion[] | null) => void;
}> = ({ config, jobDescription, own, onOwn }) => {
  const [result, setResult] = useState<QuestionReviewResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** Index of the own question whose points are being written. */
  const [writingPoints, setWritingPoints] = useState<number | null>(null);
  // Each request has a number; an answer to an older one is ignored.
  const run = useRef(0);
  const ownRef = useRef(own);
  ownRef.current = own;

  // Buddy's list belongs to this job description, domain and difficulty.
  const basis = JSON.stringify([
    Boolean(own), jobDescription.trim(), config.domain_interview?.domain, config.interview_tuning, config.question_bank_count,
  ]);
  useEffect(() => {
    setResult(null);
    setError(null);
    setWritingPoints(null);
    return () => {
      run.current += 1;
    };
  }, [basis]);

  const poll = async (
    alanConfiguration: Record<string, any>,
    onUpdate: (r: QuestionReviewResult) => void,
    onError: (message: string) => void
  ) => {
    run.current += 1;
    const mine = run.current;
    for (let start = true; ; start = false) {
      try {
        const r = await api.questionReview({ alanConfiguration, jobDescription, start });
        if (run.current !== mine) return;
        onUpdate(r);
        if (r.status !== 'writing') return;
      } catch (e) {
        if (run.current === mine) onError(errorMessage(e));
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      if (run.current !== mine) return;
    }
  };

  const show = () => {
    setError(null);
    setResult({ status: 'writing', questions: [] });
    void poll(config, setResult, (m) => {
      setResult(null);
      setError(m);
    });
  };

  const patch = (i: number, change: Partial<ReviewQuestion>) =>
    onOwn((ownRef.current ?? []).map((q, n) => (n === i ? { ...q, ...change } : q)));

  const writePoints = (i: number) => {
    const question = (ownRef.current ?? [])[i]?.question.trim();
    if (!question) return;
    setError(null);
    setWritingPoints(i);
    const stop = (message?: string) => {
      setWritingPoints(null);
      if (message) setError(message);
    };
    void poll(
      { ...config, question_bank: [{ question }] },
      (r) => {
        if (r.status === 'writing') return;
        const points = r.questions[0]?.points;
        // The question may have been edited or moved while Buddy was writing.
        const at = (ownRef.current ?? []).findIndex((q) => q.question.trim() === question);
        if (r.status === 'ready' && points?.length) {
          if (at >= 0) patch(at, { points, whatIf: r.questions[0].whatIf ?? null });
          stop();
        } else if (r.status === 'ready') {
          stop('Buddy has no points for this question. Questions about the candidate’s own work get live follow-ups; you can still add points yourself.');
        } else {
          stop('Buddy could not write the points. Check that the model is running, then try again.');
        }
      },
      stop
    );
  };

  if (own) {
    return (
      <div style={{ marginBottom: 16 }}>
        <Text type="secondary">
          This role has its own list of {own.length} {own.length === 1 ? 'question' : 'questions'}. Candidates never see the
          points. Changes are saved with the role and apply to new interviews.
        </Text>
        {error && <Alert style={{ marginTop: 8 }} type="warning" showIcon closable message={error} onClose={() => setError(null)} />}
        <Collapse
          size="small"
          style={{ marginTop: 8 }}
          items={own.map((q, i) => ({
            key: String(i),
            label: q.question.trim() ? `${i + 1}. ${q.question}` : <Text type="danger">{i + 1}. Empty question (will not be saved)</Text>,
            extra: q.competency ? <Tag>{q.competency}</Tag> : undefined,
            children: (
              <Space direction="vertical" style={{ width: '100%' }}>
                <Input.TextArea
                  aria-label={`Question ${i + 1}`}
                  autoSize={{ minRows: 2 }}
                  value={q.question}
                  status={q.question.trim() ? undefined : 'error'}
                  onChange={(e) => patch(i, { question: e.target.value })}
                />
                <Input
                  addonBefore="Skill"
                  aria-label={`Skill for question ${i + 1}`}
                  value={q.competency}
                  onChange={(e) => patch(i, { competency: e.target.value })}
                />
                <Text type="secondary">
                  What a strong answer covers, most important first. Buddy asks the follow-up of the first point that is missing.
                </Text>
                {(q.points ?? []).map((p, n) => {
                  const setPoint = (change: Partial<ReviewPoint>) =>
                    patch(i, { points: (q.points ?? []).map((x, m) => (m === n ? { ...x, ...change } : x)) });
                  return (
                    <div key={n} style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
                      <div style={{ flex: 1 }}>
                        <Input
                          addonBefore="Point"
                          aria-label={`Point ${n + 1} for question ${i + 1}`}
                          placeholder="Expected point"
                          maxLength={300}
                          value={p.point}
                          onChange={(e) => setPoint({ point: e.target.value })}
                        />
                        <Input
                          addonBefore="Follow-up"
                          style={{ marginTop: 4 }}
                          aria-label={`Follow-up ${n + 1} for question ${i + 1}`}
                          placeholder="No follow-up: Buddy skips this point"
                          maxLength={300}
                          value={p.probe}
                          onChange={(e) => setPoint({ probe: e.target.value })}
                        />
                      </div>
                      <Button
                        aria-label={`Remove point ${n + 1} from question ${i + 1}`}
                        icon={<DeleteOutlined />}
                        onClick={() => patch(i, { points: (q.points ?? []).filter((_, m) => m !== n) })}
                      />
                    </div>
                  );
                })}
                {!q.points?.length && <Text type="secondary">No points set here, so Buddy uses the ones it prepares when the role is saved. Write them now to see or edit them.</Text>}
                <Text type="secondary">
                  After a good answer, Buddy may change one condition to test it (up to 3 questions per interview). The
                  answer is reported but not scored.
                </Text>
                <Input
                  addonBefore="What if"
                  aria-label={`What if for question ${i + 1}`}
                  placeholder={q.whatIf === '' ? 'None for this question' : 'Buddy prepares one when the role is saved'}
                  maxLength={300}
                  value={q.whatIf ?? ''}
                  onChange={(e) => patch(i, { whatIf: e.target.value })}
                />
                <Space wrap>
                  <Button
                    size="small"
                    icon={<PlusOutlined />}
                    disabled={(q.points ?? []).length >= MAX_POINTS}
                    onClick={() => patch(i, { points: [...(q.points ?? []), { point: '', probe: '' }] })}
                  >
                    Add point
                  </Button>
                  {q.points?.length ? (
                    <Popconfirm title="Replace these points and the “what if” with ones written by Buddy?" okText="Replace" onConfirm={() => writePoints(i)}>
                      <Button size="small" loading={writingPoints === i} disabled={writingPoints !== null || !q.question.trim()}>
                        Let Buddy rewrite the points
                      </Button>
                    </Popconfirm>
                  ) : (
                    <Button
                      size="small"
                      loading={writingPoints === i}
                      disabled={writingPoints !== null || !q.question.trim()}
                      onClick={() => writePoints(i)}
                    >
                      Let Buddy write the points
                    </Button>
                  )}
                  <Popconfirm
                    title="Remove this question from the role?"
                    okText="Remove"
                    disabled={own.length === 1}
                    onConfirm={() => onOwn(own.filter((_, n) => n !== i))}
                  >
                    <Button size="small" danger disabled={own.length === 1 || writingPoints !== null}>
                      Remove question
                    </Button>
                  </Popconfirm>
                </Space>
              </Space>
            ),
          }))}
        />
        <Space style={{ marginTop: 8 }} wrap>
          <Button
            icon={<PlusOutlined />}
            disabled={own.length >= MAX_QUESTIONS}
            onClick={() => onOwn([...own, { question: '', competency: '', points: null }])}
          >
            Add question
          </Button>
          <Popconfirm
            title="Drop this list and let Buddy write the questions from the job description?"
            okText="Drop the list"
            onConfirm={() => onOwn(null)}
          >
            <Button>Use questions written by Buddy</Button>
          </Popconfirm>
        </Space>
      </div>
    );
  }

  const questions = result?.questions ?? [];
  const done = questions.filter((q) => q.points !== null).length;
  return (
    <div style={{ marginBottom: 16 }}>
      {!result && (
        <Button onClick={show} disabled={!jobDescription.trim()}>
          Review the questions
        </Button>
      )}
      {!result && !jobDescription.trim() && (
        <Text type="warning" style={{ marginLeft: 8 }}>Add a job description first.</Text>
      )}
      {error && <Alert style={{ marginTop: 8 }} type="error" showIcon message={error} />}
      {result?.status === 'writing' && (
        <Space>
          <Spin size="small" />
          <Text role="status">
            {questions.length
              ? `Writing the expected points: ${done} of ${questions.length} questions done`
              : 'Writing the questions. This can take a minute or two the first time.'}
          </Text>
        </Space>
      )}
      {(result?.status === 'failed' || result?.status === 'unavailable') && (
        <Alert
          type="warning"
          showIcon
          message={
            result.status === 'unavailable'
              ? 'Questions written for the job are not available with the current settings.'
              : questions.length
                ? 'Some points could not be written. You can edit the list now, or try again.'
                : 'Buddy could not write the questions. Check that the model is running, then try again.'
          }
          action={<Button size="small" onClick={show}>Try again</Button>}
        />
      )}
      {questions.length > 0 && (
        <>
          <Collapse
            size="small"
            style={{ marginTop: 8 }}
            items={questions.map((q, i) => ({
              key: String(i),
              label: `${i + 1}. ${q.question}`,
              extra: q.competency ? <Tag>{q.competency}</Tag> : undefined,
              children:
                q.points === null ? (
                  <Text type="secondary">The points are not written yet.</Text>
                ) : (
                  <>
                    {q.points.length === 0 ? (
                      <Text type="secondary">No prepared points. Buddy writes the follow-up live.</Text>
                    ) : (
                      <ol style={{ margin: 0, paddingLeft: 20 }}>
                        {q.points.map((p, n) => (
                          <li key={n}>
                            {p.point}
                            <br />
                            <Text type="secondary">{p.probe ? `Follow-up: ${p.probe}` : 'No follow-up passed the checks.'}</Text>
                          </li>
                        ))}
                      </ol>
                    )}
                    {q.whatIf && (
                      <div style={{ marginTop: 8 }}>
                        After a good answer: <Text type="secondary">{q.whatIf}</Text>
                      </div>
                    )}
                  </>
                ),
            }))}
          />
          {result?.status !== 'writing' && (
            <Space style={{ marginTop: 8 }}>
              <Button type="primary" ghost onClick={() => onOwn(questions)}>
                Edit these questions
              </Button>
              <Text type="secondary">This makes them the role&apos;s fixed list.</Text>
            </Space>
          )}
        </>
      )}
    </div>
  );
};
