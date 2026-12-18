import React, { useState, useEffect, useMemo } from 'react'
import * as XLSX from 'xlsx'
import { useStore } from '../store'
import MultiSelect from './MultiSelect'

export default function PreRebootExplorer() {
  const {
    user,
    preRebootFilters, preRebootResults, preRebootTotal,
    preRebootPage, preRebootPageSize, preRebootTotalPages,
    preRebootSortCol, preRebootSortAsc, preRebootLoading,
    preRebootStats, setPreRebootFilter, setPreRebootSort,
    setPreRebootPage, runPreRebootSearch, clearPreRebootFilters,
    authFetch, setPreRebootStats, setCurrentView,
    mobileFiltersOpen, toggleMobileFilters, setMobileFiltersOpen
  } = useStore()

  const [openRows, setOpenRows] = useState(new Set())
  const [downloadingExcel, setDownloadingExcel] = useState(false)

  const canDownload = Boolean(user?.role === 'admin' || user?.can_download)

  // Load initial stats & search on mount
  useEffect(() => {
    authFetch('/api/pre_reboot/stats')
      .then(r => r.json())
      .then(setPreRebootStats)
      .catch(() => {})

    runPreRebootSearch()
  }, [])

  const toggleRow = (id) => {
    setOpenRows(prev => {
      const n = new Set(prev)
      n.has(id) ? n.delete(id) : n.add(id)
      return n
    })
  }

  const handleDownloadExcel = async () => {
    if (!canDownload) {
      alert("Download access is restricted. An administrator must grant download permissions for your account.")
      return
    }

    setDownloadingExcel(true)
    try {
      // Fetch up to 1000 matching rows for export
      const qs = new URLSearchParams()
      const arr = (k, v) => { if (v?.length) qs.set(k, v.join(',')) }
      if (preRebootFilters.mbt) qs.set('mbt', preRebootFilters.mbt)
      arr('main_cancer_type', preRebootFilters.main_cancer_type)
      arr('cancer_type', preRebootFilters.cancer_type)
      arr('primary_study', preRebootFilters.primary_study)
      arr('hospital', preRebootFilters.hospital)
      arr('year', preRebootFilters.year)
      arr('qualification_status', preRebootFilters.qualification_status)
      arr('final_qualification', preRebootFilters.final_qualification)
      if (preRebootFilters.ffpe_block) qs.set('ffpe_block', 'true')
      if (preRebootFilters.scored_only) qs.set('scored_only', 'true')
      qs.set('page', 0)
      qs.set('page_size', 500)

      const res = await authFetch(`/api/pre_reboot/search?${qs.toString()}`)
      const data = await res.json()
      const rows = data.results || []

      if (rows.length === 0) {
        alert("No samples match current filters to export.")
        return
      }

      const wb = XLSX.utils.book_new()
      const ws = XLSX.utils.json_to_sheet(rows)
      XLSX.utils.book_append_sheet(wb, ws, "Discovery_Cohort")
      XLSX.writeFile(wb, `Discovery_Cohort_${rows.length}_tumors.xlsx`)
    } catch (err) {
      console.error("Export error:", err)
      alert("Failed to export Discovery Cohort data.")
    } finally {
      setDownloadingExcel(false)
    }
  }

  const stats = preRebootStats || {}
  const totalSamples = stats.total_samples?.toLocaleString() ?? '22,094'
  const ffpeCount = stats.ffpe_available_count?.toLocaleString() ?? '—'
  const scoredCount = stats.scored_samples_count?.toLocaleString() ?? '—'
  const imageCount = stats.image_samples_count?.toLocaleString() ?? '—'

  return (
    <div className={`body-layout${mobileFiltersOpen ? ' filters-open' : ''}`}>
      {mobileFiltersOpen && (
        <div className="mobile-drawer-backdrop" onClick={() => setMobileFiltersOpen(false)} />
      )}
      {/* ── Left Sidebar Filters ── */}
      <aside>
        <div className="mobile-drawer-header">
          <span>Discovery Filters</span>
          <button
            type="button"
            className="mobile-drawer-close"
            onClick={() => setMobileFiltersOpen(false)}
            aria-label="Close filters"
          >
            ✕
          </button>
        </div>
        <div className="sb-section">
          <div className="sb-head">Discovery Cohort Filters</div>

          {/* Sample ID Search */}
          <div className="ff">
            <label>Sample ID</label>
            <input
              className="ft-input"
              placeholder="e.g. 3107, 2401..."
              value={preRebootFilters.mbt}
              onChange={e => setPreRebootFilter('mbt', e.target.value)}
              onKeyDown={e => e.key === 'Enter' && runPreRebootSearch()}
            />
          </div>

          {/* Main Cancer Types */}
          <MultiSelect
            field="main_cancer_type"
            label="Main Cancer Type"
            placeholder="e.g. HNSCC, Ca CaBr, CRC..."
            selected={preRebootFilters.main_cancer_type}
            onChange={v => setPreRebootFilter('main_cancer_type', v)}
            apiEndpoint="/api/pre_reboot/autocomplete"
          />

          {/* Primary Study */}
          <MultiSelect
            field="primary_study"
            label="Primary Study"
            placeholder="e.g. NA, Biopharma..."
            selected={preRebootFilters.primary_study}
            onChange={v => setPreRebootFilter('primary_study', v)}
            apiEndpoint="/api/pre_reboot/autocomplete"
          />

          {/* Qualification Status */}
          <MultiSelect
            field="qualification_status"
            label="Qualification"
            placeholder="e.g. 1st level attrition, Q, NQ..."
            selected={preRebootFilters.qualification_status}
            onChange={v => setPreRebootFilter('qualification_status', v)}
            apiEndpoint="/api/pre_reboot/autocomplete"
          />

          {/* Final Qualification */}
          <MultiSelect
            field="final_qualification"
            label="Final Qualification"
            placeholder="Filter final qualification..."
            selected={preRebootFilters.final_qualification}
            onChange={v => setPreRebootFilter('final_qualification', v)}
            apiEndpoint="/api/pre_reboot/autocomplete"
          />

          {/* Clinical Site */}
          <MultiSelect
            field="hospital"
            label="Clinical Site"
            placeholder="e.g. Kidwai, Manipal..."
            selected={preRebootFilters.hospital}
            onChange={v => setPreRebootFilter('hospital', v)}
            apiEndpoint="/api/pre_reboot/autocomplete"
          />

          {/* Collection Year */}
          <MultiSelect
            field="year"
            label="Collection Year"
            placeholder="e.g. 2017, 2018, 2019, 2020"
            selected={preRebootFilters.year}
            onChange={v => setPreRebootFilter('year', v)}
            apiEndpoint="/api/pre_reboot/autocomplete"
          />

          {/* Quick Toggles */}
          <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <label className="qual-checkbox-label" style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer', color: 'var(--txt)' }}>
              <input
                type="checkbox"
                checked={Boolean(preRebootFilters.ffpe_block)}
                onChange={e => {
                  setPreRebootFilter('ffpe_block', e.target.checked)
                  setTimeout(() => runPreRebootSearch(), 10)
                }}
              />
              <span style={{ fontWeight: 600 }}>FFPE Blocks Available Only</span>
            </label>

            <label className="qual-checkbox-label" style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer', color: 'var(--txt)' }}>
              <input
                type="checkbox"
                checked={Boolean(preRebootFilters.scored_only)}
                onChange={e => {
                  setPreRebootFilter('scored_only', e.target.checked)
                  setTimeout(() => runPreRebootSearch(), 10)
                }}
              />
              <span style={{ fontWeight: 600 }}>Scored Samples Only (T0/T72)</span>
            </label>
          </div>

          {/* Search & Reset Buttons */}
          <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
            <button className="btn-go" onClick={() => { runPreRebootSearch(); setMobileFiltersOpen(false); }}>🔍 Search</button>
            <button className="btn-clr" onClick={clearPreRebootFilters}>Reset</button>
          </div>
        </div>
      </aside>

      {/* ── Main Data Workspace ── */}
      <main>
        {/* Mobile / Tablet Filter Toggle Bar */}
        <div className="mobile-filter-bar">
          <button
            type="button"
            className="mobile-filter-toggle-btn"
            onClick={toggleMobileFilters}
          >
            <span>☰ Discovery Filters</span>
          </button>
          {preRebootTotal > 0 && (
            <span className="mobile-res-count">
              <b>{preRebootTotal.toLocaleString()}</b> tumors
            </span>
          )}
        </div>

        {/* Detail-page intro banner */}
        <div className="detail-intro-banner discovery">
          <div className="banner-text">
            <strong className="banner-title">Discovery Cohort:</strong>
            Archived FFPE blocks organized into large indication cohorts, ready for target and marker interrogation by H&E, IHC, NanoString and other RNA expression assays.
          </div>
          <button 
            className="btn-back-hub" 
            onClick={() => setCurrentView('hub')}
            title="Return to Portal Hub"
          >
            ← Back to Hub
          </button>
        </div>

        {/* Context bar */}
        <div className="ctx-bar">
          <span className="ctx-tag" style={{ background: '#FEF3C7', borderColor: '#FDE68A' }}>
            <span className="label" style={{ color: '#92400E' }}>Cohort</span>
            <span className="val" style={{ color: '#B45309', fontWeight: 700 }}>Discovery Cohort (FFPE Archive)</span>
          </span>

          {preRebootFilters.mbt && (
            <span className="ctx-tag">
              <span className="label">Sample ID</span>
              <span className="val">{preRebootFilters.mbt}</span>
            </span>
          )}
          {preRebootFilters.main_cancer_type?.map((v, i) => (
            <span className="ctx-tag" key={`mct-${i}`}><span className="label">Cancer</span><span className="val">{v}</span></span>
          ))}
          {preRebootFilters.primary_study?.map((v, i) => (
            <span className="ctx-tag" key={`ps-${i}`}><span className="label">Study</span><span className="val">{v}</span></span>
          ))}
          {preRebootFilters.qualification_status?.map((v, i) => (
            <span className="ctx-tag" key={`qs-${i}`}><span className="label">Qualification</span><span className="val">{v}</span></span>
          ))}
          {preRebootFilters.final_qualification?.map((v, i) => (
            <span className="ctx-tag" key={`fq-${i}`}><span className="label">Final Qual</span><span className="val">{v}</span></span>
          ))}
          {preRebootFilters.hospital?.map((v, i) => (
            <span className="ctx-tag" key={`h-${i}`}><span className="label">Clinical Site</span><span className="val">{v}</span></span>
          ))}
          {preRebootFilters.year?.map((v, i) => (
            <span className="ctx-tag" key={`y-${i}`}><span className="label">Year</span><span className="val">{v}</span></span>
          ))}
          {preRebootFilters.ffpe_block && (
            <span className="ctx-tag"><span className="label">Filter</span><span className="val">FFPE Blocks Only</span></span>
          )}
          {preRebootFilters.scored_only && (
            <span className="ctx-tag"><span className="label">Filter</span><span className="val">Scored Only</span></span>
          )}

          {preRebootTotal > 0 && (
            <span className="res-count">
              <b>{preRebootTotal.toLocaleString()}</b> result{preRebootTotal !== 1 ? 's' : ''}
            </span>
          )}

          <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 10 }}>
            <button 
              className="dl-btn"
              onClick={handleDownloadExcel}
              disabled={downloadingExcel || preRebootTotal === 0}
              title={!canDownload ? "Download access restricted. Contact an Administrator to request permission." : "Export matching Discovery Cohort records to Excel"}
              style={!canDownload ? { opacity: 0.8, cursor: 'not-allowed', background: '#F3F4F6', color: '#6B7280', borderColor: '#D1D5DB' } : {}}
            >
              {downloadingExcel ? 'Exporting...' : !canDownload ? '🔒 Export to Excel' : '📥 Export to Excel'}
            </button>
          </div>
        </div>

        {preRebootLoading ? (
          <div className="spinner" style={{ margin: '60px auto' }} />
        ) : preRebootResults.length === 0 ? (
          <div className="empty">
            <div className="empty-icon">
              <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#F59E0B" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="9" strokeDasharray="3 2" />
                <path d="M12 3v4M12 17v4M3 12h4M17 12h4" />
                <circle cx="12" cy="12" r="3" fill="#F59E0B" fillOpacity="0.25" />
              </svg>
            </div>
            <div>No archived tumors match the selected filter criteria.</div>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', flex: 1, overflow: 'hidden' }}>
            <div className="tbl-outer">
              <table className="res-table">
                <thead>
                  <tr>
                    <th style={{ width: 34 }}></th>
                    <th onClick={() => setPreRebootSort('mbt')} style={{ width: 120, cursor: 'pointer' }}>
                      Sample ID {preRebootSortCol === 'mbt' ? (preRebootSortAsc ? '▲' : '▼') : '⇅'}
                    </th>
                    <th onClick={() => setPreRebootSort('year')} style={{ width: 85, cursor: 'pointer' }}>
                      Year {preRebootSortCol === 'year' ? (preRebootSortAsc ? '▲' : '▼') : '⇅'}
                    </th>
                    <th style={{ width: 110 }}>Date / Month</th>
                    <th onClick={() => setPreRebootSort('main_cancer_type')} style={{ width: 140, cursor: 'pointer' }}>
                      Main Cancer {preRebootSortCol === 'main_cancer_type' ? (preRebootSortAsc ? '▲' : '▼') : '⇅'}
                    </th>
                    <th style={{ width: 140 }}>Specific Diagnosis</th>
                    <th style={{ width: 130 }}>Primary Study</th>
                    <th style={{ width: 130 }}>Clinical Site</th>
                    <th style={{ width: 90 }}>Age / Sex</th>
                    <th style={{ width: 100 }}>FFPE Block</th>
                    <th style={{ width: 120 }}>Pathology Scores</th>
                    <th style={{ width: 90 }}>Images</th>
                    <th onClick={() => setPreRebootSort('qualification_status')} style={{ width: 130, cursor: 'pointer' }}>
                      Qualification {preRebootSortCol === 'qualification_status' ? (preRebootSortAsc ? '▲' : '▼') : '⇅'}
                    </th>
                    <th onClick={() => setPreRebootSort('final_qualification')} style={{ width: 140, cursor: 'pointer' }}>
                      Final Qualification {preRebootSortCol === 'final_qualification' ? (preRebootSortAsc ? '▲' : '▼') : '⇅'}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {preRebootResults.map((r, idx) => {
                    const rowKey = r.id || `${r.mbt}_${idx}`
                    const isOpen = openRows.has(rowKey)

                    const hasT0Score = Boolean(r.t0_score && r.t0_score !== 'nan' && r.t0_score !== '')
                    const hasT72Score = Boolean(r.t72_score && r.t72_score !== 'nan' && r.t72_score !== '')
                    const hasT0FFPE = String(r.t0_ffpe_block_availability || '').trim().toLowerCase() === 'yes'
                    const hasT72FFPE = String(r.t72_ffpe_block_availability || '').trim().toLowerCase() === 'yes'
                    const hasLegacyFFPE = String(r.ffpe_block_availability || '').trim().toLowerCase() === 'yes'
                    const hasT0Img = Boolean((r.t0_images && !['nan', 'no', 'n', 'na', 'none', ''].includes(String(r.t0_images).trim().toLowerCase())) || (r.markers_t0 && !['nan', 'no', 'n', 'na', 'none', ''].includes(String(r.markers_t0).trim().toLowerCase())))
                    const hasT72Img = Boolean((r.t72_images && !['nan', 'no', 'n', 'na', 'none', ''].includes(String(r.t72_images).trim().toLowerCase())) || (r.markers_t72 && !['nan', 'no', 'n', 'na', 'none', ''].includes(String(r.markers_t72).trim().toLowerCase())))

                    return (
                      <React.Fragment key={rowKey}>
                        <tr 
                          className={`data-row${isOpen ? ' row-open' : ''}`}
                          onClick={() => toggleRow(rowKey)}
                        >
                          <td className="td-toggle">
                            <span className="toggle-icon">{isOpen ? '▼' : '▶'}</span>
                          </td>
                          <td className="td-sid" style={{ color: '#D97706', fontWeight: 700 }}>
                            {r.mbt || '—'}
                          </td>
                          <td style={{ fontFamily: 'var(--mono)', fontSize: 12, color: 'var(--txt)', fontWeight: 600 }}>
                            {r.year || '—'}
                          </td>
                          <td style={{ fontSize: 12, color: 'var(--muted)' }}>
                            {r.collection_date || r.month || '—'}
                          </td>
                          <td>
                            {r.main_cancer_type ? (
                              <span className="ind-pill">{r.main_cancer_type}</span>
                            ) : (
                              <span style={{ color: 'var(--muted)' }}>—</span>
                            )}
                          </td>
                          <td style={{ fontSize: 12, color: 'var(--txt)' }}>
                            {r.cancer_type || '—'}
                          </td>
                          <td style={{ fontSize: 12, color: 'var(--muted)' }}>
                            {r.primary_study || r.study_name || '—'}
                          </td>
                          <td style={{ fontSize: 12, color: 'var(--muted)' }}>
                            {r.hospital || '—'}
                          </td>
                          <td style={{ fontSize: 12, color: 'var(--muted)' }}>
                            {r.age ? `${r.age}y` : ''} {r.gender ? `/ ${r.gender[0]}` : '—'}
                          </td>
                          <td>
                            <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                              {hasT0FFPE && <span className="scope-badge unrestricted" style={{ fontSize: 10, padding: '2px 6px' }} title="T0 FFPE Block Available">T0</span>}
                              {hasT72FFPE && <span className="scope-badge scoped" style={{ fontSize: 10, padding: '2px 6px' }} title="T72 FFPE Block Available">T72</span>}
                              {!hasT0FFPE && !hasT72FFPE && hasLegacyFFPE && <span className="scope-badge unrestricted" style={{ fontSize: 10, padding: '2px 6px' }}>Yes</span>}
                              {!hasT0FFPE && !hasT72FFPE && !hasLegacyFFPE && <span style={{ color: 'var(--muted)', fontSize: 12 }}>{r.t0_ffpe_block_availability || '—'}</span>}
                            </div>
                          </td>
                          <td>
                            <div style={{ display: 'flex', gap: 4 }}>
                              {hasT0Score && <span className="scope-badge scoped" style={{ fontSize: 10, padding: '2px 6px' }} title={`T0: ${r.t0_score}`}>T0: {r.t0_score}</span>}
                              {hasT72Score && <span className="scope-badge sample-scoped" style={{ fontSize: 10, padding: '2px 6px' }} title={`T72: ${r.t72_score}`}>T72: {r.t72_score}</span>}
                              {!hasT0Score && !hasT72Score && <span style={{ color: 'var(--muted)', fontSize: 12 }}>—</span>}
                            </div>
                          </td>
                          <td>
                            <div style={{ display: 'flex', gap: 4 }}>
                              {hasT0Img ? <span className="scope-badge scoped" style={{ fontSize: 10, padding: '2px 6px' }} title={`T0 Images: ${r.t0_images || r.markers_t0}`}>T0</span> : null}
                              {hasT72Img ? <span className="scope-badge sample-scoped" style={{ fontSize: 10, padding: '2px 6px' }} title={`T72 Images: ${r.t72_images || r.markers_t72}`}>T72</span> : null}
                              {!hasT0Img && !hasT72Img && <span style={{ color: 'var(--muted)', fontSize: 12 }}>—</span>}
                            </div>
                          </td>
                          <td>
                            {r.qualification_status ? (
                              <span 
                                className="ind-pill" 
                                style={{ 
                                  background: r.qualification_status.toLowerCase().includes('attrition') ? '#FEF2F2' : '#F1F5F9', 
                                  color: r.qualification_status.toLowerCase().includes('attrition') ? '#B91C1C' : '#475569', 
                                  borderColor: r.qualification_status.toLowerCase().includes('attrition') ? '#FECACA' : '#CBD5E1' 
                                }}
                              >
                                {r.qualification_status}
                              </span>
                            ) : (
                              <span style={{ color: 'var(--muted)', fontSize: 12 }}>—</span>
                            )}
                          </td>
                          <td>
                            {r.final_qualification ? (
                              <span className="ind-pill" style={{ background: '#F0FDF4', color: '#166534', borderColor: '#BBF7D0' }}>
                                {r.final_qualification}
                              </span>
                            ) : (
                              <span style={{ color: 'var(--muted)', fontSize: 12 }}>—</span>
                            )}
                          </td>
                        </tr>

                        {/* Expanded Detail Row */}
                        {isOpen && (
                          <tr className="detail-row">
                            <td colSpan={14}>
                              <div className="detail-inner">
                                <div>
                                  <div className="detail-title">Sample Details</div>
                                  <div className="meta-grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', maxWidth: 960, gap: 12 }}>
                                    <div className="meta-cell">
                                      <div className="mc-label">Collection Year</div>
                                      <div className="mc-val">{r.year || '—'}</div>
                                    </div>
                                    <div className="meta-cell">
                                      <div className="mc-label">Sample ID</div>
                                      <div className="mc-val" style={{ color: '#D97706', fontWeight: 700 }}>{r.mbt || '—'}</div>
                                    </div>
                                    <div className="meta-cell">
                                      <div className="mc-label">Clinical Site & Procedure</div>
                                      <div className="mc-val">{r.hospital ? `${r.hospital}` : 'Standard Protocol'}</div>
                                    </div>
                                    <div className="meta-cell">
                                      <div className="mc-label">T0 FFPE Block</div>
                                      <div className="mc-val">{r.t0_ffpe_block_availability || '—'}</div>
                                    </div>
                                    <div className="meta-cell">
                                      <div className="mc-label">T72 FFPE Block</div>
                                      <div className="mc-val">{r.t72_ffpe_block_availability || '—'}</div>
                                    </div>
                                    <div className="meta-cell">
                                      <div className="mc-label">T0 Images / Markers</div>
                                      <div className="mc-val">{r.t0_images || r.markers_t0 || '—'}</div>
                                    </div>
                                    <div className="meta-cell">
                                      <div className="mc-label">T72 Images / Markers</div>
                                      <div className="mc-val">{r.t72_images || r.markers_t72 || '—'}</div>
                                    </div>
                                  </div>
                                </div>
                              </div>
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>

            {/* Pagination Bar */}
            <div style={{
              display: 'flex', alignItems: 'center', gap: 12,
              padding: '10px 18px', borderTop: '1px solid var(--bdr)',
              background: 'var(--s1)', fontSize: 12, color: 'var(--muted)'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <button
                  className="btn-clr" style={{ width: 'auto', padding: '5px 14px', fontSize: 12 }}
                  disabled={preRebootPage === 0}
                  onClick={() => setPreRebootPage(preRebootPage - 1)}
                >← Prev</button>
                <span>Page <b style={{ color: 'var(--txt)' }}>{preRebootPage + 1}</b> of {preRebootTotalPages || 1}</span>
                <button
                  className="btn-clr" style={{ width: 'auto', padding: '5px 14px', fontSize: 12 }}
                  disabled={preRebootPage >= preRebootTotalPages - 1}
                  onClick={() => setPreRebootPage(preRebootPage + 1)}
                >Next →</button>
              </div>

              <span style={{ marginLeft: 'auto' }}>
                Showing <b style={{ color: 'var(--accent)', fontFamily: 'var(--mono)' }}>{preRebootResults.length}</b> of <b style={{ color: 'var(--accent)', fontFamily: 'var(--mono)' }}>{preRebootTotal.toLocaleString()}</b>
              </span>
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
