import { useSafety } from '../context/SafetyContext'
import { Map } from 'lucide-react'

const ZONES = [
  { id: 'Zone-A', title: 'Zone A', subtitle: 'Processing' },
  { id: 'Zone-B', title: 'Zone B', subtitle: 'Reaction' },
  { id: 'Zone-C', title: 'Zone C', subtitle: 'Storage' },
  { id: 'Zone-D', title: 'Zone D', subtitle: 'Hazardous' },
  { id: 'Control-Room', title: 'Control Center', subtitle: 'Central Operations', fullWidth: true },
]

export default function FacilityHeatmap() {
  const { state } = useSafety()
  const { zoneBreakdown = {} } = state || {}

  return (
    <div className="card" style={{ padding: 'var(--spacing-4)', display: 'flex', flexDirection: 'column' }}>
      <div className="card-header" style={{ marginBottom: '1rem' }}>
        <span className="card-title"><Map size={18} color="var(--accent)" /> Facility Heatmap</span>
        <span className="badge badge-info" style={{ background: 'var(--accent-bg)', color: 'var(--accent)' }}>Live Map</span>
      </div>

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))',
          gap: '0.75rem',
          flexGrow: 1,
        }}
      >
        {ZONES.map((z) => {
          const info = zoneBreakdown[z.id]
          const color = info?.color || 'var(--border)'
          const score = info?.risk_score ?? '--'
          const level = info?.risk_level || 'NO DATA'

          return (
            <div
              key={z.id}
              style={{
                gridColumn: z.fullWidth ? '1 / -1' : undefined,
                border: `2px solid ${color}`,
                borderRadius: 'var(--radius-sm)',
                padding: '0.85rem 1rem',
                background: 'var(--bg-base)',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: '0.5rem',
              }}
            >
              <div>
                <div style={{ fontWeight: 700, fontSize: '0.95rem', color: 'var(--text-primary)' }}>{z.title}</div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{z.subtitle}</div>
              </div>
              <div style={{ textAlign: 'right' }}>
                <div style={{ fontWeight: 800, fontSize: '1.1rem', color: info ? color : 'var(--text-muted)' }}>{score}</div>
                <div style={{ fontSize: '0.7rem', fontWeight: 600, color: 'var(--text-secondary)' }}>{level}</div>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
