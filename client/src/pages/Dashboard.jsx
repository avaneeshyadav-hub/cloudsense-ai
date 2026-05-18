import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { RefreshCw, CloudOff, Settings, Loader2 } from 'lucide-react';
import {
  LineChart, Line, BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from 'recharts';
import { useNavigate, useParams, Navigate } from 'react-router-dom';
import { dashboardService } from '@/services/dashboardService';
import {
  DASHBOARD_FILTER_OPTIONS,
  PROVIDER_DASHBOARD_OPTIONS,
  PROVIDER_CONFIG,
  CLOUD_PROVIDERS,
  ROUTES,
} from '@/constants';
import MetricCard from '@/components/MetricCard';
import Skeleton from '@/components/Skeleton';
import Button from '@/components/Button';
import Select from '@/components/Select';
import toast from 'react-hot-toast';

const POLL_INTERVAL_MS = 5000;

const TOOLTIP_STYLE = {
  borderRadius: 12,
  border: '1px solid var(--border-default)',
  fontSize: 13,
  backgroundColor: 'var(--bg-card)',
  color: 'var(--text-primary)',
};

const AXIS_TICK = { fontSize: 12, fill: 'var(--text-muted)' };
const GRID_STROKE = 'var(--border-light)';
const AXIS_STROKE = 'var(--text-muted)';

const SyncBadge = ({ label }) => (
  <span
    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium"
    style={{
      backgroundColor: 'var(--bg-hover)',
      color: 'var(--text-secondary)',
      border: '1px solid var(--border-light)',
    }}
  >
    <Loader2 className="w-3 h-3 animate-spin" />
    {label}
  </span>
);

const VALID_PROVIDERS = new Set(Object.values(CLOUD_PROVIDERS));

const Dashboard = () => {
  const { provider: providerParam } = useParams();
  const navigate = useNavigate();

  const provider = VALID_PROVIDERS.has(providerParam) ? providerParam : null;
  const providerMeta = provider ? PROVIDER_CONFIG[provider] : null;
  const providerOpts = provider ? PROVIDER_DASHBOARD_OPTIONS[provider] : null;

  const defaultFilters = useMemo(() => ({
    timeRange: '30d',
    service: providerOpts?.defaultService || 'ec2',
    region: providerOpts?.defaultRegion || 'ap-south-1',
  }), [providerOpts]);

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [filterLoading, setFilterLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [syncStatus, setSyncStatus] = useState('idle');
  const [filters, setFilters] = useState(defaultFilters);
  const pollRef = useRef(null);
  const prevSyncRef = useRef('idle');

  const isSyncing = syncStatus === 'in_progress';
  const providerColor = providerMeta?.color || 'var(--color-accent)';
  const providerShort = providerMeta?.shortName || 'cloud';

  const fetchData = useCallback(
    async (currentFilters) => {
      if (!provider) return;
      try {
        const result = await dashboardService.getFilteredData(currentFilters, provider);
        setData(result);
        if (result.syncStatus) {
          setSyncStatus(result.syncStatus);
        }
      } catch {
        toast.error('Failed to load dashboard data');
      }
    },
    [provider],
  );

  useEffect(() => {
    if (!provider) return undefined;
    let cancelled = false;
    const isFilterChange = !loading;
    if (isFilterChange) setFilterLoading(true);

    (async () => {
      try {
        const result = await dashboardService.getFilteredData(filters, provider);
        if (!cancelled) {
          setData(result);
          if (result.syncStatus) {
            setSyncStatus(result.syncStatus);
          }
        }
      } catch {
        if (!cancelled) toast.error('Failed to load dashboard data');
      } finally {
        if (!cancelled) {
          setLoading(false);
          setFilterLoading(false);
        }
      }
    })();

    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, provider]);

  useEffect(() => {
    if (!provider) return undefined;
    if (!isSyncing) {
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
      if (prevSyncRef.current === 'in_progress' && (syncStatus === 'completed' || syncStatus === 'idle')) {
        toast.success('Data sync complete');
        fetchData(filters);
      }
      prevSyncRef.current = syncStatus;
      return undefined;
    }

    prevSyncRef.current = syncStatus;

    pollRef.current = setInterval(async () => {
      try {
        const status = await dashboardService.getRefreshStatus(provider);
        setSyncStatus(status.status);
      } catch {
        /* ignore transient polling errors */
      }
    }, POLL_INTERVAL_MS);

    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [isSyncing, syncStatus, filters, fetchData, provider]);

  if (!provider) {
    return <Navigate to={ROUTES.DASHBOARD_AWS} replace />;
  }

  const handleRefresh = async () => {
    if (isSyncing) return;
    setRefreshing(true);
    try {
      await dashboardService.refreshDashboard(provider);
      setSyncStatus('in_progress');
      toast.success(`${providerShort} data collection started in background`);
    } catch (err) {
      toast.error(err.message || `Failed to refresh ${providerShort} dashboard`);
    } finally {
      setRefreshing(false);
    }
  };

  const handleFilterChange = (e) => {
    setFilters((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  const hasData = data && (
    data.billingTrend?.length > 0 ||
    data.costByService?.length > 0 ||
    data.utilizationTrend?.length > 0 ||
    data.resourceUtilization?.length > 0
  );

  if (loading) {
    return (
      <div className="p-4 sm:p-6 lg:p-8 space-y-6">
        <Skeleton className="h-8 w-48" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[...Array(4)].map((_, i) => (
            <Skeleton key={i} className="h-32" />
          ))}
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <Skeleton className="h-80" />
          <Skeleton className="h-80" />
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-7xl mx-auto space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center gap-3 flex-wrap">
            <span
              className="px-2.5 py-1 rounded-md text-xs font-semibold uppercase tracking-wide"
              style={{
                backgroundColor: `${providerColor}20`,
                color: providerColor,
                border: `1px solid ${providerColor}60`,
              }}
            >
              {providerShort}
            </span>
            <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>
              Dashboard
            </h1>
            {isSyncing && <SyncBadge label={`Syncing with ${providerShort}...`} />}
          </div>
          <p className="text-sm mt-1" style={{ color: 'var(--text-secondary)' }}>
            Cloud resource insights and billing overview
            {data?.lastRefreshed && (
              <span className="ml-2 text-xs" style={{ color: 'var(--text-muted)' }}>
                Last refreshed: {new Date(data.lastRefreshed).toLocaleString()}
              </span>
            )}
          </p>
        </div>
        <Button
          variant="secondary"
          onClick={handleRefresh}
          loading={refreshing}
          disabled={isSyncing}
          size="sm"
        >
          <RefreshCw className={`w-4 h-4 ${(refreshing || isSyncing) ? 'animate-spin' : ''}`} />
          {isSyncing ? 'Syncing...' : 'Refresh'}
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Select
          name="timeRange"
          options={DASHBOARD_FILTER_OPTIONS.timeRange}
          value={filters.timeRange}
          onChange={handleFilterChange}
          className="w-40"
        />
        <Select
          name="service"
          options={providerOpts.service}
          value={filters.service}
          onChange={handleFilterChange}
          className="w-56"
        />
        <Select
          name="region"
          options={providerOpts.region}
          value={filters.region}
          onChange={handleFilterChange}
          className="w-56"
        />
        {filterLoading && (
          <span className="text-xs animate-pulse" style={{ color: 'var(--text-muted)' }}>
            Updating...
          </span>
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {data?.metrics?.map((metric) => (
          <MetricCard key={metric.id} {...metric} />
        ))}
      </div>

      {!hasData ? (
        <div className="card flex flex-col items-center justify-center py-16 text-center">
          <CloudOff className="w-16 h-16 mb-4" style={{ color: 'var(--text-muted)' }} />
          <h3 className="text-lg font-semibold mb-2" style={{ color: 'var(--text-primary)' }}>
            {isSyncing ? `Syncing data from ${providerShort}...` : 'No dashboard data yet'}
          </h3>
          <p className="text-sm mb-6 max-w-md" style={{ color: 'var(--text-secondary)' }}>
            {isSyncing
              ? `We are collecting data from all your ${providerShort} regions. This may take a minute. The dashboard will update automatically when done.`
              : `Configure your ${providerShort} provider and click Refresh to fetch the latest data.`}
          </p>
          {isSyncing ? (
            <SyncBadge label={`Syncing with ${providerShort}...`} />
          ) : (
            <div className="flex gap-3">
              <Button variant="secondary" onClick={() => navigate(ROUTES.CONFIGURATION)} size="sm">
                <Settings className="w-4 h-4" />
                Configure Provider
              </Button>
              <Button variant="primary" onClick={handleRefresh} loading={refreshing} size="sm">
                <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin' : ''}`} />
                Refresh Now
              </Button>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="card">
              <h3 className="text-base font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>
                Billing Trend
              </h3>
              <ResponsiveContainer width="100%" height={280}>
                <LineChart data={data?.billingTrend}>
                  <CartesianGrid strokeDasharray="3 3" stroke={GRID_STROKE} />
                  <XAxis dataKey="month" tick={AXIS_TICK} stroke={AXIS_STROKE} />
                  <YAxis tick={AXIS_TICK} stroke={AXIS_STROKE} tickFormatter={(v) => `$${v}`} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(value) => [`$${value}`, 'Cost']} />
                  <Line
                    type="monotone"
                    dataKey="cost"
                    stroke={providerColor}
                    strokeWidth={2.5}
                    dot={{ fill: providerColor, r: 4 }}
                    activeDot={{ r: 6 }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>

            <div className="card">
              <h3 className="text-base font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>
                Cost by {provider === 'gcp' ? 'Machine Type' : provider === 'azure' ? 'VM Size' : 'Instance Type'}
              </h3>
              <ResponsiveContainer width="100%" height={280}>
                <PieChart>
                  <Pie
                    data={data?.costByService}
                    cx="50%"
                    cy="50%"
                    innerRadius={65}
                    outerRadius={100}
                    paddingAngle={4}
                    dataKey="value"
                    label={({ name, percent }) => `${name} ${((percent ?? 0) * 100).toFixed(0)}%`}
                  >
                    {data?.costByService?.map((entry) => (
                      <Cell key={entry.name} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(value) => [`$${value}`, 'Cost']} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card">
            <h3 className="text-base font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>
              Resource Utilization Trend
            </h3>
            <ResponsiveContainer width="100%" height={300}>
              <BarChart data={data?.utilizationTrend}>
                <CartesianGrid strokeDasharray="3 3" stroke={GRID_STROKE} />
                <XAxis dataKey="day" tick={AXIS_TICK} stroke={AXIS_STROKE} />
                <YAxis tick={AXIS_TICK} stroke={AXIS_STROKE} tickFormatter={(v) => `${v}%`} />
                <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(value) => [`${value}%`]} />
                <Legend iconType="circle" />
                <Bar dataKey="cpu" name="CPU" fill={providerColor} radius={[4, 4, 0, 0]} />
                <Bar dataKey="memory" name="Memory" fill="#3B82F6" radius={[4, 4, 0, 0]} />
                <Bar dataKey="network" name="Network" fill="#10B981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="card">
            <h3 className="text-base font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>
              Resource Overview
            </h3>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--border-light)' }}>
                    <th className="text-left py-3 px-4 font-semibold" style={{ color: 'var(--text-secondary)' }}>Resource</th>
                    <th className="text-center py-3 px-4 font-semibold" style={{ color: 'var(--text-secondary)' }}>Running</th>
                    <th className="text-center py-3 px-4 font-semibold" style={{ color: 'var(--text-secondary)' }}>Stopped</th>
                    <th className="text-center py-3 px-4 font-semibold" style={{ color: 'var(--text-secondary)' }}>Utilization</th>
                    <th className="text-right py-3 px-4 font-semibold" style={{ color: 'var(--text-secondary)' }}>Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {data?.resourceUtilization?.map((row) => (
                    <tr key={row.resource} style={{ borderBottom: '1px solid var(--border-light)' }}>
                      <td className="py-3 px-4 font-medium" style={{ color: 'var(--text-primary)' }}>{row.resource}</td>
                      <td className="text-center py-3 px-4">
                        <span className="text-green-600 font-medium">{row.running}</span>
                      </td>
                      <td className="text-center py-3 px-4">
                        <span style={{ color: 'var(--text-muted)' }} className="font-medium">{row.stopped}</span>
                      </td>
                      <td className="py-3 px-4">
                        <div className="flex items-center justify-center gap-2">
                          <div className="w-20 h-2 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--bg-hover)' }}>
                            <div
                              className="h-full rounded-full transition-all duration-500"
                              style={{
                                width: `${row.utilization}%`,
                                backgroundColor: row.utilization > 70 ? '#ef4444' : row.utilization > 50 ? providerColor : '#22c55e',
                              }}
                            />
                          </div>
                          <span className="text-xs w-8" style={{ color: 'var(--text-secondary)' }}>{row.utilization}%</span>
                        </div>
                      </td>
                      <td className="text-right py-3 px-4 font-medium" style={{ color: 'var(--text-primary)' }}>{row.cost}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
};

export default Dashboard;
