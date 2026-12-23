/**
 * B6 (docs/local-buddy-roadmap.md): admin sign-in, shown when the backend runs
 * with auth enabled (`BUDDY_AUTH_DISABLED=false`). The admin layout sends users
 * here after a 401 (see AppLayout). Uses the existing `/api/local/login` flow
 * and stores the token exactly like `loginAs` (localStorage, admin role).
 * With auth disabled (the local default) nobody is sent here; opening it
 * directly just offers to continue.
 */
import React, { useEffect, useState } from 'react';
import { Alert, Button, Card, Form, Input, Typography } from 'antd';
import { LockOutlined, MailOutlined } from '@ant-design/icons';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { errorMessage, fetchAuthDisabled, getAuth, loginAdmin } from '@/api/client';

const { Title, Text } = Typography;

function safeNext(next: string | null): string {
  // Only same-origin app paths; never bounce back to /login.
  if (!next || !next.startsWith('/') || next.startsWith('//') || next.startsWith('/login')) {
    return '/admin/buddy/sessions';
  }
  return next;
}

export const LoginPage: React.FC = () => {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get('next'));
  const [authDisabled, setAuthDisabled] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const expired = params.get('reason') === 'expired';

  useEffect(() => {
    let alive = true;
    fetchAuthDisabled().then((v) => alive && setAuthDisabled(v));
    return () => {
      alive = false;
    };
  }, []);

  // The app's admin bootstrap (App.tsx) may obtain a token while a first 401
  // already brought us here; continue as soon as it lands.
  useEffect(() => {
    if (expired) return;
    const onChanged = () => {
      if (getAuth('admin')) navigate(next, { replace: true });
    };
    window.addEventListener('buddy-auth-changed', onChanged);
    return () => window.removeEventListener('buddy-auth-changed', onChanged);
  }, [expired, next, navigate]);

  const onFinish = async (values: { email: string; password?: string }) => {
    setBusy(true);
    setError(null);
    try {
      await loginAdmin(values.email.trim(), values.password || undefined);
      navigate(next, { replace: true });
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const current = getAuth('admin');

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 16,
        background: 'var(--buddy-bg)',
      }}
    >
      <Card style={{ width: '100%', maxWidth: 400 }}>
        <div className="buddy-brand" style={{ paddingLeft: 0 }}>
          <div className="buddy-brand-mark">B</div>
          <span>Interview Buddy</span>
        </div>
        <Title level={4} style={{ marginTop: 8 }}>
          Sign in
        </Title>
        <Text type="secondary">The admin console needs an admin session on this server.</Text>

        {expired && (
          <Alert
            style={{ marginTop: 16 }}
            type="warning"
            showIcon
            message="Your session has expired or was rejected. Please sign in again."
          />
        )}
        {authDisabled === true && (
          <Alert
            style={{ marginTop: 16 }}
            type="info"
            showIcon
            message="Auth is disabled on this server"
            description="No sign-in is needed (BUDDY_AUTH_DISABLED=true)."
            action={
              <Button size="small" onClick={() => navigate(next, { replace: true })}>
                Continue
              </Button>
            }
          />
        )}
        {error && <Alert style={{ marginTop: 16 }} type="error" showIcon message={error} />}

        <Form
          layout="vertical"
          style={{ marginTop: 16 }}
          initialValues={{ email: current?.email ?? 'admin@alan.local' }}
          onFinish={onFinish}
          requiredMark={false}
        >
          <Form.Item
            name="email"
            label="Admin email"
            rules={[
              { required: true, message: 'Enter your email' },
              { type: 'email', message: 'Enter a valid email' },
            ]}
          >
            <Input prefix={<MailOutlined />} autoComplete="username" autoFocus />
          </Form.Item>
          <Form.Item
            name="password"
            label="Password"
            extra="Needed when admin credentials are set up on the server (scripts/create_admin.py)."
          >
            <Input.Password prefix={<LockOutlined />} autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={busy} icon={<LockOutlined />}>
            Sign in
          </Button>
        </Form>
      </Card>
    </div>
  );
};

export default LoginPage;
