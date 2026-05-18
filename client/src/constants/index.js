export const CLOUD_PROVIDERS = {
  AWS: 'aws',
  AZURE: 'azure',
  GCP: 'gcp',
};

export const PROVIDER_CONFIG = {
  [CLOUD_PROVIDERS.AWS]: {
    name: 'Amazon Web Services',
    shortName: 'AWS',
    enabled: true,
    color: '#FF9900',
    fields: [
      { key: 'externalId', label: 'External ID', type: 'readonly-copy', placeholder: '' },
      { key: 'roleArn', label: 'Role ARN', type: 'text', placeholder: 'arn:aws:iam::123456789012:role/CloudSenseRole' },
    ],
  },
  [CLOUD_PROVIDERS.AZURE]: {
    name: 'Microsoft Azure',
    shortName: 'Azure',
    enabled: true,
    color: '#0078D4',
    fields: [
      { key: 'tenantId', label: 'Tenant ID', type: 'text', placeholder: 'Enter your Azure Tenant ID' },
      { key: 'clientId', label: 'Client ID', type: 'text', placeholder: 'Enter your Azure Client ID (Application ID)' },
      { key: 'clientSecret', label: 'Client Secret', type: 'password', placeholder: 'Enter your Azure Client Secret' },
      {
        key: 'subscriptionId',
        label: 'Subscription ID (optional)',
        type: 'text',
        optional: true,
        placeholder: 'Leave blank to auto-discover every subscription',
        help: 'Leave empty and CloudSense will enumerate every subscription the Service Principal has Reader access to. Provide a single subscription GUID to restrict collection to that scope.',
      },
    ],
  },
  [CLOUD_PROVIDERS.GCP]: {
    name: 'Google Cloud Platform',
    shortName: 'GCP',
    enabled: true,
    color: '#4285F4',
    fields: [
      {
        key: 'serviceAccountJson',
        label: 'Service Account JSON',
        type: 'textarea',
        rows: 10,
        placeholder: '{\n  "type": "service_account",\n  "project_id": "my-project",\n  "private_key_id": "...",\n  "private_key": "-----BEGIN PRIVATE KEY-----\\n...\\n-----END PRIVATE KEY-----\\n",\n  "client_email": "svc-account@my-project.iam.gserviceaccount.com",\n  ...\n}',
      },
    ],
  },
};

export const ROUTES = {
  LOGIN: '/login',
  SIGNUP: '/signup',
  CHAT: '/chat',
  CONFIGURATION: '/configuration',
  DASHBOARD: '/dashboard',
  DASHBOARD_AWS: '/dashboard/aws',
  DASHBOARD_GCP: '/dashboard/gcp',
  DASHBOARD_AZURE: '/dashboard/azure',
  PROFILE: '/profile',
  SECURITY_ANALYSIS: '/security-analysis',
};

export const AUTH_STORAGE_KEY = 'cloudsense_auth';

const AWS_REGIONS = [
  { value: 'ap-south-1', label: 'Asia Pacific (Mumbai)' },
  { value: 'us-east-1', label: 'US East (N. Virginia)' },
  { value: 'us-east-2', label: 'US East (Ohio)' },
  { value: 'us-west-1', label: 'US West (N. California)' },
  { value: 'us-west-2', label: 'US West (Oregon)' },
  { value: 'ap-southeast-1', label: 'Asia Pacific (Singapore)' },
  { value: 'ap-southeast-2', label: 'Asia Pacific (Sydney)' },
  { value: 'ap-northeast-1', label: 'Asia Pacific (Tokyo)' },
  { value: 'eu-west-1', label: 'EU (Ireland)' },
  { value: 'eu-central-1', label: 'EU (Frankfurt)' },
  { value: 'eu-west-2', label: 'EU (London)' },
  { value: 'sa-east-1', label: 'South America (São Paulo)' },
  { value: 'ca-central-1', label: 'Canada (Central)' },
  { value: 'me-south-1', label: 'Middle East (Bahrain)' },
  { value: 'af-south-1', label: 'Africa (Cape Town)' },
];

const AZURE_REGIONS = [
  { value: 'eastus',        label: 'East US' },
  { value: 'eastus2',       label: 'East US 2' },
  { value: 'westus2',       label: 'West US 2' },
  { value: 'westeurope',    label: 'West Europe' },
  { value: 'northeurope',   label: 'North Europe' },
  { value: 'southeastasia', label: 'Southeast Asia' },
  { value: 'australiaeast', label: 'Australia East' },
  { value: 'centralindia',  label: 'Central India' },
];

const GCP_REGIONS = [
  { value: 'asia-south1', label: 'Mumbai (asia-south1)' },
  { value: 'asia-south2', label: 'Delhi (asia-south2)' },
  { value: 'us-central1', label: 'Iowa (us-central1)' },
  { value: 'us-east1', label: 'South Carolina (us-east1)' },
  { value: 'us-east4', label: 'N. Virginia (us-east4)' },
  { value: 'us-west1', label: 'Oregon (us-west1)' },
  { value: 'us-west2', label: 'Los Angeles (us-west2)' },
  { value: 'europe-west1', label: 'Belgium (europe-west1)' },
  { value: 'europe-west2', label: 'London (europe-west2)' },
  { value: 'europe-west3', label: 'Frankfurt (europe-west3)' },
  { value: 'asia-southeast1', label: 'Singapore (asia-southeast1)' },
  { value: 'asia-northeast1', label: 'Tokyo (asia-northeast1)' },
];

export const PROVIDER_DASHBOARD_OPTIONS = {
  [CLOUD_PROVIDERS.AZURE]: {
    defaultService: 'vms',
    defaultRegion: 'eastus',
    service: [
      { value: 'vms',      label: 'Virtual Machines' },
      { value: 'storage',  label: 'Blob Storage',    disabled: true },
      { value: 'sql',      label: 'Azure SQL',        disabled: true },
      { value: 'functions',label: 'Azure Functions',  disabled: true },
    ],
    region: AZURE_REGIONS,
  },
  [CLOUD_PROVIDERS.AWS]: {
    defaultService: 'ec2',
    defaultRegion: 'ap-south-1',
    service: [
      { value: 'ec2', label: 'EC2' },
      { value: 's3', label: 'S3', disabled: true },
      { value: 'rds', label: 'RDS', disabled: true },
      { value: 'lambda', label: 'Lambda', disabled: true },
    ],
    region: AWS_REGIONS,
  },
  [CLOUD_PROVIDERS.GCP]: {
    defaultService: 'gce',
    defaultRegion: 'asia-south1',
    service: [
      { value: 'gce', label: 'Compute Engine (GCE)' },
      { value: 'gcs', label: 'Cloud Storage (GCS)', disabled: true },
      { value: 'cloudsql', label: 'Cloud SQL', disabled: true },
      { value: 'functions', label: 'Cloud Functions', disabled: true },
    ],
    region: GCP_REGIONS,
  },
};

export const DASHBOARD_FILTER_OPTIONS = {
  timeRange: [
    { value: '7d', label: 'Last 7 Days' },
    { value: '30d', label: 'Last 30 Days' },
    { value: '90d', label: 'Last 90 Days' },
  ],
  service: PROVIDER_DASHBOARD_OPTIONS[CLOUD_PROVIDERS.AWS].service,
  region: PROVIDER_DASHBOARD_OPTIONS[CLOUD_PROVIDERS.AWS].region,
};
