import { useId } from "react";
import Icon from "./Icon";

export default function SearchField({ value, onChange, label, placeholder }) {
  const id = useId();
  return (
    <div className="search-field">
      <label htmlFor={id}>{label}</label>
      <div className="toolbar-search">
        <Icon name="search" size={16} />
        <input
          id={id}
          type="search"
          value={value}
          onChange={onChange}
          placeholder={placeholder}
        />
        {value && (
          <button
            type="button"
            className="search-clear"
            aria-label={`Clear ${label.toLowerCase()}`}
            onClick={() => onChange({ target: { value: "" } })}
          >
            <Icon name="close" size={16} />
          </button>
        )}
      </div>
    </div>
  );
}
