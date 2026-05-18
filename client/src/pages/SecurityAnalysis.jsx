import { useMemo, useState, useCallback, useEffect } from 'react';
import {
  ShieldCheck, AlertTriangle, XCircle, CheckCircle2,
  RefreshCw, ChevronDown, ChevronUp, Shield, ClipboardList,
} from 'lucide-react';
import Select from '@/components/Select';

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const STATUS_OPTIONS = [
  { value: 'all',      label: 'All Statuses' },
  { value: 'Critical', label: 'Non-Compliant' },
  { value: 'Passed',   label: 'Compliant' },
];

const STATUS_META = {
  Critical: { color: 'var(--color-danger)',  bg: 'var(--color-danger)18',  label: 'Non-Compliant', icon: XCircle },
  Passed:   { color: 'var(--color-success)', bg: 'var(--color-success)18', label: 'Compliant',     icon: CheckCircle2 },
};

const CATEGORY_COLOR = {
  'Access Control': '#f59e0b',
  'Encryption':     'var(--color-danger)',
  'Governance':     '#6366f1',
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function bucketStatus(item) {
  return Object.keys(item.failed_rules ?? {}).length > 0 ? 'Critical' : 'Passed';
}

// Flatten failed_rules into a flat list of { category, issue, remediation } rows
function flattenIssues(failed_rules = {}) {
  const rows = [];
  for (const [category, data] of Object.entries(failed_rules)) {
    // data may be nested (see elastic-package bucket in sample — has sub-keys)
    // Collect all issues + suggestions at any level
    const issues      = [];
    const suggestions = [];

    function collect(obj) {
      if (!obj || typeof obj !== 'object') return;
      if (Array.isArray(obj.issues)) issues.push(...obj.issues);
      if (Array.isArray(obj.remediation_suggestions)) suggestions.push(...obj.remediation_suggestions);
      for (const val of Object.values(obj)) {
        if (val && typeof val === 'object' && !Array.isArray(val)) collect(val);
      }
    }
    collect(data);

    const maxLen = Math.max(issues.length, suggestions.length);
    for (let i = 0; i < maxLen; i++) {
      rows.push({
        id:          `${category}-${i}`,
        category,
        issue:       issues[i]      ?? '—',
        remediation: suggestions[i] ?? '—',
      });
    }
  }
  return rows;
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

const SummaryCard = ({ icon: Icon, label, count, color, loading }) => (
  <div className="card flex items-center gap-4 p-5" style={{ borderLeft: `4px solid ${color}` }}>
    <div
      className="w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0"
      style={{ backgroundColor: `${color}20` }}
    >
      <Icon className="w-5 h-5" style={{ color }} />
    </div>
    <div>
      {loading ? (
        <div className="h-7 w-10 rounded animate-pulse mb-1" style={{ backgroundColor: 'var(--bg-muted)' }} />
      ) : (
        <p className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>{count}</p>
      )}
      <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>{label}</p>
    </div>
  </div>
);

const StatusBadge = ({ status }) => {
  const meta = STATUS_META[status] ?? STATUS_META.Passed;
  const Icon = meta.icon;
  return (
    <span
      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap"
      style={{ backgroundColor: meta.bg, color: meta.color }}
    >
      <Icon className="w-3 h-3" />
      {meta.label}
    </span>
  );
};

const CategoryBadge = ({ name }) => {
  const color = CATEGORY_COLOR[name] ?? 'var(--text-muted)';
  return (
    <span
      className="inline-block px-2 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap"
      style={{ backgroundColor: `${color}20`, color }}
    >
      {name}
    </span>
  );
};

// Issue table row — one issue + remediation + action textarea
const IssueRow = ({ row, isLast }) => {
  const [action, setAction] = useState('');
  return (
    <tr style={{ borderBottom: isLast ? 'none' : '1px solid var(--border-default)' }}>
      {/* Category */}
      <td className="px-4 py-3 align-top w-36">
        <CategoryBadge name={row.category} />
      </td>

      {/* Issue */}
      <td className="px-4 py-3 align-top">
        <div className="flex items-start gap-2">
          <XCircle className="w-3.5 h-3.5 mt-0.5 flex-shrink-0" style={{ color: 'var(--color-danger)' }} />
          <p className="text-xs leading-relaxed" style={{ color: 'var(--text-primary)' }}>
            {row.issue}
          </p>
        </div>
      </td>

      {/* Remediation */}
      <td className="px-4 py-3 align-top">
        <div className="flex items-start gap-2">
          <CheckCircle2 className="w-3.5 h-3.5 mt-0.5 flex-shrink-0" style={{ color: 'var(--color-success)' }} />
          <p className="text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
            {row.remediation}
          </p>
        </div>
      </td>

      {/* Action status textarea */}
      <td className="px-4 py-3 align-top w-52">
        <textarea
          value={action}
          onChange={(e) => setAction(e.target.value)}
          placeholder="Add action / status note…"
          rows={2}
          className="w-full text-xs rounded-lg px-3 py-2 resize-none focus:outline-none"
          style={{
            backgroundColor: 'var(--bg-page)',
            border: '1px solid var(--border-default)',
            color: 'var(--text-primary)',
            lineHeight: '1.5',
          }}
        />
      </td>
    </tr>
  );
};

// Expandable bucket card with inline issue table
const BucketRow = ({ item }) => {
  const [expanded, setExpanded] = useState(false);
  const status     = bucketStatus(item);
  const meta       = STATUS_META[status];
  const issueRows  = useMemo(() => flattenIssues(item.failed_rules), [item.failed_rules]);
  const issueCount = issueRows.length;

  return (
    <div
      className="rounded-xl overflow-hidden"
      style={{ border: `1px solid ${meta.color}40`, backgroundColor: 'var(--bg-card)' }}
    >
      {/* ── Bucket header row ── */}
      <button
        onClick={() => setExpanded((v) => !v)}
        className="w-full flex items-center gap-4 px-5 py-4 text-left hover:opacity-90 transition-opacity"
      >
        <div className="w-1 h-8 rounded-full flex-shrink-0" style={{ backgroundColor: meta.color }} />

        {/* Service / resource name / region */}
        <div className="flex-1 min-w-0 grid grid-cols-3 gap-4 items-center">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider mb-0.5" style={{ color: 'var(--text-muted)' }}>
              Service
            </p>
            <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>{item.service}</p>
          </div>
          <div className="col-span-1">
            <p className="text-xs font-semibold uppercase tracking-wider mb-0.5" style={{ color: 'var(--text-muted)' }}>
              Resource
            </p>
            <p className="text-sm font-medium truncate" style={{ color: 'var(--text-primary)' }}>
              {item.resource_name}
            </p>
          </div>
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider mb-0.5" style={{ color: 'var(--text-muted)' }}>
              Region
            </p>
            <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>{item.region}</p>
          </div>
        </div>

        {/* Issue count pill */}
        {issueCount > 0 && (
          <span
            className="hidden sm:inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold"
            style={{ backgroundColor: 'var(--color-danger)18', color: 'var(--color-danger)' }}
          >
            <AlertTriangle className="w-3 h-3" />
            {issueCount} issue{issueCount !== 1 ? 's' : ''}
          </span>
        )}

        <StatusBadge status={status} />

        {expanded
          ? <ChevronUp   className="w-4 h-4 flex-shrink-0" style={{ color: 'var(--text-muted)' }} />
          : <ChevronDown className="w-4 h-4 flex-shrink-0" style={{ color: 'var(--text-muted)' }} />
        }
      </button>

      {/* ── Expanded issue table ── */}
      {expanded && (
        <div style={{ borderTop: '1px solid var(--border-default)' }}>
          {issueRows.length === 0 ? (
            <div className="px-5 py-4 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4" style={{ color: 'var(--color-success)' }} />
              <p className="text-sm" style={{ color: 'var(--color-success)' }}>
                No failed rules — bucket is compliant.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm" style={{ borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ backgroundColor: 'var(--bg-muted)' }}>
                    {['Category', 'Issue', 'Remediation', 'Action / Status'].map((h) => (
                      <th
                        key={h}
                        className="px-4 py-2.5 text-left text-xs font-semibold uppercase tracking-wider"
                        style={{ color: 'var(--text-muted)', borderBottom: '1px solid var(--border-default)' }}
                      >
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {issueRows.map((row, idx) => (
                    <IssueRow key={row.id} row={row} isLast={idx === issueRows.length - 1} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

const ErrorBanner = ({ message, onRetry }) => (
  <div
    className="flex items-center gap-3 px-4 py-3 rounded-lg text-sm"
    style={{
      backgroundColor: 'var(--color-danger)15',
      border: '1px solid var(--color-danger)40',
      color: 'var(--color-danger)',
    }}
  >
    <XCircle className="w-4 h-4 flex-shrink-0" />
    <span className="flex-1">{message}</span>
    {onRetry && (
      <button
        onClick={onRetry}
        className="flex items-center gap-1 text-xs font-medium underline underline-offset-2 hover:opacity-80"
      >
        <RefreshCw className="w-3 h-3" /> Retry
      </button>
    )}
  </div>
);

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

const SecurityAnalysis = () => {
  const [items, setItems]               = useState([]);
  const [loading, setLoading]           = useState(true);
  const [error, setError]               = useState(null);
  const [statusFilter, setStatusFilter] = useState('all');
  const [regionFilter, setRegionFilter] = useState('all');

  const fetchFindings = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch('/api/security/findings', {
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body?.detail ?? `Server error ${res.status}`);
      }
      const data = await res.json();
      // Router returns the parsed list directly
      setItems(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err.message ?? 'Failed to load security findings.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchFindings(); }, [fetchFindings]);

  // Dynamic region list from live data
  const ALL_REGIONS = useMemo(() => {
    const unique = Array.from(new Set(items.map((b) => b.region))).filter(Boolean).sort();
    return [
      { value: 'all', label: 'All Regions' },
      ...unique.map((r) => ({ value: r, label: r })),
    ];
  }, [items]);

  // Filtered list
  const filtered = useMemo(() =>
    items.filter((item) => {
      if (statusFilter !== 'all' && bucketStatus(item) !== statusFilter) return false;
      if (regionFilter !== 'all' && item.region !== regionFilter)        return false;
      return true;
    }),
  [items, statusFilter, regionFilter]);

  // Summary counts
  const criticalCount = useMemo(() => items.filter((i) => bucketStatus(i) === 'Critical').length, [items]);
  const passedCount   = useMemo(() => items.filter((i) => bucketStatus(i) === 'Passed').length,   [items]);
  const totalIssues   = useMemo(() =>
    items.reduce((n, i) => n + flattenIssues(i.failed_rules).length, 0),
  [items]);

  return (
    <div className="p-6 space-y-6" style={{ backgroundColor: 'var(--bg-page)', minHeight: '100%' }}>

      {/* Header */}
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div
            className="w-10 h-10 rounded-xl flex items-center justify-center"
            style={{ backgroundColor: 'var(--color-accent)20' }}
          >
            <ShieldCheck className="w-5 h-5" style={{ color: 'var(--color-accent)' }} />
          </div>
          <div>
            <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>
              Security Analysis
            </h1>
            <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>
              AWS S3 compliance findings · click any row to expand issues
            </p>
          </div>
        </div>
        <button
          onClick={fetchFindings}
          disabled={loading}
          className="flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium transition-opacity hover:opacity-80 disabled:opacity-50"
          style={{
            backgroundColor: 'var(--bg-card)',
            border: '1px solid var(--border-default)',
            color: 'var(--text-secondary)',
          }}
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          {loading ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>

      {error && <ErrorBanner message={error} onRetry={fetchFindings} />}

      {/* Summary cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <SummaryCard icon={XCircle}       label="Non-Compliant Buckets" count={criticalCount} color="var(--color-danger)"  loading={loading} />
        <SummaryCard icon={AlertTriangle} label="Total Issues"          count={totalIssues}   color="#f59e0b"             loading={loading} />
        <SummaryCard icon={CheckCircle2}  label="Compliant Buckets"     count={passedCount}   color="var(--color-success)" loading={loading} />
      </div>

      {/* Filters */}
      <div className="card flex flex-wrap items-center gap-3 py-3 px-4">
        <Select
          name="status"
          options={STATUS_OPTIONS}
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="w-44"
        />
        <Select
          name="region"
          options={ALL_REGIONS}
          value={regionFilter}
          onChange={(e) => setRegionFilter(e.target.value)}
          className="w-52"
        />
        <span className="text-sm ml-auto" style={{ color: 'var(--text-muted)' }}>
          {loading ? 'Loading…' : `${filtered.length} bucket${filtered.length !== 1 ? 's' : ''}`}
        </span>
      </div>

      {/* Column header strip (mirrors table columns above) */}
      {!loading && filtered.length > 0 && (
        <div
          className="hidden sm:grid grid-cols-3 gap-4 px-10 py-2 rounded-lg text-xs font-semibold uppercase tracking-wider"
          style={{ color: 'var(--text-muted)', backgroundColor: 'var(--bg-muted)' }}
        >
          {/* <span>Service</span>
          <span>Resource Name</span>
          <span>Region</span> */}
        </div>
      )}

      {/* Bucket list */}
      {loading && items.length === 0 ? (
        <div className="space-y-3">
          {[...Array(4)].map((_, i) => (
            <div
              key={i}
              className="h-16 rounded-xl animate-pulse"
              style={{ backgroundColor: 'var(--bg-muted)', opacity: 1 - i * 0.18 }}
            />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div
          className="flex flex-col items-center justify-center py-16 rounded-xl text-center"
          style={{ backgroundColor: 'var(--bg-card)', border: '1px dashed var(--border-default)' }}
        >
          <Shield className="w-10 h-10 mb-3" style={{ color: 'var(--text-muted)' }} />
          <p className="font-medium" style={{ color: 'var(--text-secondary)' }}>
            No buckets match the current filters
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {filtered.map((item) => (
            <BucketRow key={item.resource_name} item={item} />
          ))}
        </div>
      )}
    </div>
  );
};

export default SecurityAnalysis;