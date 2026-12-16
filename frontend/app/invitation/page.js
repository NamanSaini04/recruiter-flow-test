"use client";
import { useEffect } from "react";
export default function Invitation() {
  useEffect(() => {
    const fragment = window.location.hash;
    const pending = sessionStorage.getItem("recruiter-invite-setup");
    const login = new URLSearchParams(window.location.search).has("login");
    window.location.replace(
      fragment || (pending && !login) ? "/signup" + fragment : "/login",
    );
  }, []);
  return (
    <main className="frame">
      <p>Opening your recruiter account…</p>
      <a href="/login">Log in</a>
    </main>
  );
}
