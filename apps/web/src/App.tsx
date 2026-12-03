import { Navigate, Route, Routes } from "react-router-dom";

import AppShell from "./components/layout/AppShell";
import Agents from "./pages/Agents";
import Chat from "./pages/Chat";
import Connectors from "./pages/Connectors";
import Dashboard from "./pages/Dashboard";
import Findings from "./pages/Findings";
import Pipelines from "./pages/Pipelines";
import Resources from "./pages/Resources";
import AiProvidersTab from "./pages/settings/AiProvidersTab";
import DataSourcesTab from "./pages/settings/DataSourcesTab";
import SettingsLayout from "./pages/settings/SettingsLayout";

export default function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Dashboard />} />
        <Route path="agents" element={<Agents />} />
        <Route path="pipelines" element={<Pipelines />} />
        <Route path="resources" element={<Resources />} />
        <Route path="connectors" element={<Connectors />} />
        <Route path="findings" element={<Findings />} />
        <Route path="chat" element={<Chat />} />
        <Route path="chat/:conversationId" element={<Chat />} />
        <Route path="settings" element={<SettingsLayout />}>
          <Route index element={<Navigate to="data-sources" replace />} />
          <Route path="data-sources" element={<DataSourcesTab />} />
          <Route path="ai-providers" element={<AiProvidersTab />} />
        </Route>
      </Route>
    </Routes>
  );
}
