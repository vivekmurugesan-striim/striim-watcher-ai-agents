import { NavLink, Outlet } from "react-router-dom";

export default function SettingsLayout() {
  return (
    <div>
      <h1 className="mb-3 text-xl font-semibold">Settings</h1>
      <div className="mb-5 flex gap-1 border-b border-slate-200 dark:border-slate-800">
        {[
          { to: "/settings/data-sources", label: "Data sources" },
          { to: "/settings/ai-providers", label: "AI providers" },
        ].map((t) => (
          <NavLink
            key={t.to}
            to={t.to}
            className={({ isActive }) =>
              `-mb-px border-b-2 px-3 py-2 text-sm ${
                isActive
                  ? "border-accent font-semibold text-slate-900 dark:text-slate-50"
                  : "border-transparent text-slate-500 dark:text-slate-400"
              }`
            }
          >
            {t.label}
          </NavLink>
        ))}
      </div>
      <Outlet />
    </div>
  );
}
