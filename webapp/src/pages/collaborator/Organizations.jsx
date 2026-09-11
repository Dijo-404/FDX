import SearchField from "../../components/SearchField";
import PaginatedRegion from "../../components/PaginatedRegion";
import usePagination from "../../hooks/usePagination";
import useListQuery from "../../hooks/useListQuery";
import useAsyncAction from "../../hooks/useAsyncAction";
import { useState } from "react";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import Modal from "../../components/Modal";
import Select from "../../components/Select";
import { usePlatform } from "../../context/PlatformContext";

const emptyForm = () => ({
  name: "",
  type: "COLLEGE",
  contactName: "",
  contactEmail: "",
  phone: "",
});

export default function CollaboratorOrganizations() {
  const action = useAsyncAction();
  const { organizations, addOrganization } = usePlatform();
  const [query, setQuery] = useListQuery("search");
  const visible = organizations.filter((item) =>
    `${item.name} ${item.organization ?? ""} ${item.location ?? ""}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const collection = usePagination(visible, "collaborator organizations");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const [notice, setNotice] = useState("");

  async function submit(event) {
    event.preventDefault();
    await action.run(async () => {
      const created = await addOrganization(form);
      setNotice(`${created.name} was created and is ready for events.`);
      setForm(emptyForm());
      setOpen(false);
    });
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Collaborator workspace</p>
          <h1>Organizations</h1>
          <p>Create an organization without access to its private data.</p>
        </div>
        <button className="btn primary" onClick={() => setOpen(true)}>
          <Icon name="plus" size={16} /> New organization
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
          label="Search organizations"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search organizations"
        />
      </div>
      <section className="card section">
        <div className="section-head">
          <div>
            <h3>Available organizations</h3>
            <p>Only organization names and account state are visible.</p>
          </div>
        </div>
        <PaginatedRegion pagination={collection}>
          <table>
            <thead>
              <tr>
                <th>Organization</th>
                <th>Type</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {collection.rows.map((organization) => (
                <tr key={organization.id}>
                  <td>{organization.name}</td>
                  <td>
                    {organization.type === "COLLEGE" ? "College" : "Company"}
                  </td>
                  <td>
                    <Badge status={organization.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!organizations.length ? (
            <p className="empty-note">Create the first organization.</p>
          ) : null}
        </PaginatedRegion>
      </section>

      <Modal
        open={open}
        busy={action.pending}
        onClose={() => {
          setOpen(false);
          action.clearError();
        }}
        title="Create organization"
        description="Default storage and retention policies are applied automatically."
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
              form="collaborator-org-form"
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
        <form
          id="collaborator-org-form"
          className="form-grid"
          onSubmit={submit}
        >
          <div className="field full">
            <label htmlFor="organizations-field-1">Organization name</label>
            <input
              id="organizations-field-1"
              required
              value={form.name}
              onChange={(event) =>
                setForm({ ...form, name: event.target.value })
              }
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
        </form>
      </Modal>
    </div>
  );
}
