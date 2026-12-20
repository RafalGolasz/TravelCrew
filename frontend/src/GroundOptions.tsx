import { useState } from 'react';
import Offer, { type Quote } from './Offers';
import { requestJson } from './api';
import type { CalendarResult } from './FlightExplorer';

type TrainLeg = { title: string; operator: string | null; origin: string; destination: string; departs: string; arrives: string };
export type TrainOption = {
  ref: string; departs: string; arrives: string; duration_minutes: number | null; changes: number;
  legs: TrainLeg[]; operator_url: string | null;
};
export type GroundResult = {
  session: CalendarResult;
  car: Quote | null;
  outbound: TrainOption[];
  inbound: TrainOption[];
  note: string;
  fetched_at: string;
};

function hours(value: string) { return value.slice(-5); }
function day(value: string) {
  return new Intl.DateTimeFormat('pl-PL', { day: 'numeric', month: 'short' }).format(new Date(value.slice(0, 10) + 'T12:00:00'));
}
function duration(minutes: number | null) {
  return minutes == null ? 'brak danych' : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`;
}

function TrainList({ title, options, value, onChange, disabled }: {
  title: string; options: TrainOption[]; value: string; onChange: (ref: string) => void; disabled: boolean;
}) {
  return <fieldset className="fx-more" disabled={disabled}>
    <legend><h4>{title}</h4></legend>
    {options.length ? options.map(option => <label className="fx-flight" key={option.ref}>
      <input type="radio" name={title} checked={value === option.ref} onChange={() => onChange(option.ref)} />
      <div className="fx-flight-main">
        <strong>{day(option.departs)} · {hours(option.departs)} → {hours(option.arrives)}{option.arrives.slice(0, 10) !== option.departs.slice(0, 10) ? ' (+1 dzień)' : ''}</strong>
        <span>{duration(option.duration_minutes)} · {option.changes === 0 ? 'bez przesiadek' : `${option.changes} przesiad${option.changes === 1 ? 'ka' : 'ki'}`}</span>
        <small>{option.legs.map(leg => `${leg.title} (${leg.origin} → ${leg.destination})`).join(' · ')}</small>
      </div>
    </label>) : <p>Brak połączeń kolejowych w tym kierunku.</p>}
  </fieldset>;
}

export default function GroundOptions({ result, busy, selectedOfferIds, onChoose }: {
  result: GroundResult; busy: boolean; selectedOfferIds: string[]; onChoose: (quote: Quote) => void;
}) {
  const [outbound, setOutbound] = useState(result.outbound[0]?.ref ?? '');
  const [inbound, setInbound] = useState(result.inbound[0]?.ref ?? '');
  const [ticket, setTicket] = useState('');
  const [quote, setQuote] = useState<Quote | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');
  const currency = result.session.currency;

  async function chooseTrains() {
    setWorking(true); setError('');
    try {
      const price = ticket === '' ? null : Number(ticket);
      const { data } = await requestJson<Quote>('/api/ground/train-offer', {
        search_id: result.session.search_id, outbound_ref: outbound, return_ref: inbound, ticket_price_per_person: price,
      });
      setQuote(data);
      onChoose(data);
    } catch (e) { setError(e instanceof Error ? e.message : 'Nie udało się wybrać pociągów.'); }
    finally { setWorking(false); }
  }

  if (result.car) {
    return <div className="fx-more">
      <h4>Dojazd samochodem</h4>
      <Offer quote={result.car} selected={selectedOfferIds.includes(result.car.id)} onSelect={() => onChoose(result.car!)} />
      <p className="fx-disclaimer">{result.note}</p>
    </div>;
  }

  const canChoose = !!outbound && !!inbound && !busy && !working;
  return <div className="fx-ground">
    <TrainList title="Pociągi tam" options={result.outbound} value={outbound} onChange={ref => { setOutbound(ref); setQuote(null); }} disabled={busy || working} />
    <TrainList title="Pociągi z powrotem" options={result.inbound} value={inbound} onChange={ref => { setInbound(ref); setQuote(null); }} disabled={busy || working} />
    {result.outbound.length > 0 && result.inbound.length > 0 && <div className="fx-more">
      <label className="fx-ticket">Szacowana cena biletów tam i z powrotem na osobę ({currency}, opcjonalnie)
        <input type="number" min="0.01" step="0.01" value={ticket} onChange={e => { setTicket(e.target.value); setQuote(null); }} placeholder="Np. 180" />
      </label>
      <p className="fx-disclaimer">Bez ceny koszt pociągu będzie oznaczony w budżecie jako nieznany.</p>
      <button type="button" disabled={!canChoose} onClick={chooseTrains}>{working ? 'Zapisuję wybór…' : 'Wybieram te pociągi'}</button>
      {error && <p className="fx-error" role="alert">⚠ {error}</p>}
      {quote && <Offer quote={quote} selected={selectedOfferIds.includes(quote.id)} />}
    </div>}
    <p className="fx-disclaimer">{result.note}</p>
  </div>;
}
