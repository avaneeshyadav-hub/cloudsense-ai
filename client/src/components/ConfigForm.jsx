import { useState, useEffect, useMemo } from 'react';
import { Copy, Check, ChevronDown, ChevronRight } from 'lucide-react';
import { PROVIDER_CONFIG } from '@/constants';
import { configService } from '@/services/configService';
import { useApp } from '@/context/AppContext';
import { validators } from '@/utils/validators';
import Input from '@/components/Input';
import Select from '@/components/Select';
import Button from '@/components/Button';
import toast from 'react-hot-toast';

const CopyInput = ({ label, value }) => {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      toast.error('Failed to copy to clipboard');
    }
  };

  return (
    <div>
      {label && <label className="label">{label}</label>}
      <div className="relative">
        <input
          type="text"
          value={value}
          readOnly
          className="input-field pr-10"
          style={{ backgroundColor: 'var(--bg-hover)', cursor: 'default' }}
        />
        <button
          type="button"
          onClick={handleCopy}
          className="absolute right-3 top-1/2 -translate-y-1/2 transition-colors"
          style={{ color: copied ? 'var(--color-accent)' : 'var(--text-muted)' }}
          aria-label="Copy to clipboard"
        >
          {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
        </button>
      </div>
      <p className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>
        Add this External ID to your IAM role trust policy
      </p>
    </div>
  );
};

const AWS_IAM_POLICY = {
  Version: '2012-10-17',
  Statement: [
    {
      Sid: 'CloudSenseReadOnly',
      Effect: 'Allow',
      Action: [
        'ec2:DescribeRegions',
        'ec2:DescribeInstances',
        'cloudwatch:GetMetricData',
        'cloudwatch:DescribeAlarms',
        'ce:GetCostAndUsage',
        'ce:GetCostForecast',
        'ce:GetDimensionValues',
        'ce:GetCostCategories',
        'ce:GetAnomalies',
      ],
      Resource: '*',
    },
  ],
};

const GCP_REQUIRED_ROLES = [
  { role: 'roles/compute.viewer', purpose: 'List regions, zones and VM instances' },
  { role: 'roles/monitoring.viewer', purpose: 'Read CPU / network / memory metrics' },
  { role: 'roles/monitoring.alertPolicyViewer', purpose: 'Read alerting policies' },
];

const AZURE_REQUIRED_ROLES = [
  { role: 'Reader', purpose: 'List subscriptions, locations, VMs, and metric alert rules' },
  { role: 'Monitoring Reader', purpose: 'Read Azure Monitor platform and guest metrics' },
  { role: 'Cost Management Reader', purpose: 'Query the Cost Management API for per-VM daily costs' },
];

const CollapsibleViewer = ({ title, children }) => {
  const [expanded, setExpanded] = useState(false);
  return (
    <div
      className="rounded-lg overflow-hidden"
      style={{ border: '1px solid var(--border-color)' }}
    >
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex items-center gap-2 w-full px-4 py-3 text-sm font-medium transition-colors"
        style={{
          backgroundColor: 'var(--bg-hover)',
          color: 'var(--text-secondary)',
        }}
      >
        {expanded ? (
          <ChevronDown className="w-4 h-4" />
        ) : (
          <ChevronRight className="w-4 h-4" />
        )}
        {title}
      </button>
      {expanded && (
        <div style={{ backgroundColor: 'var(--bg-primary)' }}>{children}</div>
      )}
    </div>
  );
};

const AWSPolicyViewer = () => {
  const [copied, setCopied] = useState(false);
  const policyText = JSON.stringify(AWS_IAM_POLICY, null, 2);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(policyText);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      toast.error('Failed to copy to clipboard');
    }
  };

  return (
    <CollapsibleViewer title="View required IAM permissions">
      <div
        className="flex items-center justify-between px-4 py-2"
        style={{ borderBottom: '1px solid var(--border-color)' }}
      >
        <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
          Attach this policy to the IAM role
        </span>
        <button
          type="button"
          onClick={handleCopy}
          className="flex items-center gap-1 text-xs px-2 py-1 rounded transition-colors"
          style={{
            color: copied ? 'var(--color-accent)' : 'var(--text-muted)',
            backgroundColor: 'var(--bg-hover)',
          }}
        >
          {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
          {copied ? 'Copied!' : 'Copy Policy'}
        </button>
      </div>
      <pre
        className="px-4 py-3 text-xs overflow-x-auto"
        style={{
          color: 'var(--text-primary)',
          fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
          lineHeight: 1.6,
          maxHeight: '320px',
        }}
      >
        {policyText}
      </pre>
    </CollapsibleViewer>
  );
};

const GCPRolesViewer = () => (
  <CollapsibleViewer title="View required IAM roles">
    <div className="px-4 py-3 space-y-3">
      <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
        Grant the service account these roles on your GCP project. CloudSense
        performs read-only calls against Compute Engine and Cloud Monitoring.
      </p>
      <ul className="space-y-2 text-sm">
        {GCP_REQUIRED_ROLES.map(({ role, purpose }) => (
          <li key={role} className="flex items-start gap-2">
            <code
              className="px-1.5 py-0.5 rounded text-xs"
              style={{
                fontFamily:
                  'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
                backgroundColor: 'var(--bg-hover)',
                color: 'var(--text-primary)',
              }}
            >
              {role}
            </code>
            <span style={{ color: 'var(--text-secondary)' }}>— {purpose}</span>
          </li>
        ))}
      </ul>
      <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
        Paste the service-account JSON key file above. It is encrypted at rest
        and never written to logs.
      </p>
    </div>
  </CollapsibleViewer>
);

const AzureRolesViewer = () => (
  <CollapsibleViewer title="View required Azure roles">
    <div className="px-4 py-3 space-y-3">
      <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
        Grant your Service Principal these built-in roles at subscription
        scope. CloudSense makes read-only calls against Compute, Azure Monitor,
        and Cost Management.
      </p>
      <ul className="space-y-2 text-sm">
        {AZURE_REQUIRED_ROLES.map(({ role, purpose }) => (
          <li key={role} className="flex items-start gap-2">
            <code
              className="px-1.5 py-0.5 rounded text-xs"
              style={{
                fontFamily:
                  'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
                backgroundColor: 'var(--bg-hover)',
                color: 'var(--text-primary)',
              }}
            >
              {role}
            </code>
            <span style={{ color: 'var(--text-secondary)' }}>— {purpose}</span>
          </li>
        ))}
      </ul>
      <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
        Leave the Subscription ID empty to let CloudSense auto-discover every
        subscription the Service Principal can read. The client secret is
        encrypted at rest and never written to logs.
      </p>
    </div>
  </CollapsibleViewer>
);

const ConfigForm = ({ provider, onClose }) => {
  const { configurations, saveConfiguration } = useApp();
  const providerConfig = PROVIDER_CONFIG[provider];
  const existingConfig = configurations[provider];

  const initialValues = useMemo(() => {
    return providerConfig.fields.reduce((acc, field) => {
      if (field.type === 'readonly-copy') {
        acc[field.key] = existingConfig?.external_id || crypto.randomUUID();
      } else {
        acc[field.key] = '';
      }
      return acc;
    }, {});
  }, [providerConfig, existingConfig]);

  const [values, setValues] = useState(initialValues);
  const [errors, setErrors] = useState({});
  const [touched, setTouched] = useState({});
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setValues(initialValues);
    setErrors({});
    setTouched({});
  }, [initialValues]);

  const handleChange = (e) => {
    const { name, value } = e.target;
    setValues((prev) => ({ ...prev, [name]: value }));
    setErrors((prev) => ({ ...prev, [name]: '' }));
  };

  const handleBlur = (e) => {
    const { name, value } = e.target;
    setTouched((prev) => ({ ...prev, [name]: true }));
    const field = providerConfig.fields.find((f) => f.key === name);
    if (field?.optional) {
      setErrors((prev) => ({ ...prev, [name]: '' }));
      return;
    }
    const error = validators.required(value);
    setErrors((prev) => ({ ...prev, [name]: error || '' }));
  };

  const editableFields = providerConfig.fields.filter((f) => f.type !== 'readonly-copy');
  const isValid = editableFields.every((f) => f.optional || values[f.key]?.trim());

  const handleSave = async () => {
    const newTouched = {};
    const newErrors = {};
    editableFields.forEach((f) => {
      newTouched[f.key] = true;
      if (f.optional) return;
      const error = validators.required(values[f.key]);
      if (error) newErrors[f.key] = error;
    });
    setTouched(newTouched);
    setErrors(newErrors);
    if (Object.keys(newErrors).length > 0) return;

    setSaving(true);
    try {
      const result = await configService.saveConfig(provider, values);
      saveConfiguration(provider, {
        ...result.config,
        external_id: result.external_id,
        role_arn: result.role_arn,
      });
      toast.success(`${providerConfig.shortName} configuration saved!`);
      onClose();
    } catch (err) {
      toast.error(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <div
        className="p-3 rounded-xl mb-6 text-sm font-medium"
        style={{
          backgroundColor: `${providerConfig.color}10`,
          color: providerConfig.color,
          borderLeft: `3px solid ${providerConfig.color}`,
        }}
      >
        {existingConfig
          ? `Update your ${providerConfig.name} credentials`
          : `Configure your ${providerConfig.name} credentials`
        }
      </div>

      {existingConfig && (
        <div
          className="p-3 rounded-lg mb-4 text-xs"
          style={{ backgroundColor: 'var(--bg-hover)', color: 'var(--text-secondary)' }}
        >
          This provider is already configured. Enter new values below to update.
        </div>
      )}

      <div className="space-y-4">
        {providerConfig.fields.map((field) => {
          if (field.type === 'readonly-copy') {
            return (
              <CopyInput
                key={field.key}
                label={field.label}
                value={values[field.key] || ''}
              />
            );
          }
          if (field.type === 'select') {
            return (
              <Select
                key={field.key}
                label={field.label}
                name={field.key}
                options={field.options}
                placeholder={field.placeholder}
                value={values[field.key]}
                onChange={handleChange}
                onBlur={handleBlur}
                error={errors[field.key]}
                touched={touched[field.key]}
              />
            );
          }
          return (
            <div key={field.key}>
              <Input
                label={field.label}
                name={field.key}
                type={field.type}
                rows={field.rows}
                placeholder={existingConfig?.role_arn && field.key === 'roleArn'
                  ? existingConfig.role_arn
                  : field.placeholder
                }
                value={values[field.key]}
                onChange={handleChange}
                onBlur={handleBlur}
                error={errors[field.key]}
                touched={touched[field.key]}
              />
              {field.help && (
                <p
                  className="text-xs mt-1"
                  style={{ color: 'var(--text-muted)' }}
                >
                  {field.help}
                </p>
              )}
            </div>
          );
        })}
      </div>

      {provider === 'aws' && (
        <div className="mt-4">
          <AWSPolicyViewer />
        </div>
      )}

      {provider === 'gcp' && (
        <div className="mt-4">
          <GCPRolesViewer />
        </div>
      )}

      {provider === 'azure' && (
        <div className="mt-4">
          <AzureRolesViewer />
        </div>
      )}

      <div className="flex flex-col sm:flex-row gap-3 mt-6">
        <Button
          onClick={handleSave}
          loading={saving}
          disabled={!isValid}
          className="flex-1"
        >
          {existingConfig ? 'Update Configuration' : 'Save Configuration'}
        </Button>
      </div>
    </div>
  );
};

export default ConfigForm;
