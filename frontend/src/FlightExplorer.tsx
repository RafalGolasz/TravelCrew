import { useEffect, useMemo, useState, type FormEvent } from 'react';
import './flight-explorer.css';
import { startWorkflow, requestJson } from './api';
import type { SavedSearch } from './Profile';
import Offer, { type Quote } from './Offers';
import GroundOptions, { type GroundResult } from './GroundOptions';
import { TRANSPORT_LABELS, type TransportKind } from './tripResults';

export type TravelRequirements = {
  destination_city?: string | null;
  origin: string | null;
  destination: string | null;
  departure_date: string | null;
  return_date: string | null;
  month: number | null;
  preferred_month?: string | null;
  duration_days: number | null;
  travelers: number | null;
  estimates_per_person?: Record<string, number | string>;
  strict_budget?: boolean;
  budget_amount: number | null;
  currency: string | null;
  interests: string[];
  constraints: string[];
};

type CalendarItem = {
  departure_date: string;
  return_date: string;
  nights: number;
  price: number | null;
  fetched_at: string | null;
  low_price: boolean;
};
export type CalendarResult = {
  search_id: string;
  origin_iata: string;
  destination_iata: string;
  month: string;
  adults: number;
  currency: string;
  fetched_at: string;
  request_count: number;
  min_nights?: number | null;
  max_nights?: number | null;
  mode?: 'calendar' | 'exact';
  transport?: TransportKind;
  items: CalendarItem[];
  warning?: string;
  archive?: {
    term: CalendarItem | null;
    outbound: FlightDetails | null;
    returning: FlightDetails | null;
    hotels: HotelComparison | null;
  } | null;
};
type FlightOption = {
  airline: string;
  departure_time: string | null;
  arrival_time: string | null;
  duration_minutes: number | null;
  stops: number | null;
  price: number | null;
  departure_token: string | null;
  offer_ref: string | null;
  flight_numbers: string[];
};
type FlightDetails = {
  direction: 'outbound' | 'return';
  currency: string;
  date: string;
  options: FlightOption[];
  fetched_at: string;
  note: string;
};
type Hotel = { name: string; price_total: number | null; url: string | null; offer_ref: string | null; fetched_at: string | null };

type HotelComparison = {
  currency: string;
  fetched_at: string;
  compared: Array<{
    departure_date: string;
    return_date: string;
    nights: number;
    calendar_flight_price: number | null;
    hotel: Hotel | null;
    alternatives: Hotel[];
    indicative_total: number | null;
    error: string | null;
  }>;
  note: string;
};

export type FlightChoice = {
  departure_date: string;
  return_date: string;
  origin_iata: string;
  destination_iata: string;
  travelers: number;
  currency: string;
  quote?: Quote;
  hotelCity?: string;
};

type Props = {
  requirements: TravelRequirements | null;
  onSearch: (requirements: TravelRequirements) => void;
  selectedOfferIds: string[];
  compareAlternatives: boolean;
  onCandidates: (choices: FlightChoice[]) => void;
  onChoose: (values: FlightChoice) => void;
  disabled?: boolean;
  canSave: boolean;
  onSignIn: () => void;
  restored?: CalendarResult | null;
};

const CITY_AIRPORTS: Record<string, string> = {
  'katowice': 'KTW', 'kraków': 'KRK', 'krakow': 'KRK',
  'warszawa': 'WAW', 'warsaw': 'WAW', 'gdańsk': 'GDN',
  'gdansk': 'GDN', 'wrocław': 'WRO', 'wroclaw': 'WRO',
  'poznań': 'POZ', 'poznan': 'POZ', 'barcelona': 'BCN',
  'lizbona': 'LIS', 'lisbon': 'LIS', 'porto': 'OPO',
  'rzym': 'FCO', 'rome': 'FCO', 'mediolan': 'MXP',
  'paryż': 'CDG', 'paris': 'CDG', 'londyn': 'LHR',
  'london': 'LHR', 'madryt': 'MAD', 'madrid': 'MAD',
  'palermo': 'PMO', 'bari': 'BRI',
};

export function codeFor(text: string | null): string | null {
  if (!text) return null;
  const code = text.toUpperCase().trim().match(/^[A-Z]{3}$|\([A-Z]{3}\)/);
  if (code) return code[0].replace(/[()]/g, '');
  return CITY_AIRPORTS[text.toLowerCase().trim()] ?? null;
}

function money(value: number | null, currency: string) {
  if (value == null) return 'Brak ceny';
  return new Intl.NumberFormat('pl-PL', { style: 'currency', currency }).format(value);
}
function localDay(value: string, withYear = false) {
  return new Intl.DateTimeFormat('pl-PL', { day: 'numeric', month: 'short', year: withYear ? 'numeric' : undefined }).format(new Date(`${value}T12:00:00`));
}
function monthTitle(month: string) {
  return new Intl.DateTimeFormat('pl-PL', { month: 'long', year: 'numeric' }).format(new Date(`${month}-01T12:00:00`));
}
function toMonthDate(month: string, d: number) {
  return `${month}-${String(d).padStart(2, '0')}`;
}
function datePart(time?: string | null) { return time ? time.slice(-5) : '—'; }
function duration(minutes: number | null) {
  return minutes == null ? 'brak danych' : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`;
}
const CITY_BY_AIRPORT: Record<string, string> = {
  KTW: 'Katowice', KRK: 'Kraków', WAW: 'Warszawa', GDN: 'Gdańsk', WRO: 'Wrocław', POZ: 'Poznań',
  BCN: 'Barcelona', LIS: 'Lizbona', OPO: 'Porto', FCO: 'Rzym', CIA: 'Rzym', MXP: 'Mediolan',
  CDG: 'Paryż', LHR: 'Londyn', MAD: 'Madryt', PMO: 'Palermo', BRI: 'Bari',
};

function getCity(text: string | null) {
  if (!text) return '';
  return CITY_BY_AIRPORT[codeFor(text) ?? ''] ?? (/^[A-Z]{3}$/.test(text) ? '' : text.replace(/\s*\([A-Z]{3}\)\s*/g, '').trim());
}

/** Orientacyjna cena litra benzyny, tylko jako wartość startowa formularza. */
const FUEL_PRICE: Record<string, string> = { PLN: '6.20', EUR: '1.75', USD: '1.00' };

function message(reason: unknown, fallback: string) {
  return reason instanceof Error ? reason.message : fallback;
}

function parseTags(text: string) {
  return text.split(',').map(tag => tag.trim()).filter(Boolean);
}

function nextMonth() {
  const today = new Date();
  const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
  return tomorrow.getFullYear() + '-' + String(tomorrow.getMonth() + 1).padStart(2, '0');
}

export default function FlightExplorer({ requirements, compareAlternatives, onCandidates, onChoose, disabled, restored, canSave, onSignIn, onSearch, selectedOfferIds }: Props) {
  const [mode, setMode] = useState<'calendar' | 'exact'>('exact');
  const [travel, setTravel] = useState<TransportKind>('flight');
  const [fuelConsumption, setFuelConsumption] = useState('7');
  const [fuelPrice, setFuelPrice] = useState(FUEL_PRICE.PLN);
  const [ground, setGround] = useState<GroundResult | null>(null);
  const byAir = travel === 'flight';
  const [departureDate, setDepartureDate] = useState('');
  const [returnDate, setReturnDate] = useState('');
  const [exactResult, setExactResult] = useState(false);
  const [historical, setHistorical] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedSearch, setSavedSearch] = useState<string | null>(null);
  const [requests, setRequests] = useState<number | null>(null);
  const [quotes, setQuotes] = useState<{ item: CalendarItem; offers: Quote[] } | null>(null);
  const [origin, setOrigin] = useState('');
  const [destination, setDestination] = useState('');
  const [city, setCity] = useState('');
  const [searchCity, setSearchCity] = useState('');
  const [estimates, setEstimates] = useState<Record<string,string>>({});
  const [strict, setStrict] = useState(false);
  const [budget, setBudget] = useState('');
  const [interests, setInterests] = useState('');
  const [constraints, setConstraints] = useState('');
  const [flightError, setFlightError] = useState('');
  const [hotelError, setHotelError] = useState('');
  const [month, setMonth] = useState(nextMonth);
  const [minNights, setMinNights] = useState(4);
  const [maxNights, setMaxNights] = useState(4);
  const [allowExtraLength, setAllowExtraLength] = useState(false);
  const [adults, setAdults] = useState(2);
  const [currency, setCurrency] = useState('PLN');
  const [calendar, setCalendar] = useState<CalendarResult | null>(null);
  const [selected, setSelected] = useState<CalendarItem | null>(null);
  const [flightDetails, setFlightDetails] = useState<FlightDetails | null>(null);
  const [outboundToken, setOutboundToken] = useState<string | null>(null);
  const [returns, setReturns] = useState<FlightDetails | null>(null);
  const [hotels, setHotels] = useState<HotelComparison | null>(null);
  const [sortFlights, setSortFlights] = useState<'quality' | 'price'>('quality');
  const [busy, setBusy] = useState<null | 'exact' | 'calendar' | 'details' | 'returns' | 'hotels' | 'offers'>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!requirements) return;
    // Kody lotnisk tylko dla lotów; samochód i pociąg szukają po nazwie miasta.
    const departure = byAir ? codeFor(requirements.origin) : requirements.origin;
    const arrival = byAir ? codeFor(requirements.destination) : requirements.destination;
    if (departure) setOrigin(departure);
    if (arrival) setDestination(arrival);
    if (requirements.destination) setCity(current => current || getCity(requirements.destination));
    setStrict(!!requirements.strict_budget);
    setEstimates(Object.fromEntries(Object.entries(requirements.estimates_per_person ?? {}).map(([k,v]) => [k,String(v)])));
    if (requirements.budget_amount != null) setBudget(String(requirements.budget_amount));
    if (requirements.travelers && requirements.travelers <= 8) setAdults(requirements.travelers);
    if (requirements.departure_date) setDepartureDate(requirements.departure_date);
    if (requirements.return_date) setReturnDate(requirements.return_date);
    if (requirements.currency && ['PLN','EUR','USD'].includes(requirements.currency)) setCurrency(requirements.currency);
    if (requirements.preferred_month) {
      setMonth(requirements.preferred_month);
    } else if (requirements.month) {
      const now = new Date();
      const year = requirements.month < now.getMonth() + 1 ? now.getFullYear() + 1 : now.getFullYear();
      setMonth(`${year}-${String(requirements.month).padStart(2,'0')}`);
    }
    if (requirements.duration_days && requirements.duration_days >= 2 && requirements.duration_days <= 22) {
      setMinNights(requirements.duration_days - 1);
      setMaxNights(requirements.duration_days - 1);
    }
  }, [requirements?.origin, requirements?.destination, requirements?.travelers, requirements?.currency, requirements?.month, requirements?.departure_date, requirements?.return_date, requirements?.preferred_month, requirements?.duration_days, requirements?.budget_amount, requirements?.strict_budget, requirements?.estimates_per_person]);

  useEffect(() => {
    if (!requirements) return;
    setInterests(requirements.interests.join(', '));
    setConstraints(requirements.constraints.join(', '));
  }, [requirements?.interests, requirements?.constraints]);

  useEffect(() => {
    if (!restored) return;
    const exact = restored.mode === 'exact';
    setHistorical(true);
    setExactResult(exact);
    setTravel(restored.transport ?? 'flight');
    setGround(null);
    setMode(exact ? 'exact' : 'calendar');
    setCalendar(restored);
    setOrigin(restored.origin_iata);
    setDestination(restored.destination_iata);
    setCity(getCity(restored.destination_iata));
    setSearchCity(getCity(restored.destination_iata));
    setFlightError(''); setHotelError('');
    setMonth(restored.month);
    setMinNights(restored.min_nights ?? 4);
    setMaxNights(restored.max_nights ?? restored.min_nights ?? 4);
    setAllowExtraLength(false);
    setAdults(restored.adults);
    setCurrency(restored.currency);
    setDepartureDate(exact ? restored.items[0]?.departure_date ?? '' : '');
    setReturnDate(exact ? restored.items[0]?.return_date ?? '' : '');
    setSelected(restored.archive?.term ?? (exact ? restored.items[0] ?? null : null));
    setFlightDetails(restored.archive?.outbound ?? null);
    setReturns(restored.archive?.returning ?? null);
    setHotels(restored.archive?.hotels ?? null);
    setQuotes(null); setRequests(null); setError('');
    setSavedSearch(restored.search_id);
  }, [restored]);

  async function saveSearch() {
    if (!calendar) return;
    setSaving(true);
    setError('');
    try {
      await requestJson<SavedSearch>('/api/profile/searches', { search_id: calendar.search_id });
      setSavedSearch(calendar.search_id);
    } catch (err) { setError(err instanceof Error ? err.message : 'Nie udało się zapisać wyniku.'); }
    finally { setSaving(false); }
  }

  const bestOnDay = useMemo(() => {
    const map = new Map<string, CalendarItem>();
    for (const item of calendar?.items ?? []) {
      if (!map.has(item.departure_date) || (item.price ?? Infinity) < (map.get(item.departure_date)!.price ?? Infinity)) {
        map.set(item.departure_date, item);
      }
    }
    return map;
  }, [calendar]);
  const sorted = useMemo(() => [...(calendar?.items ?? [])].sort((a,b) => (a.price ?? Infinity) - (b.price ?? Infinity) || a.departure_date.localeCompare(b.departure_date)), [calendar]);
  const minimumPrice = sorted[0]?.price;
  const displayMonth = calendar?.month ?? month;
  const year = Number(displayMonth.slice(0, 4));
  const monthIndex = Number(displayMonth.slice(5, 7)) - 1;
  const days = new Date(year, monthIndex + 1, 0).getDate();
  const startingDay = (new Date(year, monthIndex, 1).getDay() + 6) % 7;
  const cheapestForDay = sorted.slice(0, 5);
  const requestCount = maxNights - minNights + 1;
  const validLengthRange = requestCount >= 1 && requestCount <= (allowExtraLength ? 4 : 3);
  const shownOptions = useMemo(() => {
    const options = [...(flightDetails?.options ?? [])];
    if (sortFlights === 'price') return options.sort((a,b)=>(a.price ?? Infinity) - (b.price ?? Infinity));
    return options;
  }, [flightDetails, sortFlights]);

  const overLimit = (requirements?.travelers ?? 0) > 8;

  async function search<T>(path: string, payload?: unknown): Promise<T> {
    setRequests(null);
    const { data, requests } = await requestJson<T>('/api/flights' + path, payload);
    setRequests(requests);
    return data;
  }

  function datePayload(source: CalendarResult, item: CalendarItem) {
    return { search_id: source.search_id, departure_date: item.departure_date, return_date: item.return_date };
  }

  async function loadExactOffers(source: CalendarResult, item: CalendarItem, hotelCity: string) {
    const [flights, hotels] = await Promise.allSettled([
      requestJson<FlightDetails>('/api/flights/details', datePayload(source, item)),
      requestJson<HotelComparison>('/api/flights/compare-hotels', { search_id: source.search_id, city: hotelCity }),
    ]);
    if (flights.status === 'fulfilled') setFlightDetails(flights.value.data);
    else setFlightError(message(flights.reason, 'Nie udało się pobrać lotów.'));
    if (hotels.status === 'fulfilled') setHotels(hotels.value.data);
    else setHotelError(message(hotels.reason, 'Nie udało się pobrać noclegów.'));
    if (flights.status === 'fulfilled' && hotels.status === 'fulfilled') {
      setRequests(flights.value.requests + hotels.value.requests);
    }
  }

  function resetResults() {
    setCalendar(null); setSelected(null); setHistorical(false); setSavedSearch(null);
    setFlightDetails(null); setReturns(null); setHotels(null); setQuotes(null); setGround(null);
  }

  async function searchGround() {
    const from = origin.trim();
    const to = destination.trim();
    if (from.length < 2 || to.length < 2 || from.toLowerCase() === to.toLowerCase()) {
      setError('Wpisz dwa różne miasta: miejsce wyjazdu i cel podróży.'); return;
    }
    const hotelCity = city.trim() || to;
    if (!departureDate || !returnDate || returnDate <= departureDate) {
      setError('Wpisz datę powrotu późniejszą od daty wyjazdu.'); return;
    }
    if (travel === 'car' && !(Number(fuelPrice) > 0 && Number(fuelConsumption) > 0)) {
      setError('Podaj spalanie i cenę paliwa, aby oszacować koszt przejazdu.'); return;
    }
    startWorkflow();
    setBusy('exact'); setError(''); setFlightError(''); setHotelError('');
    resetResults();
    setSearchCity(hotelCity);
    setCity(hotelCity);
    onSearch({ origin: from, destination: to, destination_city: hotelCity, travelers: adults, currency, strict_budget: strict, budget_amount: Number(budget),
      estimates_per_person: Object.fromEntries(Object.entries(estimates).filter(([,v]) => v !== '')),
      departure_date: departureDate, return_date: returnDate,
      preferred_month: departureDate.slice(0, 7), month: Number(departureDate.slice(5, 7)), duration_days: null,
      interests: parseTags(interests), constraints: parseTags(constraints) });
    try {
      const { data, requests: groundCalls } = await requestJson<GroundResult>('/api/ground/search', {
        mode: travel, origin: from, destination: to, departure_date: departureDate, return_date: returnDate, adults, currency,
        ...(travel === 'car' ? { fuel_consumption: Number(fuelConsumption), fuel_price: Number(fuelPrice) } : {}),
      });
      setGround(data);
      setCalendar(data.session);
      setExactResult(true);
      const term = data.session.items[0];
      setSelected(term);
      if (data.car) onCandidates([choice(data.session, term, data.car, hotelCity)]);
      try {
        const hotelsResult = await requestJson<HotelComparison>('/api/flights/compare-hotels', { search_id: data.session.search_id, city: hotelCity });
        setHotels(hotelsResult.data);
        setRequests(groundCalls + hotelsResult.requests);
      } catch (e) { setHotelError(message(e, 'Nie udało się pobrać noclegów.')); setRequests(groundCalls); }
    } catch (e) { setError(message(e, 'Nie udało się wyszukać dojazdu.')); }
    finally { setBusy(null); }
  }

  async function searchCalendar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (overLimit) return;
    if (!byAir) { await searchGround(); return; }
    if (mode === 'calendar' && !validLengthRange) {
      setError('Wybierz do trzech długości pobytu lub potwierdź czwarte zapytanie.'); return;
    }
    const exact = mode === 'exact';
    const from = codeFor(origin);
    const to = codeFor(destination);
    if (!from || !to || from === to) {
      setError('Wybierz dwa różne lotniska z listy lub wpisz ich kody IATA.'); return;
    }
    const hotelCity = city.trim() || getCity(to);
    if (hotelCity.length < 2) {
      setError('Wpisz miasto, w którym chcesz znaleźć nocleg.'); return;
    }
    if (exact && (!departureDate || !returnDate || returnDate <= departureDate)) {
      setError('Wpisz datę powrotu późniejszą od daty wylotu.'); return;
    }
    startWorkflow();
    const travelMonth = exact ? departureDate.slice(0, 7) : month;
    const base = { origin_iata: from, destination_iata: to, adults, currency };
    setBusy(exact ? 'exact' : 'calendar'); setError(''); setFlightError(''); setHotelError('');
    resetResults();
    setSearchCity(hotelCity);
    setCity(hotelCity);
    onSearch({ origin: from, destination: to, destination_city: hotelCity, travelers: adults, currency, strict_budget: strict, budget_amount: Number(budget),
      estimates_per_person: Object.fromEntries(Object.entries(estimates).filter(([,v]) => v !== '')),
      departure_date: exact ? departureDate : null, return_date: exact ? returnDate : null,
      preferred_month: travelMonth, month: Number(travelMonth.slice(5, 7)), duration_days: null,
      interests: parseTags(interests), constraints: parseTags(constraints) });
    try {
      const response = await search<CalendarResult>(exact ? '/exact' : '/calendar', exact ? {
        ...base, departure_date: departureDate, return_date: returnDate,
      } : { ...base, month, min_nights: minNights, max_nights: maxNights, allow_extra_length: allowExtraLength });
      setCalendar(response);
      setExactResult(exact);
      if (exact && response.items[0]) {
        const term = response.items[0];
        setSelected(term);
        setRequests(null);
        await loadExactOffers(response, term, hotelCity);
      }
    } catch (e) { setError(message(e, 'Nie udało się rozpocząć wyszukiwania.')); }
    finally { setBusy(null); }
  }

  function selectDay(item: CalendarItem) {
    setSelected(item); setFlightDetails(null); setReturns(null); setQuotes(null); setError(''); setFlightError('');
  }

  async function fetchDetails() {
    if (!calendar || !selected || historical) return;
    setSavedSearch(null);
    setBusy('details'); setFlightError(''); setError(''); setQuotes(null); setFlightDetails(null); setReturns(null);
    try {
      const response = await search<FlightDetails>('/details', {
        search_id: calendar.search_id,
        departure_date: selected.departure_date, return_date: selected.return_date,
      });
      setFlightDetails(response);
    } catch (e) { setFlightError(message(e, 'Nie udało się pobrać lotów.')); }
    finally { setBusy(null); }
  }

  async function fetchReturns(token: string) {
    if (!calendar || !selected || historical) return;
    setSavedSearch(null);
    setBusy('returns'); setError(''); setQuotes(null); setReturns(null);
    try {
      const response = await search<FlightDetails>('/return-options', {
        search_id: calendar.search_id,
        departure_date: selected.departure_date, return_date: selected.return_date,
        departure_token: token,
      });
      setReturns(response);
      setOutboundToken(token);
    } catch (e) { setError(e instanceof Error ? e.message : 'Błąd lotów powrotnych'); }
    finally { setBusy(null); }
  }

  async function compareHotels() {
    if (!calendar || historical) return;
    setSavedSearch(null);
    setBusy('hotels'); setHotelError(''); setError(''); setQuotes(null); setHotels(null);
    try {
      const response = await search<HotelComparison>('/compare-hotels', {
        search_id: calendar.search_id, city: searchCity,
      });
      setHotels(response);
    } catch (e) { setHotelError(message(e, 'Nie udało się pobrać noclegów.')); }
    finally { setBusy(null); }
  }

  async function showQuotes(ref: string, item: CalendarItem) {
    if (!calendar || historical) return;
    setBusy('offers'); setError(''); setQuotes(null);
    try {
      const path = '/api/flights/offers/';
      const primary = await requestJson<{ offers: Quote[] }>(path + ref);
      const offers = primary.data.offers;
      let choices = offers;
      let calls = primary.requests;
      if (compareAlternatives && offers.length) {
        const term = hotels?.compared.find(h => h.departure_date === item.departure_date && h.return_date === item.return_date);
        const refs = offers[0].kind === 'flight' ? returns?.options.map(f => f.offer_ref)
          : [term?.hotel, ...(term?.alternatives ?? [])].map(h => h?.offer_ref);
        const refSet = new Set(refs?.filter((id): id is string => !!id && id !== ref).slice(0, offers[0].kind === 'hotel' ? 2 : 1));
        if (offers[0].kind === 'flight' && outboundToken) {
          const other = flightDetails?.options.find(f => f.departure_token && f.departure_token !== outboundToken);
          if (other) {
            try {
              const pairs = await requestJson<FlightDetails>('/api/flights/return-options', {
                ...datePayload(calendar,item), departure_token:other.departure_token, for_comparison:true,
              });
              calls += pairs.requests;
              const alternative = pairs.data.options.find(f => f.offer_ref)?.offer_ref;
              if (alternative) refSet.add(alternative);
            } catch { setError('Nie udało się sprawdzić alternatywnego wylotu. Pozostałe oferty są dostępne.'); }
          }
        }
        refSet.delete(ref);
        const checked = await Promise.allSettled([...refSet].map(id => requestJson<{offers:Quote[]}>(path + id)));
        for (const response of checked) {
          if (response.status === 'fulfilled') {
            calls += response.value.requests;
            choices = [...choices, ...response.value.data.offers];
          } else {
            setError('Część alternatywnych ofert jest chwilowo niedostępna. Porównanie obejmuje sprawdzone ceny.');
          }
        }
      }
      setRequests(calls);
      onCandidates(choices.map(quote => choice(calendar, item, quote)));
      setQuotes({ item, offers });
      if (offers.length === 1) choose(item, offers[0]);
      else requestAnimationFrame(() => document.getElementById('booking-options')?.scrollIntoView({ block: 'center' }));
    } catch (e) { setError(e instanceof Error ? e.message : 'Błąd opcji rezerwacji'); }
    finally { setBusy(null); }
  }

  function choice(source: CalendarResult, item: CalendarItem, quote?: Quote, hotelCity = searchCity): FlightChoice {
    return { departure_date: item.departure_date, return_date: item.return_date,
      origin_iata: source.origin_iata, destination_iata: source.destination_iata,
      travelers: source.adults, currency: source.currency, quote, hotelCity };
  }

  function choose(item: CalendarItem, quote?: Quote) {
    if (calendar) onChoose(choice(calendar, item, quote));
  }

  return <section className="fx" id="flight-explorer">
    <div className="fx-heading"><div><h2>Dane podróży</h2><p>{byAir ? 'Wyszukiwanie ofert przez Google Flights i Google Hotels.'
      : travel === 'car' ? 'Trasa samochodowa z OpenStreetMap, szacowany koszt paliwa i hotele z Google Hotels.'
      : 'Rozkład pociągów z Google Maps i hotele z Google Hotels.'}</p></div></div>
    <form className="fx-form" onSubmit={searchCalendar}>
      <fieldset disabled={disabled || busy !== null}>
      <div className="fx-fields">
        <label>Środek transportu<select value={travel} onChange={e=>{
          const next = e.target.value as TransportKind;
          setTravel(next); resetResults(); setError('');
          if (next !== 'flight') { setMode('exact'); setOrigin(current => getCity(current) || current); setDestination(current => getCity(current) || current); }
        }}>{(Object.keys(TRANSPORT_LABELS) as TransportKind[]).map(kind => <option key={kind} value={kind}>{TRANSPORT_LABELS[kind]}</option>)}</select></label>
        <label>{byAir ? 'Lotnisko wylotu' : 'Miejsce wyjazdu'}<input value={origin} onChange={e=>setOrigin(e.target.value)} list={byAir ? 'airport-options' : 'city-options'}
          placeholder={byAir ? 'Np. Katowice (KTW)' : 'Np. Katowice'} maxLength={100} required/></label>
        <label>{byAir ? 'Lotnisko docelowe' : 'Cel podróży'}<input value={destination} onChange={e=>{
          setDestination(e.target.value); setCity(byAir ? getCity(e.target.value) : e.target.value);
        }} list={byAir ? 'airport-options' : 'city-options'} placeholder={byAir ? 'Np. Rzym (FCO)' : 'Np. Kraków'} maxLength={100} required/></label>
        <datalist id="airport-options">{Object.entries(CITY_BY_AIRPORT).map(([code, name]) =>
          <option key={code} value={name + ' (' + code + ')'} />)}</datalist>
        <datalist id="city-options">{[...new Set(Object.values(CITY_BY_AIRPORT))].map(name => <option key={name} value={name} />)}</datalist>
        <label>Miasto noclegu<input value={city} onChange={e=>setCity(e.target.value)} placeholder="Np. Rzym" maxLength={100} required/></label>
        <label>Termin<select value={mode} onChange={e=>setMode(e.target.value as typeof mode)} disabled={!byAir}>
          <option value="exact">Dokładne daty</option>{byAir && <option value="calendar">Cały miesiąc</option>}
        </select></label>
        {mode === 'calendar' ? <>
          <label>Miesiąc wyjazdu<input type="month" value={month} onChange={e=>setMonth(e.target.value)} required/></label>
          <label>Minimum nocy<input type="number" value={minNights} min={1} max={21} onChange={e=>{ const n=Number(e.target.value); setMinNights(n); setMaxNights(current=>Math.max(n,Math.min(current,n+3))); }} required/></label>
          <label>Maksimum nocy<input type="number" value={maxNights} min={minNights} max={Math.min(21,minNights+3)} onChange={e=>setMaxNights(Number(e.target.value))} required/></label>
        </> : <>
          <label>{byAir ? 'Wylot' : 'Wyjazd'}<input type="date" value={departureDate} onChange={e=>setDepartureDate(e.target.value)} required/></label>
          <label>Powrót<input type="date" value={returnDate} onChange={e=>setReturnDate(e.target.value)} required/></label>
        </>}
        <label>Liczba dorosłych<input type="number" value={overLimit ? (requirements?.travelers ?? '') : adults} min={1} max={8} disabled={overLimit} onChange={e=>setAdults(Number(e.target.value))} required/></label>
        <label>Budżet całej grupy<input type="number" value={budget} onChange={e=>setBudget(e.target.value)}
          min={1} step="0.01" required placeholder="Np. 4000"/></label>
        <label>Waluta<select value={currency} onChange={e=>{
          if (fuelPrice === FUEL_PRICE[currency]) setFuelPrice(FUEL_PRICE[e.target.value]);
          setCurrency(e.target.value);
        }}><option>PLN</option><option>EUR</option><option>USD</option></select></label>
        {travel === 'car' && <>
          <label>Spalanie (l/100 km)<input type="number" min="0.1" max="30" step="0.1" value={fuelConsumption} onChange={e=>setFuelConsumption(e.target.value)} required/></label>
          <label>Cena paliwa ({currency}/l)<input type="number" min="0.01" max="100" step="0.01" value={fuelPrice} onChange={e=>setFuelPrice(e.target.value)} required/></label>
        </>}
      </div>
      <label className="budget-toggle"><input type="checkbox" checked={strict} onChange={e => setStrict(e.target.checked)} /> Budżet nieprzekraczalny</label>
      <details><summary>Szacowane dodatkowe wydatki na osobę za cały pobyt</summary>
        <div className="fx-fields">{Object.entries({food:'Wyżywienie',local:'Transport lokalny',tickets:'Bilety poza potwierdzonymi cenami',other:'Pozostałe wydatki'}).map(([key,label]) =>
          <label key={key}>{label} ({currency})<input type="number" min="0" step=".01" value={estimates[key] ?? ''}
            onChange={e => setEstimates({...estimates,[key]:e.target.value})}/></label>)}</div></details>
      <div className="fx-fields trip-preferences">
        <label>Zainteresowania<input value={interests} onChange={e=>setInterests(e.target.value)} maxLength={400}
          placeholder="Np. Sylwester, lokalne jedzenie"/></label>
        <label>Ograniczenia<input value={constraints} onChange={e=>setConstraints(e.target.value)} maxLength={400}
          placeholder="Np. bez nocnych przesiadek"/></label>
      </div>
      {mode === 'calendar' && requestCount === 4 && <label className="calendar-consent">
        <input type="checkbox" checked={allowExtraLength} onChange={event => setAllowExtraLength(event.target.checked)} />
        Sprawdź wszystkie cztery długości pobytu, z maksymalnie czterema zapytaniami
      </label>}
      {overLimit && <p role="status">Wyszukiwarka obsługuje do 8 dorosłych. Plan zachowuje grupę {requirements?.travelers} osób.</p>}
      <div className="fx-form-actions">
        {mode === 'calendar' && <p>Maksymalnie {Math.max(0,requestCount)} zapytań kalendarza, po jednym na długość pobytu.</p>}
        <button disabled={overLimit || (mode === 'calendar' && !validLengthRange)} type="submit">
          {!byAir ? (busy === 'exact' ? 'Szukam dojazdu i noclegów…' : travel === 'car' ? 'Wyznacz trasę i szukaj noclegów' : 'Szukaj pociągów i noclegów')
            : busy === 'exact' ? 'Szukam lotów i noclegów…' : busy === 'calendar' ? 'Sprawdzam daty…' : mode === 'exact' ? 'Szukaj lotów i noclegów' : 'Sprawdź ceny w całym miesiącu'}
        </button>
      </div>
      </fieldset>
    </form>
    {busy === 'exact' && <p role="status">Pobieram {byAir ? 'loty' : 'dojazd'} i noclegi dla wybranych dat.</p>}
    {error && <p className="fx-error" role="alert">⚠ {error}</p>}
    {requests !== null && <p role="status">Ostatnia operacja wysłała {requests} zapytań HTTP do SerpApi.</p>}
    {calendar && <div className="saved-search-action">
      {historical ? <p role="status">Archiwalny wynik. Użyj formularza powyżej, aby pobrać aktualne oferty.</p>
        : (canSave && savedSearch === calendar.search_id) ? <p role="status">Wynik zapisany w profilu.</p>
        : <button type="button" disabled={saving || disabled} onClick={canSave ? saveSearch : onSignIn}>
          {saving ? 'Zapisuję…' : canSave ? 'Zapisz wyszukiwanie w profilu' : 'Zaloguj się, aby zapisać wyszukiwanie'}
        </button>}
    </div>}
    {calendar && <fieldset className="fx-results" disabled={disabled || overLimit || busy !== null}>
      {calendar.warning && sorted.length > 0 && <p role="status">{calendar.warning}</p>}
      {!exactResult && <>
      <div className="fx-result-top"><div><h3>{monthTitle(calendar.month)}</h3><p>{calendar.origin_iata} → {calendar.destination_iata} · {calendar.adults} dorosłych · {calendar.items.length} kombinacji</p></div><div className="fx-side"><span>Najniższa cena w wynikach</span><strong>{minimumPrice != null ? money(minimumPrice,calendar.currency) : '—'}</strong></div></div>
      <p className="fx-disclaimer">Kwoty pochodzą z SerpApi/Google Flights i są orientacyjne. Kalendarz nie zawiera godzin lotów ani cen hoteli. Wylot musi wypadać w podanym miesiącu, powrót może być w kolejnym.</p>
      <div className="fx-calendar">
        {['Pon','Wt','Śr','Czw','Pt','Sob','Nd'].map(d=><div className="fx-weekday" key={d}>{d}</div>)}
        {Array.from({length: startingDay}, (_,i)=><div className="fx-blank" key={'blank'+i} />)}
        {Array.from({length: days}, (_,i)=>{
          const full=toMonthDate(displayMonth,i+1);const item=bestOnDay.get(full);
          return <button type="button" className={`fx-day ${item?'has-price':''} ${selected?.departure_date===full?'selected':''} ${item&&item.price===minimumPrice?'cheapest':''}`} key={full} onClick={()=>item&&selectDay(item)} disabled={!item} aria-label={item?`${full}, ${money(item.price,calendar.currency)}, ${item.nights} nocy`:`${full}, brak ofert`}>
            <span className="fx-day-number">{i+1}</span><span className="fx-day-price">{item?money(item.price, calendar.currency):'–'}</span>
          </button>;
        })}
      </div>
      <div className="fx-legend"><span><i className="fx-dot fx-dot-cheap" /> Najtaniej</span><span><i className="fx-dot fx-dot-have" /> Dostępny wynik</span><span><i className="fx-dot fx-dot-absent" /> Brak ceny w danych</span></div>
      <h4 className="fx-subtitle">5 najtańszych terminów</h4>
      {cheapestForDay.length ? <div className="fx-candidates">{cheapestForDay.map((item,i)=><button type="button" key={`${item.departure_date}:${item.nights}`} onClick={()=>selectDay(item)} className={`fx-candidate ${selected?.departure_date===item.departure_date&&selected.nights===item.nights?'selected':''}`}><span className="fx-position">{i+1}</span><span className="fx-candidate-dates"><strong>{localDay(item.departure_date)} – {localDay(item.return_date)}</strong><small>{item.nights} nocy</small></span><strong className="fx-candidate-price">{money(item.price, calendar.currency)}</strong></button>)}</div> : <p className="fx-disclaimer">{calendar.warning ?? 'Nie znaleziono cen. Spróbuj innego lotniska lub terminu.'}</p>}
      </>}
      {selected && <div className="fx-selected"><div><span>Wybrany termin</span><h4>{localDay(selected.departure_date, true)} – {localDay(selected.return_date, true)}</h4><p>{selected.nights} nocy · {selected.price != null && money(selected.price, calendar.currency) + ' w kalendarzu'}</p></div><div className="fx-selected-actions">{!exactResult && !historical && <button type="button" className="fx-secondary" onClick={fetchDetails}>Sprawdź loty</button>}{(!exactResult || historical) && <button type="button" onClick={()=>choose(selected)}>Użyj dat w planie</button>}</div></div>}
      {ground && selected && !historical && <GroundOptions key={ground.session.search_id} result={ground} busy={busy !== null}
        selectedOfferIds={selectedOfferIds} onChoose={quote => { onCandidates([choice(ground.session, selected, quote)]); choose(selected, quote); }} />}
      {calendar.transport && calendar.transport !== 'flight' && historical && <p role="status">Archiwalne wyszukiwanie: {TRANSPORT_LABELS[calendar.transport].toLowerCase()} {calendar.origin_iata} → {calendar.destination_iata}.</p>}
      {flightError && <div className="fx-more"><h4>Loty</h4><p className="fx-error" role="alert">{flightError}</p>
        <button type="button" className="fx-secondary" onClick={fetchDetails}>Ponów wyszukiwanie lotów</button></div>}
      {flightDetails && <div className="fx-more"><div className="fx-more-header"><div><h4>Połączenia wylotowe</h4><p>Zweryfikowane osobnym zapytaniem. Wyszukiwanie i ranking dotyczą tylko wybranego terminu.</p></div><select aria-label="Sortowanie połączeń" value={sortFlights} onChange={e=>setSortFlights(e.target.value as 'quality'|'price')}><option value="quality">Najwygodniejsze</option><option value="price">Najtańsze</option></select></div>
        {shownOptions.length ? shownOptions.map((option,i)=><div className="fx-flight" key={`${option.airline}-${i}`}><div className="fx-flight-main"><strong>{option.airline}</strong><span>{datePart(option.departure_time)} → {datePart(option.arrival_time)} · {duration(option.duration_minutes)} · {option.stops ?? '–'} przesiadek</span><small>{option.flight_numbers.join(' · ')}</small></div><div className="fx-flight-side"><strong>{option.price != null?money(option.price,flightDetails.currency):'Bez ceny'}</strong>{option.departure_token&&<button type="button" disabled={busy!==null} onClick={()=>fetchReturns(option.departure_token!)}>Sprawdź powrót</button>}</div></div>) : <p>SerpApi nie zwróciło lotów dla tej trasy i dat. Możesz sprawdzić inne lotnisko lub daty.</p>}
        <p className="fx-disclaimer">{flightDetails.note} · {new Date(flightDetails.fetched_at).toLocaleString('pl-PL')}</p>
      </div>}
      {returns && <div className="fx-more"><h4>Połączenia powrotne</h4>{returns.options.length ? returns.options.map((opt,i)=><div className="fx-flight" key={i}><div className="fx-flight-main"><strong>{opt.airline}</strong><span>{datePart(opt.departure_time)} → {datePart(opt.arrival_time)} · {duration(opt.duration_minutes)} · {opt.stops ?? '–'} przesiadek</span></div><div className="fx-flight-side"><strong>{money(opt.price, returns.currency)}</strong>
        {opt.offer_ref && selected ? <button type="button" onClick={()=>showQuotes(opt.offer_ref!, selected)}>Wybieram ten lot</button>
          : !historical && <small>Link rezerwacyjny niedostępny</small>}</div></div>):<p>Brak opcji powrotu.</p>}<p className="fx-disclaimer">{returns.note} · {new Date(returns.fetched_at).toLocaleString('pl-PL')}</p></div>}
      {!historical && !exactResult && sorted.length>0 && <div className="fx-hotels">
        <div><h4>Noclegi w mieście {searchCity}</h4><p>Porównaj hotele dla trzech najtańszych terminów lotniczych.</p></div>
        <button type="button" className="fx-secondary" onClick={compareHotels}>Porównaj lot i nocleg</button>
      </div>}
      {hotelError && <div className="fx-more"><h4>Noclegi</h4><p className="fx-error" role="alert">{hotelError}</p>
        <button type="button" className="fx-secondary" onClick={compareHotels}>Ponów wyszukiwanie noclegów</button></div>}
      {hotels && <div className="fx-more">
        <h4>{exactResult ? 'Hotele w wybranym terminie' : 'Porównanie lotów i hoteli (do 3 terminów)'}</h4>
        {[...hotels.compared].sort((a,b)=>(a.indicative_total ?? Infinity)-(b.indicative_total ?? Infinity)).map(h => {
          const item = calendar.items.find(x=>x.departure_date===h.departure_date&&x.return_date===h.return_date);
          return <div className="fx-hotel-row" key={h.departure_date + h.return_date}>
            <div className="fx-flight-main">
              <strong>{localDay(h.departure_date)} – {localDay(h.return_date)}</strong>
              {h.hotel ? <>
                <span>{h.hotel.name} · {h.hotel.price_total == null ? 'Brak ceny całego pobytu' : money(h.hotel.price_total, hotels.currency) + ' za pobyt'}</span>
                {h.hotel.fetched_at && <small>SerpApi Google Hotels · {new Date(h.hotel.fetched_at).toLocaleString('pl-PL')}</small>}
                {h.hotel.url && <a href={h.hotel.url} target="_blank" rel="noopener noreferrer">Strona obiektu</a>}
              </> : <small>{h.error}</small>}
            </div>
            <div className="fx-flight-side">
              {h.indicative_total != null && <strong>{money(h.indicative_total, hotels.currency)} za lot i hotel</strong>}
              {item && (!exactResult || historical) && <button type="button" onClick={()=>choose(item)}>Użyj dat</button>}
              {item && h.hotel?.offer_ref
                ? <button type="button" onClick={()=>showQuotes(h.hotel!.offer_ref!, item)}>Wybieram ten hotel</button>
                : h.hotel && !historical && <small>Link rezerwacyjny niedostępny</small>}
            </div>
          </div>;
        })}
        {hotels.compared.flatMap(h => h.alternatives.map((hotel, index) => {
          const item = calendar.items.find(x=>x.departure_date===h.departure_date&&x.return_date===h.return_date);
          return <div className="fx-hotel-row" key={h.departure_date + h.return_date + index}>
            <div className="fx-flight-main">
              <strong>{hotel.name}</strong>
              <span>{localDay(h.departure_date)} – {localDay(h.return_date)} · {money(hotel.price_total, hotels.currency)}</span>
              {hotel.url && <a href={hotel.url} target="_blank" rel="noopener noreferrer">Strona obiektu</a>}
            </div>
            {item && hotel.offer_ref
              ? <button type="button" onClick={()=>showQuotes(hotel.offer_ref!, item)}>Wybieram ten hotel</button>
              : !historical && <small>Link rezerwacyjny niedostępny</small>}
          </div>;
        }))}
        <p className="fx-disclaimer">{hotels.note}</p>
      </div>}
      {quotes && <div id="booking-options" className="fx-more">
        <h4>Oferta sprzedawcy · {localDay(quotes.item.departure_date)} – {localDay(quotes.item.return_date)}</h4>
        {quotes.offers.length === 0 && <p>Link rezerwacyjny niedostępny. Możesz ponowić wyszukiwanie.</p>}
        {quotes.offers.map(quote=><Offer key={quote.id} quote={quote} selected={selectedOfferIds.includes(quote.id)} onSelect={()=>choose(quotes.item, quote)} />)}
      </div>}
      {!exactResult && <p className="fx-source">SerpApi Google Flights Calendar · Najstarszy odczyt: {new Date(calendar.fetched_at).toLocaleString('pl-PL')}</p>}
    </fieldset>}
  </section>;
}
