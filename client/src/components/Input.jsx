import { memo, useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';

const Input = ({
  label,
  name,
  type = 'text',
  error,
  touched,
  className = '',
  rows = 8,
  ...props
}) => {
  const [showPassword, setShowPassword] = useState(false);
  const isPassword = type === 'password';
  const isTextarea = type === 'textarea';
  const hasError = touched && error;

  return (
    <div className={className}>
      {label && (
        <label htmlFor={name} className="label">
          {label}
        </label>
      )}
      <div className="relative">
        {isTextarea ? (
          <textarea
            id={name}
            name={name}
            rows={rows}
            className={`input-field ${hasError ? 'input-error' : ''}`}
            style={{
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
              fontSize: 12,
              lineHeight: 1.5,
              resize: 'vertical',
            }}
            aria-invalid={!!hasError}
            aria-describedby={hasError ? `${name}-error` : undefined}
            {...props}
          />
        ) : (
          <input
            id={name}
            name={name}
            type={isPassword && showPassword ? 'text' : type}
            className={`input-field ${hasError ? 'input-error' : ''} ${isPassword ? 'pr-10' : ''}`}
            aria-invalid={!!hasError}
            aria-describedby={hasError ? `${name}-error` : undefined}
            {...props}
          />
        )}
        {isPassword && (
          <button
            type="button"
            onClick={() => setShowPassword((prev) => !prev)}
            className="absolute right-3 top-1/2 -translate-y-1/2 transition-colors"
            style={{ color: 'var(--text-muted)' }}
            tabIndex={0}
            aria-label={showPassword ? 'Hide password' : 'Show password'}
          >
            {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
          </button>
        )}
      </div>
      {hasError && (
        <p id={`${name}-error`} className="error-text" role="alert">
          {error}
        </p>
      )}
    </div>
  );
};

export default memo(Input);
