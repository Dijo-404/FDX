import SearchField from "../../components/SearchField";
import useListQuery from "../../hooks/useListQuery";
import PaginatedRegion from "../../components/PaginatedRegion";
import { localDate } from "../../lib/eventDates";
import useAsyncAction from "../../hooks/useAsyncAction";
import { useMemo, useState } from "react";
import Badge from "../../components/Badge";
import Gauge from "../../components/Gauge";
import Icon from "../../components/Icon";
import Modal from "../../components/Modal";
import Select from "../../components/Select";
import Toggle from "../../components/Toggle";
import ConfirmAction from "../../components/ConfirmAction";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";
import "./Organizations.css";

const defaultExpiry = () => {
  const value = new Date();
  value.setFullYear(value.getFullYear() + 1);
  return localDate(value);
};
const emptyForm = () => ({
  name: "",
  type: "COLLEGE",
  contactName: "",
  contactEmail: "",
  phone: "",
  storageLimitGB: 100,
  retentionDays: 90,
  expiry: defaultExpiry(),
});

function PolicyEditor({ organization, update }) {
  const action = useAsyncAction();
  const [quota, setQuota] = useState(organization.storageLimitGB);
  const [retention, setRetention] = useState(organization.retentionDays);
  const [expiry, setExpiry] = useState(organization.expiry ?? "");
  const [saved, setSaved] = useState(false);
  const dirty =
    Number(quota) !== organization.storageLimitGB ||
    Number(retention) !== organization.retentionDays ||
    expiry !== (organization.expiry ?? "");
  async function save(event) {
    event.preventDefault();
    await action.run(async () => {
      await update(organization.id, {
        storageLimitGB: Number(quota),
        retentionDays: Number(retention),
        expiry: expiry || null,
      });
      setSaved(true);
    });
  }
  return (
    <form className="form-grid single" onSubmit={save}>
      <div className="field">
        <label htmlFor="policy-quota">Storage quota (GB)</label>
        <input
          id="policy-quota"
          type="number"
          required
          min={Math.max(1, organization.storageUsedGB)}
          value={quota}
          onChange={(event) => setQuota(event.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="policy-retention">Retention policy (days)</label>
        <input
          id="policy-retention"
          type="number"
          required
          min="1"
          max="3650"
          value={retention}
          onChange={(event) => setRetention(event.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="policy-expiry">Account expiry</label>
        <input
          id="policy-expiry"
          type="date"
          value={expiry}
          onChange={(event) => setExpiry(event.target.value)}
        />
      </div>
      {action.error ? (
        <p className="notice error" role="alert">
          {action.error}
        </p>
      ) : null}
      {saved && !dirty ? (
        <p className="notice success" role="status">
          Organization policy saved.
        </p>
      ) : null}
      <button
        type="submit"
        className="btn primary"
        disabled={!dirty || action.pending}
      >
        {action.pending ? "Saving…" : "Save policy"}
      </button>
    </form>
  );
}

export default function Organizations() {
  const action = useAsyncAction();
  const accountAction = useAsyncAction();
  const [accountChange, setAccountChange] = useState(null);
  const { organizations, addOrganization, updateOrganization } = usePlatform();
  const [selectedId, setSelectedId] = useState("");
  const [query, setQuery] = useListQuery("search", "");
  const [type, setType] = useListQuery("type", "ALL");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const selected =
    organizations.find((item) => item.id === selectedId) ?? organizations[0];
  const visible = useMemo(
    () =>
      organizations.filter(
        (item) =>
          (type === "ALL" || item.type === type) &&
          `${item.name} ${item.contactEmail}`
            .toLowerCase()
            .includes(query.toLowerCase()),
      ),
    [organizations, query, type],
  );
  const organizationsTable = usePagination(visible, "Organization records");

  async function submit(event) {
    event.preventDefault();
    await action.run(async () => {
      const created = await addOrganization(form);
      setSelectedId(created.id);
      setForm(emptyForm());
      setOpen(false);
    });
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Tenant management</p>
          <h1>Organizations</h1>
          <p>
            Create colleges and companies, control access, quotas and retention.
          </p>
        </div>
        <button className="btn primary" onClick={() => setOpen(true)}>
          <Icon name="plus" size={16} /> New organization
        </button>
      </div>
      <div className="toolbar">
        <SearchField
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
          }}
          label="Search organizations"
          placeholder="Search organizations"
        />
        <Select
          value={type}
          onValueChange={(value) => {
            setType(value);
          }}
          ariaLabel="Filter by organization type"
          options={[
            { value: "ALL", label: "All types" },
            { value: "COLLEGE", label: "Colleges" },
            { value: "COMPANY", label: "Companies" },
          ]}
        />
        <span className="result-count">{visible.length} organizations</span>
      </div>
      <div className="admin-split">
        <PaginatedRegion
          className="card table-wrap organizations-table"
          pagination={organizationsTable}
        >
          <table>
            <thead>
              <tr>
                <th>Organization</th>
                <th>Type</th>
                <th>Status</th>
                <th>Usage</th>
                <th>Next expiry</th>
              </tr>
            </thead>
            <tbody>
              {organizationsTable.rows.map((organization) => (
                <tr
                  key={organization.id}
                  className={
                    selected?.id === organization.id ? "row-selected" : ""
                  }
                  onClick={() => setSelectedId(organization.id)}
                >
                  <td>
                    <div className="table-identity">
                      <span className="org-avatar small">
                        {organization.name.slice(0, 2).toUpperCase()}
                      </span>
                      <div>
                        <button
                          type="button"
                          className="table-select-button"
                          aria-pressed={selected?.id === organization.id}
                          onClick={() => setSelectedId(organization.id)}
                        >
                          {organization.name}
                        </button>
                        <span>{organization.contactEmail}</span>
                      </div>
                    </div>
                  </td>
                  <td>
                    {organization.type === "COLLEGE" ? "College" : "Company"}
                  </td>
                  <td>
                    <Badge status={organization.status} />
                  </td>
                  <td>
                    <div className="mini-usage">
                      <span>
                        <i
                          style={{
                            width: `${Math.min(100, (organization.storageUsedGB / organization.storageLimitGB) * 100)}%`,
                          }}
                        />
                      </span>
                      {organization.storageUsedGB}/{organization.storageLimitGB}{" "}
                      GB
                    </div>
                  </td>
                  <td>{organization.nextDataExpiry ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!visible.length ? (
            <p className="empty-note">No organizations found.</p>
          ) : null}
        </PaginatedRegion>
        {selected ? (
          <aside className="card section organization-detail">
            <div className="section-head">
              <div>
                <p className="eyebrow">Organization profile</p>
                <h3>{selected.name}</h3>
              </div>
              <Toggle
                label="Account active"
                disabled={accountAction.pending}
                checked={selected.status === "active"}
                onChange={() => {
                  accountAction.clearError();
                  setAccountChange({
                    id: selected.id,
                    name: selected.name,
                    status:
                      selected.status === "active" ? "suspended" : "active",
                  });
                }}
              />
            </div>
            <div className="gauge-row">
              <Gauge
                value={selected.storageUsedGB}
                max={selected.storageLimitGB}
                label="Storage used"
                sublabel={`${selected.storageUsedGB} GB`}
              />
              <Gauge
                value={Math.max(
                  0,
                  selected.storageLimitGB - selected.storageUsedGB,
                )}
                max={selected.storageLimitGB}
                label="Remaining"
                sublabel={`${Math.max(0, selected.storageLimitGB - selected.storageUsedGB)} GB`}
              />
            </div>
            {accountAction.error ? (
              <p className="notice error" role="alert">
                {accountAction.error}
              </p>
            ) : null}
            <PolicyEditor
              key={selected.id}
              organization={selected}
              update={updateOrganization}
            />
            <div className="detail-stat-row">
              <div>
                <p className="detail-stat-label">Users</p>
                <p className="detail-stat-value">{selected.users}</p>
              </div>
              <div>
                <p className="detail-stat-label">Events</p>
                <p className="detail-stat-value">{selected.events}</p>
              </div>
              <div>
                <p className="detail-stat-label">Retention</p>
                <p className="detail-stat-value">{selected.retentionDays}d</p>
              </div>
            </div>
            <div className="contact-block">
              <p className="eyebrow">Primary contact</p>
              <strong>{selected.contactName}</strong>
              <span>{selected.contactEmail}</span>
              <span>{selected.phone}</span>
            </div>
          </aside>
        ) : null}
      </div>
      <ConfirmAction
        open={Boolean(accountChange)}
        onClose={() => setAccountChange(null)}
        title={
          accountChange?.status === "suspended"
            ? "Suspend organization?"
            : "Activate organization?"
        }
        description={`${accountChange?.name ?? "This organization"} will ${accountChange?.status === "suspended" ? "lose access to its workspace" : "regain access to its workspace"}.`}
        confirmLabel={
          accountChange?.status === "suspended"
            ? "Suspend organization"
            : "Activate organization"
        }
        danger={accountChange?.status === "suspended"}
        pending={accountAction.pending}
        error={accountAction.error}
        onConfirm={() =>
          accountAction.run(async () => {
            await updateOrganization(accountChange.id, {
              status: accountChange.status,
            });
            setAccountChange(null);
          })
        }
      />
      <Modal
        open={open}
        busy={action.pending}
        onClose={() => {
          setOpen(false);
          action.clearError();
        }}
        title="Create organization"
        description="Provision a college or company tenant with its own policy boundaries."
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
              form="organization-form"
            >
              {action.pending ? "Creating…" : "Create organization"}
            </button>
          </>
        }
      >
        {action.error ? (
          <p className="notice error" role="alert">
            {action.error}
          </p>
        ) : null}
        <form id="organization-form" className="form-grid" onSubmit={submit}>
          <div className="field full">
            <label htmlFor="organizations-field-1">Organization name</label>
            <input
              id="organizations-field-1"
              required
              value={form.name}
              onChange={(event) =>
                setForm({ ...form, name: event.target.value })
              }
              placeholder="e.g. Chennai Institute of Technology"
            />
          </div>
          <div className="field">
            <label htmlFor="organizations-select-1">Organization type</label>
            <Select
              id="organizations-select-1"
              value={form.type}
              onValueChange={(value) => setForm({ ...form, type: value })}
              ariaLabel="Organization type"
              options={[
                { value: "COLLEGE", label: "College" },
                { value: "COMPANY", label: "Company" },
              ]}
            />
          </div>
          <div className="field">
            <label htmlFor="organizations-field-2">Contact name</label>
            <input
              id="organizations-field-2"
              required
              value={form.contactName}
              onChange={(event) =>
                setForm({ ...form, contactName: event.target.value })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="organizations-field-3">Contact email</label>
            <input
              id="organizations-field-3"
              required
              type="email"
              value={form.contactEmail}
              onChange={(event) =>
                setForm({ ...form, contactEmail: event.target.value })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="organizations-field-4">Phone</label>
            <input
              id="organizations-field-4"
              value={form.phone}
              onChange={(event) =>
                setForm({ ...form, phone: event.target.value })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="organizations-field-5">Storage quota (GB)</label>
            <input
              id="organizations-field-5"
              required
              type="number"
              min="1"
              value={form.storageLimitGB}
              onChange={(event) =>
                setForm({ ...form, storageLimitGB: Number(event.target.value) })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="organizations-field-6">Retention (days)</label>
            <input
              id="organizations-field-6"
              required
              type="number"
              min="1"
              max="3650"
              value={form.retentionDays}
              onChange={(event) =>
                setForm({ ...form, retentionDays: Number(event.target.value) })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="organizations-field-7">Account expiry</label>
            <input
              id="organizations-field-7"
              type="date"
              value={form.expiry}
              onChange={(event) =>
                setForm({ ...form, expiry: event.target.value })
              }
            />
          </div>
        </form>
      </Modal>
    </div>
  );
}
