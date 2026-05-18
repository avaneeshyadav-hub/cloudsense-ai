import { memo } from 'react';

const BrandName = ({ suffix = '', className = '' }) => (
  <span className={`font-bold ${className}`}>
    <span style={{ color: 'var(--color-accent)' }}>Cloud</span>
    <span style={{ color: 'var(--text-primary)' }}>Sense</span>
    {' '}
    <span style={{ color: 'var(--color-accent)' }}>AI</span>
    {suffix && (
      <span style={{ color: 'var(--text-primary)' }}>{` ${suffix}`}</span>
    )}
  </span>
);

export default memo(BrandName);
