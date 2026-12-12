import { useEffect, useState, type FormEvent } from 'react';
import { postJson, requestJson, type Account } from './api';
import type { CalendarResult } from './FlightExplorer';

export type SavedSearch = { id: string; created_at: string; result: CalendarResult };
type ProfileData = {
  display_name: string;
  searches: Array<{ id: string; created_at: string; origin: string; destination: string; term: string; adults: string; currency: string }>;
  trips: Array<{ id: string; origin: string; destination: string; start_date: string | null; end_date: string | null }>;
};

export default function Profile({ account, onSignOut, signingOut, openTrip, loadSearch, lastTrip }: {
  account: Account;
  onSignOut: () => void;
  signingOut: boolean;
  openTrip: (id: string, claim?: boolean) => Promise<void>;
  loadSearch: (result: CalendarResult) => void;
  lastTrip: string;
}) {
  const [profile, setProfile] = useState<ProfileData | null>(null);
  const [name, setName] = useState(account.display_name);
  const [importId, setImportId] = useState(lastTrip);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    requestJson<ProfileData>('/api/profile/overview').then(({data}) => {
      if (!active) return;
      setProfile(data);
      setName(data.display_name);
    }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, []);

  async function rename(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(''); setBusy(true);
    try {
      const data = await postJson<{display_name: string}>('/api/profile/name', { display_name: name });
      setProfile(current => current && { ...current, display_name: data.display_name });
      setName(data.display_name);
    } catch (err) { setError(err instanceof Error ? err.message : 'Nie udało się zapisać nazwy.'); }
    finally { setBusy(false); }
  }

  async function importTrip(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(''); setBusy(true);
    try { await openTrip(importId.trim(), true); }
    catch (err) { setError(err instanceof Error ? err.message : 'Nie udało się otworzyć podróży.'); }
    finally { setBusy(false); }
  }

  async function viewSearch(id: string) {
    setBusy(true); setError('');
    try { loadSearch((await requestJson<CalendarResult>('/api/profile/searches/' + id)).data); }
    catch (err) { setError(err instanceof Error ? err.message : 'Nie udało się otworzyć wyszukiwania.'); }
    finally { setBusy(false); }
  }

  async function viewTrip(id: string) {
    setError(''); setBusy(true);
    try { await openTrip(id); }
    catch (err) { setError(err instanceof Error ? err.message : 'Nie udało się otworzyć podróży.'); }
    finally { setBusy(false); }
  }

  return <section className="profile-page">
    <article className="panel">
      <div className="profile-heading">
        <div><h1>{profile?.display_name ?? account.display_name}</h1><p>{account.email}</p></div>
        <button type="button" className="account-secondary" onClick={onSignOut} disabled={signingOut}>
          {signingOut ? 'Wylogowuję…' : 'Wyloguj się'}
        </button>
      </div>
      <form onSubmit={rename} className="profile-form">
        <label>Nazwa profilu<input value={name} onChange={event => setName(event.target.value)} maxLength={80} required /></label>
        <button className="account-secondary" disabled={busy || !profile || name.trim() === profile.display_name}>Zapisz nazwę</button>
      </form>
      {error && <p className="fx-error" role="alert">{error}</p>}
      {!profile && !error && <p role="status">Pobieram profil…</p>}
    </article>
    <section className="profile-grid">
      <article className="panel">
        <h2>Zapisane wyszukiwania</h2>
        {profile?.searches.length === 0 && <p>Zapisz wynik w wyszukiwarce, aby pojawił się tutaj.</p>}
        <ul className="profile-list">{profile?.searches.map(item => {
          return <li key={item.id}>
            <div><strong>{item.origin} → {item.destination}</strong>
              <small>{item.term} · {item.adults} os. · {item.currency}</small>
              <small>Zapisano {new Date(item.created_at).toLocaleString('pl-PL')}</small>
            </div>
            <button type="button" className="account-secondary" disabled={busy} onClick={() => viewSearch(item.id)}>Wczytaj wynik</button>
          </li>;
        })}</ul>
      </article>
      <article className="panel">
        <h2>Zapisane podróże</h2>
        {profile?.trips.length === 0 && <p>Zapisz plan podróży, aby pojawił się tutaj.</p>}
        <ul className="profile-list">{profile?.trips.map(trip =>
          <li key={trip.id}><div><strong>{trip.origin} → {trip.destination}</strong>
            <small>{trip.start_date} – {trip.end_date}</small></div>
            <button type="button" className="account-secondary" disabled={busy} onClick={() => viewTrip(trip.id)}>Otwórz plan</button>
          </li>)}</ul>
        <details><summary>Przypisz wcześniejszą podróż po identyfikatorze</summary>
          <form onSubmit={importTrip} className="profile-form">
            <label>Identyfikator<input value={importId} onChange={event => setImportId(event.target.value)} required /></label>
            <button className="account-secondary" disabled={busy}>Dodaj do profilu</button>
          </form>
        </details>
      </article>
    </section>
  </section>;
}

