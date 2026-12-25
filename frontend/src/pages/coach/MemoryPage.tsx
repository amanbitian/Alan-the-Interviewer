/** What Buddy remembers: every item with its source, and the ways to correct it, delete it or switch it off. */
import React, { useState } from 'react';
import { App, Button, Card, Empty, Input, Modal, Popconfirm, Select, Skeleton, Switch, Tag, Typography } from 'antd';
import { DeleteOutlined, DownloadOutlined, EditOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { getAuth } from '@/api/client';
import { coachApi, friendly, type CoachSettings, type MemoryItem, type MemoryKind } from '@/api/coach';
import { useFeature } from '@/lib/features';
import { useCandidateId } from '@/pages/local/practiceCandidate';
import { forgetProgress } from '@/pages/practice/progress';
import { showDay, Trouble } from './parts';

const { Title, Text } = Typography;

const GROUPS: { kind: MemoryKind; title: string; empty: string }[] = [
  { kind: 'goals', title: 'Your goals', empty: 'No goal yet. Pre Buddy asks for one.' },
  { kind: 'facts', title: 'About your work', empty: 'Nothing yet. Buddy learns this from your resume and your answers.' },
  { kind: 'stories', title: 'Your stories', empty: 'No stories yet.' },
  { kind: 'preferences', title: 'What you prefer', empty: 'Nothing yet.' },
];
const SOURCES: Record<string, string> = {
  resume: 'your resume', jd: 'the job description', interview: 'an interview', project: 'your project', person: 'you',
};
const STATUS: Record<string, { label: string; color?: string }> = {
  written: { label: 'Written, not shown yet' }, said: { label: 'You said this' }, shown: { label: 'Shown in an answer', color: 'green' },
  old: { label: 'On an earlier resume' }, corrected: { label: 'Corrected by you', color: 'blue' }, disputed: { label: 'Not clear', color: 'orange' },
};

const Item: React.FC<{ item: MemoryItem; onEdit: () => void; onDelete: () => Promise<unknown> }> = ({ item, onEdit, onDelete }) => {
  const source = SOURCES[item.source] ?? item.source;
  const status = STATUS[item.status];
  return (
    <div className="co-item">
      <div>
        <div>{item.text} {status && <Tag bordered={false} color={status.color}>{status.label}</Tag>}</div>
        <Text type="secondary" style={{ fontSize: 13 }}>
          {[source && `From ${source}`, showDay(item.at)].filter(Boolean).join(', ')}
          {item.sourceLine && item.sourceLine !== item.text && <>: “{item.sourceLine}”</>}
        </Text>
      </div>
      {item.fromPlan ? <Link to="/pre-buddy">Change it in your plan</Link> : <div className="co-row" style={{ flexWrap: 'nowrap' }}>
        <Button size="small" type="text" icon={<EditOutlined />} aria-label={`Correct: ${item.text}`} onClick={onEdit} />
        <Popconfirm title="Delete this?" description="Buddy will not use it any more." okText="Delete" cancelText="Keep it" onConfirm={onDelete}>
          <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label={`Delete: ${item.text}`} />
        </Popconfirm>
      </div>}
    </div>
  );
};

const SettingRow: React.FC<{ title: string; help: string; checked: boolean; busy: boolean; onChange: (on: boolean) => void }> = (p) => (
  <div className="co-item">
    <div>
      <div>{p.title}</div>
      <Text type="secondary" style={{ fontSize: 13 }}>{p.help}</Text>
    </div>
    <Switch aria-label={p.title} checked={p.checked} loading={p.busy} onChange={p.onChange} />
  </div>
);

export const MemoryPage: React.FC = () => {
  const { message, modal } = App.useApp();
  const qc = useQueryClient();
  const me = useCandidateId();
  const on = useFeature('memory');
  const memory = useQuery(['coach', me, 'memory'], coachApi.memory, { enabled: on !== false });
  const settings = useQuery(['coach', me, 'settings'], () => coachApi.settings(), { enabled: on !== false });
  const [editing, setEditing] = useState<{ kind: MemoryKind; id: string; text: string }>();
  const [downloading, setDownloading] = useState(false);
  const failed = (e: unknown) => void message.error(friendly(e));
  // The skill map, the Today card and the plan are made from the same memory.
  const refresh = () => qc.invalidateQueries(['coach']);

  const save = useMutation((change: Partial<CoachSettings>) => coachApi.saveSettings(change), {
    onSuccess: refresh, onError: failed,
  });
  const correct = useMutation(coachApi.correctMemory, {
    onSuccess: () => { setEditing(undefined); void message.success('Corrected.'); return refresh(); }, onError: failed,
  });
  const remove = (kind: MemoryKind, id: string) => coachApi.deleteMemory(kind, id).then(refresh, failed);

  const erase = () => modal.confirm({
    title: 'Erase everything Buddy remembers about you?',
    content: 'Your skill map, facts, stories and goals will be gone, and also your Pre Buddy plan and the solved marks, notes and code of the practice pages. Interviews and their reports stay. This can’t be undone, so you may want to download a copy first.',
    okText: 'Erase everything',
    okButtonProps: { danger: true },
    cancelText: 'Keep it',
    autoFocusButton: 'cancel',
    onOk: async () => {
      try {
        const userId = getAuth('candidate')?.userId;
        await coachApi.eraseMemory();
        if (userId !== undefined) forgetProgress(userId);
        await refresh();
        void message.success('Everything is erased.');
      } catch (e) {
        failed(e);
      }
    },
  });

  const download = async () => {
    setDownloading(true);
    try {
      const file = new Blob([JSON.stringify(await coachApi.exportMemory(), null, 2)], { type: 'application/json' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(file);
      link.download = 'what-buddy-remembers.json';
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    } catch (e) {
      failed(e);
    } finally {
      setDownloading(false);
    }
  };

  if (on === false) return <Empty description="Memory is switched off for everyone in Feature switches." />;
  const s = settings.data;
  const busy = (key: keyof CoachSettings) => save.isLoading && save.variables !== undefined && key in save.variables;

  return (
    <div className="co-page" style={{ maxWidth: 820 }}>
      <div className="co-head">
        <div>
          <Title level={3}>What Buddy remembers</Title>
          <Text type="secondary">Correct or delete anything. It counts from the next question.</Text>
        </div>
        <Button icon={<DownloadOutlined />} loading={downloading} onClick={() => void download()}>Download</Button>
      </div>

      {settings.error ? <Trouble error={settings.error} onRetry={() => void settings.refetch()} /> : null}
      {s && (
        <Card size="small">
          <SettingRow title="Memory" checked={s.memory} busy={busy('memory')} onChange={(memory) => save.mutate({ memory })}
            help={s.memory ? 'Buddy keeps what you show and picks questions that fit.' : 'Off. Buddy keeps nothing new. What is below stays until you delete it.'} />
          <SettingRow title="Small talk" checked={s.smallTalk} busy={busy('smallTalk')} onChange={(smallTalk) => save.mutate({ smallTalk })}
            help="A few friendly words at the start and the end." />
          <div className="co-item" style={{ display: 'block' }}>
            <div>Words Buddy should know</div>
            <Text type="secondary" style={{ fontSize: 13 }}>Names and terms you use, so that Buddy hears them right.</Text>
            <Select mode="tags" open={false} suffixIcon={null} aria-label="Words Buddy should know" style={{ width: '100%', marginTop: 8 }}
              placeholder="Type a word and press Enter" tokenSeparators={[',']} loading={busy('words')}
              value={s.words ?? []} onChange={(words: string[]) => save.mutate({ words })} />
          </div>
        </Card>
      )}

      {memory.error ? <Trouble error={memory.error} onRetry={() => void memory.refetch()} /> : null}
      {memory.isLoading && <Skeleton active />}
      {memory.data && GROUPS.map(({ kind, title, empty }) => {
        const items = memory.data[kind] ?? [];
        return (
          <Card key={kind} size="small" title={title}>
            {items.length ? items.map((item) => (
              <Item key={item.id} item={item} onEdit={() => setEditing({ kind, id: item.id, text: item.text })} onDelete={() => remove(kind, item.id)} />
            )) : <Text type="secondary">{empty}</Text>}
          </Card>
        );
      })}

      {memory.data && (
        <div className="co-between">
          <Text type="secondary">
            {memory.data.events > 0 ? `Your skill map is made from ${memory.data.events} answers and lessons.` : 'Your skill map is still empty.'}
          </Text>
          <Button danger onClick={erase}>Erase everything</Button>
        </div>
      )}

      <Modal open={Boolean(editing)} title="Correct this" okText="Save" confirmLoading={correct.isLoading} onCancel={() => setEditing(undefined)}
        okButtonProps={{ disabled: !editing?.text.trim() }} onOk={() => editing && correct.mutate({ ...editing, text: editing.text.trim() })}>
        <Input.TextArea aria-label="The corrected text" autoFocus autoSize={{ minRows: 2, maxRows: 8 }} maxLength={600} value={editing?.text}
          onChange={(e) => editing && setEditing({ ...editing, text: e.target.value })} />
      </Modal>
    </div>
  );
};

export default MemoryPage;
