import { lazy, Suspense, useEffect, useRef, useState } from 'react';

import FlightExplorer, { codeFor, type FlightChoice, type CalendarResult, type TravelRequirements } from './FlightExplorer';
import Offer, { type Quote } from './Offers';
import { ApiError, postJson, requestJson, type Account } from './api';
import AccountAccess from './AccountAccess';
import Profile from './Profile';
import Comparison, { type ComparisonData, type Style } from './Comparison';
import './planning.css';
import { budgetState, isTransport, offerCategory } from './tripResults';

const LegacyPlan = lazy(async () => {
  const [{ default: Markdown }, { default: gfm }] = await Promise.all([import('react-markdown'), import('remark-gfm')]);
  return { default: ({ text }: { text: string }) => <Markdown remarkPlugins={[gfm]}>{text}</Markdown> };
});

type PlanResponse = {
  status: 'needs_input' | 'ready';
  requirements: TravelRequirements;
  missing_fields: string[];
  plan: string | null;
  comparison?: ComparisonData | null;
  selected_variant?: Style | null;
};

type SavedTrip = {
  id: string;
  versions: Array<{ version: number; created_at: string; plan: PlanResponse; offers: Quote[] }>;
};
const LAST_TRIP_KEY = 'travelcrew:last-trip';

/** Porównuje trasę z planu z trasą wyniku: kod lotniska dla lotów, nazwa miasta dla samochodu i pociągu. */
function samePlace(text: string | null | undefined, place: string) {
  if (!text) return false;
  return codeFor(text) === place || text.trim().toLowerCase() === place.trim().toLowerCase();
}

export default function App() {
  const readTab = () => window.location.hash === '#profil' ? 'profile' : 'plan';
  const [tab, updateTab] = useState<'plan' | 'profile'>(readTab);
  function setTab(next: 'plan' | 'profile') {
    window.location.hash = next === 'profile' ? 'profil' : 'planowanie';
    updateTab(next);
  }
  useEffect(() => {
    const sync = () => updateTab(readTab());
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, []);
  const [restored, setRestored] = useState<CalendarResult | null>(null);
  const candidates = useRef<FlightChoice[]>([]);
  const [manual, setManual] = useState(false);
  const planRequest = useRef(0);
  const [preview, setPreview] = useState<Style>('balanced');
  const [transport, setTransport] = useState<'walking' | 'driving'>('walking');
  const [comparing, setComparing] = useState(false);
  const [result, setResult] = useState<PlanResponse | null>(null);
  const [draft, setDraft] = useState<TravelRequirements | null>(null);
  const [error, setError] = useState('');
  const [selectedOffers, setSelectedOffers] = useState<Quote[]>([]);
  const [saved, setSaved] = useState<SavedTrip | null>(null);
  const [version, setVersion] = useState(1);
  const [tripId] = useState(() => localStorage.getItem(LAST_TRIP_KEY) ?? '');
  const [storageBusy, setStorageBusy] = useState(false);

  const [account, setAccount] = useState<Account | null | undefined>(undefined);
  const [accountError, setAccountError] = useState('');
  const [workspaceId, setWorkspaceId] = useState(0);
  const [authBusy, setAuthBusy] = useState(false);

  function clearPrivateView() {
    setAccount(null);
    setWorkspaceId(current => current + 1);
    setSaved(null);
    setRestored(null);
    setResult(null);
    setDraft(null);
    planRequest.current += 1;
    setComparing(false);
    candidates.current = [];
    setSelectedOffers([]);
  }

  useEffect(() => {
    let active = true;
    requestJson<Account>('/api/auth/session').then(({ data }) => {
      if (active) setAccount(data);
    }).catch(err => {
      if (!active) return;
      setAccount(null);
      setAccountError(err instanceof ApiError && err.status === 401 ? '' : 'Nie udało się sprawdzić sesji konta.');
    });
    function expired() {
      clearPrivateView();
      setTab('profile');
      setAccountError('Sesja wygasła. Zaloguj się ponownie.');
    }
    window.addEventListener('travelcrew:session-expired', expired);
    return () => {
      active = false;
      window.removeEventListener('travelcrew:session-expired', expired);
    };
  }, []);

  async function signOut() {
    setAuthBusy(true);
    setAccountError('');
    try {
      await postJson<void>('/api/auth/logout', {});
      clearPrivateView();
    } catch (err) {
      setAccountError(err instanceof Error ? err.message : 'Nie udało się wylogować.');
    } finally { setAuthBusy(false); }
  }

  function showSaved(trip: SavedTrip, requestedVersion = trip.versions[0].version) {
    const snapshot = trip.versions.find(item => item.version === requestedVersion);
    if (!snapshot) return;
    setSaved(trip);
    setVersion(snapshot.version);
    candidates.current = [];
    setSelectedOffers(snapshot.offers);
    setResult(snapshot.plan);
    setPreview(snapshot.plan.selected_variant ?? 'balanced');
    setDraft(snapshot.plan.requirements);
  }

  async function openFromProfile(id: string, claim = false) {
    if (!/^[a-f0-9-]{36}$/i.test(id)) throw new Error('Wpisz identyfikator zapisanej podróży.');
    const path = '/api/trips/' + id;
    const trip = claim ? await postJson<SavedTrip>(path + '/claim', {})
      : (await requestJson<SavedTrip>(path)).data;
    showSaved(trip);
    setTab('plan');
    window.scrollTo(0, 0);
  }

  async function manageTrip(action: 'save' | 'refresh' | 'approve' | 'program', accepted = false) {
    setStorageBusy(true);
    setError('');
    try {
      if (action === 'save' && result) {
        showSaved(await postJson<SavedTrip>('/api/trips', {
          requirements: { ...result.requirements, offer_ids: selectedOffers.map(offer => offer.id) },
          plan: result.plan, comparison_id: result.comparison?.id,
          selected_variant: result.selected_variant,
          accept_over_budget: !!result.comparison && result.comparison.variants.some(v => v.id === result.selected_variant && budgetState(v.budget).over),
        }));
        setTab('profile');
      } else if (saved) {
        const path = '/api/trips/' + saved.id;
        showSaved(await postJson<SavedTrip>(path + (action === 'approve' ? '/approve-variant' : action === 'program' ? '/refresh-program' : '/refresh'),
          action === 'approve' ? { version, variant: preview, accept_over_budget: accepted } : { version }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Błąd obsługi zapisanej podróży.');
    } finally {
      setStorageBusy(false);
    }
  }

  async function compareTrip(requirements: TravelRequirements, offers: Quote[]) {
    const alternatives = candidates.current.filter(c => samePlace(requirements.origin, c.origin_iata)
      && samePlace(requirements.destination, c.destination_iata) && c.departure_date === requirements.departure_date
      && c.return_date === requirements.return_date && c.travelers === requirements.travelers
      && c.currency === requirements.currency && c.hotelCity === requirements.destination_city);
    const ids = new Set(offers.map(offer => offer.id));
    if (!manual) {
      for (const category of ['transport', 'hotel']) {
        const quotes = alternatives.map(c => c.quote).filter(q => q && offerCategory(q.kind) === category);
        const sorted = quotes.filter((q): q is Quote => !!q).sort((a,b) => (a.price ?? Infinity) - (b.price ?? Infinity));
        const seen = new Set<string>();
        const distinct = sorted.filter(q => {
          const key = q.journey_key || q.title || q.id;
          if (seen.has(key)) return false;
          seen.add(key);
          return true;
        });
        for (const quote of [...new Map([...distinct, ...sorted].map(q => [q.id,q])).values()].slice(0,8)) ids.add(quote.id);
      }
    }
    const request = ++planRequest.current;
    setComparing(true); setError('');
    try {
      const comparison = await postJson<ComparisonData>('/api/plan/variants', {
        ...requirements, offer_ids: [...ids], mode: transport,
      });
      if (request !== planRequest.current) return;
      setResult({status: 'ready', requirements, missing_fields: [], plan: null, comparison, selected_variant: null});
      requestAnimationFrame(() => document.getElementById('trip-itinerary')?.scrollIntoView({ block: 'start' }));
      setDraft(requirements);
      setPreview('balanced');
      setSaved(null);
    } catch (err) {
      if (request === planRequest.current) setError(err instanceof Error ? err.message : 'Nie udało się ułożyć planu.');
    } finally { if (request === planRequest.current) setComparing(false); }
  }

  function chooseVariant(accepted: boolean) {
    if (saved) {
      void manageTrip('approve', accepted);
    } else if (result?.comparison) {
      setResult({ ...result, selected_variant: preview });
    }
  }

  function startSearch(requirements: TravelRequirements) {
    setDraft(requirements);
    candidates.current = [];
    setSelectedOffers([]);
    planRequest.current += 1;
    setComparing(false);
    setSaved(null);
    setError('');
    setResult({status: 'needs_input', requirements, missing_fields: [], plan: null});
  }

  const ready = result?.status === 'ready' && Boolean(result.plan || result.comparison);
  const busy = storageBusy || comparing;
  const usableDraft = !!(draft?.origin && draft.destination && draft.departure_date && draft.return_date
    && draft.travelers && draft.budget_amount && draft.currency);
  const hasOffers = ['transport', 'hotel'].every(category => selectedOffers.some(offer => offerCategory(offer.kind) === category));
  const saveable = ready && (!result?.comparison || result.selected_variant === preview);

  function applyFlightDates(flight: FlightChoice) {
    const initial: TravelRequirements = draft ?? result?.requirements ?? {
      origin: null, destination: null, departure_date: null, return_date: null,
      month: null, duration_days: null, travelers: null, budget_amount: null,
      currency: 'PLN', interests: [], constraints: [],
    };
    const originMatches = samePlace(initial.origin, flight.origin_iata);
    const destinationMatches = samePlace(initial.destination, flight.destination_iata);
    const travelersMatch = initial.travelers === flight.travelers;
    if ((initial.travelers ?? 0) > 8) {
      setError('Wynik obejmuje do 8 osób. Skład grupy w planie został zachowany.');
      return;
    }
    const changesRoute = (initial.origin && !originMatches) || (initial.destination && !destinationMatches);
    const changesTravelers = initial.travelers !== null && !travelersMatch;
    const changesCurrency = initial.currency && initial.currency !== flight.currency;
    if ((changesRoute || changesTravelers || changesCurrency) && !window.confirm(
      `Zastosować parametry wyszukiwania? Plan: ${initial.origin ?? '—'} → ${initial.destination ?? '—'}, ${initial.travelers ?? '—'} os., ${initial.currency ?? '—'}. Wynik: ${flight.origin_iata} → ${flight.destination_iata}, ${flight.travelers} os., ${flight.currency}.`
    )) return;

    const hotelCity = flight.quote?.city;
    const hotelAirport = codeFor(hotelCity ?? null);
    if (hotelCity && hotelCity !== flight.hotelCity && hotelAirport !== flight.destination_iata
      && !samePlace(hotelCity, flight.destination_iata) && !window.confirm(
      'Wyszukiwano hotel w miejscowości ' + hotelCity + ', a dojazd kończy się w miejscu '
        + flight.destination_iata + '. Dodać ten hotel do planu?'
    )) return;

    const keepOffers = originMatches && destinationMatches && travelersMatch
      && initial.departure_date === flight.departure_date && initial.return_date === flight.return_date
      && initial.currency === flight.currency && !saved;
    const offers = keepOffers ? selectedOffers : [];
    const quote = flight.quote;
    const nextOffers = quote ? [...offers.filter(offer => offerCategory(offer.kind) !== offerCategory(quote.kind)), quote] : offers;
    setSelectedOffers(nextOffers);
    setSaved(null);
    const updated: TravelRequirements = {
      ...initial,
      destination_city: flight.hotelCity || initial.destination_city,
      origin: nextOffers.length || !originMatches ? flight.origin_iata : initial.origin,
      destination: nextOffers.length || !destinationMatches ? flight.destination_iata : initial.destination,
      currency: flight.currency,
      month: Number(flight.departure_date.slice(5, 7)),
      preferred_month: flight.departure_date.slice(0, 7),
      departure_date: flight.departure_date,
      return_date: flight.return_date,
      duration_days: Math.round((new Date(flight.return_date).getTime() - new Date(flight.departure_date).getTime()) / 86_400_000) + 1,
      travelers: flight.travelers,
    };
    setDraft(updated);
    const missingFields = ['origin','destination','departure_date','return_date','travelers','budget_amount','currency'].filter((key) => !updated[key as keyof TravelRequirements]);
    setResult({status:'needs_input',requirements:updated,missing_fields:missingFields,plan:null});
    setError('');
    if (nextOffers.length === 2 && updated.budget_amount) void compareTrip(updated, nextOffers);
  }

  return (
    <main className="page">
      <header className="topbar">
        <div className="brand"><span className="brand-icon">✈</span> TravelCrew<span>AI</span></div>
        <div className="topbar-right"><span className="top-label">Wersja 0.4</span><span className="status-dot" /> MVP online lokalnie</div>
      </header>

      <nav className="workspace-nav" aria-label="Obszary TravelCrew">
        <div className="nav-segment">
          <button type="button" aria-current={tab === 'plan' ? 'page' : undefined} onClick={() => setTab('plan')}>Planowanie</button>
          <button type="button" aria-current={tab === 'profile' ? 'page' : undefined} onClick={() => setTab('profile')}>Profil użytkownika</button>
        </div>
      </nav>
      {tab === 'profile' && <>
        {accountError && <p className="notice error" role="alert">{accountError}</p>}
        {account === undefined && <p role="status">Sprawdzam sesję…</p>}
        {account === null && <AccountAccess onSignedIn={user => {
          setAccount(user);
          setAccountError('');
        }} />}
        {account && <Profile account={account} onSignOut={signOut} signingOut={authBusy}
          openTrip={openFromProfile} lastTrip={tripId} loadSearch={search => {
            setResult(null);
            setSaved(null);
            setDraft(null);
            planRequest.current += 1;
            setComparing(false);
            candidates.current = [];
            setSelectedOffers([]);
            setRestored({ ...search });
            setTab('plan');
            window.setTimeout(() => document.getElementById('flight-explorer')?.scrollIntoView(), 0);
          }} />}
      </>}
      <div hidden={tab !== 'plan'}>
      <header className="intro">
        <div><h1>Zaplanuj <em>podróż.</em></h1>
          <p className="lead">Wybierz trasę, daty i środek transportu, sprawdź dojazd i noclegi, a potem ułóż harmonogram.</p></div>
      </header>

      <FlightExplorer key={workspaceId} requirements={draft ?? result?.requirements ?? null} compareAlternatives={!manual} onCandidates={items => { candidates.current = [...candidates.current, ...items]; }} onChoose={applyFlightDates} onSearch={startSearch}
        disabled={busy} restored={restored} 
        selectedOfferIds={selectedOffers.map(offer => offer.id)} canSave={!!account} onSignIn={() => setTab('profile')} />

      {saved && <section className="panel">
        <h2>Wersje zapisanej podróży</h2>
        <div className="plan-actions">
          <label>Wersja<select value={version} disabled={busy}
            onChange={event => showSaved(saved, Number(event.target.value))}>
            {saved.versions.map(item => <option key={item.version} value={item.version}>
              {item.version} · {new Date(item.created_at).toLocaleString('pl-PL')}
            </option>)}
          </select></label>
          <button type="button" disabled={busy || version !== saved.versions[0].version} onClick={() => manageTrip('program')}>
            Aktualizuj atrakcje, jedzenie i wydarzenia
          </button>
          <button type="button" onClick={() => manageTrip('refresh')}
            disabled={busy || version !== saved.versions[0].version || selectedOffers.length === 0}>
            Odśwież ceny i dostępność
          </button>
        </div>
      </section>}

      {error && <section className="notice error" role="alert">⚠ {error}</section>}

      {result && <section className="results">
        <div className="section-title"><h2>Twój wyjazd</h2>
          {ready && <span className="result-badge ready">{result.comparison && !result.selected_variant ? 'Wybierz wariant' : 'Plan gotowy'}</span>}
        </div>
        <article className="panel requirements-panel">
          <div className="facts-grid">
            <div className="fact"><span>Trasa</span><strong>{result.requirements.origin} → {result.requirements.destination}</strong></div>
            <div className="fact"><span>Termin</span><strong>{result.requirements.departure_date && result.requirements.return_date
              ? result.requirements.departure_date + ' – ' + result.requirements.return_date : result.requirements.preferred_month ?? '—'}</strong></div>
            <div className="fact"><span>Budżet grupy</span><strong>{result.requirements.budget_amount?.toLocaleString('pl-PL')} {result.requirements.currency}</strong></div>
          </div>
        </article>

        {draft && !saved && <article className="panel">
          <h2>Plan podróży dzień po dniu</h2>
          <p>{selectedOffers.some(o => isTransport(o.kind)) ? 'Dojazd wybrany' : 'Wybierz dojazd'} · {selectedOffers.some(o => o.kind === 'hotel') ? 'Hotel wybrany' : 'Wybierz hotel'}</p>
          {!!draft.interests.length && <p>Zainteresowania: {draft.interests.join(', ')}</p>}
          <div className="plan-actions">
            <label>Oferty w wariantach<select value={manual ? 'manual' : 'pool'} disabled={busy} onChange={e => setManual(e.target.value === 'manual')}>
              <option value="pool">Porównaj sprawdzone oferty</option><option value="manual">Zachowaj mój dojazd i hotel</option>
            </select></label>
            <label>Transport lokalny<select value={transport} onChange={event => setTransport(event.target.value as typeof transport)}>
              <option value="walking">Pieszo</option><option value="driving">Samochodem</option>
            </select></label>
            <button className="account-primary" type="button" disabled={!usableDraft || busy} onClick={() => draft && compareTrip(draft, selectedOffers)}>
              {comparing ? 'Układam harmonogram…' : 'Ułóż plan podróży'}
            </button>
          </div>
          {!usableDraft ? <p>Wybierz konkretne daty pobytu.</p> : !hasOffers &&
            <p>Możesz już ułożyć plan częściowy. Wybranie dojazdu i hotelu uruchomi planowanie automatycznie.</p>}
        </article>}

        {result.comparison && <Comparison data={result.comparison}
          strict={!!result.requirements.strict_budget} historical={!!saved && version !== saved.versions[0].version}
          active={result.selected_variant ?? null} preview={preview} onPreview={setPreview}
          onApprove={chooseVariant} canApprove={!saved || version === saved.versions[0].version} busy={busy} />}
        {saveable && !saved && <button className="account-primary save-plan-button" type="button" disabled={busy}
          onClick={() => account ? manageTrip('save') : setTab('profile')}>
          {account ? 'Zapisz podróż w profilu' : 'Zaloguj się, aby zapisać podróż'}
        </button>}
        {selectedOffers.length > 0 && (saved || !result.comparison) && <section className="panel">
          <h2>Wybrane oferty</h2>
          {selectedOffers.map(quote => <Offer key={quote.id} quote={quote}
            historical={!!saved && version !== saved.versions[0].version} />)}
        </section>}

        {ready && result.plan && <article className="panel plan-panel">
          <div className="panel-header"><span className="step-number">03</span><div><h2>Planner Agent — Twój harmonogram</h2><p>Wstępna propozycja, bez weryfikacji ofert</p></div></div>
          <div className="markdown"><Suspense fallback={<p>Wczytuję zapisany plan…</p>}><LegacyPlan text={result.plan} /></Suspense></div>
        </article>}
      </section>}

      </div>
      <footer>TravelCrew AI • Wersja demonstracyjna. Ceny, dostępność i godziny otwarcia wymagają weryfikacji.</footer>
    </main>
  );
}
