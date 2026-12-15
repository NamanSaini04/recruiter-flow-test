'use client'

import Link from 'next/link'
import { useState } from 'react'

const api = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8001'

export default function SignupPage() {
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  async function signup(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setMessage('')

    try {
      const response = await fetch(`${api}/signup`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email: form.get('email').trim(),
          password: form.get('password'),
        }),
      })

      if (response.status === 202) {
        setMessage('Check your email for the next step.')
      } else if (response.status === 429) {
        setMessage('Too many attempts. Please try again later.')
      } else {
        setMessage('Signup could not be completed. Please try again.')
      }
    } catch {
      setMessage('Could not reach the signup service. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main>
      <h1>Create a recruiter account</h1>
      <form className="login" onSubmit={signup}>
        <label>Email
          <input name="email" type="email" autoComplete="email" required />
        </label>
        <label>Password (at least 8 characters)
          <input name="password" type="password" autoComplete="new-password" minLength={8} required />
        </label>
        <button type="submit" disabled={busy}>
          {busy ? 'Creating account…' : 'Create account'}
        </button>
        <div role="status">{message}</div>
        <Link href="/login">Already have an account? Log in</Link>
      </form>
    </main>
  )
}
