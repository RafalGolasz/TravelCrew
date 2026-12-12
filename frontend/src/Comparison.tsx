import { useRef, useState } from 'react';
import { LABELS, budgetState, money, type Variant, type ComparisonData, type Style } from './tripResults';
import VariantOverview from './VariantOverview';
import BudgetOverview from './BudgetOverview';
import TransportAndStay from './TransportAndStay';
import DayTimeline from './DayTimeline';
import LocalGuide from './LocalGuide';
import './trip-results.css';
export type { ComparisonData, Style } from './tripResults';
export { LABELS } from './tripResults';

function scheduleChanges(previous: Variant, next: Variant) {
  const stops = (variant: Variant) => new Map(variant.days.flatMap(day =>
    day.stops.map(stop => [day.date + ' ' + stop.time + ' ' + stop.place.id, {
      name: stop.place.name, date: day.date, time: stop.time,
    }] as const)));
  const before = stops(previous);
  const after = stops(next);
  return {
    added: [...after].filter(([key]) => !before.has(key)),
    removed: [...before].filter(([key]) => !after.has(key)),
  };
}

function Approve({variant, strict, busy, onApprove}: {
  variant:Variant; strict:boolean; busy:boolean; onApprove:(accepted:boolean)=>void;
}) {
  const [accepted, setAccepted] = useState(false);
  const { over, incomplete, balance } = budgetState(variant.budget);
  const blocked = strict && (incomplete || over);
  return <div className="approve-variant">
    {blocked ? <p>Przy nieprzekraczalnym budżecie wybierz wariant z pełną wyceną mieszczącą się w limicie.</p> :
      over && <label><input type="checkbox" checked={accepted} onChange={e=>setAccepted(e.target.checked)}/>
      Akceptuję przekroczenie budżetu o {money(Math.abs(balance!), variant.budget.currency)}.</label>}
    <button className="account-primary" type="button" disabled={busy || blocked || (over && !accepted)} onClick={()=>onApprove(over && accepted)}>
      Wybierz wariant {LABELS[variant.id].toLowerCase()}</button>
  </div>;
}

export default function Comparison({ data, active, preview, onPreview, onApprove, canApprove, busy, strict, historical }: {
  data: ComparisonData; active: Style | null; preview: Style; onPreview: (id: Style) => void; strict:boolean; historical:boolean;
  onApprove: (accepted:boolean) => void; canApprove: boolean; busy: boolean;
}) {
  const details = useRef<HTMLElement>(null);
  const selected = data.variants.find(v => v.id === preview) ?? data.variants[0];
  if (!selected) return <section role="status">Nie udało się przygotować wariantów.</section>;
  const previous = data.variants.find(item => item.id === active);
  const changed = previous && previous.id !== selected.id;
  const scheduleDiff = changed ? scheduleChanges(previous, selected) : null;
  const notices = [...new Set([...data.notices,...selected.issues])];
  return <section id="trip-itinerary" className="trip-results" aria-label="Porównanie i plan podróży">
    <header><h2>{data.destination?.name ?? 'Twój plan podróży'}</h2><p>Porównaj koszt całej grupy i wybierz tempo zwiedzania.</p></header>
    <VariantOverview variants={data.variants} preview={selected.id} active={active} onPreview={id=>{
      onPreview(id);
      requestAnimationFrame(()=>details.current?.focus());
    }}/>
    <section className="result-block" ref={details} tabIndex={-1} aria-label="Szczegóły wariantu"><div className="result-heading">
      <div><small>Szczegóły wariantu</small><h2>{LABELS[selected.id]}</h2></div>
      {active === selected.id && <span className="state-pill">✓ Wybrany wariant</span>}
    </div>
    {selected.score != null && <details className="score-detail"><summary>Ocena dopasowania · {selected.score}/100</summary>
      <dl className="criteria-list">{Object.entries(selected.criteria ?? {}).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{Math.round(value*100)}/100</dd></div>)}</dl></details>}
        {changed && <><h3>Zmiana względem wariantu {LABELS[previous.id].toLowerCase()}</h3>
          <p>Różnica cen ze źródeł: {money(selected.budget.known_total - previous.budget.known_total, selected.budget.currency)}.</p>
          <p>{selected.offers.map(offer => offer.journey_key || offer.id).join() === previous.offers.map(offer => offer.journey_key || offer.id).join()
            ? 'Te same oferty lotu i noclegu.' : 'Zmienia się wybór ofert lotniczych lub noclegowych.'}</p>
          {scheduleDiff && (scheduleDiff.added.length || scheduleDiff.removed.length ? <details>
            <summary>Zmiany harmonogramu · {scheduleDiff.added.length} dodanych, {scheduleDiff.removed.length} usuniętych</summary>
            <ul>{[...scheduleDiff.added.map(([key, stop]) => [key, stop, 'Dodano'] as const),
                   ...scheduleDiff.removed.map(([key, stop]) => [key, stop, 'Usunięto'] as const)]
              .map(([key, stop, action]) => <li key={action + key}>{action} {stop.name} · {stop.date}, {stop.time}</li>)}</ul>
          </details> : <p>Program wizyt pozostaje taki sam.</p>)}
        </>}

    {canApprove && selected.id !== active && <Approve key={selected.id + data.fetched_at} variant={selected} strict={strict} busy={busy} onApprove={onApprove}/>}
    </section>
    <BudgetOverview budget={selected.budget}/>
    <TransportAndStay variant={selected} historical={historical}/>
    <section className="result-block timeline"><h2>Plan dzień po dniu</h2><DayTimeline key={selected.id} variant={selected} center={data.destination}/></section>
    <LocalGuide data={data}/>
    <details className="result-block"><summary>Źródła i uwagi {notices.length ? '· ' + notices.length : ''}</summary>
      {!!notices.length && <ul>{notices.map(n=><li key={n}>{n}</li>)}</ul>}
      {data.provider_requests != null && <small>Zapytania SerpApi · {data.provider_requests} / z pamięci podręcznej · {data.cache_hits ?? 0}</small>}
    </details>
  </section>;
}
