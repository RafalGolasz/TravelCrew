import type { BookingLink, CostLine } from './Offers';
export type Style = 'economic' | 'balanced' | 'comfort';
export type TransportKind = 'flight' | 'car' | 'train';
export type OfferKind = TransportKind | 'hotel';
export const TRANSPORT_LABELS: Record<TransportKind, string> = { flight: 'Samolot', car: 'Samochód', train: 'Pociąg' };
export function isTransport(kind: string): kind is TransportKind {
  return kind === 'flight' || kind === 'car' || kind === 'train';
}
/** Plan ma najwyżej jeden dojazd (lot, pociąg lub samochód) i jeden nocleg. */
export function offerCategory(kind: string): 'transport' | 'hotel' {
  return isTransport(kind) ? 'transport' : 'hotel';
}
export type Point = { lat: number; lon: number };
export type Admission = { terms: string; url: string; checked: string };
export type Place = Point & { website?: string | null; price_level?: string | null; rating?: number | null; reviews?: number | null; admission?: Admission | null; free?: boolean | null; id: string; name: string; source?: string; category: string; kind: 'attraction' | 'food'; opening_hours: string | null };
type Stop = { reason?: string | null; hours_verified?: boolean; visit_minutes?: number; time: string; place: Place; transport: null | { distance_m: number; duration_seconds: number; mode: string } };
export type Day = {
  event?: {admission?: Admission | null; title:string; starts_at:string; url:string; venue:string} | null;
  date: string;
  stops: Stop[];
  weather: null | { max_temp: number | null; precipitation: number | null; code: number | null };
  note: string | null;
};
export type Offer = { id: string; kind: OfferKind; estimated_price?: number | null; distance_km?: number | null; cost_breakdown?: CostLine[]; cost_warnings?: string[]; title: string | null; seller: string; price: number | null; fetched_at: string;
  duration_minutes: number | null; stops: number | null; rating: number | null;
  currency?: string; source?:string; city?:string|null; address?:string|null; hotel_class?:number|null; journey_key?:string|null;
  latitude?:number|null; longitude?:number|null; room?:string|null; check_in?:string|null; check_out?:string|null;
  nights?:number|null; travelers?:number|null; outbound?:Segment[]; inbound?:Segment[]; property_url?:string|null;
  booking?:BookingLink|null; leg_links?:BookingLink[]; separate_tickets?:boolean };
type Segment = { number:string; origin:string; destination:string; departs:string; arrives:string; airline:string };
export type Variant = {
  id: Style;
  score?:number|null; reasons?:string[]; criteria?:Record<string,number>;
  offers: Offer[];
  budget: {categories?: {name:string; verified:number|null; estimated:number|null; unknown:boolean}[]; estimated_total?:number; projected_total?:number|null; projected_remaining?:number|null; currency: string; limit: number; known_total: number; remaining: number; missing: string[]};
  days: Day[];
  issues: string[];
};

export type ComparisonData = {
  provider_requests?: number;
  cache_hits?: number;
  id?: string;
  attractions?: Place[];
  food?: (Place & { cuisine?: string | null })[];
  events?: {admission?: Admission | null; title: string; venue: string; starts_at: string; url: string}[];
  destination: (Point & { name: string; country: string }) | null;
  variants: Variant[];
  notices: string[];
  fetched_at: string;
};

export const LABELS: Record<Style, string> = {
  economic: 'Ekonomiczny', balanced: 'Zrównoważony', comfort: 'Komfortowy',
};

export function money(value: number, currency: string) {
  return new Intl.NumberFormat('pl-PL', { style: 'currency', currency }).format(value);
}

export function budgetState(b: Variant['budget']) {
  const balance = b.projected_remaining ?? (b.projected_total == null ? null : b.limit - b.projected_total);
  const over = balance !== null && balance < 0;
  const incomplete = !!b.missing?.length || balance === null;
  return { balance, over, incomplete, label: over ? 'Ponad budżetem' : incomplete ? 'Wycena częściowa' : 'W budżecie' };
}

export function attractionCount(v: Variant) {
  return v.days.reduce((total, day) => total + day.stops.filter(s => s.place.kind === 'attraction').length, 0);
}

export function projection(v: Variant) {
  return v.budget.projected_total == null ? 'Brak wyceny' : money(v.budget.projected_total, v.budget.currency);
}
