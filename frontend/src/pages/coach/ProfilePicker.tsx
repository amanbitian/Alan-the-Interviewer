/** Who is practising: You, Guest or another profile. No passwords; everyone has their own history. */
import React, { useEffect, useState } from 'react';
import { App, Button, Dropdown, Input, Modal } from 'antd';
import { CheckOutlined, DeleteOutlined, DownOutlined, PlusOutlined, SmileOutlined, UserOutlined } from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { coachApi, friendly, type Profile } from '@/api/coach';
import { FEATURES_KEY, useFeature } from '@/lib/features';
import { candidateQuietly, chooseProfile, chosenProfile, myUserId, useCandidateId } from '@/pages/local/practiceCandidate';
import { forgetProgress } from '@/pages/practice/progress';

const CLEAR = 'clear-guest';

export const ProfilePicker: React.FC = () => {
  const { message, modal } = App.useApp();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const memory = useFeature('memory');
  const me = useCandidateId();
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const { data, refetch } = useQuery(['coach', me, 'profiles'], async () => ((await candidateQuietly()) ? coachApi.profiles() : []),
    { retry: false, staleTime: 60_000 });
  const profiles = data ?? [];
  const mine = myUserId();
  const chosen = chosenProfile();

  const show = async (work: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await work();
      // Everything on the page belongs to the person before. The switches are the same for everyone.
      await qc.resetQueries({ predicate: (q) => q.queryKey[0] !== FEATURES_KEY[0] });
      if (done) void message.success(done);
    } catch (e) {
      void message.error(friendly(e));
    } finally {
      setBusy(false);
    }
  };
  const open = (p: Pick<Profile, 'userId' | 'name' | 'guest'>) =>
    chooseProfile(p.userId === mine ? null : { userId: p.userId, name: p.name, guest: p.guest });

  // A guest is deleted a day after the last use. Go back to "You" instead of practising as nobody.
  const gone = Boolean(chosen && profiles.length && chosen.userId === me && !profiles.some((p) => p.userId === chosen.userId));
  useEffect(() => {
    if (!gone) return;
    void show(async () => {
      forgetProgress(chosen.userId);
      await chooseProfile(null);
      void message.info(`${chosen.name} was deleted. You are back on your own profile.`);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gone]);

  const addProfile = () => {
    const wanted = name.trim();
    if (!wanted) return;
    void show(async () => {
      const made = await coachApi.addProfile(wanted);
      // The number of a deleted profile can come back: nothing of the old one may show.
      forgetProgress(made.userId);
      await open({ ...made, name: made.name ?? wanted, guest: false });
      setAdding(false);
      setName('');
    }, `Hello ${wanted}.`);
  };
  const openGuest = () => show(async () => {
    const known = profiles.find((p) => p.guest);
    const guest = await coachApi.guest();
    if (known?.userId !== guest.userId) forgetProgress(guest.userId);
    await open({ ...guest, name: guest.name ?? 'Guest', guest: true });
  });
  const clearGuest = (guest: Profile) => modal.confirm({
    title: 'Clear the guest?',
    content: 'The guest’s interviews, reports and progress are deleted now. This can’t be undone.',
    okText: 'Clear guest',
    okButtonProps: { danger: true },
    cancelText: 'Keep',
    onOk: () => show(async () => {
      // Leave first: a deleted profile can't be signed in.
      if (guest.userId === chosenProfile()?.userId) await chooseProfile(null);
      await coachApi.deleteProfile(guest.userId);
      forgetProgress(guest.userId);
    }, 'The guest is cleared.'),
  });

  const guest = profiles.find((p) => p.guest);
  const others = profiles.filter((p) => !p.guest && p.userId !== mine);
  const now = profiles.find((p) => p.userId === me);
  const label = me === undefined || me === mine ? 'You' : now?.name ?? (chosen?.userId === me ? chosen.name : 'Another candidate');
  const tick = (on: boolean) => (on ? <CheckOutlined /> : <span style={{ display: 'inline-block', width: 14 }} />);

  return (
    <>
      <Dropdown trigger={['click']} disabled={busy} onOpenChange={(isOpen) => { if (isOpen) void refetch(); }} menu={{
        items: [
          { key: 'you', icon: tick(me === undefined || me === mine), label: 'You', onClick: () => show(() => chooseProfile(null)) },
          ...others.map((p) => ({ key: String(p.userId), icon: tick(p.userId === me), label: p.name, onClick: () => show(() => open(p)) })),
          { key: 'guest', icon: guest && guest.userId === me ? <CheckOutlined /> : <SmileOutlined />, label: 'Guest', onClick: openGuest },
          { type: 'divider' as const },
          { key: 'add', icon: <PlusOutlined />, label: 'Add profile', onClick: () => setAdding(true) },
          ...(guest ? [{ key: CLEAR, icon: <DeleteOutlined />, danger: true, label: 'Clear guest', onClick: () => { clearGuest(guest); } }] : []),
          ...(memory ? [{ type: 'divider' as const }, { key: 'memory', label: 'What Buddy remembers', onClick: () => navigate('/memory') }] : []),
        ],
      }}>
        <Button type="text" loading={busy} icon={<UserOutlined />} aria-label={`Profile: ${label}`}>
          <span style={{ maxWidth: 110, overflow: 'hidden', textOverflow: 'ellipsis' }}>{label}</span> <DownOutlined style={{ fontSize: 10 }} />
        </Button>
      </Dropdown>
      <Modal open={adding} title="Add a profile" okText="Add" confirmLoading={busy} okButtonProps={{ disabled: !name.trim() }}
        onOk={addProfile} onCancel={() => setAdding(false)}>
        <Input autoFocus aria-label="Name" placeholder="Name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} onPressEnter={addProfile} />
      </Modal>
    </>
  );
};
