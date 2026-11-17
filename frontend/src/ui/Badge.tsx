import "./ui.css";

export interface BadgeProps {
  children: React.ReactNode;
  accent?: boolean;
}

export default function Badge({ children, accent = false }: BadgeProps): React.ReactElement {
  return <span className={`ui-badge${accent ? " ui-badge--accent" : ""}`}>{children}</span>;
}
