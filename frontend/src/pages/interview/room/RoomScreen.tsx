/** What the candidate sees: the question, the buttons, the live transcript and, while coding, the editor. */
import React, { useState } from 'react';
import { Alert, Button, Card, Col, Modal, Progress, Row, Space, Tag, Tooltip, Typography } from 'antd';
import {
  CheckOutlined,
  EditOutlined,
  ExpandOutlined,
  LogoutOutlined,
  RedoOutlined,
  SoundOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import { TURNED_OFF_NOTE } from '@/lib/interrupt';
import { formatDuration } from '@/lib/media';
import { CodePanel } from '@/pages/blueprint/CodePanel';
import { TechEditor, TechProblemPanel } from '../TechWorkspace';
import type { Room } from './state';

const { Text, Title } = Typography;

export const RoomScreen: React.FC<{
  room: Room;
  finish: () => void;
  stopAll: () => void;
  submitAnswer: (finishAfterSubmit?: boolean) => Promise<void>;
  stopTalking: () => void;
  typing: boolean;
  startTyping: () => void;
  markTyping: (at: number) => void;
  finishCode: () => void;
  typedPanel: React.ReactNode;
  continuePrevious: () => void;
  replayQuestion: () => void;
  retry: () => Promise<void>;
  askHint: () => Promise<void>;
  finishProblem: () => Promise<void>;
}> = ({
  room, finish, stopAll, submitAnswer, stopTalking, typing, startTyping, markTyping, finishCode, typedPanel, continuePrevious,
  replayQuestion, retry, askHint, finishProblem,
}) => {
  const {
    sessionId, videoRef, durationSec, practice, proctorNote, phase, turn, finalText, interim, level, error,
    continuingNote, history, startedAt, now, fullscreen, canContinuePrev, tdCfg, tech, workspace, codePanel, hintBusy,
    doneBusy, tracker, playback, capture, supersedeTarget, phaseRef, lastTypingAt, cbs, contDoneRef, resumedRef,
    canInterrupt, interruptOff,
  } = room;

  const practiceRemaining = practice ? practice.endsAt - performance.now() : null;
  const elapsed = practice && practiceRemaining !== null
    ? Math.max(0, practice.durationMinutes * 60_000 - practiceRemaining)
    : now - startedAt;
  const remaining = practice ? practiceRemaining : tech
    ? Math.max(0, tech.interviewMinutesLeft * 60_000)
    : durationSec
      ? durationSec * 1000 - elapsed
      : null;
  const techEditor = Boolean(tech?.current.editor && tech.current.problem);
  const [leaveOpen, setLeaveOpen] = useState(false);

  const statusTag =
    phase === 'speaking' ? (
      <Tag color="blue" icon={<SoundOutlined />}>
        Buddy is speaking
      </Tag>
    ) : phase === 'listening' ? (
      <Tag color="green">Listening…</Tag>
    ) : phase === 'thinking' ? (
      <Tag color="purple">Buddy is thinking…</Tag>
    ) : phase === 'loading' ? (
      <Tag>Connecting…</Tag>
    ) : phase === 'error' ? (
      <Tag color="red">Problem</Tag>
    ) : (
      <Tag color="green">Done</Tag>
    );

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: 16 }}>
      <Space style={{ justifyContent: 'space-between', width: '100%', marginBottom: 12 }} wrap>
        <Space>
          <div className="buddy-brand-mark">B</div>
          <Title level={5} style={{ margin: 0 }}>
            {practice ? 'Mock Interview with Buddy' : 'Interview with Buddy'}
          </Title>
          {practice && <Tag>{practice.topic}</Tag>}
          {statusTag}
        </Space>
        <Space wrap>
          <Text type="secondary">Elapsed {formatDuration(elapsed)}</Text>
          {remaining !== null && (
            <Tag color={remaining < 60_000 ? 'red' : 'default'}>
              {remaining > 0 ? `${formatDuration(remaining)} left` : 'time is up'}
            </Tag>
          )}
          {!practice && !fullscreen && (
            <Button
              size="small"
              icon={<ExpandOutlined />}
              onClick={() => document.documentElement.requestFullscreen?.().catch(() => undefined)}
            >
              Fullscreen
            </Button>
          )}
          {practice ? (
            <Button size="small" disabled={phase === 'thinking' || phase === 'done'}
              onClick={() => setLeaveOpen(true)}>
              Finish practice
            </Button>
          ) : (
            <Button size="small" danger icon={<LogoutOutlined />} onClick={() => setLeaveOpen(true)}>
              Leave
            </Button>
          )}
        </Space>
      </Space>
      {/* Practice has no fullscreen requirement (and no button to enter it). */}
      {(practice?.lessons?.length ?? 0) > 0 && (
        <Space wrap style={{ marginBottom: 12 }}>
          <Text type="secondary">Read along (opens in a new tab):</Text>
          {practice?.lessons?.map((l) => <a key={l.path} href={l.path} target="_blank" rel="noreferrer">{l.label}</a>)}
        </Space>
      )}
      {!practice && !fullscreen && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="Please stay in fullscreen for the whole interview — exiting is recorded."
        />
      )}
      {proctorNote && <Alert type="info" showIcon style={{ marginBottom: 12 }} message={proctorNote} />}
      {tracker.status === 'unavailable' && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="Face check unavailable — please keep your face visible to the camera. This has been recorded."
        />
      )}
      {tech && (
        <Space wrap style={{ marginBottom: 12 }}>
          <Tag color="geekblue">{tech.current.type.replace('_', ' ')}</Tag>
          <Tag>{tech.current.phase}</Tag>
          {tech.current.minutesLeft > 0 && tech.current.type !== 'intro' && (
            <Tag color={tech.current.minutesLeft < 3 ? 'red' : 'default'}>
              {formatDuration(tech.current.minutesLeft * 60_000)} left in this section
            </Tag>
          )}
          {tech.current.quiet && <Text type="secondary">Buddy stays quiet while you code — just talk when you want to.</Text>}
        </Space>
      )}
      {techEditor && tech ? (
        <Row gutter={[16, 16]}>
          <Col xs={24} lg={9}>
            <Card size="small">
              <Space direction="vertical" style={{ width: '100%' }}>
                <Space>
                  <div
                    className={`buddy-orb small ${phase === 'speaking' ? 'speaking' : phase === 'thinking' ? 'thinking' : ''}`}
                  />
                  <Text strong>Buddy</Text>
                </Space>
                <div className="buddy-question" style={{ fontSize: 15 }}>
                  {phase === 'loading' ? 'Connecting to Buddy…' : turn?.contentText ?? ''}
                </div>
                {phase === 'error' && (
                  <Alert type="error" showIcon message="Something went wrong" description={error}
                    action={<Button size="small" icon={<RedoOutlined />} onClick={retry}>Retry</Button>} />
                )}
                <Space wrap>
                  {phase === 'listening' && !typing && !tech.current.quiet && (
                    <Button type="primary" size="small" icon={<CheckOutlined />}
                      onClick={() => {
                        if (resumedRef.current && contDoneRef.current) contDoneRef.current();
                        else void submitAnswer();
                      }}>
                      Done answering
                    </Button>
                  )}
                  {phase === 'speaking' && <Button size="small" onClick={() => playback.current?.stop()}>Skip</Button>}
                  {phase === 'listening' && !supersedeTarget.current && (
                    <Button size="small" icon={<RedoOutlined />} onClick={replayQuestion}>Repeat</Button>
                  )}
                  {phase === 'listening' && !typing && !supersedeTarget.current && (
                    <Button size="small" icon={<EditOutlined />} onClick={startTyping}>Type instead</Button>
                  )}
                </Space>
                {typedPanel}
                <div style={{ minHeight: 24 }}>
                  <span>{finalText} </span>
                  <span className="buddy-transcript-interim">{interim}</span>
                </div>
                <Progress percent={Math.round(level * 100)} showInfo={false} size="small" strokeColor={level > 0.08 ? '#52c41a' : undefined} />
              </Space>
            </Card>
            <div style={{ marginTop: 16 }}>
              <TechProblemPanel state={tech} />
            </div>
            <Card size="small" title="You" style={{ marginTop: 16 }}>
              <video ref={videoRef} autoPlay muted playsInline className="buddy-video" />
            </Card>
          </Col>
          <Col xs={24} lg={15}>
            <TechEditor
              sessionId={sessionId}
              state={tech}
              disabled={phase === 'done'}
              onTyping={(at) => (lastTypingAt.current = at)}
              onHint={askHint}
              hintBusy={hintBusy}
              onDone={['approach', 'code', 'test'].includes(tech.current.phase) ? finishProblem : undefined}
              doneBusy={doneBusy}
              hintDisabled={phase !== 'listening'}
            />
            <Card size="small" title="Conversation" style={{ marginTop: 16 }}>
              <div style={{ maxHeight: 220, overflow: 'auto' }}>
                {history.map((m, i) => (
                  <div key={i} style={{ marginBottom: 6 }}>
                    <Tag color={m.role === 'buddy' ? 'blue' : 'green'}>{m.role === 'buddy' ? 'Buddy' : 'You'}</Tag>
                    <Text>{m.text}</Text>
                  </div>
                ))}
              </div>
            </Card>
          </Col>
        </Row>
      ) : (
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={workspace ? 9 : 15}>
          {tech?.current.problem && (
            <div style={{ marginBottom: 16 }}>
              <TechProblemPanel state={tech} />
            </div>
          )}
          <Card style={{ minHeight: workspace ? undefined : 360 }}>
            <Space direction="vertical" size="large" style={{ width: '100%' }}>
              <div
                className={`buddy-orb ${phase === 'speaking' ? 'speaking' : phase === 'thinking' ? 'thinking' : ''}`}
              />
              <div className="buddy-question" style={{ textAlign: 'center', minHeight: 64 }}>
                {phase === 'loading' ? 'Connecting to Buddy…' : turn?.contentText ?? ''}
              </div>
              {workspace && <Text type="secondary">Buddy stays quiet while you code. Talk when you want to.</Text>}
              {turn?.isWait && <Text type="secondary">Take your time — Buddy is waiting for you.</Text>}
              {phase === 'thinking' && (
                <Text type="secondary" style={{ textAlign: 'center', display: 'block' }}>
                  Buddy is thinking…
                </Text>
              )}
              {continuingNote && <Alert type="info" showIcon message={continuingNote} />}
              {canInterrupt && interruptOff && <Alert type="info" showIcon closable message={TURNED_OFF_NOTE} />}
              {phase === 'error' && (
                <Alert
                  type="error"
                  showIcon
                  message="Something went wrong"
                  description={error}
                  action={
                    <Button size="small" icon={<RedoOutlined />} onClick={retry}>
                      Retry
                    </Button>
                  }
                />
              )}
              <Space wrap style={{ justifyContent: 'center', width: '100%' }}>
                {phase === 'listening' && !typing && (
                  <Button
                    type="primary"
                    size="large"
                    icon={<CheckOutlined />}
                    onClick={() => {
                      if (resumedRef.current && contDoneRef.current) contDoneRef.current();
                      else void submitAnswer();
                    }}
                  >
                    Done answering
                  </Button>
                )}
                {phase === 'speaking' && (
                  <Button onClick={stopTalking}>
                    {canInterrupt ? 'Stop' : 'Skip to answer'}
                  </Button>
                )}
                {phase === 'listening' && !supersedeTarget.current && (
                  <Button icon={<RedoOutlined />} onClick={replayQuestion}>
                    Repeat question
                  </Button>
                )}
                {!practice && phase === 'listening' && !typing && !supersedeTarget.current && (
                  <Tooltip title="Can't speak right now? Type your answer instead.">
                    <Button icon={<EditOutlined />} onClick={startTyping}>
                      Type instead
                    </Button>
                  </Tooltip>
                )}
                {canContinuePrev && (phase === 'speaking' || phase === 'listening') && !supersedeTarget.current && (
                  <Tooltip title="Resume your previous answer — Buddy will discard this question and consider your full answer.">
                    <Button icon={<UndoOutlined />} onClick={continuePrevious}>
                      I wasn&apos;t finished
                    </Button>
                  </Tooltip>
                )}
              </Space>
              {typedPanel}
            </Space>
          </Card>
          <Card size="small" title="Live transcript" style={{ marginTop: 16 }}>
            <div style={{ minHeight: 48 }}>
              {phase === 'listening' || finalText || interim ? (
                <>
                  <span>{finalText} </span>
                  <span className="buddy-transcript-interim">{interim}</span>
                  {!finalText && !interim && <Text type="secondary">Start speaking when you are ready…</Text>}
                </>
              ) : (
                <Text type="secondary">Your answer will appear here as you speak.</Text>
              )}
            </div>
            <Progress
              percent={Math.round(level * 100)}
              showInfo={false}
              size="small"
              strokeColor={level > 0.08 ? '#52c41a' : undefined}
            />
            <Text type="secondary" style={{ fontSize: 11 }}>
              End of turn after ~{(Math.max(1200, tdCfg.endTimeoutMs * tdCfg.eagerEndThreshold) / 1000).toFixed(1)}s
              of silence (max {(tdCfg.endTimeoutMs / 1000).toFixed(1)}s) · profile {tdCfg.profile ?? '—'}
            </Text>
          </Card>
        </Col>
        <Col xs={24} lg={workspace ? 15 : 9}>
          {workspace && (
            <CodePanel key={workspace.problem.id} ref={codePanel} sessionId={sessionId} workspace={workspace}
              disabled={phase === 'done'} onTyping={markTyping} onDone={finishCode}
              doneDisabled={phase !== 'listening'} />
          )}
          {!practice && (
            <Card size="small" title="You">
              <video ref={videoRef} autoPlay muted playsInline className="buddy-video" />
            </Card>
          )}
          <Card size="small" title="Conversation" style={{ marginTop: 16 }}>
            <div style={{ maxHeight: 340, overflow: 'auto' }}>
              {history.length === 0 ? (
                <Text type="secondary">—</Text>
              ) : (
                history.map((m, i) => (
                  <div key={i} style={{ marginBottom: 8 }}>
                    <Tag color={m.role === 'buddy' ? 'blue' : 'green'}>{m.role === 'buddy' ? 'Buddy' : 'You'}</Tag>
                    <Text>{m.text}</Text>
                  </div>
                ))
              )}
            </div>
          </Card>
        </Col>
      </Row>
      )}
      <Modal
        open={leaveOpen}
        title={practice ? 'Finish this practice interview?' : 'Leave the interview?'}
        okText={practice ? 'Get feedback' : 'Leave interview'}
        okButtonProps={{ danger: !practice }}
        onCancel={() => setLeaveOpen(false)}
        onOk={() => {
          setLeaveOpen(false);
          if (practice) {
            if (phaseRef.current === 'thinking') return;
            if (capture.current?.hasSpeech || capture.current?.transcript) void submitAnswer(true);
            else finish();
          }
          else {
            stopAll();
            cbs.current.onLeave();
          }
        }}
      >
        {practice
          ? 'Buddy will save any answer in progress, then prepare your feedback.'
          : 'If you leave now the interview ends and cannot be resumed.'}
      </Modal>
    </div>
  );
};
