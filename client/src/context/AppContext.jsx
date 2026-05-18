import { createContext, useContext, useState, useCallback, useMemo, useEffect, useRef } from 'react';
import toast from 'react-hot-toast';
import { useAuth } from '@/context/AuthContext';
import { configService } from '@/services/configService';

const AppContext = createContext(null);

export const useApp = () => {
  const context = useContext(AppContext);
  if (!context) {
    throw new Error('useApp must be used within an AppProvider');
  }
  return context;
};

export const AppProvider = ({ children }) => {
  const { user } = useAuth();
  const prevUserIdRef = useRef(user?.id ?? null);

  const [configurations, setConfigurations] = useState({});
  const [configLoading, setConfigLoading] = useState(false);
  const [chatMessages, setChatMessages] = useState([]);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  useEffect(() => {
    const currentUserId = user?.id ?? null;
    const previousUserId = prevUserIdRef.current;

    if (previousUserId !== currentUserId) {
      prevUserIdRef.current = currentUserId;

      setChatMessages([]);
      setConfigurations({});
      setSidebarOpen(false);
    }

    if (!currentUserId) return;

    let cancelled = false;
    setConfigLoading(true);

    (async () => {
      try {
        const items = await configService.getAll();
        if (cancelled) return;
        const configMap = {};
        for (const item of items) {
          configMap[item.provider] = {
            ...item.config,
            external_id: item.external_id,
            role_arn: item.role_arn,
          };
        }
        setConfigurations(configMap);
      } catch (err) {
        if (!cancelled && err?.response?.status !== 401) {
          // 401s are handled globally (redirect to login). For anything else
          // tell the user their configurations could not be loaded instead of
          // silently showing an empty list.
          toast.error('Could not load cloud configurations. Please retry.');
        }
      } finally {
        if (!cancelled) setConfigLoading(false);
      }
    })();

    return () => { cancelled = true; };
  }, [user]);

  const saveConfiguration = useCallback((provider, config) => {
    setConfigurations((prev) => ({ ...prev, [provider]: config }));
  }, []);

  const isProviderConfigured = useCallback(
    (provider) => !!configurations[provider],
    [configurations]
  );

  const addChatMessage = useCallback((message) => {
    setChatMessages((prev) => [...prev, message]);
  }, []);

  const clearChat = useCallback(() => {
    setChatMessages([]);
  }, []);

  const toggleSidebar = useCallback(() => {
    setSidebarOpen((prev) => !prev);
  }, []);

  const value = useMemo(
    () => ({
      configurations,
      configLoading,
      saveConfiguration,
      isProviderConfigured,
      chatMessages,
      addChatMessage,
      clearChat,
      sidebarOpen,
      setSidebarOpen,
      toggleSidebar,
    }),
    [
      configurations,
      configLoading,
      saveConfiguration,
      isProviderConfigured,
      chatMessages,
      addChatMessage,
      clearChat,
      sidebarOpen,
      toggleSidebar,
    ]
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
};
