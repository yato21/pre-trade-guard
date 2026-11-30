import "./ui.css";

interface BadgeProps {
  children: React.ReactNode;
}

export default function Badge({ children }: BadgeProps): React.ReactElement {
  return <span className="ui-badge">{children}</span>;
}
