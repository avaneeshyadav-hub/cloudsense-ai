import { memo } from 'react';

const Skeleton = ({ className = '', variant = 'rectangular' }) => {
  const variantClasses = {
    rectangular: '',
    circular: '!rounded-full',
    text: '!rounded-md h-4',
  };

  return (
    <div
      className={`animate-pulse rounded-xl ${variantClasses[variant]} ${className}`}
      style={{ backgroundColor: 'var(--border-default)' }}
    />
  );
};

export default memo(Skeleton);
