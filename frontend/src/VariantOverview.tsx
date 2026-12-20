import { attractionCount, budgetState, isTransport, LABELS, money, offerCategory, projection, TRANSPORT_LABELS, type Variant, type Style } from './tripResults';

const profiles = {
  economic: ['◒', 'Największy nacisk na cenę i bezpłatne zwiedzanie.'],
  balanced: ['◈', 'Cena, położenie hotelu i wygodne połączenia.'],
  comfort: ['✧', 'Krótszy dojazd, wygodny nocleg i więcej czasu wolnego.'],
};

function sameProduct(variants: Variant[], category: 'transport' | 'hotel') {
  const keys = variants.map(v => v.offers.find(o => offerCategory(o.kind) === category)).map(o => o?.journey_key || o?.id);
  return variants.length > 1 && !!keys[0] && keys.every(key => key === keys[0]);
}

const metrics: [string, (v:Variant) => string | number | undefined | null][] = [
  ['Prognoza dla grupy', projection],
  ['Dojazd', v => { const o=v.offers.find(o=>isTransport(o.kind)); return o && isTransport(o.kind) ? TRANSPORT_LABELS[o.kind] : null; }],
  ['Czas dojazdu łącznie', v => { const n=v.offers.find(o=>isTransport(o.kind))?.duration_minutes; return n == null ? null : n+' min'; }],
  ['Przesiadki łącznie', v=>v.offers.find(o=>isTransport(o.kind))?.stops],
  ['Hotel', v=>v.offers.find(o=>o.kind==='hotel')?.title],
  ['Standard hotelu', v=>{const n=v.offers.find(o=>o.kind==='hotel')?.hotel_class; return n ? n+' ★' : null;}],
  ['Lokalizacja', v=>{const h=v.offers.find(o=>o.kind==='hotel'); return h?.address || h?.city;}],
  ['Atrakcje w planie', attractionCount],
];

export default function VariantOverview({variants, preview, active, onPreview}: {
  variants:Variant[]; preview:Style; active:Style|null; onPreview:(id:Style)=>void;
}) {
  const sameFlight = sameProduct(variants, 'transport');
  const sameHotel = sameProduct(variants, 'hotel');
  return <>
    <div className="variant-deck">{variants.map(v=>{
      const status=budgetState(v.budget);
      return <article className="trip-option" data-preview={v.id === preview} key={v.id}>
        <header><span className="style-icon" aria-hidden="true">{profiles[v.id][0]}</span>
          <h3>{LABELS[v.id]}</h3></header>
        <p>{profiles[v.id][1]}</p>
        <span className="price-caption">{status.incomplete ? 'Prognoza częściowa dla grupy' : 'Przewidywany koszt grupy'}</span>
        <strong className="hero-price">{projection(v)}</strong>
        <span className={'state-pill '+(status.over ? 'over' : status.incomplete ? 'partial' : '')}>{status.label}</span>
        <dl className="figure-list"><div><dt>Ceny ze źródeł</dt><dd>{money(v.budget.known_total,v.budget.currency)}</dd></div>
          <div><dt>Szacunki</dt><dd>{v.budget.estimated_total == null ? 'Brak danych' : money(v.budget.estimated_total,v.budget.currency)}</dd></div>
          <div><dt>Atrakcje w planie</dt><dd>{attractionCount(v)}</dd></div></dl>
        {v.reasons?.length ? <p className="option-reason">{v.reasons[0]}</p> : null}
        <button type="button" aria-pressed={preview===v.id} onClick={()=>onPreview(v.id)}>
          {active===v.id ? '✓ Wybrany wariant' : preview===v.id ? 'Oglądasz szczegóły' : 'Zobacz szczegóły'}</button>
      </article>;
    })}</div>
    {(sameFlight || sameHotel) && <p className="shared-offers">W każdym wariancie {sameFlight && sameHotel ? 'ten sam dojazd i hotel' : sameFlight ? 'ten sam dojazd' : 'ten sam hotel'}.</p>}
    <details className="result-block comparison-table"><summary>Porównaj warianty w tabeli</summary>
      <div role="region" aria-label="Tabela porównawcza" tabIndex={0}><table><thead><tr><th scope="col">Cecha</th>
        {variants.map(v=><th scope="col" key={v.id}>{LABELS[v.id]}</th>)}</tr></thead><tbody>
        {metrics.map(([label,format])=><tr key={label}><th scope="row">{label}</th>{variants.map(v=><td key={v.id}>{format(v) ?? 'Brak danych'}</td>)}</tr>)}
      </tbody></table></div></details>
  </>;
}

