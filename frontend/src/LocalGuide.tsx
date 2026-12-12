import type { ComparisonData } from './tripResults';
import { TicketFare } from './DayTimeline';

export default function LocalGuide({data}: {data:ComparisonData}) {
  return <details className="result-block guide"><summary>Przewodnik po okolicy</summary>
    {data.attractions && <section><h3>Co zwiedzić</h3>
      {data.attractions.length ? <ul>{data.attractions.map(p => <li key={p.id}>
        <a href={p.website || (p.source?.startsWith('https://') ? p.source : 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(p.name + ' ' + (data.destination?.name ?? '')))}
          target="_blank" rel="noopener noreferrer">{p.name}</a>
        <TicketFare fare={p.admission} free={p.free} /></li>)}</ul> : <p>Nie znaleziono atrakcji w pobliżu celu.</p>}</section>}
    {data.food && <section><h3>Gdzie zjeść</h3>
      {data.food.length ? <ul>{data.food.map(p => <li key={p.id}>{p.source?.startsWith('https://') ? <a href={p.source} target="_blank" rel="noopener noreferrer">{p.name}</a> : p.name}{p.cuisine && ' · ' + p.cuisine.split(';').join(', ')}
        {p.price_level && <small> · Poziom cen: {p.price_level}</small>}
        {p.rating != null && <small> · {p.rating}/5{p.reviews != null && ' (' + p.reviews + ' opinii)'}</small>}
        {' · '}<a target="_blank" rel="noopener noreferrer" href={p.website || ('https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(p.name + ' ' + (data.destination?.name ?? '')))}> {p.website ? 'Strona lokalu' : 'Zobacz na mapie'}</a></li>)}</ul> : <p>Nie znaleziono lokali w pobliżu celu.</p>}</section>}
    {!!data.events?.length && <section><h3>Wydarzenia w terminie podróży</h3>
      <ul>{data.events.map(e => <li key={e.url + e.starts_at}><time dateTime={e.starts_at}>{e.starts_at.slice(0, 16).replace('T', ' ')}</time>
        {' · '}<a href={e.url} target="_blank" rel="noopener noreferrer">{e.title}</a>{e.venue && ' · ' + e.venue}<TicketFare fare={e.admission} /></li>)}</ul></section>}
  </details>;
}
