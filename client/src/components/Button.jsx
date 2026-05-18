import { memo } from 'react';
import { Loader2 } from 'lucide-react';

const variants = {
  primary: 'btn-primary',
  secondary: 'btn-secondary',
  danger: 'bg-red-500 hover:bg-red-600 text-white font-semibold py-2.5 px-6 rounded-xl transition-all duration-200 focus:outline-none focus:ring-2 focus:ring-red-400 focus:ring-offset-2',
  ghost: 'bg-transparent font-medium py-2.5 px-6 rounded-xl transition-all duration-200',
};

const sizes = {
  sm: 'py-1.5 px-4 text-sm',
  md: 'py-2.5 px-6 text-sm',
  lg: 'py-3 px-8 text-base',
};

const Button = ({
  children,
  variant = 'primary',
  size = 'md',
  loading = false,
  disabled = false,
  className = '',
  type = 'button',
  ...props
}) => {
  const ghostStyle = variant === 'ghost' ? { color: 'var(--text-secondary)' } : {};

  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={`${variants[variant]} ${sizes[size]} inline-flex items-center justify-center gap-2 ${className}`}
      style={ghostStyle}
      {...props}
    >
      {loading && <Loader2 className="w-4 h-4 animate-spin" />}
      {children}
    </button>
  );
};

export default memo(Button);
