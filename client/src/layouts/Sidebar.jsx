import { memo, useState, useMemo } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import {
  MessageSquare,
  Settings,
  BarChart3,
  ShieldCheck,
  User,
  X,
  Sun,
  Moon,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';
import { ROUTES, CLOUD_PROVIDERS, PROVIDER_CONFIG } from '@/constants';
import { useApp } from '@/context/AppContext';
import { useAuth } from '@/context/AuthContext';
import { useTheme } from '@/context/ThemeContext';
import Logo from '@/components/Logo';

const topNavItems = [
  { path: ROUTES.CHAT, label: 'Chat', icon: MessageSquare },
  { path: ROUTES.CONFIGURATION, label: 'Configuration', icon: Settings },
  { path: ROUTES.SECURITY_ANALYSIS, label: 'Security Analysis', icon: ShieldCheck },
];

const DASHBOARD_PROVIDERS = [
  { provider: CLOUD_PROVIDERS.AWS,   path: ROUTES.DASHBOARD_AWS },
  { provider: CLOUD_PROVIDERS.GCP,   path: ROUTES.DASHBOARD_GCP },
  { provider: CLOUD_PROVIDERS.AZURE, path: ROUTES.DASHBOARD_AZURE },
];

const Sidebar = () => {
  const { sidebarOpen, setSidebarOpen, isProviderConfigured } = useApp();
  const { user } = useAuth();
  const { isDark, toggleTheme } = useTheme();
  const { pathname } = useLocation();

  const firstName = user?.name?.split(' ')[0] || 'User';

  // Only surface dashboards for providers the user has successfully configured
  // (a provider is only persisted after its live-credential check passes).
  const dashboardChildren = useMemo(
    () =>
      DASHBOARD_PROVIDERS.filter(({ provider }) => isProviderConfigured(provider)).map(
        ({ provider, path }) => ({
          path,
          label: PROVIDER_CONFIG[provider]?.shortName || provider.toUpperCase(),
          dotColor: PROVIDER_CONFIG[provider]?.color || 'var(--color-accent)',
        }),
      ),
    [isProviderConfigured],
  );

  const dashboardSectionActive = pathname.startsWith(ROUTES.DASHBOARD);
  const [dashboardsExpanded, setDashboardsExpanded] = useState(dashboardSectionActive);

  const linkClasses = ({ isActive }) =>
    `sidebar-link ${isActive ? 'sidebar-link-active' : ''}`;

  const childLinkClasses = ({ isActive }) =>
    `sidebar-link pl-10 ${isActive ? 'sidebar-link-active' : ''}`;

  return (
    <>
      {sidebarOpen && (
        <div
          className="fixed inset-0 bg-black/50 z-40 lg:hidden"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        className={`
          fixed top-0 left-0 z-50 h-full w-64
          bg-[var(--color-sidebar)] flex flex-col
          transition-transform duration-300 ease-in-out
          lg:translate-x-0 lg:static lg:z-auto
          ${sidebarOpen ? 'translate-x-0' : '-translate-x-full'}
        `}
      >
        <div className="flex items-center justify-between p-5 border-b border-white/10">
          <Logo />
          <button
            onClick={() => setSidebarOpen(false)}
            className="p-1.5 rounded-lg hover:bg-white/10 text-gray-400 lg:hidden"
            aria-label="Close sidebar"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <nav className="flex-1 p-4 space-y-1" aria-label="Main navigation">
          {topNavItems.map(({ path, label, icon: Icon }) => (
            <NavLink
              key={path}
              to={path}
              onClick={() => setSidebarOpen(false)}
              className={linkClasses}
            >
              <Icon className="w-5 h-5" />
              <span>{label}</span>
            </NavLink>
          ))}

          {dashboardChildren.length > 0 && (
            <>
              <button
                type="button"
                onClick={() => setDashboardsExpanded((v) => !v)}
                className={`sidebar-link w-full ${dashboardSectionActive ? 'sidebar-link-active' : ''}`}
                aria-expanded={dashboardsExpanded}
                aria-controls="dashboards-submenu"
              >
                <BarChart3 className="w-5 h-5" />
                <span className="flex-1 text-left">Dashboards</span>
                {dashboardsExpanded ? (
                  <ChevronDown className="w-4 h-4 opacity-70" />
                ) : (
                  <ChevronRight className="w-4 h-4 opacity-70" />
                )}
              </button>

              {dashboardsExpanded && (
                <div id="dashboards-submenu" className="mt-0.5 space-y-1">
                  {dashboardChildren.map(({ path, label, dotColor }) => (
                    <NavLink
                      key={path}
                      to={path}
                      onClick={() => setSidebarOpen(false)}
                      className={childLinkClasses}
                    >
                      <span
                        aria-hidden="true"
                        className="w-2 h-2 rounded-full"
                        style={{ backgroundColor: dotColor }}
                      />
                      <span>{label}</span>
                    </NavLink>
                  ))}
                </div>
              )}
            </>
          )}
        </nav>

        <div className="p-4 border-t border-white/10 space-y-2">
          <button
            onClick={toggleTheme}
            className="sidebar-link w-full"
            aria-label={isDark ? 'Switch to light mode' : 'Switch to dark mode'}
          >
            {isDark ? <Sun className="w-5 h-5" /> : <Moon className="w-5 h-5" />}
            <span>{isDark ? 'Light Mode' : 'Dark Mode'}</span>
          </button>

          <NavLink
            to={ROUTES.PROFILE}
            onClick={() => setSidebarOpen(false)}
            className={linkClasses}
          >
            <div className="w-7 h-7 rounded-full bg-[var(--color-accent)]/20 flex items-center justify-center">
              <User className="w-3.5 h-3.5 text-[var(--color-accent)]" />
            </div>
            <span>{firstName}</span>
          </NavLink>
        </div>
      </aside>
    </>
  );
};

export default memo(Sidebar);
