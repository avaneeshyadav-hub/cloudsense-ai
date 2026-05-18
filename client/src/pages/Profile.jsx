import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { User, Mail, Shield, Calendar, LogOut } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { authService } from '@/services/authService';
import { validators } from '@/utils/validators';
import Input from '@/components/Input';
import Button from '@/components/Button';
import toast from 'react-hot-toast';
import { ROUTES } from '@/constants';

const Profile = () => {
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const [passwordForm, setPasswordForm] = useState({
    currentPassword: '',
    newPassword: '',
    confirmPassword: '',
  });
  const [errors, setErrors] = useState({});
  const [touched, setTouched] = useState({});
  const [saving, setSaving] = useState(false);

  const hasPasswordChanges = Object.values(passwordForm).some((v) => v.trim());

  const handlePasswordChange = (e) => {
    const { name, value } = e.target;
    setPasswordForm((prev) => ({ ...prev, [name]: value }));
    setErrors((prev) => ({ ...prev, [name]: '' }));
  };

  const handleBlur = (e) => {
    const { name } = e.target;
    setTouched((prev) => ({ ...prev, [name]: true }));

    let error = '';
    if (name === 'currentPassword') error = validators.required(passwordForm.currentPassword);
    if (name === 'newPassword') error = validators.password(passwordForm.newPassword);
    if (name === 'confirmPassword') error = validators.confirmPassword(passwordForm.confirmPassword, passwordForm.newPassword);
    if (error) setErrors((prev) => ({ ...prev, [name]: error }));
  };

  const handleUpdatePassword = async () => {
    const newErrors = {};
    newErrors.currentPassword = validators.required(passwordForm.currentPassword);
    newErrors.newPassword = validators.password(passwordForm.newPassword);
    newErrors.confirmPassword = validators.confirmPassword(passwordForm.confirmPassword, passwordForm.newPassword);

    const filteredErrors = Object.fromEntries(Object.entries(newErrors).filter(([, v]) => v));
    setErrors(filteredErrors);
    setTouched({ currentPassword: true, newPassword: true, confirmPassword: true });

    if (Object.keys(filteredErrors).length > 0) return;

    setSaving(true);
    try {
      await authService.updatePassword(passwordForm.currentPassword, passwordForm.newPassword);
      toast.success('Password updated successfully');
      setPasswordForm({ currentPassword: '', newPassword: '', confirmPassword: '' });
      setTouched({});
    } catch (err) {
      toast.error(err.message);
    } finally {
      setSaving(false);
    }
  };

  const handleLogout = () => {
    logout();
    toast.success('Logged out successfully');
    navigate(ROUTES.LOGIN, { replace: true });
  };

  const infoRowStyle = {
    backgroundColor: 'var(--bg-hover)',
  };

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-2xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>Profile</h1>
        <p className="text-sm mt-1" style={{ color: 'var(--text-secondary)' }}>Manage your account settings</p>
      </div>

      <div className="card">
        <div className="flex items-center gap-4 mb-6">
          <div className="w-16 h-16 rounded-full bg-[var(--color-accent)]/15 flex items-center justify-center">
            <User className="w-8 h-8 text-[var(--color-accent)]" />
          </div>
          <div>
            <h2 className="text-lg font-semibold" style={{ color: 'var(--text-primary)' }}>
              {user?.name || 'User'}
            </h2>
            <span className="text-xs font-medium text-[var(--color-accent)] bg-[var(--color-accent)]/10 px-2.5 py-0.5 rounded-full">
              {user?.role || 'Viewer'}
            </span>
          </div>
        </div>

        <div className="space-y-4">
          <div className="flex items-center gap-3 p-3 rounded-xl" style={infoRowStyle}>
            <Mail className="w-4 h-4" style={{ color: 'var(--text-muted)' }} />
            <div>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>Email</p>
              <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>{user?.email}</p>
            </div>
          </div>
          <div className="flex items-center gap-3 p-3 rounded-xl" style={infoRowStyle}>
            <Shield className="w-4 h-4" style={{ color: 'var(--text-muted)' }} />
            <div>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>Role</p>
              <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>{user?.role}</p>
            </div>
          </div>
          <div className="flex items-center gap-3 p-3 rounded-xl" style={infoRowStyle}>
            <Calendar className="w-4 h-4" style={{ color: 'var(--text-muted)' }} />
            <div>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>Member since</p>
              <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
                {user?.createdAt ? new Date(user.createdAt).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' }) : 'N/A'}
              </p>
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <h3 className="text-base font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>
          Update Password
        </h3>
        <div className="space-y-4">
          <Input
            label="Current Password"
            name="currentPassword"
            type="password"
            placeholder="Enter current password"
            value={passwordForm.currentPassword}
            onChange={handlePasswordChange}
            onBlur={handleBlur}
            error={errors.currentPassword}
            touched={touched.currentPassword}
          />
          <Input
            label="New Password"
            name="newPassword"
            type="password"
            placeholder="At least 6 characters"
            value={passwordForm.newPassword}
            onChange={handlePasswordChange}
            onBlur={handleBlur}
            error={errors.newPassword}
            touched={touched.newPassword}
          />
          <div className="relative">
            <Input
              label="Confirm New Password"
              name="confirmPassword"
              type="password"
              placeholder="Confirm new password"
              value={passwordForm.confirmPassword}
              onChange={handlePasswordChange}
              onBlur={handleBlur}
              error={errors.confirmPassword}
              touched={touched.confirmPassword}
            />
          </div>
          {hasPasswordChanges && (
            <Button
              onClick={handleUpdatePassword}
              loading={saving}
              size="sm"
              className="mt-2"
            >
              Update Password
            </Button>
          )}
        </div>
      </div>

      <div className="card" style={{ borderColor: 'var(--color-danger)', borderWidth: '1px' }}>
        <h3 className="text-base font-semibold mb-2" style={{ color: 'var(--text-primary)' }}>
          Danger Zone
        </h3>
        <p className="text-sm mb-4" style={{ color: 'var(--text-secondary)' }}>
          Logging out will clear your session and redirect to the login page.
        </p>
        <Button variant="danger" onClick={handleLogout} size="sm">
          <LogOut className="w-4 h-4" />
          Logout
        </Button>
      </div>
    </div>
  );
};

export default Profile;
