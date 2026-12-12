import { useState } from 'react';
import type { Admission, ComparisonData, Place, Point, Variant } from './tripResults';

export function TicketFare({ fare, free }: { fare?: Admission | null; free?: boolean | null }) {
  if (!fare) return <small className="ticket-fare">{free === true ? 'Wstęp bezpłatny wg OSM' : free === false ? 'Wstęp płatny · cena do sprawdzenia' : 'Cena do sprawdzenia'}</small>;
  return <small className="ticket-fare">{fare.terms} · <a href={fare.url} target="_blank" rel="noopener noreferrer">Źródło</a>
    {' · '}{new Date(fare.checked + 'T12:00:00').toLocaleDateString('pl-PL')}</small>;
}

function mapEmbed(point: Point) {
  const bbox = [point.lon - .014, point.lat - .008, point.lon + .014, point.lat + .008];
  return 'https://www.openstreetmap.org/export/embed.html?' + new URLSearchParams({
    bbox: bbox.join(','), layer: 'mapnik', marker: point.lat + ',' + point.lon,
  });
}

export default function DayTimeline({variant, center}: { variant: Variant; center: ComparisonData['destination'] }) {
  const [place, setPlace] = useState<Place | null>(null);
  const point = place ?? center;
  return <div className="itinerary-grid">
    <section aria-label="Harmonogram dzienny">
      {variant.days.map((day, index) => <details key={day.date} className="itinerary-day" open={index === 0}>
        <summary><span className="day-index">Dzień {index + 1}</span>{new Date(day.date + 'T12:00:00').toLocaleDateString('pl-PL', { dateStyle: 'full' })}</summary>
        {day.weather && <p className="itinerary-meta">
          Open-Meteo · {day.weather.max_temp == null ? 'brak temperatury' : day.weather.max_temp + '°C'}
          {day.weather.precipitation != null && ' · opady ' + day.weather.precipitation + '%'}
        </p>}
        {day.note && <p>{day.note}</p>}
        <ol>{day.stops.map((stop, i) => <li key={stop.place.id} data-kind={stop.place.kind}>
          <button type="button" className="place-button" onClick={() => setPlace(stop.place)} aria-pressed={place?.id === stop.place.id}>
            <time>{stop.time}</time> {stop.place.name}
          </button>
          <small>{stop.place.kind === 'food' ? '♨ Gastronomia' : '◇ Atrakcja'} · {stop.place.category}
            {stop.hours_verified ? ' · godziny wg OSM: ' + stop.place.opening_hours : ' · godziny niezweryfikowane'}{stop.visit_minutes && ' · wizyta ' + stop.visit_minutes + ' min'}</small>
          {stop.reason && <small>{stop.reason}</small>}
          {stop.place.website && <a href={stop.place.website} target="_blank" rel="noopener noreferrer">Strona miejsca</a>}
          {stop.place.kind === 'food' && <small>{stop.place.price_level || 'Cena posiłku do sprawdzenia'}</small>}
          {stop.place.kind === 'attraction'  && <TicketFare fare={stop.place.admission} free={stop.place.free} />}
          {!stop.transport && i > 0 && <a target="_blank" rel="noopener noreferrer"
            href={'https://www.google.com/maps/dir/?api=1&origin=' + day.stops[i-1].place.lat + ',' + day.stops[i-1].place.lon
              + '&destination=' + stop.place.lat + ',' + stop.place.lon}>Sprawdź trasę do tego punktu</a>}
          {stop.transport && <small>↳ {stop.transport.mode === 'walking' ? 'Pieszo' : 'Samochodem'} · {
            Math.ceil(stop.transport.duration_seconds / 60)} min · {(stop.transport.distance_m / 1000).toFixed(1)} km (OSRM)</small>}
        </li>)}</ol>
        {day.event && <div className="scheduled-event"><strong>♪ Wydarzenie</strong> <time>{day.event.starts_at.slice(11,16)}</time> · <a href={day.event.url} target="_blank" rel="noopener noreferrer">{day.event.title}</a> · {day.event.venue}<TicketFare fare={day.event.admission} /></div>}
      </details>)}
      {variant.days.some(day => day.stops.some(stop => stop.transport)) && <small>
        Routing OSRM · dane © OpenStreetMap · <a href="https://www.openstreetmap.org/fixthemap"
          target="_blank" rel="noopener noreferrer">Zgłoś błąd mapy</a>
      </small>}
    </section>
    {point && <aside className="itinerary-map">
      <h3>{place?.name ?? center?.name}</h3>
      <iframe title={'Mapa: ' + (place?.name ?? center?.name)} src={mapEmbed(point)} loading="lazy" />
      <a href={'https://www.openstreetmap.org/?mlat=' + point.lat + '&mlon=' + point.lon + '#map=15/' + point.lat + '/' + point.lon}
        target="_blank" rel="noopener noreferrer">Otwórz w OpenStreetMap</a>
    </aside>}
  </div>;
}

