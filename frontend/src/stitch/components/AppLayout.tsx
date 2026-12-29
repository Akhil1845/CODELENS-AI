import React, { useEffect, useRef, useState } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import { ChevronsUpDown, LogIn, LogOut, Menu, Moon, PanelLeftClose, Search, Sun, X } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { SearchDialog } from './SearchDialog';
import { ImportProjectDialog } from './ImportProjectDialog';

const navItems = [
  { label: 'Dashboard', to: '/dashboard' },
  { label: 'Project/Audit', to: '/projects' },
  { label: 'Generator', to: '/generator' },
  { label: 'Agents', to: '/agents' },
  { label: 'Organizations', to: '/organizations' },
  { label: 'Vault', to: '/vault' },
  { label: 'Approvals', to: '/approvals' },
  { label: 'Profile', to: '/profile' },
  { label: 'Settings', to: '/settings' },
];

const routeLabelMap: Record<string, string> = {
  '/dashboard': 'Dashboard',
  '/projects': 'Project/Audit',
  '/generator': 'Generator',
  '/agents': 'Agents',
  '/organizations': 'Organizations',
  '/vault': 'Credential Vault',
  '/approvals': 'Approval Gates',
  '/profile': 'Profile',
  '/settings': 'Settings',
};

export function AppLayout({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const currentTitle = routeLabelMap[location.pathname] ?? 'Dashboard';
  const accountContainerRef = useRef<HTMLDivElement>(null);
  const [desktopSidebarOpen, setDesktopSidebarOpen] = useState(true);

  const {
    user,
    accountMenuOpen,
    setAccountMenuOpen,
    openSignInDialog,
    signOut,
    healthState,
    setSearchOpen,
    setImportOpen,
    mobileNavOpen,
    setMobileNavOpen,
    theme,
    toggleTheme,
  } = useApp();

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname, setMobileNavOpen]);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (
        accountMenuOpen &&
        accountContainerRef.current &&
        !accountContainerRef.current.contains(event.target as Node)
      ) {
        setAccountMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [accountMenuOpen, setAccountMenuOpen]);

  const healthMeta =
    healthState === 'healthy'
      ? { dot: 'bg-status-verified', label: 'System healthy' }
      : healthState === 'degraded'
        ? { dot: 'bg-status-warning', label: 'Service degraded' }
        : healthState === 'loading'
          ? { dot: 'bg-status-muted', label: 'Checking status...' }
          : { dot: 'bg-status-error', label: "Can't reach server" };

  const sidebarContent = (
    <div className="flex flex-col justify-between h-full">
      <div>
        <div className="h-12 px-md flex items-center justify-between border-b border-border">
          <Link
            to="/"
            className="font-title text-title-md text-on-surface tracking-tight whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text rounded-sm"
          >
            CodeLens AI
          </Link>
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            aria-label="Close navigation"
            className="lg:hidden w-7 h-7 rounded flex items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-elevated"
          >
            <X className="w-4 h-4" strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>

        <nav className="p-sm flex flex-col gap-xs" aria-label="Primary links">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/dashboard'}
              className={({ isActive }) =>
                isActive
                  ? 'h-8 px-sm rounded flex items-center bg-accent-soft text-accent-text font-label text-label-md border border-border whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text'
                  : 'h-8 px-sm rounded flex items-center text-on-surface-muted hover:text-on-surface hover:bg-surface-elevated font-label text-label-md whitespace-nowrap transition-colors duration-state-change ease-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text'
              }
            >
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>
      </div>

      {/* Account Area + System Health */}
      <div className="p-sm border-t border-border flex flex-col gap-xs relative">
        {!user ? (
          <div>
            <button
              type="button"
              id="open-signin-btn"
              onClick={() => openSignInDialog('signin')}
              className="w-full h-8 px-sm rounded bg-surface border border-border-strong text-on-surface font-label text-label-sm hover:bg-surface-elevated text-left flex items-center justify-between focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
            >
              <span className="whitespace-nowrap">Sign in</span>
              <LogIn
                className="w-4 h-4 text-on-surface-muted shrink-0"
                strokeWidth={1.75}
                aria-hidden="true"
              />
            </button>
          </div>
        ) : (
          <div className="relative" ref={accountContainerRef}>
            <button
              type="button"
              id="account-menu-trigger"
              aria-haspopup="menu"
              aria-expanded={accountMenuOpen}
              onClick={() => setAccountMenuOpen(!accountMenuOpen)}
              className="w-full px-sm py-xs rounded hover:bg-surface-elevated flex items-center justify-between gap-sm text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
            >
              <div className="min-w-0">
                <div className="font-label text-label-sm text-on-surface truncate">
                  {user.name}
                </div>
                {user.role && (
                  <div className="font-body text-body-sm text-on-surface-muted truncate">
                    {user.role}
                  </div>
                )}
              </div>
              <ChevronsUpDown
                className="w-4 h-4 text-on-surface-muted shrink-0"
                strokeWidth={1.75}
                aria-hidden="true"
              />
            </button>

            {accountMenuOpen && (
              <div
                id="account-menu"
                role="menu"
                aria-label="Account actions"
                className="absolute bottom-full left-0 right-0 mb-xs bg-surface border border-border rounded shadow-sm py-xs z-30"
              >
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setAccountMenuOpen(false);
                    setMobileNavOpen(false);
                    navigate('/profile');
                  }}
                  className="w-full h-8 px-sm text-left font-body text-body-sm text-on-surface hover:bg-surface-elevated focus-visible:outline-none focus-visible:bg-surface-elevated whitespace-nowrap"
                >
                  View profile
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => openSignInDialog('signin')}
                  className="w-full h-8 px-sm text-left font-body text-body-sm text-on-surface hover:bg-surface-elevated focus-visible:outline-none focus-visible:bg-surface-elevated whitespace-nowrap"
                >
                  Switch account
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    void signOut().then(() => {
                      setMobileNavOpen(false);
                      navigate('/');
                    });
                  }}
                  className="w-full h-8 px-sm text-left font-body text-body-sm text-on-surface hover:bg-surface-elevated focus-visible:outline-none focus-visible:bg-surface-elevated whitespace-nowrap"
                >
                  Sign out
                </button>
              </div>
            )}
          </div>
        )}

        {user && (
          <button
            type="button"
            onClick={() => {
              void signOut().then(() => {
                setMobileNavOpen(false);
                navigate('/');
              });
            }}
            className="w-full h-8 px-sm rounded flex items-center gap-sm text-on-surface-muted hover:text-status-error-text hover:bg-surface-elevated transition-colors duration-state-change ease-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
          >
            <LogOut className="w-4 h-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span className="font-label text-label-sm whitespace-nowrap">Sign out</span>
          </button>
        )}

        <Link
          to="/settings#settings-health"
          className="h-8 px-sm rounded flex items-center gap-sm text-on-surface-muted hover:text-on-surface hover:bg-surface-elevated transition-colors duration-state-change ease-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
          title="View service health in Settings"
        >
          <span className={`w-2 h-2 rounded-full shrink-0 ${healthMeta.dot}`} aria-hidden="true" />
          <span className="font-body text-body-sm whitespace-nowrap">{healthMeta.label}</span>
        </Link>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen w-full bg-canvas text-on-surface">
      {/* Desktop Slide-Open Sidebar */}
      <aside
        aria-label="Primary navigation"
        className={`hidden lg:flex flex-col min-h-screen bg-sidebar shrink-0 relative z-20 transition-all duration-200 overflow-hidden ${
          desktopSidebarOpen
            ? 'w-[220px] min-w-[220px] border-r border-border'
            : 'w-0 min-w-0 border-r-0'
        }`}
      >
        <div className="w-[220px] h-full flex flex-col justify-between">{sidebarContent}</div>
      </aside>

      {/* Tablet / Mobile Drawer Sidebar */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-40 lg:hidden flex"
          role="dialog"
          aria-modal="true"
          aria-label="Navigation menu"
        >
          <div
            className="fixed inset-0 bg-on-surface/30"
            onClick={() => setMobileNavOpen(false)}
          />
          <aside className="relative z-10 w-[220px] max-w-[80vw] h-full bg-sidebar border-r border-border flex flex-col">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-12 px-md lg:px-lg border-b border-border bg-surface flex items-center justify-between gap-md shrink-0">
          <div className="flex items-center gap-sm min-w-0">
            <button
              type="button"
              onClick={() => setDesktopSidebarOpen((v) => !v)}
              aria-label={desktopSidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
              className="hidden lg:flex w-8 h-8 rounded items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-elevated shrink-0"
            >
              {desktopSidebarOpen ? (
                <PanelLeftClose className="w-[18px] h-[18px]" strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <Menu className="w-[18px] h-[18px]" strokeWidth={1.75} aria-hidden="true" />
              )}
            </button>
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation"
              className="lg:hidden w-8 h-8 rounded flex items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-elevated shrink-0"
            >
              <Menu className="w-[18px] h-[18px]" strokeWidth={1.75} aria-hidden="true" />
            </button>
            <nav aria-label="Breadcrumb" className="flex items-center gap-sm min-w-0">
              <Link
                to="/"
                className="font-body text-body-sm text-on-surface-muted hover:text-on-surface whitespace-nowrap focus-visible:outline-none focus-visible:underline"
              >
                CodeLens AI
              </Link>
              <span className="font-body text-body-sm text-on-surface-muted" aria-hidden="true">
                /
              </span>
              <span className="font-label text-label-md text-on-surface truncate whitespace-nowrap">
                {currentTitle}
              </span>
            </nav>
          </div>

          <div className="flex items-center gap-sm shrink-0">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              className="w-8 h-8 rounded border border-border bg-surface hover:bg-surface-elevated flex items-center justify-center text-on-surface-muted hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
            >
              {theme === 'dark' ? (
                <Sun className="w-4 h-4" strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <Moon className="w-4 h-4" strokeWidth={1.75} aria-hidden="true" />
              )}
            </button>
            <button
              type="button"
              onClick={() => setSearchOpen(true)}
              className="hidden sm:flex items-center w-48 md:w-64 h-8 bg-surface border border-border rounded px-sm hover:border-border-strong text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
            >
              <Search
                className="w-4 h-4 text-on-surface-muted mr-sm shrink-0"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <span className="font-body text-body-sm text-on-surface-muted flex-1 truncate">
                Search projects...
              </span>
              <kbd className="ml-sm px-xs py-0.5 rounded-sm bg-accent-soft border border-border font-mono text-mono-sm text-accent-text shrink-0 whitespace-nowrap">
                Ctrl+K
              </kbd>
            </button>
            <button
              type="button"
              onClick={() => setImportOpen(true)}
              className="inline-flex items-center justify-center h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover shrink-0 whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
            >
              Import project
            </button>
          </div>
        </header>

        <main className="flex-1 p-md lg:p-lg max-w-6xl w-full mx-auto flex flex-col gap-lg">
          {children}
        </main>
      </div>

      {/* Overlays */}
      <SearchDialog />
      <ImportProjectDialog />
    </div>
  );
}
