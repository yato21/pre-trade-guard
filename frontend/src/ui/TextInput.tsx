import type { InputHTMLAttributes } from "react";

import "./ui.css";

export default function TextInput({ className = "", ...props }: InputHTMLAttributes<HTMLInputElement>): React.ReactElement {
  return <input className={`ui-control ${className}`.trim()} {...props} />;
}
