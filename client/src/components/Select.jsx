import { memo } from 'react';
import { ChevronDown } from 'lucide-react';

const Select = ({
  label,
  name,
  options = [],
  error,
  touched,
  placeholder = 'Select an option',
  className = '',
  ...props
}) => {
  const hasError = touched && error;

  return (
    <div className={className}>
      {label && (
        <label htmlFor={name} className="label">
          {label}
        </label>
      )}
      <div className="relative">
        <select
          id={name}
          name={name}
          className={`input-field appearance-none pr-10 ${hasError ? 'input-error' : ''}`}
          aria-invalid={!!hasError}
          {...props}
        >
          {!props.value && <option value="">{placeholder}</option>}
          {options.map((opt) => {
            const isObj = typeof opt !== 'string';
            const value = isObj ? opt.value : opt;
            const label = isObj ? opt.label : opt;
            const disabled = isObj && opt.disabled;
            return (
              <option key={value} value={value} disabled={disabled}>
                {label}{disabled ? ' (coming soon)' : ''}
              </option>
            );
          })}
        </select>
        <ChevronDown
          className="absolute right-3 top-1/2 -translate-y-1/2 w-4 h-4 pointer-events-none"
          style={{ color: 'var(--text-muted)' }}
        />
      </div>
      {hasError && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}
    </div>
  );
};

export default memo(Select);
