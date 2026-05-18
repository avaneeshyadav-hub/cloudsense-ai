import { memo } from 'react';
import { CheckCircle2, Lock } from 'lucide-react';
import { getProviderLogo } from './CloudProviderLogos';

const ProviderCard = ({ provider, config, isConfigured, onClick }) => {
  const { name, shortName, enabled, color } = config;
  const LogoComponent = getProviderLogo(provider);

  return (
    <button
      onClick={() => enabled && onClick(provider)}
      disabled={!enabled}
      className={`
        card relative text-left w-full transition-all duration-200 group
        ${enabled ? 'hover:shadow-lg hover:-translate-y-0.5 cursor-pointer' : 'opacity-50 cursor-not-allowed'}
        ${isConfigured ? 'ring-2 ring-green-400' : ''}
      `}
      style={isConfigured ? { borderColor: '#86efac' } : undefined}
      aria-label={`${name} configuration${!enabled ? ' (coming soon)' : ''}`}
    >
      {isConfigured && (
        <div className="absolute top-3 right-3">
          <CheckCircle2 className="w-5 h-5 text-green-500" />
        </div>
      )}

      {!enabled && (
        <div className="absolute top-3 right-3">
          <Lock className="w-4 h-4" style={{ color: 'var(--text-muted)' }} />
        </div>
      )}

      <div
        className="w-12 h-12 rounded-xl flex items-center justify-center mb-4"
        style={{ backgroundColor: `${color}15` }}
      >
        {LogoComponent ? (
          <LogoComponent size={32} />
        ) : null}
      </div>

      <h3 className="text-lg font-semibold" style={{ color: 'var(--text-primary)' }}>
        {shortName}
      </h3>
      <p className="text-sm mt-1" style={{ color: 'var(--text-secondary)' }}>
        {name}
      </p>

      {!enabled && (
        <span
          className="inline-block mt-3 text-xs font-medium px-2.5 py-1 rounded-full"
          style={{ color: 'var(--text-muted)', backgroundColor: 'var(--bg-hover)' }}
        >
          Coming Soon
        </span>
      )}

      {enabled && !isConfigured && (
        <span className="inline-block mt-3 text-xs font-medium text-[var(--color-accent)] bg-[var(--color-accent)]/10 px-2.5 py-1 rounded-full">
          Click to Configure
        </span>
      )}

      {isConfigured && (
        <span className="inline-block mt-3 text-xs font-medium text-green-600 bg-green-50 px-2.5 py-1 rounded-full">
          Configured — Click to Edit
        </span>
      )}
    </button>
  );
};

export default memo(ProviderCard);
