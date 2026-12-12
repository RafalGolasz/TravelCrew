import { useState, type FormEvent } from 'react';
import { postJson, type Account } from './api';

export default function AccountAccess({ onSignedIn }: { onSignedIn: (account: Account) => void }) {
  const [registering, setRegistering] = useState(false);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const account = await postJson<Account>(registering ? '/api/auth/register' : '/api/auth/login', {
        email, password, ...(registering ? { display_name: name } : {}),
      });
      onSignedIn(account);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Nie udało się otworzyć konta.');
    } finally { setBusy(false); }
  }

  function changeMode(register: boolean) {
    setRegistering(register);
    setError('');
    setPassword('');
  }

  return <section className="account-access panel" aria-labelledby="account-heading">
    <h1 id="account-heading">{registering ? 'Załóż konto' : 'Zaloguj się'}</h1>
    <p>Otwieraj swoje zapisane wyszukiwania i podróże na różnych urządzeniach.</p>
    <div className="nav-segment account-switch" role="group" aria-label="Dostęp do konta">
      <button type="button" aria-pressed={!registering} onClick={() => changeMode(false)} disabled={busy}>Logowanie</button>
      <button type="button" aria-pressed={registering} onClick={() => changeMode(true)} disabled={busy}>Rejestracja</button>
    </div>
    <form className="account-form" onSubmit={submit}>
      {registering && <label>Nazwa profilu<input value={name} onChange={event => setName(event.target.value)}
        autoComplete="nickname" maxLength={80} required /></label>}
      <label>Adres e-mail<input type="email" value={email} onChange={event => setEmail(event.target.value)}
        autoComplete="username" maxLength={254} required /></label>
      <label>Hasło<input type="password" value={password} onChange={event => setPassword(event.target.value)}
        autoComplete={registering ? 'new-password' : 'current-password'}
        minLength={registering ? 12 : undefined} maxLength={256} required /></label>
      {registering && <small>Co najmniej 12 znaków</small>}
      {error && <p className="fx-error" role="alert">{error}</p>}
      <button className="account-primary" disabled={busy || (registering && !name.trim())}>
        {busy ? 'Proszę czekać…' : registering ? 'Utwórz konto' : 'Zaloguj się'}
      </button>
    </form>
  </section>;
}

