import { isTransport, type OfferKind } from './tripResults';

export type BookingLink = { url: string; fields: [string, string][] | null; label: string };
export type CostLine = { label: string; amount: number | null; original?: string | null; url?: string | null; note?: string | null };

/** Składniki szacunku dojazdu (paliwo, winiety) i ostrzeżenia o kosztach bez wyceny. */
export function CostBreakdown({ lines, warnings, currency }: { lines?: CostLine[]; warnings?: string[]; currency: string }) {
  if (!lines?.length && !warnings?.length) return null;
  return <div className="cost-breakdown">
    {!!lines?.length && <ul>{lines.map(line => <li key={line.label}>
      <span>{line.url ? <a href={line.url} target="_blank" rel="noopener noreferrer">{line.label}</a> : line.label}
        {(line.original || line.note) && <small>{[line.original, line.note].filter(Boolean).join(' · ')}</small>}</span>
      <strong>{line.amount == null ? 'Cena do sprawdzenia' : line.amount.toLocaleString('pl-PL', { style: 'currency', currency })}</strong>
    </li>)}</ul>}
    {warnings?.map(warning => <p key={warning} className="cost-warning">⚠ {warning}</p>)}
  </div>;
}

export function BookingAction({ link }: { link: BookingLink }) {
  return link.fields ? <form action={link.url} method="post" target="_blank" rel="noopener noreferrer">
    {link.fields.map(([name, value], index) => <input type="hidden" key={index} name={name} value={value} />)}
    <button className="offer-link" type="submit">{link.label}</button>
  </form> : <a className="offer-link" href={link.url} target="_blank" rel="noopener noreferrer">{link.label}</a>;
}

export type Quote = {
  journey_key?: string | null;
  id: string;
  kind: OfferKind;
  estimated_price?: number | null;
  distance_km?: number | null;
  cost_breakdown?: CostLine[];
  cost_warnings?: string[];
  seller: string;
  title?: string | null;
  price: number | null;
  currency: string;
  fetched_at: string;
  source: string;
  booking: BookingLink | null;
  leg_links: BookingLink[];
  separate_tickets: boolean;
  city: string | null;
  property_url: string | null;
  status: 'available' | 'unconfirmed';
};

export function BookingLinks({quote, historical}: {
  quote: Partial<Pick<Quote,'booking' | 'leg_links' | 'separate_tickets' | 'property_url' | 'kind'>>; historical:boolean;
}) {
  return <>
      {!historical && <>
        {quote.booking && <BookingAction link={quote.booking} />}
        {(quote.leg_links ?? []).map(link => <BookingAction key={link.label} link={link} />)}
        {!quote.booking && quote.kind !== 'car' && (quote.leg_links?.length ?? 0) < (quote.separate_tickets ? 2 : 1) &&
          <small>{(quote.leg_links?.length ?? 0) ? 'Brakuje linku do drugiego biletu' : 'Link rezerwacyjny niedostępny'}</small>}
      </>}
      {quote.property_url && <a className="offer-link" href={quote.property_url} target="_blank" rel="noopener noreferrer">Strona obiektu</a>}
  </>;
}

export default function Offer({ quote, onSelect, selected = false, historical = false }: {
  quote: Quote; onSelect?: () => void; selected?: boolean; historical?: boolean;
}) {
  return <div className="offer-card" data-selected={selected || undefined}>
    <div className="offer-info">
      <strong>{quote.title || quote.seller}</strong>
      {quote.title && quote.seller && quote.title.trim().toLowerCase() !== quote.seller.trim().toLowerCase() && <span>Sprzedawca · {quote.seller}</span>}
      <span className="offer-price">{quote.price != null ? quote.price.toLocaleString('pl-PL', { style: 'currency', currency: quote.currency })
        : quote.estimated_price != null ? 'Szacunek: ' + quote.estimated_price.toLocaleString('pl-PL', { style: 'currency', currency: quote.currency })
        : 'Cena niepotwierdzona'}</span>
      {quote.distance_km != null && <small>{quote.distance_km.toLocaleString('pl-PL')} km w jedną stronę</small>}
      {quote.city && <small>Nocleg · {quote.city}</small>}
      <CostBreakdown lines={quote.cost_breakdown} warnings={quote.cost_warnings} currency={quote.currency} />
      {quote.separate_tickets && <small>Osobne bilety</small>}
      <small>{quote.source} · {new Date(quote.fetched_at).toLocaleString('pl-PL')}</small>
    </div>
    <div className="offer-actions">
      <BookingLinks quote={quote} historical={historical}/>
      {onSelect && <button className="offer-pick" type="button" onClick={onSelect} disabled={selected}>{selected ? '✓ Dodano do planu' : quote.kind === 'flight' ? 'Wybieram tę ofertę lotu' : isTransport(quote.kind) ? 'Wybieram ten dojazd' : 'Wybieram tę ofertę hotelu'}</button>}
    </div>
  </div>;
}

