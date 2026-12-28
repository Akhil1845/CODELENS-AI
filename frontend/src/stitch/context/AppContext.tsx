import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  AsyncHealthState,
  AuthTabMode,
  ProjectItem,
  ServiceHealthItem,
  ThemeMode,
  UserProfile,
} from '../types';
import { STATIC_SERVICES } from '../constants/product';
import {
  ApiError,
  checkHealth,
  createProject,
  fetchCurrentUser,
  fetchProjects,
  getAuthToken,
  logoutRequest,
} from '../services/api';

interface AppContextValue {
  user: UserProfile | null;
  authLoading: boolean;
  setUser: (user: UserProfile | null) => void;
  accountMenuOpen: boolean;
  setAccountMenuOpen: (open: boolean) => void;
  authDialogOpen: boolean;
  setAuthDialogOpen: (open: boolean) => void;
  authTab: AuthTabMode;
  setAuthTab: (tab: AuthTabMode) => void;
  openSignInDialog: (tab?: AuthTabMode) => void;
  signOut: () => Promise<void>;

  projects: ProjectItem[];
  projectsLoading: boolean;
  projectsError: string | null;
  refreshProjects: () => Promise<void>;
  importProject: (input: {
    name: string;
    source: string;
    language?: string;
    sourceType?: 'github_url' | 'local_directory' | 'zip_upload';
    branch?: string;
    zipFile?: File;
  }) => Promise<ProjectItem>;

  theme: ThemeMode;
  toggleTheme: () => void;

  healthState: AsyncHealthState;
  healthServices: ServiceHealthItem[];
  healthError: string | null;
  refreshHealth: () => Promise<void>;

  searchOpen: boolean;
  setSearchOpen: (open: boolean) => void;
  importOpen: boolean;
  setImportOpen: (open: boolean) => void;
  mobileNavOpen: boolean;
  setMobileNavOpen: (open: boolean) => void;
}

const AppContext = createContext<AppContextValue | undefined>(undefined);

const initialServices: ServiceHealthItem[] = STATIC_SERVICES.map((svc) => ({
  id: svc.id,
  name: svc.name,
  status: 'Checking',
}));

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [authDialogOpen, setAuthDialogOpen] = useState(false);
  const [authTab, setAuthTab] = useState<AuthTabMode>('signin');

  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [projectsError, setProjectsError] = useState<string | null>(null);

  const [authLoading, setAuthLoading] = useState<boolean>(() => Boolean(getAuthToken()));
  const [healthState, setHealthState] = useState<AsyncHealthState>('loading');
  const [healthServices, setHealthServices] = useState<ServiceHealthItem[]>(initialServices);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [searchOpen, setSearchOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [theme, setTheme] = useState<ThemeMode>(() => {
    try {
      return localStorage.getItem('codelens_theme') === 'dark' ? 'dark' : 'light';
    } catch {
      return 'light';
    }
  });

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
    try {
      localStorage.setItem('codelens_theme', theme);
    } catch {
      // Ignore storage errors
    }
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === 'light' ? 'dark' : 'light'));
  }, []);

  const refreshHealth = useCallback(async () => {
    setHealthState('loading');
    setHealthError(null);
    setHealthServices(
      STATIC_SERVICES.map((svc) => ({
        id: svc.id,
        name: svc.name,
        status: 'Checking',
      }))
    );
    const result = await checkHealth();
    setHealthState(result.state);
    setHealthServices(result.services);
    setHealthError(result.error);
  }, []);

  const refreshProjects = useCallback(async () => {
    if (!getAuthToken()) {
      setProjects([]);
      setProjectsError(null);
      setProjectsLoading(false);
      return;
    }
    setProjectsLoading(true);
    setProjectsError(null);
    try {
      const list = await fetchProjects();
      setProjects(list);
    } catch (err) {
      setProjects([]);
      if (err instanceof ApiError && err.kind === 'unauthorized') {
        setProjectsError(null);
      } else {
        setProjectsError(err instanceof Error ? err.message : "Can't reach server");
      }
    } finally {
      setProjectsLoading(false);
    }
  }, []);

  const importProject = useCallback(
    async (input: {
      name: string;
      source: string;
      language?: string;
      sourceType?: 'github_url' | 'local_directory' | 'zip_upload';
      branch?: string;
      zipFile?: File;
    }) => {
      const created = await createProject(input);
      setProjects((prev) => [created, ...prev]);
      return created;
    },
    []
  );

  useEffect(() => {
    void refreshHealth();
    void (async () => {
      try {
        const currentUser = await fetchCurrentUser();
        if (currentUser) {
          setUser(currentUser);
        }
      } catch {
        // Ignore session hydration failure when backend is unreachable
      } finally {
        setAuthLoading(false);
        await refreshProjects();
      }
    })();
  }, [refreshHealth, refreshProjects]);

  useEffect(() => {
    if (user) {
      void refreshProjects();
    }
  }, [user, refreshProjects]);

  const openSignInDialog = useCallback((tab: AuthTabMode = 'signin') => {
    setAuthTab(tab);
    setAuthDialogOpen(true);
  }, []);

  const signOut = useCallback(async () => {
    await logoutRequest();
    setUser(null);
    setProjects([]);
    setAccountMenuOpen(false);
  }, []);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      } else if (e.key === 'Escape') {
        if (searchOpen) {
          setSearchOpen(false);
        } else if (importOpen) {
          setImportOpen(false);
        } else if (authDialogOpen) {
          setAuthDialogOpen(false);
        } else if (accountMenuOpen) {
          setAccountMenuOpen(false);
        } else if (mobileNavOpen) {
          setMobileNavOpen(false);
        }
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [searchOpen, importOpen, authDialogOpen, accountMenuOpen, mobileNavOpen]);

  return (
    <AppContext.Provider
      value={{
        user,
        authLoading,
        setUser,
        accountMenuOpen,
        setAccountMenuOpen,
        authDialogOpen,
        setAuthDialogOpen,
        authTab,
        setAuthTab,
        openSignInDialog,
        signOut,
        projects,
        projectsLoading,
        projectsError,
        refreshProjects,
        importProject,
        healthState,
        healthServices,
        healthError,
        refreshHealth,
        searchOpen,
        setSearchOpen,
        importOpen,
        setImportOpen,
        mobileNavOpen,
        setMobileNavOpen,
        theme,
        toggleTheme,
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) {
    throw new Error('useApp must be used within AppProvider');
  }
  return ctx;
}
