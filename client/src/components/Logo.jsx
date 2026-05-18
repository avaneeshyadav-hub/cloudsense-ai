import { memo } from 'react';

const CloudSenseLogo = ({ size = 28 }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 40 40"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    aria-hidden="true"
  >
    <rect width="40" height="40" rx="10" fill="var(--color-accent)" fillOpacity="0.15" />
    <path
      d="M28 22.5a4 4 0 0 0-3.8-4 5.5 5.5 0 0 0-10.4-1A4 4 0 0 0 10 21.5a4 4 0 0 0 4 4h14a4 4 0 0 0 0-8z"
      fill="var(--color-accent)"
      opacity="0.9"
    />
    <circle cx="20" cy="20" r="3" fill="none" stroke="#fff" strokeWidth="1.5" opacity="0.9" />
    <circle cx="20" cy="20" r="6" fill="none" stroke="#fff" strokeWidth="1" opacity="0.5" />
    <circle cx="20" cy="20" r="9" fill="none" stroke="#fff" strokeWidth="0.7" opacity="0.25" />
  </svg>
);

const Logo = ({ collapsed = false }) => (
  <div className="flex items-center gap-2.5">
    <CloudSenseLogo />
    {!collapsed && (
      <span className="text-base font-bold leading-none whitespace-nowrap">
        <span className="text-[var(--color-accent)]">Cloud</span>
        <span className="text-white">Sense</span>
        {' '}
        <span className="text-[var(--color-accent)]">AI</span>
      </span>
    )}
  </div>
);

export default memo(Logo);
