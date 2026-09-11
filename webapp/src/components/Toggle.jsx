import "./Toggle.css";

export default function Toggle({ checked, onChange, label, disabled = false }) {
  return (
    <label className="toggle">
      <input
        type="checkbox"
        disabled={disabled}
        aria-label={label || "Enable setting"}
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span className="toggle-track">
        <span className="toggle-thumb" />
      </span>
      {label ? <span className="toggle-label">{label}</span> : null}
    </label>
  );
}
