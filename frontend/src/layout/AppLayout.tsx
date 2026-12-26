import React, { useEffect, useRef, useState } from 'react';
import { Layout, Menu, Button, Space, Tooltip, Drawer, Grid } from 'antd';
import {
  AudioOutlined,
  DashboardOutlined,
  FileSearchOutlined,
  MessageOutlined,
  TeamOutlined,
  TrophyOutlined,
  CodeOutlined,
  LinkOutlined,
  HeartOutlined,
  CheckSquareOutlined,
  SoundOutlined,
  BulbOutlined,
  BulbFilled,
  MenuOutlined,
  RocketOutlined,
  ConsoleSqlOutlined,
  RiseOutlined,
  ControlOutlined,
  ApartmentOutlined,
  AimOutlined,
  CalendarOutlined,
  FileDoneOutlined,
  FolderOpenOutlined,
  BankOutlined,
  CompassOutlined,
  EditOutlined,
  ExperimentOutlined,
  SolutionOutlined,
} from '@ant-design/icons';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useThemeMode } from '@/theme';
import { useFeature } from '@/lib/features';
import { AUTH_REQUIRED_EVENT, fetchAuthDisabled, getAuth, setAuth } from '@/api/client';
import type { AuthRole } from '@/api/client';
import type { FeatureKey } from '@/api/types';
import { ProfilePicker } from '@/pages/coach/ProfilePicker';
import { useProfileVersion } from '@/pages/local/practiceCandidate';

const { Sider, Header, Content } = Layout;

const DESIGN_PRACTICE = '/design-practice';
const PRE_BUDDY = '/pre-buddy';
const SKILL_MAP = '/skill-map';
/** Menu entries that are only there while their feature is on. */
const SWITCHED: Record<string, FeatureKey> = { [DESIGN_PRACTICE]: 'design_practice', [PRE_BUDDY]: 'pre_buddy', [SKILL_MAP]: 'memory' };

const TEST_INTERVIEWS = '/admin/test-interviews';
const group = (key: string, label: string, children: { key: string; icon: React.ReactNode; label: string }[]) =>
  ({ type: 'group' as const, key, label, children });

const items = [
  group('g-interviews', 'Interviews', [
    { key: '/mock-interview', icon: <MessageOutlined />, label: 'Mock interview' },
    { key: '/project-interview', icon: <FolderOpenOutlined />, label: 'Project deep dive' },
    { key: '/company-rounds', icon: <BankOutlined />, label: 'Company rounds' },
    { key: '/schedule', icon: <CalendarOutlined />, label: 'Schedule' },
    { key: '/start', icon: <AudioOutlined />, label: 'Assigned interviews' },
  ]),
  group('g-prepare', 'Prepare', [
    { key: PRE_BUDDY, icon: <CompassOutlined />, label: 'Pre Buddy' },
    { key: SKILL_MAP, icon: <AimOutlined />, label: 'Skill map' },
    { key: '/practice', icon: <RocketOutlined />, label: 'Coding practice' },
    { key: '/sql-practice', icon: <ConsoleSqlOutlined />, label: 'SQL practice' },
    { key: DESIGN_PRACTICE, icon: <ApartmentOutlined />, label: 'System design & LLM' },
  ]),
  group('g-results', 'Results', [
    { key: '/admin/buddy/sessions', icon: <FileSearchOutlined />, label: 'Sessions' },
    { key: TEST_INTERVIEWS, icon: <ExperimentOutlined />, label: 'Test interviews' },
    { key: '/admin/calibration', icon: <CheckSquareOutlined />, label: 'Expert ratings' },
    { key: '/admin/buddy/monitoring', icon: <DashboardOutlined />, label: 'Monitoring' },
  ]),
  group('g-hiring', 'Hiring', [
    { key: '/admin/candidates', icon: <TeamOutlined />, label: 'Candidates' },
    { key: '/admin/challenges', icon: <TrophyOutlined />, label: 'Challenges' },
    { key: '/admin/assignments', icon: <LinkOutlined />, label: 'Assignments' },
    { key: '/admin/resumes', icon: <SolutionOutlined />, label: 'Resume scorer' },
  ]),
  group('g-questions', 'Questions', [
    { key: '/admin/tech/problems', icon: <CodeOutlined />, label: 'Problem bank' },
    { key: '/admin/questions', icon: <FileDoneOutlined />, label: 'Question check' },
    { key: '/admin/research', icon: <RiseOutlined />, label: 'Trending questions' },
  ]),
  group('g-settings', 'Settings', [
    { key: '/admin/buddy_ai_prompts', icon: <EditOutlined />, label: 'AI prompts' },
    { key: '/admin/voice', icon: <SoundOutlined />, label: 'Voice' },
    { key: '/admin/features', icon: <ControlOutlined />, label: 'Feature switches' },
    { key: '/admin/health', icon: <HeartOutlined />, label: 'System health' },
  ]),
];

const allKeys = items.flatMap((g) => g.children.map((c) => c.key));

export const AppLayout: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { mode, toggle } = useThemeMode();
  const screens = Grid.useBreakpoint();
  const [drawer, setDrawer] = useState(false);

  // B6: an admin call answered 401. With auth enabled on the backend, drop the
  // (missing / expired) admin token and go to the Login page. With auth
  // disabled (local default) nothing changes.
  const handlingAuth = useRef(false);
  const locationRef = useRef(location);
  locationRef.current = location;
  useEffect(() => {
    const onAuthRequired = async (e: Event) => {
      const role = (e as CustomEvent<{ role?: AuthRole }>).detail?.role;
      if (role && role !== 'admin') return;
      if (handlingAuth.current) return;
      handlingAuth.current = true;
      try {
        const disabled = await fetchAuthDisabled();
        const hadToken = !!getAuth('admin');
        if (disabled === true) {
          // offline_plan 1.12: with login off, a stored admin token still
          // expires after 24 h and every admin call then answers 401. Without a
          // token the backend uses the local admin, so drop it and reload once.
          if (hadToken) {
            setAuth(null, 'admin');
            window.location.reload();
          }
          return;
        }
        if (hadToken) setAuth(null, 'admin');
        const loc = locationRef.current;
        const next = encodeURIComponent(`${loc.pathname}${loc.search}`);
        navigate(`/login?next=${next}${hadToken ? '&reason=expired' : ''}`, { replace: true });
      } finally {
        handlingAuth.current = false;
      }
    };
    window.addEventListener(AUTH_REQUIRED_EVENT, onAuthRequired);
    return () => window.removeEventListener(AUTH_REQUIRED_EVENT, onAuthRequired);
  }, [navigate]);

  const selected =
    allKeys
      .filter((k) => location.pathname === k || location.pathname.startsWith(`${k}/`))
      .sort((a, b) => b.length - a.length)[0] ?? '';

  const area = items.find((g) => g.children.some((c) => c.key === selected));
  const page = area?.children.find((c) => c.key === selected);

  const on: Partial<Record<FeatureKey, boolean>> = {
    design_practice: useFeature('design_practice'), pre_buddy: useFeature('pre_buddy'), memory: useFeature('memory'),
  };
  const shown = items.map((g) => ({ ...g, children: g.children.filter((c) => !SWITCHED[c.key] || on[SWITCHED[c.key]]) }));
  const profileVersion = useProfileVersion();

  const menu = (
    <>
      <div className="buddy-brand">
        <div className="buddy-brand-mark">B</div>
        <span>Interview Buddy</span>
      </div>
      <Menu
        className="buddy-menu"
        mode="inline"
        selectedKeys={[selected]}
        items={shown}
        style={{ borderInlineEnd: 'none', background: 'transparent', paddingBottom: 24 }}
        onClick={(e) => {
          navigate(e.key);
          setDrawer(false);
        }}
      />
    </>
  );

  const narrow = !screens.lg;

  return (
    <Layout style={{ minHeight: '100vh' }}>
      {!narrow && (
        <Sider
          className="buddy-sider"
          width={232}
          style={{
            background: 'var(--buddy-sider)',
            borderRight: '1px solid var(--buddy-border)',
            position: 'sticky',
            top: 0,
            height: '100vh',
            overflow: 'auto',
          }}
        >
          {menu}
        </Sider>
      )}
      <Drawer
        open={narrow && drawer}
        onClose={() => setDrawer(false)}
        placement="left"
        width={260}
        styles={{ body: { padding: 0 } }}
      >
        {menu}
      </Drawer>
      <Layout style={{ background: 'var(--buddy-bg)' }}>
        <Header
          style={{
            background: 'var(--buddy-surface)',
            borderBottom: '1px solid var(--buddy-border)',
            padding: narrow ? '0 12px' : '0 32px',
            height: 56,
            lineHeight: 'normal',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            position: 'sticky',
            top: 0,
            zIndex: 10,
          }}
        >
          <Space>
            {narrow && <Button type="text" icon={<MenuOutlined />} onClick={() => setDrawer(true)} />}
            {area && <span className="buddy-crumb">{screens.sm && `${area.label} / `}<b>{page?.label}</b></span>}
          </Space>
          <Space>
            <ProfilePicker />
            <Tooltip title={mode === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}>
              <Button
                type="text"
                aria-label="Toggle theme"
                icon={mode === 'dark' ? <BulbFilled /> : <BulbOutlined />}
                onClick={toggle}
              />
            </Tooltip>
          </Space>
        </Header>
        <Content>
          <div className="buddy-content">
            {/* Another profile starts every page fresh: nothing typed or loaded for the person before stays. */}
            <Outlet key={profileVersion} />
          </div>
        </Content>
      </Layout>
    </Layout>
  );
};
