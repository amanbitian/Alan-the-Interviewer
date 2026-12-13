import React, { lazy, Suspense, useEffect } from 'react';
import { Navigate, Route, Routes, useParams } from 'react-router-dom';
import { AppLayout } from './layout/AppLayout';
import { getAuth, loginAs } from './api/client';

const AlanReviewerSessionList = lazy(() => import('./admin/AlanReviewer/SessionList').then(m => ({ default: m.AlanReviewerSessionList })));
const AlanReviewerSessionDetail = lazy(() => import('./admin/AlanReviewer/SessionDetail').then(m => ({ default: m.AlanReviewerSessionDetail })));
const AlanMonitoring = lazy(() => import('./admin/AlanMonitoring'));
const AlanAiPromptsManagement = lazy(() => import('./admin/AlanAiPrompts'));
const CandidatesPage = lazy(() => import('./pages/local/CandidatesPage').then(m => ({ default: m.CandidatesPage })));
const ChallengesPage = lazy(() => import('./pages/local/ChallengesPage').then(m => ({ default: m.ChallengesPage })));
const ProblemBankPage = lazy(() => import('./pages/local/ProblemBankPage').then(m => ({ default: m.ProblemBankPage })));
const AssignmentsPage = lazy(() => import('./pages/local/AssignmentsPage').then(m => ({ default: m.AssignmentsPage })));
const VoicePage = lazy(() => import('./pages/local/VoicePage').then(m => ({ default: m.VoicePage })));
const ResumeScorer = lazy(() => import('./pages/local/resume/ResumeScorerPage'));
const HealthPage = lazy(() => import('./pages/local/HealthPage').then(m => ({ default: m.HealthPage })));
const StartInterviewPage = lazy(() => import('./pages/local/StartInterviewPage').then(m => ({ default: m.StartInterviewPage })));
const MockSetupPage = lazy(() => import('./pages/local/MockSetupPage'));
const PracticePage = lazy(() => import('./pages/practice/PracticePage'));
const PracticeTopicPage = lazy(() => import('./pages/practice/PracticeTopicPage'));
const PracticeQuestionPage = lazy(() => import('./pages/practice/PracticeQuestionPage'));
const SqlPracticePage = lazy(() => import('./pages/sql/SqlPracticePage'));
const SqlPlaygroundPage = lazy(() => import('./pages/sql/SqlPlaygroundPage'));
const SqlTopicPage = lazy(() => import('./pages/sql/SqlTopicPage'));
const SqlQuestionPage = lazy(() => import('./pages/sql/SqlQuestionPage'));
const MockInterview = lazy(() => import('./pages/interview/MockInterview'));
const LoginPage = lazy(() => import('./pages/local/LoginPage').then(m => ({ default: m.LoginPage })));
const InvitePage = lazy(() => import('./pages/interview/InvitePage'));
const CalibrationPage = lazy(() => import('./pages/local/CalibrationPage'));
const QuestionResearchPage = lazy(() => import('./pages/local/QuestionResearchPage').then(m => ({ default: m.QuestionResearchPage })));
const InterviewFlow = lazy(() => import('./pages/interview/InterviewFlow').then(m => ({ default: m.InterviewFlow })));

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
    <Suspense fallback={<div role="status" style={{ padding: 24 }}>Loading…</div>}>
      <Routes>
        <Route path="/interview/invite/:token" element={<InvitePage />} />
        <Route path="/interview/mock/:sessionId" element={<MockInterview />} />
        <Route path="/interview/:trackChallengeId" element={<InterviewFlow />} />
        <Route path="/login" element={<LoginPage />} />
        <Route element={<AppLayout />}>
          <Route path="/" element={<Navigate to="/admin/alan/sessions" replace />} />
          <Route path="/start" element={<StartInterviewPage />} />
          <Route path="/mock-interview" element={<MockSetupPage />} />
          <Route path="/practice" element={<PracticePage />} />
          <Route path="/practice/:topicId" element={<PracticeTopicPage />} />
          <Route path="/practice/:topicId/:questionId" element={<PracticeQuestionPage />} />
          <Route path="/sql-practice" element={<SqlPracticePage />} />
          <Route path="/sql-practice/playground" element={<SqlPlaygroundPage />} />
          <Route path="/sql-practice/:topicId" element={<SqlTopicPage />} />
          <Route path="/sql-practice/:topicId/:questionId" element={<SqlQuestionPage />} />
          <Route path="/admin/alan/sessions" element={<AlanReviewerSessionList />} />
          <Route path="/admin/alan/sessions/:sessionId" element={<SessionDetailRoute />} />
          <Route path="/admin/alan/monitoring" element={<AlanMonitoring />} />
          <Route path="/admin/alan_ai_prompts" element={<AlanAiPromptsManagement />} />
          <Route path="/admin/candidates" element={<CandidatesPage />} />
          <Route path="/admin/challenges" element={<ChallengesPage />} />
          <Route path="/admin/tech/problems" element={<ProblemBankPage />} />
          <Route path="/admin/assignments" element={<AssignmentsPage />} />
          <Route path="/admin/calibration" element={<CalibrationPage />} />
          <Route path="/admin/research" element={<QuestionResearchPage />} />
          <Route path="/admin/resumes/:resumeId?" element={<ResumeScorer />} />
          <Route path="/admin/voice" element={<VoicePage />} />
          <Route path="/admin/health" element={<HealthPage />} />
          <Route path="*" element={<Navigate to="/admin/alan/sessions" replace />} />
        </Route>
      </Routes>
    </Suspense>
  );
};
