import React, { useEffect, useRef, useState } from 'react';
import { Layout, Menu, Button, Space, Tooltip, Typography, Tag, Drawer, Grid } from 'antd';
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
} from '@ant-design/icons';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useThemeMode } from '@/theme';
import { useFeature } from '@/lib/features';
import { AUTH_REQUIRED_EVENT, fetchAuthDisabled, getAuth, setAuth } from '@/api/client';
import type { AuthRole } from '@/api/client';

const { Sider, Header, Content } = Layout;

const DESIGN_PRACTICE = '/design-practice';

const items = [
  {
    type: 'group' as const,
    label: 'Candidate',
    key: 'g-candidate',
    children: [
      { key: '/start', icon: <AudioOutlined />, label: 'Start interview' },
      { key: '/mock-interview', icon: <MessageOutlined />, label: 'Mock Interview' },
      { key: '/practice', icon: <RocketOutlined />, label: 'Coding practice' },
      { key: '/sql-practice', icon: <ConsoleSqlOutlined />, label: 'SQL practice' },
      { key: DESIGN_PRACTICE, icon: <ApartmentOutlined />, label: 'System design & LLM' },
    ],
  },
  {
    type: 'group' as const,
    label: 'Admin',
    key: 'g-admin',
    children: [
      { key: '/admin/buddy/sessions', icon: <FileSearchOutlined />, label: 'Sessions' },
      { key: '/admin/buddy/monitoring', icon: <DashboardOutlined />, label: 'Monitoring' },
      { key: '/admin/buddy_ai_prompts', icon: <MessageOutlined />, label: 'AI Prompts' },
      { key: '/admin/candidates', icon: <TeamOutlined />, label: 'Candidates' },
      { key: '/admin/challenges', icon: <TrophyOutlined />, label: 'Challenges' },
      { key: '/admin/tech/problems', icon: <CodeOutlined />, label: 'Problem bank' },
      { key: '/admin/research', icon: <RiseOutlined />, label: 'Trending questions' },
      { key: '/admin/assignments', icon: <LinkOutlined />, label: 'Assignments' },
      { key: '/admin/calibration', icon: <CheckSquareOutlined />, label: 'Expert ratings' },
      { key: '/admin/resumes', icon: <FileSearchOutlined />, label: 'Resume Scorer' },
      { key: '/admin/voice', icon: <SoundOutlined />, label: 'Voice clone' },
      { key: '/admin/features', icon: <ControlOutlined />, label: 'Feature switches' },
      { key: '/admin/health', icon: <HeartOutlined />, label: 'Health' },
    ],
  },
];

const allKeys = items.flatMap((g) => g.children.map((c) => c.key));

export const AppLayout: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { mode, toggle } = useThemeMode();
  const screens = Grid.useBreakpoint();
  const [drawer, setDrawer] = useState(false);
  const [auth, setAuthState] = useState(() => getAuth('admin'));
  useEffect(() => {
    const h = () => setAuthState(getAuth('admin'));
    window.addEventListener('buddy-auth-changed', h);
    return () => window.removeEventListener('buddy-auth-changed', h);
  }, []);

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
      .filter((k) => location.pathname.startsWith(k))
      .sort((a, b) => b.length - a.length)[0] ?? '';

  const designOn = useFeature('design_practice');
  const shown = items.map((g) => ({ ...g, children: g.children.filter((c) => c.key !== DESIGN_PRACTICE || designOn) }));

  const menu = (
    <>
      <div className="buddy-brand">
        <div className="buddy-brand-mark">B</div>
        <span>Interview Buddy</span>
      </div>
      <Menu
        mode="inline"
        selectedKeys={[selected]}
        items={shown}
        style={{ borderInlineEnd: 'none', background: 'transparent' }}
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
            padding: '0 16px',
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
            <Typography.Text type="secondary">AI interviewer — local console</Typography.Text>
          </Space>
          <Space>
            {auth ? (
              <Tag color="blue">
                admin · user #{auth.userId}
              </Tag>
            ) : (
              <Tag>auth disabled (no token)</Tag>
            )}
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
            <Outlet />
          </div>
        </Content>
      </Layout>
    </Layout>
  );
};
