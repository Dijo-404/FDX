import { useRef, useState } from "react";
import Icon from "./Icon";
import "./Dropzone.css";

export default function Dropzone({
  title,
  hint,
  accept,
  multiple = true,
  directory = false,
  allowDirectory = false,
  disabled = false,
  value,
  onFiles,
  maxFileBytes,
}) {
  const inputRef = useRef(null);
  const directoryInputRef = useRef(null);
  const [dragOver, setDragOver] = useState(false);
  const [localFiles, setLocalFiles] = useState([]);
  const [selectionError, setSelectionError] = useState("");
  const files = value ?? localFiles;

  function addFiles(fileList) {
    if (disabled) return;
    const patterns = (accept || "")
      .split(",")
      .map((item) => item.trim().toLowerCase());
    const list = Array.from(fileList).filter((file) => {
      const matches =
        !accept ||
        patterns.some((pattern) =>
          pattern.startsWith(".")
            ? file.name.toLowerCase().endsWith(pattern)
            : pattern.endsWith("/*")
              ? file.type.startsWith(pattern.slice(0, -1))
              : file.type === pattern,
        );
      return (
        matches && file.size > 0 && (!maxFileBytes || file.size <= maxFileBytes)
      );
    });
    const rejected = fileList.length - list.length;
    setSelectionError(
      rejected
        ? `${rejected} file(s) could not be added. Check the allowed formats${maxFileBytes ? ` and ${Math.round(maxFileBytes / 1024 ** 2)} MB size limit` : ""}; empty files are not accepted.`
        : "",
    );
    if (!list.length) return;
    const next = multiple ? [...list, ...files] : list.slice(0, 1);
    if (value === undefined) setLocalFiles(next);
    onFiles?.(next);
  }

  return (
    <div className="dropzone-block">
      <div
        className={`dropzone-area${dragOver ? " dragover" : ""}${disabled ? " disabled" : ""}`}
        onDragOver={(event) => {
          event.preventDefault();
          if (!disabled) setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragOver(false);
          addFiles(event.dataTransfer.files);
        }}
        role="group"
        aria-label={title}
        aria-disabled={disabled}
      >
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple={multiple}
          disabled={disabled}
          webkitdirectory={directory ? "" : undefined}
          directory={directory ? "" : undefined}
          hidden
          onChange={(event) => {
            if (event.target.files.length) addFiles(event.target.files);
            event.target.value = "";
          }}
        />
        {allowDirectory ? (
          <input
            ref={directoryInputRef}
            type="file"
            accept={accept}
            multiple
            disabled={disabled}
            webkitdirectory=""
            directory=""
            hidden
            onChange={(event) => {
              if (event.target.files.length) addFiles(event.target.files);
              event.target.value = "";
            }}
          />
        ) : null}
        <Icon name="upload" size={22} />
        <strong>{title}</strong>
        <span>{hint}</span>
        {
          <div className="dropzone-actions">
            <button
              type="button"
              className="dropzone-action primary"
              disabled={disabled}
              onClick={() => inputRef.current?.click()}
            >
              Choose files
            </button>
            {allowDirectory && (
              <button
                type="button"
                className="dropzone-action"
                disabled={disabled}
                onClick={() => directoryInputRef.current?.click()}
              >
                Choose folder
              </button>
            )}
          </div>
        }
      </div>

      {selectionError && (
        <p className="notice error" role="alert">
          {selectionError}
        </p>
      )}
      {files.length > 0 ? (
        <ul className="dropzone-file-list">
          {files.slice(0, 5).map((file, index) => (
            <li key={`${file.name}-${index}`}>
              <span>{file.name}</span>
              <span className="dropzone-file-size">
                {(file.size / 1024).toFixed(0)} KB
              </span>
              <button
                type="button"
                className="btn small"
                disabled={disabled}
                aria-label={`Remove ${file.name}`}
                onClick={() => {
                  const next = files.filter(
                    (_, currentIndex) => currentIndex !== index,
                  );
                  if (value === undefined) setLocalFiles(next);
                  onFiles?.(next);
                }}
              >
                Remove
              </button>
            </li>
          ))}
          {files.length > 5 ? (
            <li className="dropzone-more-files">
              <span>+ {files.length - 5} more files</span>
            </li>
          ) : null}
        </ul>
      ) : null}
    </div>
  );
}
