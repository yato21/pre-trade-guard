import "./ui.css";

export interface FieldProps {
  label: string;
  htmlFor?: string;
  hint?: string;
  hintId?: string;
  error?: string;
  errorId?: string;
  children: React.ReactNode;
}

export default function Field({ label, htmlFor, hint, hintId, error, errorId, children }: FieldProps): React.ReactElement {
  const labelElement = htmlFor ? (
    <label className="ui-field__label" htmlFor={htmlFor}>
      {label}
    </label>
  ) : (
    <span className="ui-field__label">{label}</span>
  );

  return (
    <div className="ui-field">
      {labelElement}
      {children}
      {hint ? (
        <p className="ui-field__hint" id={hintId}>
          {hint}
        </p>
      ) : null}
      {error ? (
        <p className="ui-field__error" id={errorId} role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
