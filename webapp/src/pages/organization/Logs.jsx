import LogsTable from "../../components/LogsTable";
import { usePlatform } from "../../context/PlatformContext";
export default function OrganizationLogs() {
  const { logs, logTotal } = usePlatform();
  return (
    <LogsTable
      logs={logs}
      total={logTotal}
      title="Audit logs"
      subtitle="Tenant-isolated upload, processing, matching and delivery activity."
    />
  );
}
