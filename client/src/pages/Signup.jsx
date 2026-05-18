import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '@/context/AuthContext';
import { authService } from '@/services/authService';
import { useForm } from '@/hooks/useForm';
import { validators } from '@/utils/validators';
import Button from '@/components/Button';
import Input from '@/components/Input';
import Logo from '@/components/Logo';
import toast from 'react-hot-toast';
import { ROUTES } from '@/constants';

const Signup = () => {
  const navigate = useNavigate();
  const { signup } = useAuth();
  const [loading, setLoading] = useState(false);

  const { values, errors, touched, isValid, handleChange, handleBlur, validate } = useForm(
    { name: '', email: '', password: '', confirmPassword: '' },
    {
      name: [validators.name],
      email: [validators.email],
      password: [validators.password],
      confirmPassword: [(val, fields) => validators.confirmPassword(val, fields.password)],
    }
  );

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!validate()) return;

    setLoading(true);
    try {
      const user = await authService.signup(values.name, values.email, values.password);
      signup(user);
      toast.success('Account created successfully!');
      navigate(ROUTES.CHAT, { replace: true });
    } catch (err) {
      toast.error(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-[#232f3e] via-[#1a2332] to-[#0f1923] px-4">
      <div className="w-full max-w-md">
        <div className="flex justify-center mb-8">
          <Logo />
        </div>

        <div className="rounded-2xl shadow-2xl p-8" style={{ backgroundColor: 'var(--bg-card)' }}>
          <div className="text-center mb-6">
            <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>Create account</h1>
            <p className="text-sm mt-1" style={{ color: 'var(--text-secondary)' }}>
              Get started with CloudSense AI
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
            <Input
              label="Full Name"
              name="name"
              placeholder="John Doe"
              value={values.name}
              onChange={handleChange}
              onBlur={handleBlur}
              error={errors.name}
              touched={touched.name}
              autoComplete="name"
            />

            <Input
              label="Email"
              name="email"
              type="email"
              placeholder="you@example.com"
              value={values.email}
              onChange={handleChange}
              onBlur={handleBlur}
              error={errors.email}
              touched={touched.email}
              autoComplete="email"
            />

            <Input
              label="Password"
              name="password"
              type="password"
              placeholder="At least 6 characters"
              value={values.password}
              onChange={handleChange}
              onBlur={handleBlur}
              error={errors.password}
              touched={touched.password}
              autoComplete="new-password"
            />

            <Input
              label="Confirm Password"
              name="confirmPassword"
              type="password"
              placeholder="Confirm your password"
              value={values.confirmPassword}
              onChange={handleChange}
              onBlur={handleBlur}
              error={errors.confirmPassword}
              touched={touched.confirmPassword}
              autoComplete="new-password"
            />

            <Button
              type="submit"
              loading={loading}
              disabled={!isValid}
              className="w-full mt-2"
            >
              Create Account
            </Button>
          </form>

          <p className="text-center text-sm mt-6" style={{ color: 'var(--text-secondary)' }}>
            Already have an account?{' '}
            <Link to={ROUTES.LOGIN} className="text-[var(--color-accent)] hover:underline font-medium">
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
};

export default Signup;
