import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { get, post } from '../lib/api'
import type { CampaignOut, DecideOut, JobOut, Page } from '../lib/types'
import { ACCOUNT_FIELDS, CONTACT_FIELDS, JOB_STATUSES } from '../lib/types'
import { PageHeader } from '../components/PageHeader'
import { DataTable, Pagination } from '../components/DataTable'
import type { Column } from '../components/DataTable'
import { Drawer } from '../components/Drawer'
import { StatusBadge, Badge } from '../components/Badge'
import { JsonViewer } from '../components/JsonViewer'
import { ErrorNote, KV, errorMessage } from '../components/misc'
import { fmtCredits, fmtDate, fmtNum, shortId } from '../lib/format'
import { useAuth } from '../lib/auth'

const PAGE_SIZE = 50

export function RequestsPage() {
  const { hasRole } = useAuth()
  const [statusFilter, setStatusFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<JobOut | null>(null)
  const [showNew, setShowNew] = useState(false)

  const jobs = useQuery({
    queryKey: ['jobs', statusFilter, offset],
    queryFn: () =>
      get<Page<JobOut>>('/v1/enrichment/jobs', {
        status: statusFilter || undefined,
        limit: PAGE_SIZE,
        offset,
      }),
  })

  const columns: Column<JobOut>[] = [
    {
      key: 'id',
      header: 'Job',
      render: (j) => <span className="mono">{shortId(j.id)}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      render: (j) => <StatusBadge status={j.status} />,
      sortValue: (j) => j.status,
    },
    {
      key: 'entity_type',
      header: 'Entity',
      render: (j) => (
        <span>
          {j.entity_type}{' '}
          {j.entity_id && (
            <Link
              to={`/entities/${j.entity_type}/${j.entity_id}`}
              className="mono"
              onClick={(e) => e.stopPropagation()}
            >
              {shortId(j.entity_id)}
            </Link>
          )}
        </span>
      ),
    },
    {
      key: 'fields',
      header: 'Requested fields',
      render: (j) => <span className="muted">{j.requested_fields.join(', ') || '—'}</span>,
    },
    {
      key: 'pre_decision',
      header: 'Decision',
      render: (j) => (j.pre_decision ? <StatusBadge status={j.pre_decision} /> : <span className="faint">—</span>),
      sortValue: (j) => j.pre_decision ?? '',
    },
    {
      key: 'cost',
      header: 'Cost',
      align: 'right',
      render: (j) => <span className="nowrap">{fmtCredits(j.actual_cost_credits)}</span>,
      sortValue: (j) => j.actual_cost_credits,
    },
    {
      key: 'dry_run',
      header: '',
      render: (j) => (j.dry_run ? <Badge tone="accent">CRM preview</Badge> : null),
    },
    {
      key: 'created_at',
      header: 'Created',
      render: (j) => <span className="nowrap muted">{fmtDate(j.created_at)}</span>,
      sortValue: (j) => j.created_at ?? '',
    },
  ]

  return (
    <>
      <PageHeader
        title="Enrichment requests"
        subtitle="Every enrichment job with its pre-decision, cost, and result. Click a row for the full decision trail."
        actions={
          hasRole('operator') ? (
            <button type="button" className="btn primary" onClick={() => setShowNew(true)}>
              New enrichment
            </button>
          ) : undefined
        }
      />
      <div className="filter-bar">
        <label htmlFor="job-status-filter">Status</label>
        <select
          id="job-status-filter"
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value)
            setOffset(0)
          }}
        >
          <option value="">All statuses</option>
          {JOB_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        {jobs.data && <span className="muted">{jobs.data.total.toLocaleString()} jobs</span>}
      </div>
      <div className="panel">
        <DataTable
          columns={columns}
          rows={jobs.data?.items}
          rowKey={(j) => j.id}
          loading={jobs.isPending}
          error={jobs.isError ? errorMessage(jobs.error) : null}
          emptyText="No enrichment jobs match this filter."
          onRowClick={setSelected}
          footer={
            jobs.data ? (
              <Pagination
                total={jobs.data.total}
                limit={PAGE_SIZE}
                offset={offset}
                onOffset={setOffset}
              />
            ) : undefined
          }
        />
      </div>

      <Drawer
        open={selected !== null}
        title={selected ? `Job ${shortId(selected.id, 12)}` : ''}
        onClose={() => setSelected(null)}
      >
        {selected && <JobDetail job={selected} />}
      </Drawer>

      <Drawer open={showNew} title="New enrichment" onClose={() => setShowNew(false)}>
        <NewEnrichmentForm />
      </Drawer>
    </>
  )
}

function JobDetail({ job }: { job: JobOut }) {
  return (
    <>
      <KV
        pairs={[
          ['Status', <StatusBadge status={job.status} key="s" />],
          ['Pre-decision', job.pre_decision ?? '—'],
          ['Entity', `${job.entity_type} ${job.entity_id ?? ''}`],
          ['Requested fields', job.requested_fields.join(', ')],
          ['Estimated cost', fmtCredits(job.estimated_cost_credits)],
          ['Actual cost', fmtCredits(job.actual_cost_credits)],
          ['CRM preview only', job.dry_run ? 'yes' : 'no'],
          ['Trace ID', <span className="mono" key="t">{job.trace_id ?? '—'}</span>],
          ['Batch ID', job.batch_id ? <span className="mono">{job.batch_id}</span> : '—'],
          ['Created', fmtDate(job.created_at)],
          ['Finished', fmtDate(job.finished_at)],
        ]}
      />
      {job.error && <div className="error-note">{job.error}</div>}
      <h3 style={{ margin: '14px 0 6px', fontSize: 13 }}>Decision reasons</h3>
      {job.decision_reasons.length === 0 ? (
        <div className="faint">No decision reasons recorded.</div>
      ) : (
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {job.decision_reasons.map((r, i) => (
            <li key={i} className="muted">
              {typeof r === 'string' ? r : JSON.stringify(r)}
            </li>
          ))}
        </ul>
      )}
      <h3 style={{ margin: '14px 0 6px', fontSize: 13 }}>Result summary</h3>
      <JsonViewer data={job.result_summary} label="result_summary" defaultOpen />
      {job.entity_id && (
        <p>
          <Link to={`/entities/${job.entity_type}/${job.entity_id}`}>
            View entity {shortId(job.entity_id)} →
          </Link>
        </p>
      )}
    </>
  )
}

// ── New enrichment form ──────────────────────────────────────

/** "1.00 – 3.00 credits", one number when both ends agree. */
function fmtQuoteRange(min: number, max: number): string {
  const low = fmtNum(min, 2)
  const high = fmtNum(max, 2)
  return low === high ? `${low} credits` : `${low} – ${high} credits`
}

function QuotePanel({ quote }: { quote: DecideOut }) {
  const buys = quote.decision === 'enrich'
  return (
    <section aria-label="Quote" style={{ marginTop: 16 }}>
      <h3 style={{ margin: '0 0 6px', fontSize: 13 }}>Quote</h3>
      <KV
        pairs={[
          ['Decision', <StatusBadge status={quote.decision} key="d" />],
          [
            'Estimated cost',
            <strong key="c">
              {buys ? fmtQuoteRange(quote.quote_min_credits, quote.quote_max_credits) : 'No spend'}
            </strong>,
          ],
          ['Fields to buy', quote.fields_to_enrich.join(', ') || 'none'],
          ['Fields from cache', Object.keys(quote.fields_from_cache).join(', ') || 'none'],
        ]}
      />
      {quote.reasons.length > 0 && (
        <ul style={{ margin: '8px 0 0', paddingLeft: 18 }}>
          {quote.reasons.map((r, i) => (
            <li key={i} className="muted">
              {r}
            </li>
          ))}
        </ul>
      )}
      {!quote.entity_known && (
        <div className="info-note">New record — created only when you execute.</div>
      )}
      {quote.budget_warning && (
        <div className="info-note">
          <Badge tone="warn">budget</Badge> This request reaches the budget&rsquo;s warning threshold.
        </div>
      )}
    </section>
  )
}

const CONTACT_IDENTIFIERS: Array<{ key: string; label: string; type?: string }> = [
  { key: 'full_name', label: 'Full name' },
  { key: 'work_email', label: 'Work email', type: 'email' },
  { key: 'company_domain', label: 'Company domain' },
  { key: 'company_name', label: 'Company name' },
  { key: 'country', label: 'Country' },
  { key: 'external_crm_id', label: 'External CRM ID' },
]
const ACCOUNT_IDENTIFIERS: Array<{ key: string; label: string; type?: string }> = [
  { key: 'name', label: 'Company name' },
  { key: 'website', label: 'Website', type: 'url' },
  { key: 'root_domain', label: 'Root domain' },
  { key: 'external_crm_id', label: 'External CRM ID' },
]

function NewEnrichmentForm() {
  const queryClient = useQueryClient()
  const [entityType, setEntityType] = useState<'contact' | 'account'>('contact')
  const [identifiers, setIdentifiers] = useState<Record<string, string>>({})
  const [fields, setFields] = useState<string[]>([])
  const [campaignId, setCampaignId] = useState('')
  const [mode, setMode] = useState<'sync' | 'async'>('sync')
  const [crmPreview, setCrmPreview] = useState(false)

  const campaigns = useQuery({
    queryKey: ['campaigns'],
    queryFn: () => get<CampaignOut[]>('/v1/admin/campaigns'),
  })

  const entity: Record<string, string> = {}
  for (const [k, v] of Object.entries(identifiers)) {
    if (v.trim()) entity[k] = v.trim()
  }
  const request = {
    entity_type: entityType,
    entity,
    requested_fields: fields,
    campaign_id: campaignId || null,
  }

  const quote = useMutation({
    mutationFn: (body: typeof request) => post<DecideOut>('/v1/enrichment/decide', body),
  })
  // A quote answers one exact request: stop showing it once the form asks for something else.
  const quoteIsCurrent = JSON.stringify(quote.variables) === JSON.stringify(request)

  const submit = useMutation({
    mutationFn: () =>
      post<JobOut>('/v1/enrichment/execute', { ...request, mode, dry_run: crmPreview }),
    onSuccess: () => {
      quote.reset() // the stored values it was based on have changed
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })

  const availableFields = entityType === 'contact' ? CONTACT_FIELDS : ACCOUNT_FIELDS
  const identifierDefs = entityType === 'contact' ? CONTACT_IDENTIFIERS : ACCOUNT_IDENTIFIERS
  const incomplete = fields.length === 0 || Object.keys(entity).length === 0

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        submit.mutate()
      }}
    >
      <div className="field">
        <label htmlFor="enrich-entity-type">Entity type</label>
        <select
          id="enrich-entity-type"
          value={entityType}
          onChange={(e) => {
            setEntityType(e.target.value as 'contact' | 'account')
            setIdentifiers({})
            setFields([])
          }}
        >
          <option value="contact">contact</option>
          <option value="account">account</option>
        </select>
      </div>

      {identifierDefs.map((f) => (
        <div className="field" key={f.key}>
          <label htmlFor={`enrich-${f.key}`}>{f.label}</label>
          <input
            id={`enrich-${f.key}`}
            type={f.type ?? 'text'}
            value={identifiers[f.key] ?? ''}
            onChange={(e) => setIdentifiers((prev) => ({ ...prev, [f.key]: e.target.value }))}
          />
        </div>
      ))}

      <div className="field">
        <label id="enrich-fields-label">Requested fields</label>
        <div className="checkbox-grid" role="group" aria-labelledby="enrich-fields-label">
          {availableFields.map((f) => (
            <label className="checkbox-row" key={f} style={{ textTransform: 'none', letterSpacing: 0 }}>
              <input
                type="checkbox"
                checked={fields.includes(f)}
                onChange={(e) =>
                  setFields((prev) => (e.target.checked ? [...prev, f] : prev.filter((x) => x !== f)))
                }
              />
              {f}
            </label>
          ))}
        </div>
      </div>

      <div className="field">
        <label htmlFor="enrich-campaign">Campaign</label>
        <select
          id="enrich-campaign"
          value={campaignId}
          onChange={(e) => setCampaignId(e.target.value)}
        >
          <option value="">No campaign</option>
          {(campaigns.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </div>

      <div className="field">
        <label htmlFor="enrich-mode">Mode</label>
        <select id="enrich-mode" value={mode} onChange={(e) => setMode(e.target.value as 'sync' | 'async')}>
          <option value="sync">sync — wait for result</option>
          <option value="async">async — queue for worker</option>
        </select>
      </div>

      <div className="field">
        <label className="checkbox-row" style={{ textTransform: 'none', letterSpacing: 0 }}>
          <input
            type="checkbox"
            checked={crmPreview}
            onChange={(e) => setCrmPreview(e.target.checked)}
          />
          CRM preview only — enrichment still runs and spends credits; nothing is written to the CRM
        </label>
      </div>

      {submit.isError && <ErrorNote error={submit.error} />}

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        <button type="submit" className="btn primary" disabled={submit.isPending || incomplete}>
          {submit.isPending ? 'Running…' : 'Execute enrichment'}
        </button>
        <button
          type="button"
          className="btn"
          disabled={quote.isPending || submit.isPending || incomplete}
          onClick={() => quote.mutate(request)}
        >
          {quote.isPending ? 'Getting quote…' : 'Get quote (no spend, no writes)'}
        </button>
      </div>
      {incomplete && (
        <div className="field-help" style={{ marginTop: 6 }}>
          Provide at least one identifier and one requested field.
        </div>
      )}

      <div aria-live="polite">
        {quoteIsCurrent && quote.isError && <ErrorNote error={quote.error} />}
        {quoteIsCurrent && quote.data && <QuotePanel quote={quote.data} />}
      </div>

      {submit.data && (
        <div style={{ marginTop: 16 }}>
          <div className="info-note">
            Job <span className="mono">{shortId(submit.data.id, 12)}</span> finished with status{' '}
            <StatusBadge status={submit.data.status} />
          </div>
          <JobDetail job={submit.data} />
        </div>
      )}
    </form>
  )
}
