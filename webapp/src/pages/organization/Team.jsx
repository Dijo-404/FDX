import { formatDateTime } from "../../lib/formatDate";
import SearchField from "../../components/SearchField";
import useListQuery from "../../hooks/useListQuery";
import PaginatedRegion from "../../components/PaginatedRegion";
import useAsyncAction from "../../hooks/useAsyncAction";
import { useMemo, useState } from "react";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import Modal from "../../components/Modal";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";

export default function Team() {
  const action = useAsyncAction();
  const { team, inviteStaff } = usePlatform();
  const [open, setOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [query, setQuery] = useListQuery("search", "");
  const [form, setForm] = useState({ name: "", email: "" });
  const visible = useMemo(
    () =>
      team.filter((member) =>
        `${member.name} ${member.email}`
          .toLowerCase()
          .includes(query.toLowerCase()),
      ),
    [query, team],
  );
  const teamTable = usePagination(visible, "Team member records");
  async function submit(event) {
    event.preventDefault();
    await action.run(async () => {
      const invited = await inviteStaff(form);
      setNotice(
        invited.developmentInviteUrl
          ? `Staff invited. Development link: ${invited.developmentInviteUrl}`
          : `Invitation sent to ${invited.email}`,
      );
      setForm({ name: "", email: "" });
      setOpen(false);
    });
  }
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Access management</p>
          <h1>Team</h1>
          <p>
            Invite operational staff without granting policy, approval, or
            delivery permissions.
          </p>
        </div>
        <button className="btn primary" onClick={() => setOpen(true)}>
          <Icon name="plus" size={16} /> Invite staff
        </button>
      </div>
      {notice ? (
        <div className="notice success" role="status">
          <Icon name="check" size={16} />
          {notice}
        </div>
      ) : null}
      <div className="toolbar">
        <SearchField
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
          }}
          label="Search team"
          placeholder="Search team"
        />
        <span className="result-count">{visible.length} members</span>
      </div>
      <PaginatedRegion className="card table-wrap" pagination={teamTable}>
        <table>
          <thead>
            <tr>
              <th>Member</th>
              <th>Role</th>
              <th>Status</th>
              <th>Invitation</th>
              <th>Last active</th>
            </tr>
          </thead>
          <tbody>
            {teamTable.rows.map((member) => (
              <tr key={member.id}>
                <td>
                  <div className="table-identity">
                    <span className="person-avatar">
                      {member.name
                        .split(" ")
                        .map((part) => part[0])
                        .slice(0, 2)
                        .join("")}
                    </span>
                    <div>
                      <strong>{member.name}</strong>
                      <span>{member.email}</span>
                    </div>
                  </div>
                </td>
                <td>
                  {member.role === "org_admin" ? "Organization Admin" : "Staff"}
                </td>
                <td>
                  <Badge status={member.status} />
                </td>
                <td>
                  <Badge status={member.invite} />
                </td>
                <td>
                  {member.lastActive ? formatDateTime(member.lastActive) : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </PaginatedRegion>
      <Modal
        open={open}
        busy={action.pending}
        onClose={() => {
          setOpen(false);
          action.clearError();
        }}
        title="Invite operations staff"
        description="Staff can upload participants and event photos but cannot change policy, approve matches, delete events, or send galleries."
        footer={
          <>
            <button
              className="btn"
              disabled={action.pending}
              onClick={() => setOpen(false)}
            >
              Cancel
            </button>
            <button
              className="btn primary"
              disabled={action.pending}
              form="staff-form"
            >
              {action.pending ? "Sending…" : "Send invitation"}
            </button>
          </>
        }
      >
        {action.error ? (
          <p className="notice error" role="alert">
            {action.error}
          </p>
        ) : null}
        <form id="staff-form" className="form-grid single" onSubmit={submit}>
          <div className="field">
            <label htmlFor="team-field-1">Full name</label>
            <input
              id="team-field-1"
              required
              value={form.name}
              onChange={(event) =>
                setForm({ ...form, name: event.target.value })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="team-field-2">Email</label>
            <input
              id="team-field-2"
              required
              type="email"
              value={form.email}
              onChange={(event) =>
                setForm({ ...form, email: event.target.value })
              }
            />
          </div>
        </form>
      </Modal>
    </div>
  );
}
