import { lazy, Suspense } from 'react';
import { Routes, Route, Navigate, useParams } from 'react-router-dom';
import { ROUTES, CLOUD_PROVIDERS } from '@/constants';
import { useApp } from '@/context/AppContext';
import ProtectedRoute from './ProtectedRoute';
import PublicRoute from './PublicRoute';
import MainLayout from '@/layouts/MainLayout';
import Spinner from '@/components/Spinner';

const Login = lazy(() => import('@/pages/Login'));
const Signup = lazy(() => import('@/pages/Signup'));
const Chat = lazy(() => import('@/pages/Chat'));
const Configuration = lazy(() => import('@/pages/Configuration'));
const Dashboard = lazy(() => import('@/pages/Dashboard'));
const Profile = lazy(() => import('@/pages/Profile'));
const SecurityAnalysis = lazy(() => import('@/pages/SecurityAnalysis'));

// Re-mount the Dashboard whenever the provider changes so filters, data, and
// polling state are reset cleanly instead of racing across providers.
const DashboardRoute = () => {
  const { provider } = useParams();
  return <Dashboard key={provider} />;
};

// Redirect /dashboard to the first provider the user has successfully
// configured. Falls back to AWS when no provider is configured yet — the
// Dashboard page shows its own "Configure Provider" empty state.
const DashboardIndexRedirect = () => {
  const { isProviderConfigured } = useApp();
  const ordered = [CLOUD_PROVIDERS.AWS, CLOUD_PROVIDERS.GCP, CLOUD_PROVIDERS.AZURE];
  const firstConfigured = ordered.find((p) => isProviderConfigured(p));
  const target = firstConfigured
    ? `/dashboard/${firstConfigured}`
    : ROUTES.DASHBOARD_AWS;
  return <Navigate to={target} replace />;
};

const SuspenseFallback = () => (
  <div className="flex items-center justify-center min-h-screen">
    <Spinner size="lg" />
  </div>
);

const AppRoutes = () => (
  <Suspense fallback={<SuspenseFallback />}>
    <Routes>
      <Route
        path={ROUTES.LOGIN}
        element={
          <PublicRoute>
            <Login />
          </PublicRoute>
        }
      />
      <Route
        path={ROUTES.SIGNUP}
        element={
          <PublicRoute>
            <Signup />
          </PublicRoute>
        }
      />

      <Route
        element={
          <ProtectedRoute>
            <MainLayout />
          </ProtectedRoute>
        }
      >
        <Route path={ROUTES.CHAT} element={<Chat />} />
        <Route path={ROUTES.CONFIGURATION} element={<Configuration />} />
        <Route path={ROUTES.DASHBOARD} element={<DashboardIndexRedirect />} />
        <Route path="/dashboard/:provider" element={<DashboardRoute />} />
        <Route path={ROUTES.PROFILE} element={<Profile />} />
        <Route path={ROUTES.SECURITY_ANALYSIS} element={<SecurityAnalysis />} />
      </Route>

      <Route path="/" element={<Navigate to={ROUTES.CHAT} replace />} />
      <Route path="*" element={<Navigate to={ROUTES.CHAT} replace />} />
    </Routes>
  </Suspense>
);

export default AppRoutes;
