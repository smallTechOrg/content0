// The app shell: navigation (a menu button below 768 px), the brand switcher, the notifications bell and the
// identity line.
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";

import { sessionRecheckDue } from "../api/client";
import { NotificationsBell } from "../features/review/NotificationsBell";
import { ErrorNote, Spinner } from "../ui";
import { useBrands, useSession } from "./session";

type NavItem = { key: string; label: string; to: string };

const LLM_BANNER =
  "The AI model is not set up, so nothing can be written or imported yet. Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL in .env and restart.";

/** What people do every day; the rest sits under "More". While making posts with the agent is switched off (A233),
 * the product is what went out and what goes out next (A239): the Calendar, adding posts and the connections. */
function navItems(brandId: string | null, create: boolean): { primary: NavItem[]; more: NavItem[] } {
  const calendar = { key: "calendar", label: "Calendar", to: "/calendar" };
  const add = { key: "add", label: "Add posts", to: "/add" };
  const review = { key: "review", label: "Review", to: "/review" };
  const library = { key: "library", label: "Library", to: "/library" };
  const brand = { key: "brand", label: "Brand", to: brandId ? `/brands/${brandId}` : "/setup" };
  const properties = { key: "properties", label: "Properties", to: "/properties" };
  const performance = { key: "performance", label: "Performance", to: "/performance" };
  const connections = { key: "connections", label: "Connections", to: "/connections" };
  if (!create) return { primary: [calendar, add, connections], more: [review, library, performance, properties, brand] };
  return {
    primary: [calendar, add, { key: "create", label: "Create", to: "/create" }, review, library, brand],
    more: [properties, performance, connections],
  };
}

const LINK = "block rounded-md px-3 py-2 text-sm font-medium";

function NavItemLink({ item, onNavigate }: { item: NavItem; onNavigate: () => void }) {
  return (
    <NavLink
      to={item.to}
      data-testid={`nav-${item.key}`}
      onClick={onNavigate}
      className={({ isActive }) => `${LINK} ${isActive ? "bg-indigo-50 text-indigo-700" : "text-slate-700 hover:bg-slate-100"}`}
    >
      {item.label}
    </NavLink>
  );
}

function Navigation({ items, onNavigate }: { items: { primary: NavItem[]; more: NavItem[] }; onNavigate: () => void }) {
  const location = useLocation();
  const inMore = items.more.some((item) => location.pathname.startsWith(item.to));
  const [open, setOpen] = useState(inMore);
  useEffect(() => {
    if (inMore) setOpen(true);
  }, [inMore]);
  return (
    <nav aria-label="Main" className="flex flex-col gap-1">
      {items.primary.map((item) => (
        <NavItemLink key={item.key} item={item} onNavigate={onNavigate} />
      ))}
      <button
        type="button"
        data-testid="nav-more"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className={`${LINK} mt-2 flex items-center justify-between text-left text-slate-500 hover:bg-slate-100`}
      >
        More <span aria-hidden="true">{open ? "▾" : "▸"}</span>
      </button>
      {open ? (
        <div data-testid="nav-more-items" className="flex flex-col gap-1 pl-2">
          {items.more.map((item) => (
            <NavItemLink key={item.key} item={item} onNavigate={onNavigate} />
          ))}
        </div>
      ) : null}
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
    <div className="flex min-w-0 items-center gap-3">
      <p data-testid="identity-line" className="min-w-0 truncate text-xs text-slate-600">
        {session.user.name || session.user.email} · {session.tenant} · {session.role}
      </p>
      <a href="/auth/logout" data-testid="sign-out" className="shrink-0 text-xs font-medium text-indigo-700 hover:underline">
        Sign out
      </a>
    </div>
  );
}

export function Shell() {
  const { session, loading, error, refetch } = useSession();
  const { current } = useBrands();
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const items = navItems(current?.id ?? null, Boolean(session?.capabilities.create));

  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);

  // A role re-check with Zer0 is due (the API said so): the next navigation is a full page load, which the server
  // turns into a silent sign-in and brings back here. Never on the first render, never mid-screen.
  const firstPath = useRef(true);
  useEffect(() => {
    if (firstPath.current) {
      firstPath.current = false;
      return;
    }
    if (sessionRecheckDue()) window.location.assign(`${location.pathname}${location.search}`);
  }, [location.pathname, location.search]);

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
            <div className="ml-auto flex min-w-0 items-center gap-3">
              {session ? <NotificationsBell /> : null}
              <IdentityLine />
            </div>
          </div>
          {menuOpen ? (
            <div id="mobile-nav" data-testid="mobile-nav" className="border-t border-slate-200 bg-white p-3 md:hidden">
              <Navigation items={items} onNavigate={() => setMenuOpen(false)} />
            </div>
          ) : null}
        </header>

        {session && session.capabilities.create && !session.llm_configured ? (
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
