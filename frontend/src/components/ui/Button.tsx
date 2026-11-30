import { type ButtonHTMLAttributes } from "react";
import "./ui.css";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** secondary и block — часть кита: экран заявки использует только primary. */
  variant?: "primary" | "secondary";
  block?: boolean;
  small?: boolean;
}

export default function Button({
  variant = "primary",
  block = false,
  small = false,
  className = "",
  type = "button",
  ...props
}: ButtonProps): React.ReactElement {
  const classes = [
    "ui-button",
    `ui-button--${variant}`,
    block ? "ui-button--block" : "",
    small ? "ui-button--small" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return <button type={type} className={classes} {...props} />;
}
