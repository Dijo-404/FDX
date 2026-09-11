import { lazy, Suspense } from "react";
import PageState from "./components/PageState";
import { Navigate, Route, Routes } from "react-router-dom";
import ProtectedRoute from "./components/ProtectedRoute";
import DashboardShell from "./components/DashboardShell";
const Login = lazy(() => import("./pages/Login"));

const SuperAdminOverview = lazy(() => import("./pages/superadmin/Overview"));
const Organizations = lazy(() => import("./pages/superadmin/Organizations"));
const OrganizationUsers = lazy(
  () => import("./pages/superadmin/OrganizationUsers"),
);
const SystemHealth = lazy(() => import("./pages/superadmin/SystemHealth"));
const SuperAdminLogs = lazy(() => import("./pages/superadmin/Logs"));

const OrganizationOverview = lazy(
  () => import("./pages/organization/Overview"),
);
const Events = lazy(() => import("./pages/organization/Events"));
const EventDetail = lazy(() => import("./pages/organization/EventDetail"));
const Participants = lazy(() => import("./pages/organization/Participants"));
const Uploads = lazy(() => import("./pages/organization/Uploads"));
const Processing = lazy(() => import("./pages/organization/Processing"));
const Deliveries = lazy(() => import("./pages/organization/Deliveries"));
const OrganizationLogs = lazy(() => import("./pages/organization/Logs"));
const Settings = lazy(() => import("./pages/organization/Settings"));
const Team = lazy(() => import("./pages/organization/Team"));
const AcceptInvite = lazy(() => import("./pages/public/AcceptInvite"));
const Enrollment = lazy(() => import("./pages/public/Enrollment"));
const Gallery = lazy(() => import("./pages/public/Gallery"));
const ForgotPassword = lazy(() => import("./pages/public/ForgotPassword"));
const ResetPassword = lazy(() => import("./pages/public/ResetPassword"));
const CollaboratorOrganizations = lazy(
  () => import("./pages/collaborator/Organizations"),
);
const CollaboratorEvents = lazy(() => import("./pages/collaborator/Events"));

const SUPER_ADMIN_NAV = [
  { to: "/admin", label: "Overview", icon: "dashboard", end: true },
  { to: "/admin/organizations", label: "Organizations", icon: "organization" },
  { to: "/admin/users", label: "Users & collaborators", icon: "users" },
  { to: "/admin/system", label: "System health", icon: "health" },
  { to: "/admin/logs", label: "Audit logs", icon: "logs" },
];

const ORGANIZATION_NAV = [
  { to: "/organization", label: "Overview", icon: "dashboard", end: true },
  { to: "/organization/events", label: "Events", icon: "events" },
  { to: "/organization/uploads", label: "Uploads", icon: "upload" },
  { to: "/organization/participants", label: "Participants", icon: "students" },
  {
    to: "/organization/processing",
    label: "Processing & matches",
    icon: "processing",
  },
  {
    to: "/organization/deliveries",
    label: "Deliveries & email",
    icon: "delivery",
  },
  {
    to: "/organization/team",
    label: "Team",
    icon: "users",
    roles: ["org_admin"],
  },
  { to: "/organization/logs", label: "Audit logs", icon: "logs" },
  {
    to: "/organization/settings",
    label: "Settings",
    icon: "settings",
    roles: ["org_admin"],
  },
];

const COLLABORATOR_NAV = [
  {
    to: "/collaborator",
    label: "Organizations",
    icon: "organization",
    end: true,
  },
  { to: "/collaborator/events", label: "Events", icon: "events" },
];

export default function App() {
  return (
    <Suspense fallback={<PageState loading />}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/accept-invite/:token" element={<AcceptInvite />} />
        <Route path="/enroll/:token" element={<Enrollment />} />
        <Route path="/gallery/:token" element={<Gallery />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password/:token" element={<ResetPassword />} />

        <Route
          path="/admin"
          element={
            <ProtectedRoute role="super_admin">
              <DashboardShell
                navItems={SUPER_ADMIN_NAV}
                roleLabel="Super Admin"
                title="FDX Control Center"
              />
            </ProtectedRoute>
          }
        >
          <Route index element={<SuperAdminOverview />} />
          <Route path="organizations" element={<Organizations />} />
          <Route path="users" element={<OrganizationUsers />} />
          <Route path="system" element={<SystemHealth />} />
          <Route path="logs" element={<SuperAdminLogs />} />
          <Route
            path="colleges"
            element={<Navigate to="/admin/organizations" replace />}
          />
        </Route>

        <Route
          path="/collaborator"
          element={
            <ProtectedRoute role="collaborator">
              <DashboardShell
                navItems={COLLABORATOR_NAV}
                roleLabel="Collaborator"
                title="Collaborator Workspace"
              />
            </ProtectedRoute>
          }
        >
          <Route index element={<CollaboratorOrganizations />} />
          <Route path="events" element={<CollaboratorEvents />} />
        </Route>

        <Route
          path="/organization"
          element={
            <ProtectedRoute roles={["org_admin", "staff"]}>
              <DashboardShell
                navItems={ORGANIZATION_NAV}
                roleLabel="Organization"
                title="Organization Workspace"
              />
            </ProtectedRoute>
          }
        >
          <Route index element={<OrganizationOverview />} />
          <Route path="events" element={<Events />} />
          <Route path="events/:eventId" element={<EventDetail />} />
          <Route path="participants" element={<Participants />} />
          <Route path="uploads" element={<Uploads />} />
          <Route path="processing" element={<Processing />} />
          <Route
            path="matches"
            element={<Navigate to="/organization/processing" replace />}
          />
          <Route path="deliveries" element={<Deliveries />} />
          <Route
            path="emails"
            element={<Navigate to="/organization/deliveries" replace />}
          />
          <Route
            path="team"
            element={
              <ProtectedRoute role="org_admin">
                <Team />
              </ProtectedRoute>
            }
          />
          <Route path="logs" element={<OrganizationLogs />} />
          <Route
            path="settings"
            element={
              <ProtectedRoute role="org_admin">
                <Settings />
              </ProtectedRoute>
            }
          />
        </Route>

        <Route
          path="/college/*"
          element={<Navigate to="/organization" replace />}
        />
        <Route path="/" element={<Navigate to="/login" replace />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </Suspense>
  );
}
