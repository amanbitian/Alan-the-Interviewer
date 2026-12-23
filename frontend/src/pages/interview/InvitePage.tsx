/**
 * A candidate's invite link (local addition; backend buddy/invites.py):
 * /interview/invite/<secret> → a candidate-only login for that one candidate,
 * then their interview. The secret is sent once and never shown again.
 */
import React, { useEffect, useState } from 'react';
import { Alert, Card, Spin, Typography } from 'antd';
import { useNavigate, useParams } from 'react-router-dom';
import { api, errorMessage, setAuth } from '@/api/client';

const { Title, Paragraph } = Typography;

export const InvitePage: React.FC = () => {
  const { token } = useParams<{ token: string }>();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await api.redeemInvite(token ?? '');
        if (cancelled) return;
        setAuth({ token: r.token, userId: r.userId, admin: false, email: r.email ?? undefined, name: r.name ?? undefined }, 'candidate');
        navigate(`/interview/${r.trackChallengeId}`, { replace: true });
      } catch (e) {
        if (!cancelled) setError(errorMessage(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [navigate, token]);

  return (
    <div style={{ maxWidth: 560, margin: '64px auto', padding: 16 }}>
      <Card>
        <Title level={4}>Your interview with Buddy</Title>
        {error ? (
          <Alert type="error" showIcon message="This link cannot be used" description={error} />
        ) : (
          <Paragraph>
            <Spin size="small" /> Opening your interview…
          </Paragraph>
        )}
      </Card>
    </div>
  );
};

export default InvitePage;
