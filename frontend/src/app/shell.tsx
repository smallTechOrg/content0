// The app shell: navigation (a menu button below 768 px), the brand switcher and the identity line.
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";

import { ErrorNote, Spinner } from "../ui";
import { useBrands, useSession } from "./session";

type NavItem = { key: string; label: string; to: string };

const LLM_BANNER =
  "The LLM gateway is not configured. Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL in .env and restart.";

function navItems(brandId: string | null): NavItem[] {
  return [
    { key: "create", label: "Create", to: "/create" },
    { key: "library", label: "Library", to: "/library" },
    { key: "brand", label: "Brand", to: brandId ? `/brands/${brandId}` : "/setup" },
    { key: "calendar", label: "Calendar", to: "/calendar" },
    { key: "review", label: "Review", to: "/review" },
    { key: "properties", label: "Properties", to: "/properties" },
    { key: "performance", label: "Performance", to: "/performance" },
    { key: "connections", label: "Connections", to: "/connections" },
  ];
}

function Navigation({ items, onNavigate }: { items: NavItem[]; onNavigate: () => void }) {
  return (
    <nav aria-label="Main" className="flex flex-col gap-1">
      {items.map((item) => (
        <NavLink
          key={item.key}
          to={item.to}
          data-testid={`nav-${item.key}`}
          onClick={onNavigate}
          className={({ isActive }) =>
            `rounded-md px-3 py-2 text-sm font-medium ${isActive ? "bg-indigo-50 text-indigo-700" : "text-slate-700 hover:bg-slate-100"}`
          }
        >
          {item.label}
        </NavLink>
      ))}
    </nav>
  );
}

function BrandSwitcher() {
  const { brands, current, setCurrent } = useBrands();
  const navigate = useNavigate();
  return (
    <div className="flex min-w-0 items-center gap-2">
      <label htmlFor="brand-switcher" className="sr-only">
        Brand
      </label>
      <select
        id="brand-switcher"
        data-testid="brand-switcher"
        value={current?.id ?? ""}
        onChange={(event) => {
          if (event.target.value === "__new__") {
            navigate("/setup");
            return;
          }
          setCurrent(event.target.value || null);
        }}
        className="min-w-0 max-w-[11rem] truncate rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm sm:max-w-xs"
      >
        {brands.length === 0 ? <option value="">No brand yet</option> : null}
        {brands.map((brand) => (
          <option key={brand.id} value={brand.id}>
            {brand.name}
          </option>
        ))}
        <option value="__new__">New brand…</option>
      </select>
      <Link to="/setup" data-testid="brand-new" className="hidden shrink-0 text-sm font-medium text-indigo-700 hover:underline sm:inline">
        New brand
      </Link>
    </div>
  );
}

function IdentityLine() {
  const { session } = useSession();
  if (!session) return null;
  if (session.mode === "dev") {
    return (
      <p data-testid="dev-mode-badge" className="rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-900">
        Developer mode · tenant <code className="font-mono">{session.tenant}</code>
      </p>
    );
  }
  return (
    <p data-testid="identity-line" className="min-w-0 truncate text-xs text-slate-600">
      {session.user.name || session.user.email} · {session.tenant} · {session.role}
    </p>
  );
}

export function Shell() {
  const { session, loading, error, refetch } = useSession();
  const { current } = useBrands();
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const items = navItems(current?.id ?? null);

  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);

  return (
    <div className="flex min-h-full flex-col md:flex-row">
      <aside className="hidden w-56 shrink-0 border-r border-slate-200 bg-white p-4 md:block" data-testid="sidebar">
        <Link to="/" className="mb-6 block text-lg font-semibold tracking-tight text-slate-900">
          content0
        </Link>
        <Navigation items={items} onNavigate={() => undefined} />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2 sm:px-6">
            <button
              type="button"
              data-testid="nav-menu-button"
              aria-expanded={menuOpen}
              aria-controls="mobile-nav"
              onClick={() => setMenuOpen((open) => !open)}
              className="rounded-md border border-slate-300 px-2.5 py-1.5 text-sm font-medium text-slate-700 md:hidden"
            >
              Menu
            </button>
            <Link to="/" className="text-base font-semibold text-slate-900 md:hidden">
              content0
            </Link>
            <BrandSwitcher />
            <div className="ml-auto min-w-0">
              <IdentityLine />
            </div>
          </div>
          {menuOpen ? (
            <div id="mobile-nav" data-testid="mobile-nav" className="border-t border-slate-200 bg-white p-3 md:hidden">
              <Navigation items={items} onNavigate={() => setMenuOpen(false)} />
            </div>
          ) : null}
        </header>

        {session && !session.llm_configured ? (
          <p data-testid="llm-banner" role="status" className="border-b border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 sm:px-6">
            {LLM_BANNER}
          </p>
        ) : null}

        <main className="min-w-0 flex-1 px-3 py-5 sm:px-6 sm:py-8">
          {loading ? (
            <p className="flex items-center gap-2 text-sm text-slate-600">
              <Spinner /> Loading…
            </p>
          ) : error ? (
            <ErrorNote error={error} onRetry={() => void refetch()} />
          ) : (
            <Outlet />
          )}
        </main>
      </div>
    </div>
  );
}
