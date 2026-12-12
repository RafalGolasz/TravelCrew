export type BookingLink = { url: string; fields: [string, string][] | null; label: string };

export function BookingAction({ link }: { link: BookingLink }) {
  return link.fields ? <form action={link.url} method="post" target="_blank" rel="noopener noreferrer">
    {link.fields.map(([name, value], index) => <input type="hidden" key={index} name={name} value={value} />)}
    <button className="offer-link" type="submit">{link.label}</button>
  </form> : <a className="offer-link" href={link.url} target="_blank" rel="noopener noreferrer">{link.label}</a>;
}

export type Quote = {
  journey_key?: string | null;
  id: string;
  kind: 'flight' | 'hotel';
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
  quote: Partial<Pick<Quote,'booking' | 'leg_links' | 'separate_tickets' | 'property_url'>>; historical:boolean;
}) {
  return <>
      {!historical && <>
        {quote.booking && <BookingAction link={quote.booking} />}
        {(quote.leg_links ?? []).map(link => <BookingAction key={link.label} link={link} />)}
        {!quote.booking && (quote.leg_links?.length ?? 0) < (quote.separate_tickets ? 2 : 1) &&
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
      <span className="offer-price">{quote.price == null ? 'Cena niepotwierdzona' : quote.price.toLocaleString('pl-PL', {
        style: 'currency', currency: quote.currency,
      })}</span>
      {quote.city && <small>Nocleg · {quote.city}</small>}
      {quote.separate_tickets && <small>Osobne bilety</small>}
      <small>{quote.source} · {new Date(quote.fetched_at).toLocaleString('pl-PL')}</small>
    </div>
    <div className="offer-actions">
      <BookingLinks quote={quote} historical={historical}/>
      {onSelect && <button className="offer-pick" type="button" onClick={onSelect} disabled={selected}>{selected ? '✓ Dodano do planu' : quote.kind === 'flight' ? 'Wybieram tę ofertę lotu' : 'Wybieram tę ofertę hotelu'}</button>}
    </div>
  </div>;
}

