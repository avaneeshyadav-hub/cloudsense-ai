import { memo } from 'react';
import { Outlet } from 'react-router-dom';
import { Menu } from 'lucide-react';
import Sidebar from './Sidebar';
import { useApp } from '@/context/AppContext';
import BrandName from '@/components/BrandName';

const MainLayout = () => {
  const { toggleSidebar } = useApp();

  return (
    <div className="flex h-screen overflow-hidden" style={{ backgroundColor: 'var(--bg-page)' }}>
      <Sidebar />

      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <header
          className="lg:hidden flex items-center gap-3 px-4 py-3 border-b"
          style={{
            backgroundColor: 'var(--bg-card)',
            borderColor: 'var(--border-light)',
          }}
        >
          <button
            onClick={toggleSidebar}
            className="p-2 rounded-xl transition-colors"
            style={{ color: 'var(--text-secondary)' }}
            aria-label="Toggle sidebar"
          >
            <Menu className="w-5 h-5" />
          </button>
          <BrandName className="text-sm" />
        </header>

        <main className="flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
};

export default memo(MainLayout);
