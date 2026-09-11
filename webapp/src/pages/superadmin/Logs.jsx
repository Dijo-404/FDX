import LogsTable from "../../components/LogsTable";
export default function SuperAdminLogs() {
  return (
    <LogsTable
      endpoint="/v2/admin/logs"
      title="Audit logs"
      subtitle="Platform-wide security, retention and administrative activity."
    />
  );
}
