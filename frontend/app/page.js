import Link from 'next/link';

export default function Home() {
  return (
    <>
      <header>
        <b>AI by AI</b>
        <span>Talent Platform</span>
      </header>

      <main>
        <h1>Recruiter workspace</h1>
        <p>Create a client, save a draft job, and return to it later.</p>

        <nav aria-label="Recruiter account">
          <p><Link href="/signup">Create account</Link></p>
          <p><Link href="/login">Log in</Link></p>
        </nav>
      </main>
    </>
  );
}