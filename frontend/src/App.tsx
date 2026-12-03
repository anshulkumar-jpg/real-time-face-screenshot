import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { ProtectedRoute } from "./routes/ProtectedRoute";
import Cameras from "./pages/Cameras";
import Dashboard from "./pages/Dashboard";
import LiveCamera from "./pages/LiveCamera";
import Login from "./pages/Login";
import Settings from "./pages/Settings";
import Snapshots from "./pages/Snapshots";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<ProtectedRoute />}>
        <Route element={<Layout />}>
          <Route index element={<Dashboard />} />
          <Route path="cameras" element={<Cameras />} />
          <Route path="live" element={<LiveCamera />} />
          <Route path="live/:cameraId" element={<LiveCamera />} />
          <Route path="snapshots" element={<Snapshots />} />
          <Route path="settings" element={<Settings />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
