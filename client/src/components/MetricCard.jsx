import { memo } from 'react';
import { Server, DollarSign, AlertTriangle, Activity, TrendingUp, TrendingDown, Minus } from 'lucide-react';

const iconMap = {
  server: Server,
  dollar: DollarSign,
  alert: AlertTriangle,
  activity: Activity,
};

const MetricCard = ({ title, value, change, changeType, icon }) => {
  const IconComponent = iconMap[icon] || Activity;

  let TrendIcon = Minus;
  let trendColor = 'var(--text-muted)';
  if (changeType === 'increase') {
    TrendIcon = TrendingUp;
    trendColor = '#ef4444';
  } else if (changeType === 'decrease') {
    TrendIcon = TrendingDown;
    trendColor = '#22c55e';
  }

  return (
    <div className="card hover:shadow-md transition-shadow duration-200">
      <div className="flex items-start justify-between">
        <div>
          <p className="text-sm font-medium" style={{ color: 'var(--text-secondary)' }}>{title}</p>
          <p className="text-2xl font-bold mt-1" style={{ color: 'var(--text-primary)' }}>{value}</p>
        </div>
        <div className="p-2.5 rounded-xl bg-[var(--color-accent)]/10">
          <IconComponent className="w-5 h-5 text-[var(--color-accent)]" />
        </div>
      </div>
      {change && (
        <div className="flex items-center gap-1.5 mt-3">
          <TrendIcon className="w-3.5 h-3.5" style={{ color: trendColor }} />
          <span className="text-xs font-medium" style={{ color: trendColor }}>
            {change}
          </span>
        </div>
      )}
    </div>
  );
};

export default memo(MetricCard);
