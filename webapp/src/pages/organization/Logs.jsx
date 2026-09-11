import LogsTable from "../../components/LogsTable";
export default function OrganizationLogs() {
  return (
    <LogsTable
      endpoint="/v2/organization/logs"
      title="Audit logs"
      subtitle="Tenant-isolated upload, processing, matching and delivery activity."
    />
  );
}
