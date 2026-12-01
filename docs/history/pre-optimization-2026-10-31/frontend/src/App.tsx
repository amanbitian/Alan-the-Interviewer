import React, { useEffect } from 'react';
import { Navigate, Route, Routes, useParams } from 'react-router-dom';
import { AppLayout } from './layout/AppLayout';
import { AlanReviewerSessionList } from './admin/AlanReviewer/SessionList';
import { AlanReviewerSessionDetail } from './admin/AlanReviewer/SessionDetail';
import AlanMonitoring from './admin/AlanMonitoring';
import AlanAiPromptsManagement from './admin/AlanAiPrompts';
import { CandidatesPage } from './pages/local/CandidatesPage';
import { ChallengesPage } from './pages/local/ChallengesPage';
import { ProblemBankPage } from './pages/local/ProblemBankPage';
import { AssignmentsPage } from './pages/local/AssignmentsPage';
import { HealthPage } from './pages/local/HealthPage';
import { StartInterviewPage } from './pages/local/StartInterviewPage';
import { LoginPage } from './pages/local/LoginPage';
import { InterviewFlow } from './pages/interview/InterviewFlow';
import { getAuth, loginAs } from './api/client';

const SessionDetailRoute: React.FC = () => {
  const { sessionId } = useParams();
  if (!sessionId) return null;
  return <AlanReviewerSessionDetail key={sessionId} sessionId={sessionId} />;
};

/**
 * The admin console needs an admin identity. Locally `ALAN_AUTH_DISABLED`
 * lets token-less requests act as an admin, but we still mint a real admin
 * token when the backend allows it so the same UI works with auth enabled.
 */
function useAdminBootstrap() {
  useEffect(() => {
    if (getAuth('admin')) return;
    loginAs({ email: 'admin@alan.local', admin: true }, 'admin', {
      email: 'admin@alan.local',
    }).catch(() => {
      /* backend not up yet or auth disabled — token-less requests still work */
    });
  }, []);
}

export const App: React.FC = () => {
  useAdminBootstrap();
  return (
    <Routes>
      <Route path="/interview/:trackChallengeId" element={<InterviewFlow />} />
      <Route path="/login" element={<LoginPage />} />
      <Route element={<AppLayout />}>
        <Route path="/" element={<Navigate to="/admin/alan/sessions" replace />} />
        <Route path="/start" element={<StartInterviewPage />} />
        <Route path="/admin/alan/sessions" element={<AlanReviewerSessionList />} />
        <Route path="/admin/alan/sessions/:sessionId" element={<SessionDetailRoute />} />
        <Route path="/admin/alan/monitoring" element={<AlanMonitoring />} />
        <Route path="/admin/alan_ai_prompts" element={<AlanAiPromptsManagement />} />
        <Route path="/admin/candidates" element={<CandidatesPage />} />
        <Route path="/admin/challenges" element={<ChallengesPage />} />
        <Route path="/admin/tech/problems" element={<ProblemBankPage />} />
        <Route path="/admin/assignments" element={<AssignmentsPage />} />
        <Route path="/admin/health" element={<HealthPage />} />
        <Route path="*" element={<Navigate to="/admin/alan/sessions" replace />} />
      </Route>
    </Routes>
  );
};
