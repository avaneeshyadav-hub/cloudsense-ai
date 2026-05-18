import { useState } from 'react';
import { PROVIDER_CONFIG } from '@/constants';
import { useApp } from '@/context/AppContext';
import ProviderCard from '@/components/ProviderCard';
import ConfigForm from '@/components/ConfigForm';
import Modal from '@/components/Modal';
import Skeleton from '@/components/Skeleton';

const Configuration = () => {
  const { isProviderConfigured, configLoading } = useApp();
  const [modalProvider, setModalProvider] = useState(null);

  const handleCardClick = (provider) => {
    setModalProvider(provider);
  };

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-5xl mx-auto">
      <div className="mb-8">
        <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>
          Configuration
        </h1>
        <p className="text-sm mt-1" style={{ color: 'var(--text-secondary)' }}>
          Manage your cloud provider credentials and integrations
        </p>
      </div>

      {configLoading ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-6">
          {[...Array(3)].map((_, i) => (
            <Skeleton key={i} className="h-48" />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-6">
          {Object.entries(PROVIDER_CONFIG).map(([key, config]) => (
            <ProviderCard
              key={key}
              provider={key}
              config={config}
              isConfigured={isProviderConfigured(key)}
              onClick={handleCardClick}
            />
          ))}
        </div>
      )}

      <Modal
        isOpen={!!modalProvider}
        onClose={() => setModalProvider(null)}
        title={`${PROVIDER_CONFIG[modalProvider]?.shortName || ''} Configuration`}
        maxWidth={modalProvider === 'gcp' ? 'max-w-2xl' : 'max-w-md'}
      >
        {modalProvider && (
          <ConfigForm
            provider={modalProvider}
            onClose={() => setModalProvider(null)}
          />
        )}
      </Modal>
    </div>
  );
};

export default Configuration;
