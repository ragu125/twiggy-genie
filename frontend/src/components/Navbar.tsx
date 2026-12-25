import React from 'react';
import { NavLink } from 'react-router-dom';
import {
  Compass,
  LogOut,
  Moon,
  Package,
  Plug,
  ShoppingBag,
  Sparkles,
  Sun,
  User as UserIcon,
  Users,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useCart } from '../context/CartContext';
import { useTheme } from '../context/ThemeContext';

const NAV_ITEMS = [
  { to: '/', label: 'Explore', icon: Compass },
  { to: '/genie', label: 'Genie AI', icon: Sparkles },
  { to: '/groups', label: 'Groups', icon: Users },
  { to: '/orders', label: 'Orders', icon: Package },
  { to: '/mcp-connect', label: 'MCP', icon: Plug },
  { to: '/profile', label: 'Profile', icon: UserIcon },
];

export const Navbar: React.FC = () => {
  const { user, logout } = useAuth();
  const { itemCount, setDrawerOpen } = useCart();
  const { theme, toggleTheme } = useTheme();

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-zinc-200/80 bg-white/90 backdrop-blur-md dark:border-zinc-800/80 dark:bg-[#0F1115]/90">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-2 px-3 sm:px-5 lg:gap-4 lg:px-6">
          <NavLink to="/" className="flex shrink-0 items-center gap-2 whitespace-nowrap">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-amber-500 text-white shadow-soft">
              <Sparkles className="h-5 w-5" />
            </div>
            <div className="leading-tight">
              <span className="text-base font-extrabold tracking-tight text-zinc-900 lg:text-lg dark:text-white">
                Twiggy <span className="text-brand-500">Genie</span>
              </span>
              <span className="hidden text-[10px] font-semibold uppercase tracking-widest text-zinc-400 lg:block">
                AI Food Commerce
              </span>
            </div>
          </NavLink>

          <nav className="hidden items-center gap-0.5 lg:flex lg:gap-1">
            {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                end={to === '/'}
                className={({ isActive }) =>
                  `inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-xl px-2 py-2 text-xs font-semibold transition lg:gap-2 lg:px-3 lg:text-sm ${
                    isActive
                      ? 'bg-orange-50 text-brand-600 dark:bg-brand-950/50 dark:text-brand-400'
                      : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                {label}
              </NavLink>
            ))}
          </nav>

          <div className="flex shrink-0 items-center gap-1.5 lg:gap-2">
            {user?.profile && (
              <span className="hidden rounded-full bg-orange-50 px-2.5 py-1 text-[11px] font-semibold text-brand-700 lg:inline-flex dark:bg-brand-950/50 dark:text-brand-300">
                {user.profile.city} · {user.profile.diet}
              </span>
            )}

            <button
              type="button"
              onClick={toggleTheme}
              className="rounded-xl p-2 text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
              aria-label="Toggle dark mode"
            >
              {theme === 'dark' ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
            </button>

            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              className="relative inline-flex items-center gap-2 rounded-xl bg-brand-500 px-3 py-2 text-sm font-bold text-white shadow-sm transition hover:bg-brand-600"
              aria-label="Open cart"
            >
              <ShoppingBag className="h-4 w-4" />
              <span className="hidden lg:inline">Cart</span>
              {itemCount > 0 && (
                <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-white px-1 text-[11px] font-extrabold text-brand-600">
                  {itemCount}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={logout}
              className="rounded-xl p-2 text-zinc-500 hover:bg-rose-50 hover:text-rose-600 dark:text-zinc-400 dark:hover:bg-rose-950/40"
              title="Sign out"
              aria-label="Sign out"
            >
              <LogOut className="h-5 w-5" />
            </button>
          </div>
        </div>
      </header>

      {/* Mobile & tablet bottom nav */}
      <nav className="fixed bottom-0 left-0 right-0 z-30 flex items-center justify-around border-t border-zinc-200 bg-white/95 px-1 py-2 backdrop-blur-md lg:hidden dark:border-zinc-800 dark:bg-[#0F1115]/95">
        {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            className={({ isActive }) =>
              `flex flex-col items-center gap-0.5 px-2 py-1 text-[10px] font-semibold ${
                isActive ? 'text-brand-600 dark:text-brand-400' : 'text-zinc-500 dark:text-zinc-400'
              }`
            }
          >
            <Icon className="h-5 w-5" />
            {label}
          </NavLink>
        ))}
      </nav>
    </>
  );
};
