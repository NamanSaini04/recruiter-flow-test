import "@fontsource-variable/space-grotesk";
import "./style.css";
export const metadata = {
  title: "AI by AI | Recruiter workspace",
  description: "Organise hiring clients and save draft job briefs.",
};
export default function Layout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
