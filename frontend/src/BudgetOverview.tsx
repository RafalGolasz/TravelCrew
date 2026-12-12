import { budgetState, money, type Variant } from './tripResults';

export default function BudgetOverview({budget:b}: {budget:Variant['budget']}) {
  const { balance, over, incomplete } = budgetState(b);
  const amount = (n:number | null | undefined)=>n == null ? 'Brak danych' : money(n,b.currency);
  return <section className="result-block budget-overview">
    <div className="result-heading"><h2>Budżet wyjazdu</h2><small>Cała grupa · cały pobyt</small></div>
    <div className="budget-summary">
      <div><small>Limit grupy</small><strong>{amount(b.limit)}</strong></div>
      <div><small>Ceny ze źródeł</small><strong>{amount(b.known_total)}</strong></div>
      <div><small>Szacunki</small><strong>{amount(b.estimated_total)}</strong></div>
      <div><small>Przewidywany koszt</small><strong>{amount(b.projected_total)}</strong></div>
    </div>
    <div className={'balance-strip '+(over ? 'over' : '')}><div>
      <strong>{over ? 'Przekroczenie budżetu' : 'Saldo po szacunkach'}</strong><strong>{amount(balance == null ? null : Math.abs(balance))}</strong></div>
      {b.projected_total != null && <><progress aria-label="Wykorzystanie budżetu" value={b.projected_total} max={b.limit}/>
      <small>{Math.round(b.projected_total / b.limit * 100)}% limitu</small></>}
    </div>
    {incomplete && <p className="shared-offers">Wycena częściowa. Do sprawdzenia · {b.missing?.join(', ') || 'pełny koszt podróży'}.</p>}
    {b.categories?.length ? <div className="cost-grid">{b.categories.map(row=><article key={row.name}>
      <h3>{row.name}</h3>
      {row.verified != null && <div><small>Cena ze źródła</small><b>{amount(row.verified)}</b></div>}
      {row.estimated != null && <div><small>Szacunek</small><b>{amount(row.estimated)}</b></div>}
      {row.unknown && <small>Brak danych{row.verified != null ? ' dla części pozycji' : ''}</small>}
      {(row.verified != null || row.estimated != null) && <meter min={0} max={b.projected_total || 1}
        value={(row.verified ?? 0)+(row.estimated ?? 0)} aria-label={'Udział w kosztach · '+row.name}/>}
    </article>)}</div> : null}
  </section>;
}

