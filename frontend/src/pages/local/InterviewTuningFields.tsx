/**
 * Interview difficulty and depth for one challenge (local addition).
 *
 * Stored as `alan_configuration.interview_tuning = { difficulty, depth }` and read by
 * backend/buddy/services/buddy/brain/interview_tuning.py. Leaving both on "Not set" removes
 * the key, and the interview then behaves exactly as it did before this setting existed.
 */
import React from 'react';
import { Col, Row, Select, Tag, Typography } from 'antd';

const { Text } = Typography;

export type TuningDifficulty = '' | 'auto' | 'easy' | 'intermediate' | 'hard';
export type TuningDepth = '' | 'auto' | 'light' | 'standard' | 'deep';

const DIFFICULTIES: TuningDifficulty[] = ['auto', 'easy', 'intermediate', 'hard'];
const DEPTHS: TuningDepth[] = ['auto', 'light', 'standard', 'deep'];

const DIFFICULTY_OPTIONS: { value: TuningDifficulty; label: string }[] = [
  { value: '', label: 'Not set' },
  { value: 'auto', label: 'Auto (from the job description)' },
  { value: 'easy', label: 'Easy (early-career)' },
  { value: 'intermediate', label: 'Intermediate (mid-level)' },
  { value: 'hard', label: 'Hard (senior)' },
];

const DEPTH_OPTIONS: { value: TuningDepth; label: string }[] = [
  { value: '', label: 'Not set' },
  { value: 'auto', label: 'Auto (from the job description)' },
  { value: 'light', label: 'Light (1 follow-up per topic, max 6; optional topics skipped)' },
  { value: 'standard', label: "Standard (the plan's own follow-ups)" },
  { value: 'deep', label: 'Deep (one more follow-up level, up to 18; every topic asked)' },
];

export function readInterviewTuning(cfg: any): { difficulty: TuningDifficulty; depth: TuningDepth } {
  const tuning = cfg && typeof cfg === 'object' ? cfg.interview_tuning : null;
  const difficulty = tuning && typeof tuning === 'object' ? String(tuning.difficulty ?? '').toLowerCase() : '';
  const depth = tuning && typeof tuning === 'object' ? String(tuning.depth ?? '').toLowerCase() : '';
  const hasTuning = Boolean(tuning && typeof tuning === 'object');
  return {
    // A key that is present but unrecognised reads as "auto", as the backend does.
    difficulty: (DIFFICULTIES as string[]).includes(difficulty) ? (difficulty as TuningDifficulty) : hasTuning ? 'auto' : '',
    depth: (DEPTHS as string[]).includes(depth) ? (depth as TuningDepth) : hasTuning ? 'auto' : '',
  };
}

export function applyInterviewTuning(
  config: Record<string, any>,
  difficulty: TuningDifficulty,
  depth: TuningDepth
): Record<string, any> {
  const next: Record<string, any> = { ...config };
  if (!difficulty && !depth) {
    delete next.interview_tuning;
    return next;
  }
  next.interview_tuning = { difficulty: difficulty || 'auto', depth: depth || 'auto' };
  return next;
}

export const InterviewTuningTag: React.FC<{ cfg: any }> = ({ cfg }) => {
  const { difficulty, depth } = readInterviewTuning(cfg);
  if (!difficulty && !depth) return null;
  return (
    <Tag color="gold">
      {difficulty || 'auto'} / {depth || 'auto'}
    </Tag>
  );
};

export const InterviewTuningFields: React.FC<{
  difficulty: TuningDifficulty;
  depth: TuningDepth;
  onDifficulty: (value: TuningDifficulty) => void;
  onDepth: (value: TuningDepth) => void;
}> = ({ difficulty, depth, onDifficulty, onDepth }) => (
  <div style={{ marginBottom: 16 }}>
    <Text strong>Question difficulty and interview depth (optional)</Text>
    <br />
    <Text type="secondary">
      Difficulty sets how hard the questions and their pass bar are. Depth sets how far Buddy follows up on
      each topic and whether optional topics are asked. &quot;Auto&quot; reads the level from the job
      description (years of experience and seniority words). Applies to new interviews; a plan that is
      already generated keeps its settings.
    </Text>
    <Row gutter={12} style={{ marginTop: 8 }}>
      <Col xs={24} md={12}>
        <Text type="secondary">Difficulty</Text>
        <Select<TuningDifficulty>
          style={{ width: '100%' }}
          value={difficulty}
          options={DIFFICULTY_OPTIONS}
          onChange={(value) => onDifficulty(value)}
        />
      </Col>
      <Col xs={24} md={12}>
        <Text type="secondary">Depth</Text>
        <Select<TuningDepth>
          style={{ width: '100%' }}
          value={depth}
          options={DEPTH_OPTIONS}
          onChange={(value) => onDepth(value)}
        />
      </Col>
    </Row>
  </div>
);
