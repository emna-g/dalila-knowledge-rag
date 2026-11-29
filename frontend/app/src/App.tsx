import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { List, Maximize2, Minimize2, PanelLeftClose, PanelLeftOpen, Scale, X } from 'lucide-react'
import clsx from 'clsx'
import { api } from './api'
import { useLangue, useNom } from './langue'
import type { Lot, Zone } from './types'
import { Entete } from './components/Entete'
import { Carte } from './components/Carte'
import { Recherche, FILTRES_VIDES, filtrer, type Filtres } from './components/Recherche'
import { FicheZone } from './components/FicheZone'
import { Comparateur } from './components/Comparateur'
import { DemandeAcquisition } from './components/DemandeAcquisition'
import { Dalila, Anneau, type Demande } from './dalila/Dalila'

const LARGEUR_MIN = 320, LARGEUR_MAX = 760   // panneau de gauche, en pixels

/** Lien partageable : #zone=931402&lot=261 */
function lireAdresse(): { zone: number | null; lot: number | null } {
  const p = new URLSearchParams(location.hash.slice(1))
  const n = (k: string) => (p.get(k) && /^\d+$/.test(p.get(k)!) ? Number(p.get(k)) : null)
  return { zone: n('zone'), lot: n('lot') }
}

export default function App() {
  const { t } = useLangue()
  const nom = useNom()
  const [zones, setZones] = useState<Zone[]>([])
  const [erreur, setErreur] = useState(false)
  const [filtres, setFiltres] = useState<Filtres>(FILTRES_VIDES)
  const [zoneId, setZoneId] = useState<number | null>(null)
  const [lots, setLots] = useState<Lot[]>([])
  const [lotId, setLotId] = useState<number | null>(null)
  const [citees, setCitees] = useState<number[]>([])
  const [fond, setFond] = useState<'plan' | 'satellite'>('plan')
  const [comparer, setComparer] = useState<number[]>([])
  const [comparateur, setComparateur] = useState(false)
  const [dalila, setDalila] = useState(false)   // réduite au départ : le bouton « Demander à Dalila » l'ouvre
  // panneau de gauche (ordinateur) : largeur réglable à la souris (gardée), plein écran, ou replié
  const [largeur, setLargeur] = useState(() => { try { return Math.min(LARGEUR_MAX, Math.max(LARGEUR_MIN, Number(localStorage.getItem('afi_panneau_largeur')) || 400)) } catch { return 400 } })
  const [modePanneau, setModePanneau] = useState<'normal' | 'plein' | 'replie'>('normal')
  const [demande, setDemande] = useState<Demande | null>(null)
  const [contexte, setContexte] = useState<Record<string, unknown> | null>(null)
  const [panneauMobile, setPanneauMobile] = useState(false)
  const [survol, setSurvol] = useState<number | null>(null)
  const [cadrage, setCadrage] = useState(0)
  const [demandeAcq, setDemandeAcq] = useState<{ lotId: number | null; session: string | null } | null>(null)
  const sessionDalila = useRef<string | null>(null)
  const premierFiltre = useRef(true)

  const choisirZone = useCallback((id: number | null, lot: number | null = null) => {
    setZoneId(id); setLotId(lot)
    if (id != null) { setPanneauMobile(true); setModePanneau((m) => (m === 'replie' ? 'normal' : m)) }   // la fiche se voit
    if (id == null) { setLots([]); return }
    api.lots(id).then((l) => setLots(l)).catch(() => setLots([]))
  }, [])

  useEffect(() => {
    api.zones().then((z) => {
      setZones(z)
      const a = lireAdresse()
      if (a.zone != null && z.some((x) => x.zone_id === a.zone)) choisirZone(a.zone, a.lot)
    }).catch(() => setErreur(true))
  }, [choisirZone])

  // l'adresse suit la sélection (lien à partager, bouton « précédent » du navigateur)
  useEffect(() => {
    if (!zones.length) return          // pas avant d'avoir lu l'adresse de départ
    const h = zoneId != null ? `#zone=${zoneId}${lotId != null ? `&lot=${lotId}` : ''}` : ''
    if (location.hash !== h) history.replaceState(null, '', h || location.pathname)
  }, [zoneId, lotId, zones.length])

  const resultats = useMemo(() => filtrer(zones, filtres), [zones, filtres])
  const zone = zones.find((z) => z.zone_id === zoneId) ?? null

  // un filtre change : la carte se cadre sur les zones trouvées
  useEffect(() => {
    if (premierFiltre.current) { premierFiltre.current = false; return }
    setCadrage((c) => c + 1)
  }, [filtres.gouvernorat, filtres.texte, filtres.dispo, filtres.encheres, filtres.dr, filtres.cahier, filtres.surface, filtres.prixMax])

  // garder le contexte de Dalila en accord avec la sélection sur la carte
  useEffect(() => {
    if (!zone) { setContexte(null); return }
    const l = lots.find((x) => x.lot_id === lotId)
    setContexte(l ? { zone: zone.zone_id, lot: l.lot_id, nom: `${t.lot} ${l.numero} · ${nom(zone.nom, zone.nom_ar)}` } : { zone: zone.zone_id, nom: nom(zone.nom, zone.nom_ar) })
  }, [zone, lotId, lots, t.lot, nom])

  const allerAuLot = useCallback(async (id: number) => {
    if (lots.some((l) => l.lot_id === id)) { setLotId(id); setPanneauMobile(true); return }
    try { const l = await api.lot(id); choisirZone(l.zone_id, id) } catch { /* lot sans contour : rien à montrer */ }
  }, [lots, choisirZone])

  const demander = useCallback((texte: string, ctx?: object) => {
    setDalila(true)
    setDemande({ texte, contexte: (ctx as Record<string, unknown>) ?? contexte, n: Date.now() })
  }, [contexte])

  const basculerComparer = (id: number) => setComparer((c) => c.includes(id) ? c.filter((x) => x !== id) : [...c, id].slice(-3))
  const mobile = () => window.innerWidth < 1024
  const { rtl } = useLangue()
  const glisser = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    const x0 = e.clientX, l0 = largeur, cible = e.currentTarget
    cible.setPointerCapture(e.pointerId)
    const bouge = (ev: PointerEvent) => setLargeur(Math.min(LARGEUR_MAX, Math.max(LARGEUR_MIN, l0 + (ev.clientX - x0) * (rtl ? -1 : 1))))
    const fin = () => {
      cible.removeEventListener('pointermove', bouge); cible.removeEventListener('pointerup', fin)
      setLargeur((l) => { try { localStorage.setItem('afi_panneau_largeur', String(Math.round(l))) } catch { /* navigation privée */ } return l })
    }
    cible.addEventListener('pointermove', bouge); cible.addEventListener('pointerup', fin)
  }
  const auClavier = (e: React.KeyboardEvent) => {
    const pas = (e.key === 'ArrowRight' ? 32 : e.key === 'ArrowLeft' ? -32 : 0) * (rtl ? -1 : 1)
    if (pas) { e.preventDefault(); setLargeur((l) => Math.min(LARGEUR_MAX, Math.max(LARGEUR_MIN, l + pas))) }
  }

  return (
    <div className="flex h-full flex-col">
      <Entete encheres={filtres.encheres} onEncheres={() => setFiltres({ ...filtres, encheres: !filtres.encheres })}
        nbComparer={comparer.length} onComparer={() => setComparateur(true)}
        onAccueil={() => { choisirZone(null); setFiltres(FILTRES_VIDES); setCitees([]); setPanneauMobile(false) }} />

      <main className="relative flex min-h-0 flex-1">
        {/* panneau : à gauche sur ordinateur, en bas de l'écran sur téléphone (la carte reste visible) */}
        <aside aria-label={zone ? nom(zone.nom, zone.nom_ar) : t.rechercheTitre}
          style={{ '--lp': `${largeur}px` } as React.CSSProperties}
          onKeyDown={(e) => { if (e.key === 'Escape' && modePanneau === 'plein') setModePanneau('normal') }}
          className={clsx('z-30 bg-white transition-transform duration-300',
            'max-lg:fixed max-lg:inset-x-0 max-lg:bottom-0 max-lg:h-[52dvh] max-lg:rounded-t-3xl max-lg:shadow-flotte',
            modePanneau === 'plein' ? 'lg:absolute lg:inset-0 lg:z-30 lg:w-full'
              : modePanneau === 'replie' ? 'lg:hidden' : 'lg:relative lg:w-[var(--lp)] lg:shrink-0 lg:border-e lg:border-trait',
            panneauMobile ? 'max-lg:translate-y-0' : 'max-lg:translate-y-full')}>
          {/* ordinateur : poignée pour élargir ou réduire, plein écran, replier */}
          {modePanneau === 'normal' && (
            <div role="separator" aria-orientation="vertical" aria-label={t.redimensionner} title={t.redimensionner} tabIndex={0}
              aria-valuemin={LARGEUR_MIN} aria-valuemax={LARGEUR_MAX} aria-valuenow={Math.round(largeur)}
              onPointerDown={glisser} onKeyDown={auClavier}
              className="group absolute inset-y-0 -end-1.5 z-40 hidden w-3 cursor-col-resize touch-none lg:block">
              <span className="mx-auto block h-full w-0.5 bg-transparent transition group-hover:bg-lien group-focus-visible:bg-lien" />
            </div>
          )}
          <div className={clsx('absolute top-1/2 z-40 hidden -translate-y-1/2 flex-col gap-1 rounded-xl bg-white p-1 shadow-carte ring-1 ring-trait lg:flex',
            modePanneau === 'plein' ? 'end-3' : '-end-5')}>
            <button type="button" onClick={() => setModePanneau(modePanneau === 'plein' ? 'normal' : 'plein')}
              aria-label={modePanneau === 'plein' ? t.quitterPleinEcran : t.pleinEcran} title={modePanneau === 'plein' ? t.quitterPleinEcran : t.pleinEcran}
              className="grid size-8 place-items-center rounded-lg text-marine hover:bg-fond">
              {modePanneau === 'plein' ? <Minimize2 size={16} aria-hidden /> : <Maximize2 size={16} aria-hidden />}
            </button>
            <button type="button" onClick={() => setModePanneau('replie')} aria-label={t.replierPanneau} title={t.replierPanneau}
              className="grid size-8 place-items-center rounded-lg text-marine hover:bg-fond">
              <PanelLeftClose size={16} aria-hidden className="rtl:rotate-180" />
            </button>
          </div>
          <div className="flex h-11 items-center justify-center lg:hidden">
            <span className="h-1.5 w-12 rounded-full bg-trait" aria-hidden />
            <button type="button" onClick={() => setPanneauMobile(false)} aria-label={t.fermer}
              className="absolute end-3 top-1.5 grid size-9 place-items-center rounded-lg text-doux hover:bg-fond"><X size={18} aria-hidden /></button>
          </div>
          <div className="h-[calc(100%-2.75rem)] overflow-hidden max-lg:rounded-t-2xl lg:h-full">
            <AnimatePresence mode="wait" initial={false}>
              {zone ? (
                <motion.div key={`z${zone.zone_id}`} className="h-full" initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -16 }} transition={{ duration: 0.2 }}>
                  <FicheZone zone={zone} lots={lots} lotChoisi={lotId} onLot={setLotId} onRetour={() => choisirZone(null)}
                    onDemander={demander} onPreparerDemande={(id) => setDemandeAcq({ lotId: id, session: sessionDalila.current })} comparee={comparer.includes(zone.zone_id)} basculerComparer={() => basculerComparer(zone.zone_id)} />
                </motion.div>
              ) : (
                <motion.div key="recherche" className="h-full" initial={{ opacity: 0, x: -16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 16 }} transition={{ duration: 0.2 }}>
                  <Recherche zones={zones} resultats={resultats} filtres={filtres} setFiltres={setFiltres} chargement={!zones.length && !erreur}
                    onZone={(id) => choisirZone(id)} comparer={comparer} basculerComparer={basculerComparer} survol={setSurvol} />
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </aside>

        {/* carte */}
        <section className="relative min-w-0 flex-1">
          <Carte zones={resultats} zoneChoisie={zone} lots={lots} lotChoisi={lotId} citees={citees} fond={fond}
            survol={survol} cadrage={cadrage} basMobile={panneauMobile} encheres={filtres.encheres}
            onZone={(id) => choisirZone(id)} onLot={(id) => { setLotId(id); setPanneauMobile(true) }} onFond={setFond} />
          {!zones.length && (
            <div className={clsx('pointer-events-none absolute inset-x-0 top-16 z-10 mx-auto w-fit rounded-xl px-4 py-2 text-sm shadow-carte',
              erreur ? 'bg-alerte text-white' : 'bg-white/95')} role="status">
              {erreur ? t.erreurZones : t.chargement}
            </div>
          )}
          {modePanneau === 'replie' && (
            <button type="button" onClick={() => setModePanneau('normal')} aria-label={t.ouvrirPanneau} title={t.ouvrirPanneau}
              className="absolute top-1/2 start-0 z-20 hidden -translate-y-1/2 rounded-e-xl bg-white p-2.5 text-marine shadow-carte ring-1 ring-trait hover:bg-fond lg:block">
              <PanelLeftOpen size={18} aria-hidden className="rtl:rotate-180" />
            </button>
          )}
          {!panneauMobile && (
            <button type="button" onClick={() => setPanneauMobile(true)}
              className="absolute bottom-24 start-3 z-10 flex min-h-11 items-center gap-2 rounded-xl bg-white px-4 font-semibold text-marine shadow-carte lg:hidden">
              <List size={18} aria-hidden /> {t.zonesTrouvees(resultats.length)}
            </button>
          )}

          {/* barre de comparaison */}
          <AnimatePresence>
            {comparer.length > 0 && !(panneauMobile && mobile()) && (
              <motion.div initial={{ y: 30, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 30, opacity: 0 }}
                className="absolute bottom-8 left-1/2 z-10 flex max-w-[calc(100%-2rem)] -translate-x-1/2 flex-wrap items-center gap-2 rounded-2xl bg-nuit/95 p-2 ps-4 text-white shadow-flotte backdrop-blur">
                <Scale size={18} className="text-ciel" aria-hidden />
                {comparer.map((id) => { const z = zones.find((x) => x.zone_id === id); return z && (
                  <span key={id} className="flex items-center gap-1 rounded-lg bg-white/10 px-2 py-1 text-sm">
                    {nom(z.nom, z.nom_ar)}
                    <button type="button" onClick={() => basculerComparer(id)} aria-label={`${t.retirerComparaison} ${z.nom}`} className="rounded p-0.5 hover:bg-white/20"><X size={14} aria-hidden /></button>
                  </span>) })}
                <button type="button" disabled={comparer.length < 2} onClick={() => setComparateur(true)}
                  className="min-h-10 rounded-xl bg-white px-4 text-sm font-semibold text-marine disabled:opacity-50">{t.comparerN(comparer.length)}</button>
              </motion.div>
            )}
          </AnimatePresence>

          {/* Dalila réduite : la mascotte en bouton */}
          <AnimatePresence>
            {!dalila && !(panneauMobile && mobile()) && (
              <motion.button type="button" onClick={() => setDalila(true)} initial={{ scale: 0.8, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.8, opacity: 0 }}
                className="group absolute bottom-8 end-4 z-20 flex items-center gap-3 rounded-full bg-white p-1.5 pe-5 shadow-flotte ring-1 ring-trait transition hover:-translate-y-0.5">
                <Anneau etat="repos" taille={58} />
                <span className="text-start">
                  <span className="block font-bold text-marine">{t.dlOuvrir}</span>
                  <span className="block text-xs text-doux">{t.dlRole} · {t.huitLangues}</span>
                </span>
              </motion.button>
            )}
          </AnimatePresence>
        </section>

        <Dalila ouvert={dalila} onFermer={() => setDalila(false)} demande={demande} contexte={contexte} onRetirerContexte={() => setContexte(null)}
          onZone={(id) => { choisirZone(id); if (mobile()) setDalila(false) }}
          onLot={(id) => { allerAuLot(id); if (mobile()) setDalila(false) }}
          onCiter={setCitees}
          onPreparerDemande={(s) => { sessionDalila.current = s; setDemandeAcq({ lotId: lotId ?? (typeof contexte?.lot === 'number' ? contexte.lot : null), session: s }) }} />
      </main>

      <footer className="hidden h-9 items-center border-t border-trait bg-white px-6 text-xs text-doux md:flex">
        {t.droits}
      </footer>

      <AnimatePresence>
        {demandeAcq && <DemandeAcquisition key={`${demandeAcq.lotId}`} lotId={demandeAcq.lotId} sessionId={demandeAcq.session} onFermer={() => setDemandeAcq(null)} />}
      </AnimatePresence>

      <AnimatePresence>
        {comparateur && comparer.length >= 2 && (
          <Comparateur ids={comparer} onFermer={() => setComparateur(false)} onZone={(id) => choisirZone(id)}
            onDemander={(q) => demander(q, {})} onRetirer={basculerComparer} />
        )}
      </AnimatePresence>
    </div>
  )
}
