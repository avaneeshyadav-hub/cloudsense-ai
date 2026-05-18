import { useState, useCallback } from 'react';

export const useForm = (initialValues = {}, validationRules = {}) => {
  const [values, setValues] = useState(initialValues);
  const [errors, setErrors] = useState({});
  const [touched, setTouched] = useState({});

  const handleChange = useCallback((e) => {
    const { name, value } = e.target;
    setValues((prev) => ({ ...prev, [name]: value }));
    setErrors((prev) => ({ ...prev, [name]: '' }));
  }, []);

  const handleBlur = useCallback(
    (e) => {
      const { name, value } = e.target;
      setTouched((prev) => ({ ...prev, [name]: true }));

      setValues((prev) => {
        const current = { ...prev, [name]: value };

        if (validationRules[name]) {
          for (const rule of validationRules[name]) {
            const error = rule(current[name], current);
            if (error) {
              setErrors((prevErr) => ({ ...prevErr, [name]: error }));
              return current;
            }
          }
          setErrors((prevErr) => ({ ...prevErr, [name]: '' }));
        }
        return current;
      });
    },
    [validationRules]
  );

  const validate = useCallback(() => {
    const newErrors = {};
    let isValid = true;

    for (const [field, rules] of Object.entries(validationRules)) {
      for (const rule of rules) {
        const error = rule(values[field], values);
        if (error) {
          newErrors[field] = error;
          isValid = false;
          break;
        }
      }
    }

    setErrors(newErrors);
    setTouched(
      Object.keys(validationRules).reduce((acc, key) => ({ ...acc, [key]: true }), {})
    );
    return isValid;
  }, [validationRules, values]);

  const reset = useCallback(() => {
    setValues(initialValues);
    setErrors({});
    setTouched({});
  }, [initialValues]);

  const setFieldValue = useCallback((name, value) => {
    setValues((prev) => ({ ...prev, [name]: value }));
  }, []);

  const isValid =
    Object.keys(validationRules).length > 0 &&
    Object.keys(validationRules).every((field) => {
      return validationRules[field].every((rule) => !rule(values[field], values));
    });

  return {
    values,
    errors,
    touched,
    isValid,
    handleChange,
    handleBlur,
    validate,
    reset,
    setFieldValue,
    setValues,
  };
};
