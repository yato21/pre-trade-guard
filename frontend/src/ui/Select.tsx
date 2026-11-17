import type { SelectHTMLAttributes } from "react";

import "./ui.css";

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  children: React.ReactNode;
}

export default function Select({ className = "", children, ...props }: SelectProps): React.ReactElement {
  return (
    <span className="ui-select">
      <select className={`ui-control ${className}`.trim()} {...props}>
        {children}
      </select>
      <svg className="ui-select__chevron" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
        <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  );
}
