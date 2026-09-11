import SearchField from "../../components/SearchField";
import useListQuery from "../../hooks/useListQuery";
import PaginatedRegion from "../../components/PaginatedRegion";
import useAsyncAction from "../../hooks/useAsyncAction";
import { useMemo, useState } from "react";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import Modal from "../../components/Modal";
import Select from "../../components/Select";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";

export default function OrganizationUsers() {
  const action = useAsyncAction();
  const { organizations, organizationUsers, addOrganizationUser } =
    usePlatform();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useListQuery("search", "");
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState({
    name: "",
    email: "",
    role: "org_admin",
    organizationId: "",
  });
  const visible = useMemo(
    () =>
      organizationUsers.filter((item) =>
        `${item.name} ${item.email} ${item.organization}`
          .toLowerCase()
          .includes(query.toLowerCase()),
      ),
    [organizationUsers, query],
  );
  const usersTable = usePagination(
    visible,
    "Organization administrator records",
  );
  const selectedOrganizationId =
    form.organizationId || organizations[0]?.id || "";

  async function submit(event) {
    event.preventDefault();
    await action.run(async () => {
      const invited = await addOrganizationUser({
        ...form,
        organizationId:
          form.role === "org_admin" ? selectedOrganizationId : null,
      });
      setNotice(
        invited.developmentInviteUrl
          ? `Invite sent. Development link: ${invited.developmentInviteUrl}`
          : `Invite queued for ${form.email}`,
      );
      setOpen(false);
      setForm({
        name: "",
        email: "",
        role: "org_admin",
        organizationId: organizations[0]?.id ?? "",
      });
    });
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Access management</p>
          <h1>Users and collaborators</h1>
          <p>
            Invite tenant administrators or restricted platform collaborators.
          </p>
        </div>
        <button className="btn primary" onClick={() => setOpen(true)}>
          <Icon name="plus" size={16} /> Invite user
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
          label="Search users or organizations"
          placeholder="Search users or organizations"
        />
        <span className="result-count">{visible.length} users</span>
      </div>
      <PaginatedRegion className="card table-wrap" pagination={usersTable}>
        <table>
          <thead>
            <tr>
              <th>User</th>
              <th>Organization</th>
              <th>Role</th>
              <th>Account</th>
              <th>Invitation</th>
              <th>Last active</th>
            </tr>
          </thead>
          <tbody>
            {usersTable.rows.map((user) => (
              <tr key={user.id}>
                <td>
                  <div className="table-identity">
                    <span className="person-avatar">
                      {user.name
                        .split(" ")
                        .map((part) => part[0])
                        .slice(0, 2)
                        .join("")}
                    </span>
                    <div>
                      <strong>{user.name}</strong>
                      <span>{user.email}</span>
                    </div>
                  </div>
                </td>
                <td>{user.organization || "Platform-wide"}</td>
                <td>
                  {user.role === "collaborator"
                    ? "Collaborator"
                    : user.role === "staff"
                      ? "Staff"
                      : "Organization Admin"}
                </td>
                <td>
                  <Badge status={user.status} />
                </td>
                <td>
                  <Badge status={user.invite} />
                </td>
                <td>{user.lastActive}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!visible.length ? <p className="empty-note">No users found.</p> : null}
      </PaginatedRegion>
      <Modal
        open={open}
        busy={action.pending}
        onClose={() => {
          setOpen(false);
          action.clearError();
        }}
        title="Invite user"
        description="The recipient will receive a secure link to set their password."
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
              form="user-form"
              disabled={
                action.pending ||
                (form.role === "org_admin" && !selectedOrganizationId)
              }
            >
              <Icon name="mail" size={15} /> Send invite
            </button>
          </>
        }
      >
        {action.error ? (
          <p className="notice error" role="alert">
            {action.error}
          </p>
        ) : null}
        <form id="user-form" className="form-grid single" onSubmit={submit}>
          <div className="field">
            <label htmlFor="organizationusers-field-1">Full name</label>
            <input
              id="organizationusers-field-1"
              required
              value={form.name}
              onChange={(event) =>
                setForm({ ...form, name: event.target.value })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="organizationusers-field-2">Email address</label>
            <input
              id="organizationusers-field-2"
              required
              type="email"
              value={form.email}
              onChange={(event) =>
                setForm({ ...form, email: event.target.value })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="organizationusers-select-1">Role</label>
            <Select
              id="organizationusers-select-1"
              value={form.role}
              onValueChange={(value) => setForm({ ...form, role: value })}
              ariaLabel="Role"
              options={[
                { value: "org_admin", label: "Organization Admin" },
                { value: "collaborator", label: "Collaborator" },
              ]}
            />
          </div>
          {form.role === "org_admin" ? (
            <div className="field">
              <label htmlFor="organizationusers-select-2">Organization</label>
              <Select
                id="organizationusers-select-2"
                value={selectedOrganizationId}
                onValueChange={(value) =>
                  setForm({ ...form, organizationId: value })
                }
                disabled={!organizations.length}
                ariaLabel="Organization"
                options={organizations.map((item) => ({
                  value: item.id,
                  label: item.name,
                }))}
              />
            </div>
          ) : null}
          <div className="permission-note">
            <strong>
              {form.role === "collaborator"
                ? "Restricted Collaborator"
                : "Organization Admin"}
            </strong>
            {form.role === "collaborator" ? (
              <p>
                Can create organizations and events. Cannot access participants,
                uploads, photos, faces, matches, deliveries, or audit data.
              </p>
            ) : (
              <p>
                Can manage events, participants, photos, matches and deliveries
                only within the selected organization.
              </p>
            )}
          </div>
        </form>
      </Modal>
    </div>
  );
}
