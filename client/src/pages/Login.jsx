import { useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '@/context/AuthContext';
import { authService } from '@/services/authService';
import { useForm } from '@/hooks/useForm';
import { validators } from '@/utils/validators';
import Button from '@/components/Button';
import Input from '@/components/Input';
import Logo from '@/components/Logo';
import toast from 'react-hot-toast';
import { ROUTES } from '@/constants';

const Login = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { login } = useAuth();
  const [loading, setLoading] = useState(false);

  const { values, errors, touched, isValid, handleChange, handleBlur, validate } = useForm(
    { email: '', password: '' },
    {
      email: [validators.email],
      password: [validators.required],
    }
  );

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!validate()) return;

    setLoading(true);
    try {
      const user = await authService.login(values.email, values.password);
      login(user);
      toast.success('Welcome back!');
      const redirectTo = location.state?.from?.pathname || ROUTES.CHAT;
      navigate(redirectTo, { replace: true });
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
            <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>Welcome back</h1>
            <p className="text-sm mt-1" style={{ color: 'var(--text-secondary)' }}>
              Sign in to your CloudSense account
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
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
              placeholder="Enter your password"
              value={values.password}
              onChange={handleChange}
              onBlur={handleBlur}
              error={errors.password}
              touched={touched.password}
              autoComplete="current-password"
            />

            <Button
              type="submit"
              loading={loading}
              disabled={!isValid}
              className="w-full mt-2"
            >
              Sign In
            </Button>
          </form>

          <p className="text-center text-sm mt-6" style={{ color: 'var(--text-secondary)' }}>
            Don&apos;t have an account?{' '}
            <Link to={ROUTES.SIGNUP} className="text-[var(--color-accent)] hover:underline font-medium">
              Sign up
            </Link>
          </p>
        </div>

        {import.meta.env.DEV && (
          <p className="text-center text-xs text-gray-400 mt-6">
            Demo: admin@cloudsense.ai / password123
          </p>
        )}
      </div>
    </div>
  );
};

export default Login;
