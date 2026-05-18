import { memo } from 'react';

const STATUS_STYLES = {
  Critical: { backgroundColor: 'var(--color-danger)', color: '#fff' },
  Warning:  { backgroundColor: '#f59e0b',             color: '#fff' },
  Passed:   { backgroundColor: 'var(--color-success)', color: '#fff' },
};

const PROVIDER_LABELS = { aws: 'AWS', azure: 'Azure', gcp: 'GCP' };

const ActionButton = ({ label, onClick }) => (
  <button
    type="button"
    onClick={onClick}
    className="btn-secondary text-xs py-1 px-2.5 rounded-lg mr-1"
  >
    {label}
  </button>
);

const SecurityTable = ({ findings }) => (
  <div className="overflow-x-auto">
    <table className="w-full text-sm" style={{ minWidth: '1100px' }}>
      <thead>
        <tr style={{ borderBottom: '1px solid var(--border-default)' }}>
          {[
            'Provider',
            'Compliance Category',
            'Resource',
            'Region',
            'Service Type',
            'Status',
            'Issue',
            'Remediation Suggestion',
            'Action',
          ].map((col) => (
            <th
              key={col}
              className="text-left py-3 px-4 font-semibold whitespace-nowrap"
              style={{ color: 'var(--text-secondary)' }}
            >
              {col}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {findings.length === 0 ? (
          <tr>
            <td
              colSpan={9}
              className="text-center py-10"
              style={{ color: 'var(--text-muted)' }}
            >
              No findings match the selected filters.
            </td>
          </tr>
        ) : (
          findings.map((f) => (
            <tr
              key={f.id}
              style={{ borderBottom: '1px solid var(--border-light)' }}
              className="hover:bg-[var(--bg-hover)] transition-colors"
            >
              <td className="py-3 px-4 whitespace-nowrap font-medium">
                {PROVIDER_LABELS[f.provider] ?? f.provider}
              </td>
              <td className="py-3 px-4 whitespace-nowrap">{f.complianceCategory}</td>
              <td
                className="py-3 px-4 max-w-[200px] truncate"
                title={f.resource}
                style={{ fontFamily: 'monospace', fontSize: '0.75rem' }}
              >
                {f.resource}
              </td>
              <td className="py-3 px-4 whitespace-nowrap">{f.region}</td>
              <td className="py-3 px-4 whitespace-nowrap">{f.serviceType}</td>
              <td className="py-3 px-4">
                <span
                  className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap"
                  style={STATUS_STYLES[f.status] ?? { backgroundColor: 'var(--bg-hover)' }}
                >
                  {f.status}
                </span>
              </td>
              <td
                className="py-3 px-4 max-w-[220px]"
                style={{ color: 'var(--text-secondary)' }}
              >
                {f.issue}
              </td>
              <td
                className="py-3 px-4 max-w-[240px]"
                style={{ color: 'var(--text-secondary)' }}
              >
                {f.remediationSuggestion}
              </td>
              <td className="py-3 px-4 whitespace-nowrap">
                <ActionButton label="View" />
                <ActionButton label="Resolve" />
                <ActionButton label="Ignore" />
              </td>
            </tr>
          ))
        )}
      </tbody>
    </table>
  </div>
);

export default memo(SecurityTable);
