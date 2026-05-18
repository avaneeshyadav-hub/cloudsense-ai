import { memo } from 'react';
import { Loader2 } from 'lucide-react';

const sizes = {
  sm: 'w-4 h-4',
  md: 'w-6 h-6',
  lg: 'w-10 h-10',
};

const Spinner = ({ size = 'md', className = '', fullScreen = false }) => {
  const spinner = (
    <Loader2 className={`animate-spin text-[var(--color-accent)] ${sizes[size]} ${className}`} />
  );

  if (fullScreen) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        {spinner}
      </div>
    );
  }

  return spinner;
};

export default memo(Spinner);
