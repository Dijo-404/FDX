import LogsTable from "../../components/LogsTable";
import { usePlatform } from "../../context/PlatformContext";
export default function SuperAdminLogs() {
  const { logs, logTotal } = usePlatform();
  return (
    <LogsTable
      logs={logs}
      total={logTotal}
      title="Audit logs"
      subtitle="Platform-wide security, retention and administrative activity."
    />
  );
}
