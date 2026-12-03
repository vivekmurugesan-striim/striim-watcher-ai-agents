import { NavLink, Outlet } from "react-router-dom";

const NAV_ITEMS = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/agents", label: "Agents" },
  { to: "/pipelines", label: "Pipelines" },
  { to: "/resources", label: "Resources" },
  { to: "/connectors", label: "Connectors" },
  { to: "/findings", label: "Findings" },
  { to: "/chat", label: "Chat" },
  { to: "/settings/data-sources", label: "Settings" },
];

export default function AppShell() {
  return (
    <div className="flex min-h-screen">
      <aside className="w-56 shrink-0 border-r border-slate-200 bg-white px-3 py-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-6 flex items-center gap-2 px-2">
          <span className="h-2.5 w-2.5 rounded-sm bg-accent" />
          <span className="text-sm font-semibold">StriimWatcher Agents</span>
        </div>
        <nav className="flex flex-col gap-1">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `rounded-lg px-3 py-2 text-sm ${
                  isActive
                    ? "bg-slate-100 font-semibold text-slate-900 dark:bg-slate-800 dark:text-slate-50"
                    : "text-slate-600 hover:bg-slate-50 dark:text-slate-400 dark:hover:bg-slate-800/60"
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="min-w-0 flex-1 px-6 py-6 md:px-10">
        <Outlet />
      </main>
    </div>
  );
}
