/** After the real interview: what came up, and how it went. */
import React, { useState } from 'react';
import { Alert, Input, Modal, Radio, Space, Typography } from 'antd';
import { friendly, prepApi, type AskedAnswer } from '@/api/coach';

const OUTCOMES = [
  { value: 'waiting', label: 'I don’t know yet' },
  { value: 'passed', label: 'I passed' },
  { value: 'next_round', label: 'There is another round' },
  { value: 'not_passed', label: 'Not this time' },
];

export const AskedModal: React.FC<{ open: boolean; onClose: () => void; onSaved: (answer: AskedAnswer) => void }> = ({ open, onClose, onSaved }) => {
  const [text, setText] = useState('');
  const [outcome, setOutcome] = useState('waiting');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const save = async () => {
    setBusy(true);
    setError(undefined);
    try {
      const answer = await prepApi.asked({ text: text.trim(), outcome });
      setText('');
      setOutcome('waiting');
      onSaved(answer);
    } catch (e) {
      setError(friendly(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} title="What did they ask?" okText="Save" confirmLoading={busy} onCancel={onClose} onOk={() => void save()}
      okButtonProps={{ disabled: !text.trim() && outcome === 'waiting' }}>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Input.TextArea autoFocus aria-label="What did they ask?" autoSize={{ minRows: 4, maxRows: 12 }} maxLength={5000} value={text}
          placeholder="Write down what you remember, one question on each line." onChange={(e) => setText(e.target.value)} />
        <div>
          <div style={{ marginBottom: 6 }}>How did it go?</div>
          <Radio.Group value={outcome} onChange={(e) => setOutcome(e.target.value)}>
            <Space direction="vertical">{OUTCOMES.map((o) => <Radio key={o.value} value={o.value}>{o.label}</Radio>)}</Space>
          </Radio.Group>
        </div>
        <Typography.Text type="secondary">This stays in your history. When you know how it went, this plan closes, and Buddy can start a new one with you.</Typography.Text>
        {error && <Alert type="error" showIcon message={error} />}
      </Space>
    </Modal>
  );
};
