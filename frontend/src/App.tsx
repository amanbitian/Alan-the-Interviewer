import React, { lazy, Suspense, useEffect } from 'react';
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom';
import { AppLayout } from './layout/AppLayout';
import { bootstrapAdmin } from './pages/local/practiceCandidate';

const BuddyReviewerSessionList = lazy(() => import('./admin/BuddyReviewer/SessionList').then(m => ({ default: m.BuddyReviewerSessionList })));
const BuddyReviewerSessionDetail = lazy(() => import('./admin/BuddyReviewer/SessionDetail').then(m => ({ default: m.BuddyReviewerSessionDetail })));
const BuddyMonitoring = lazy(() => import('./admin/BuddyMonitoring'));
const BuddyAiPromptsManagement = lazy(() => import('./admin/BuddyAiPrompts'));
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
const FeatureSwitchesPage = lazy(() => import('./pages/local/FeatureSwitchesPage'));
const DesignPracticePage = lazy(() => import('./pages/design/DesignPracticePage'));
const DesignTopicPage = lazy(() => import('./pages/design/DesignTopicPage'));
const DesignQuestionPage = lazy(() => import('./pages/design/DesignQuestionPage'));
const QuestionResearchPage = lazy(() => import('./pages/local/QuestionResearchPage').then(m => ({ default: m.QuestionResearchPage })));
const SkillMapPage = lazy(() => import('./pages/coach/SkillMapPage'));
const MemoryPage = lazy(() => import('./pages/coach/MemoryPage'));
const QuestionCheckPage = lazy(() => import('./pages/coach/QuestionCheckPage'));
const PreBuddyPage = lazy(() => import('./pages/prebuddy/PreBuddyPage'));
const ProjectPage = lazy(() => import('./pages/rooms/ProjectPage'));
const RoundsPage = lazy(() => import('./pages/rooms/RoundsPage'));
const SchedulePage = lazy(() => import('./pages/schedule/SchedulePage'));
const TestInterviewsPage = lazy(() => import('./pages/results/TestInterviewsPage'));
const TestInterviewPage = lazy(() => import('./pages/results/TestInterviewPage'));
const InterviewFlow = lazy(() => import('./pages/interview/InterviewFlow').then(m => ({ default: m.InterviewFlow })));

const SessionDetailRoute: React.FC = () => {
  const { sessionId } = useParams();
  if (!sessionId) return null;
  return <BuddyReviewerSessionDetail key={sessionId} sessionId={sessionId} />;
};

/** Bookmarks from when the app was called Alan. */
const OldAdminLink: React.FC = () => {
  const { pathname, search, hash } = useLocation();
  return <Navigate to={pathname.replace('/admin/alan', '/admin/buddy') + search + hash} replace />;
};

/**
 * The admin console needs an admin identity. Locally `BUDDY_AUTH_DISABLED`
 * lets token-less requests act as an admin, but we still mint a real admin
 * token when the backend allows it so the same UI works with auth enabled.
 */
function useAdminBootstrap() {
  useEffect(bootstrapAdmin, []);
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
          <Route path="/" element={<Navigate to="/admin/buddy/sessions" replace />} />
          <Route path="/start" element={<StartInterviewPage />} />
          <Route path="/mock-interview" element={<MockSetupPage />} />
          <Route path="/project-interview" element={<ProjectPage />} />
          <Route path="/company-rounds" element={<RoundsPage />} />
          <Route path="/schedule" element={<SchedulePage />} />
          <Route path="/pre-buddy" element={<PreBuddyPage />} />
          <Route path="/skill-map" element={<SkillMapPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="/practice" element={<PracticePage />} />
          <Route path="/practice/:topicId" element={<PracticeTopicPage />} />
          <Route path="/practice/:topicId/:questionId" element={<PracticeQuestionPage />} />
          <Route path="/sql-practice" element={<SqlPracticePage />} />
          <Route path="/sql-practice/playground" element={<SqlPlaygroundPage />} />
          <Route path="/sql-practice/:topicId" element={<SqlTopicPage />} />
          <Route path="/sql-practice/:topicId/:questionId" element={<SqlQuestionPage />} />
          <Route path="/design-practice" element={<DesignPracticePage />} />
          <Route path="/design-practice/:topicId" element={<DesignTopicPage />} />
          <Route path="/design-practice/:topicId/:questionId" element={<DesignQuestionPage />} />
          <Route path="/admin/features" element={<FeatureSwitchesPage />} />
          <Route path="/admin/buddy/sessions" element={<BuddyReviewerSessionList />} />
          <Route path="/admin/buddy/sessions/:sessionId" element={<SessionDetailRoute />} />
          <Route path="/admin/test-interviews" element={<TestInterviewsPage />} />
          <Route path="/admin/test-interviews/:run/:name" element={<TestInterviewPage />} />
          <Route path="/admin/buddy/monitoring" element={<BuddyMonitoring />} />
          <Route path="/admin/buddy_ai_prompts" element={<BuddyAiPromptsManagement />} />
          <Route path="/admin/candidates" element={<CandidatesPage />} />
          <Route path="/admin/challenges" element={<ChallengesPage />} />
          <Route path="/admin/tech/problems" element={<ProblemBankPage />} />
          <Route path="/admin/assignments" element={<AssignmentsPage />} />
          <Route path="/admin/calibration" element={<CalibrationPage />} />
          <Route path="/admin/questions" element={<QuestionCheckPage />} />
          <Route path="/admin/research" element={<QuestionResearchPage />} />
          <Route path="/admin/resumes/:resumeId?" element={<ResumeScorer />} />
          <Route path="/admin/voice" element={<VoicePage />} />
          <Route path="/admin/health" element={<HealthPage />} />
          <Route path="/admin/alan/*" element={<OldAdminLink />} />
          <Route path="/admin/alan_ai_prompts" element={<OldAdminLink />} />
          <Route path="*" element={<Navigate to="/admin/buddy/sessions" replace />} />
        </Route>
      </Routes>
    </Suspense>
  );
};
