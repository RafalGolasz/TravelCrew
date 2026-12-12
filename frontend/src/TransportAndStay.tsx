import { BookingLinks } from './Offers';
import { money, type Offer, type Variant } from './tripResults';

function Detail({name, value}: { name:string; value?:string | number | null }) {
  return <div><dt>{name}</dt><dd>{value ?? 'Brak danych'}</dd></div>;
}

function Flight({offer:o}: {offer:Offer}) {
  return <>{([['Wylot',o.outbound], ['Powrót',o.inbound]] as const).map(([direction,segments])=>{
    const route = segments ?? [];
    return <div key={direction} className="flight-route"><small>{direction}</small>
      {route.length ? route.map((s,i)=><div key={i}><b>{s.origin} → {s.destination}</b>
        <span>{s.departs} → {s.arrives}</span><small>{s.airline} · {s.number}</small></div>) : <span>Brak danych odcinka</span>}</div>;
  })}
    <dl className="figure-list"><Detail name="Czas lotów łącznie" value={o.duration_minutes == null ? null : o.duration_minutes+' min'}/>
      <Detail name="Przesiadki łącznie" value={o.stops}/><Detail name="Pasażerowie" value={o.travelers}/></dl>
    {o.separate_tickets && <span className="state-pill partial">Osobne bilety</span>}
  </>;
}

function Hotel({offer:o}: {offer:Offer}) {
  return <dl className="figure-list"><Detail name="Położenie" value={o.address || o.city}/>
    <Detail name="Ocena gości" value={o.rating == null ? null : o.rating+'/5'}/>
    <Detail name="Standard" value={o.hotel_class ? o.hotel_class+' ★' : null}/>
    <Detail name="Zameldowanie" value={o.check_in}/><Detail name="Wymeldowanie" value={o.check_out}/>
    <Detail name="Liczba nocy" value={o.nights}/><Detail name="Goście" value={o.travelers}/><Detail name="Pokój" value={o.room}/>
  </dl>;
}

export default function TransportAndStay({variant, historical}: {variant:Variant; historical:boolean}) {
  return <div className="journey-grid">{(['flight','hotel'] as const).map(kind=>{
    const o=variant.offers.find(offer=>offer.kind === kind);
    return <article className="result-block journey-card" key={kind}>
      <small>{kind==='flight' ? '✈  Przelot w obie strony' : '⌂  Nocleg'}</small>
      <h2>{o?.title || o?.seller || (kind==='flight' ? 'Lot' : 'Hotel')}</h2>
      {o ? <>{kind==='flight' ? <Flight offer={o}/> : <Hotel offer={o}/>}
        <div className="journey-price"><small>{kind==='flight' ? 'Cena za grupę' : 'Cena całego pobytu'}</small>
          <strong>{o.price == null ? 'Brak aktualnej ceny' : money(o.price,o.currency || variant.budget.currency)}</strong></div>
        <small>{[o.source,o.seller].filter(Boolean).join(' · ')} · {new Date(o.fetched_at).toLocaleString('pl-PL')}</small>
        <div className="offer-actions"><BookingLinks quote={o} historical={historical}/></div></> : <p>Brak wybranej oferty w tym wariancie.</p>}
    </article>;
  })}</div>;
}

