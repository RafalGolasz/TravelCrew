import { BookingLinks, CostBreakdown } from './Offers';
import { isTransport, money, type Offer, type TransportKind, type Variant } from './tripResults';

function Detail({name, value}: { name:string; value?:string | number | null }) {
  return <div><dt>{name}</dt><dd>{value ?? 'Brak danych'}</dd></div>;
}

const HEADINGS: Record<TransportKind, [string, string]> = {
  flight: ['✈  Przelot w obie strony', 'Lot'],
  train: ['🚆  Pociąg w obie strony', 'Pociąg'],
  car: ['🚗  Samochód w obie strony', 'Samochód'],
};

function Segments({offer:o}: {offer:Offer}) {
  const train = o.kind === 'train';
  return <>{([[train ? 'Tam' : 'Wylot',o.outbound], ['Powrót',o.inbound]] as const).map(([direction,segments])=>{
    const route = segments ?? [];
    return <div key={direction} className="flight-route"><small>{direction}</small>
      {route.length ? route.map((s,i)=><div key={i}><b>{s.origin} → {s.destination}</b>
        <span>{s.departs} → {s.arrives}</span><small>{s.airline} · {s.number}</small></div>) : <span>Brak danych odcinka</span>}</div>;
  })}
    <dl className="figure-list"><Detail name={train ? 'Czas przejazdów łącznie' : 'Czas lotów łącznie'} value={o.duration_minutes == null ? null : o.duration_minutes+' min'}/>
      <Detail name="Przesiadki łącznie" value={o.stops}/><Detail name="Pasażerowie" value={o.travelers}/></dl>
    {o.separate_tickets && <span className="state-pill partial">Osobne bilety</span>}
  </>;
}

function Car({offer:o, currency}: {offer:Offer; currency:string}) {
  return <><dl className="figure-list">
    <Detail name="Dystans w jedną stronę" value={o.distance_km == null ? null : o.distance_km.toLocaleString('pl-PL')+' km'}/>
    <Detail name="Czas jazdy tam i z powrotem" value={o.duration_minutes == null ? null : o.duration_minutes+' min'}/>
    <Detail name="Podróżni" value={o.travelers}/>
  </dl>
  <CostBreakdown lines={o.cost_breakdown} warnings={o.cost_warnings} currency={o.currency || currency} /></>;
}

function Hotel({offer:o}: {offer:Offer}) {
  return <dl className="figure-list"><Detail name="Położenie" value={o.address || o.city}/>
    <Detail name="Ocena gości" value={o.rating == null ? null : o.rating+'/5'}/>
    <Detail name="Standard" value={o.hotel_class ? o.hotel_class+' ★' : null}/>
    <Detail name="Zameldowanie" value={o.check_in}/><Detail name="Wymeldowanie" value={o.check_out}/>
    <Detail name="Liczba nocy" value={o.nights}/><Detail name="Goście" value={o.travelers}/><Detail name="Pokój" value={o.room}/>
  </dl>;
}

function Price({offer:o, currency, transport}: {offer:Offer; currency:string; transport:boolean}) {
  const label = transport ? 'Cena za grupę' : 'Cena całego pobytu';
  if (o.price != null) return <div className="journey-price"><small>{label}</small><strong>{money(o.price, o.currency || currency)}</strong></div>;
  if (o.estimated_price != null) return <div className="journey-price"><small>{o.kind === 'car' ? 'Szacowany koszt paliwa i winiet' : 'Szacowana cena biletów'}</small>
    <strong>{money(o.estimated_price, o.currency || currency)}</strong></div>;
  return <div className="journey-price"><small>{label}</small><strong>{o.kind === 'train' ? 'Cena biletów nieznana' : 'Brak aktualnej ceny'}</strong></div>;
}

export default function TransportAndStay({variant, historical}: {variant:Variant; historical:boolean}) {
  return <div className="journey-grid">{(['transport','hotel'] as const).map(category=>{
    const o=variant.offers.find(offer=>category === 'transport' ? isTransport(offer.kind) : offer.kind === 'hotel');
    const kind = o && isTransport(o.kind) ? o.kind : 'flight';
    const [heading, fallback] = category === 'transport' ? HEADINGS[kind] : ['⌂  Nocleg', 'Hotel'];
    return <article className="result-block journey-card" key={category}>
      <small>{o || category === 'hotel' ? heading : '➜  Dojazd'}</small>
      <h2>{o?.title || o?.seller || (o ? fallback : category === 'transport' ? 'Dojazd' : 'Hotel')}</h2>
      {o ? <>{o.kind === 'hotel' ? <Hotel offer={o}/> : o.kind === 'car' ? <Car offer={o} currency={variant.budget.currency}/> : <Segments offer={o}/>}
        <Price offer={o} currency={variant.budget.currency} transport={category === 'transport'}/>
        <small>{[o.source,o.seller].filter(Boolean).join(' · ')} · {new Date(o.fetched_at).toLocaleString('pl-PL')}</small>
        <div className="offer-actions"><BookingLinks quote={o} historical={historical}/></div></> : <p>Brak wybranej oferty w tym wariancie.</p>}
    </article>;
  })}</div>;
}
