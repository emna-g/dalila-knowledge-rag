"""Outil chercher_lots : lots disponibles selon le lieu, la surface, le prix, le budget, le régime et la proximité.

Rend toujours le NOMBRE EXACT de lots (compte en base) et une liste courte, la moins chère d'abord. Les lieux sont donnés
par leur nom tel que le visiteur l'a écrit (champ lieu, résolu ici par resoudre_lieu : l'agent n'a pas à enchaîner deux
outils) ou par leurs codes. Un lieu ambigu ou inconnu n'est pas deviné : le résultat rend les lieux possibles, à proposer
au visiteur en question à choix. Un lot d'une zone dont le prix n'est pas publié n'a pas de prix total :
il ne passe pas un filtre de prix ou de budget, et la zone est signalée.
"""
from typing import Literal
from pydantic import BaseModel, Field
from dalila.traitement.base import SOURCE_BASE, Source, nombre, q
from dalila.traitement.lieux import LieuPossible, lieu_unique


class EntreeLots(BaseModel):
    lieu: str | None = Field(None, max_length=100, description="nom du lieu tel que le visiteur l'a écrit (zone, "
                                                               "gouvernorat ou région, toutes langues) ; résolu par l'outil")
    gouvernorats: list[int] = Field(default_factory=list, description="codes des gouvernorats, si connus")
    zones: list[str] = Field(default_factory=list, description="codes des zones, si connus")
    surface_min_m2: float | None = Field(None, ge=0)
    surface_max_m2: float | None = Field(None, ge=0)
    prix_max_m2_dt: float | None = Field(None, ge=0, description="prix au m² maximal, en dinars")
    budget_max_dt: float | None = Field(None, ge=0, description="prix total du terrain maximal (surface × prix au m²)")
    regime: Literal["developpement_regional", "littoral"] | None = None
    groupe_developpement_regional: Literal[1, 2] | None = None
    proche_de: Literal["aeroport", "port", "gare", "autoroute"] | None = None
    distance_max_km: float | None = Field(None, ge=0, description="avec proche_de : distance maximale de la zone")
    tri: Literal["prix_total", "prix_m2", "surface"] = "prix_total"
    limite: int = Field(10, ge=1, le=20, description="nombre de lots à lister (le compte, lui, est toujours exact)")


class Lot(BaseModel):
    lot_id: int
    numero: str
    zone_id: str
    zone: str
    gouvernorat: str
    surface_m2: float
    prix_m2_dt: float | None = Field(description="prix au m² utilisé (actuel, ou dernier publié : voir prix_selon)")
    prix_total_dt: float | None
    prix_selon: str | None = Field(description="« prix actuel de l'AFI », ou dernier prix publié (à confirmer) ; "
                                               "vide : aucun prix publié")
    a_confirmer: bool


class Ailleurs(BaseModel):
    gouvernorat: str
    zone: str | None = Field(None, description="la zone proposée (si le visiteur avait demandé une zone)")
    zone_id: str | None = None
    km: float = Field(description="distance à vol d'oiseau depuis le lieu demandé (zone la plus proche)")
    nombre: int = Field(description="lots disponibles qui répondent aux mêmes critères")


class ZoneTrouvee(BaseModel):
    zone_id: str
    zone: str
    nombre: int = Field(description="lots disponibles de cette zone qui répondent aux critères")


class ResultatLots(BaseModel):
    nombre_total: int | None = Field(description="nombre exact de lots disponibles qui répondent aux filtres ; vide si "
                                                 "le lieu est à préciser")
    lieu_retenu: str | None = Field(None, description="le lieu cherché, tel que résolu")
    lieux_a_proposer: list[LieuPossible] = Field(default_factory=list, description="lieu ambigu ou inconnu : options à "
                                                 "proposer au visiteur ([[CHOIX]]) ; aucun lot cherché")
    lots: list[Lot]
    zones_prix_non_publie: list[str] = Field(description="zones du résultat sans aucun prix publié par l'AFI")
    ailleurs: list[Ailleurs] = Field(default_factory=list, description="aucun lot dans le lieu demandé : gouvernorats "
                                     "les plus proches qui en ont, avec les mêmes critères (à proposer au visiteur)")
    a_preciser: list[str] = Field(default_factory=list, description="critères que le visiteur n'a pas donnés (surface, "
                                  "budget) : lui demander, après les résultats, pour affiner (conversation suivie)")
    zones_trouvees: list[ZoneTrouvee] = Field(default_factory=list, description="zones des lots trouvés (tous, pas "
                                              "seulement ceux listés), la plus fournie d'abord")
    etendue: dict = Field(default_factory=dict, description="surfaces et prix totaux extrêmes des lots trouvés (tous)")
    filtres: dict
    sources: list[Source]


def _zones_retenues(e):
    """Zones qui passent les filtres de lieu, de régime, de groupe et de proximité (50 zones : filtrées en Python)."""
    zones = q("SELECT zone_id, gouvernorat_code, zone_developpement_regional dr, groupe_developpement_regional g "
              "FROM v_pub_zones")
    proches = None
    if e.proche_de:
        proches = {r["zone_id"] for r in q("SELECT zone_id FROM v_pub_zone_distances WHERE type = %s AND km <= %s",
                                           e.proche_de, e.distance_max_km if e.distance_max_km is not None else 1e9)}
    out = []
    for z in zones:
        if (e.gouvernorats or e.zones) and not (z["gouvernorat_code"] in e.gouvernorats or z["zone_id"] in e.zones):
            continue
        if e.regime and z["dr"] != (1 if e.regime == "developpement_regional" else 0):
            continue
        if e.groupe_developpement_regional and z["g"] != e.groupe_developpement_regional:
            continue
        if proches is not None and z["zone_id"] not in proches:
            continue
        out.append(z["zone_id"])
    return out


PRIX = "COALESCE(l.prix_m2_dt, l.prix_m2_dernier_publie_dt)"  # prix actuel, sinon dernier prix publié par l'AFI


def _sql_filtres(e, zones):
    sql = " FROM v_pub_lots_disponibles l WHERE l.zone_id IN (" + ",".join(["%s"] * len(zones)) + ")"
    p = list(zones)
    for cond, val in (("l.surface_m2 >= %s", e.surface_min_m2), ("l.surface_m2 <= %s", e.surface_max_m2),
                      (f"{PRIX} <= %s", e.prix_max_m2_dt), (f"l.surface_m2 * {PRIX} <= %s", e.budget_max_dt)):
        if val is not None:
            sql += f" AND {cond}"
            p.append(val)
    return sql, p


def _zones_du_lieu(e):
    """Toutes les zones du lieu demandé, sans les autres filtres (pour mesurer les distances)."""
    return [z["zone_id"] for z in q("SELECT zone_id, gouvernorat_code FROM v_pub_zones")
            if z["zone_id"] in e.zones or z["gouvernorat_code"] in e.gouvernorats]


def _km(a, b):
    from math import asin, cos, radians, sin, sqrt
    la1, lo1, la2, lo2 = map(radians, (a[0], a[1], b[0], b[1]))
    return 6371 * 2 * asin(sqrt(sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2))


def zones_proches_avec_lots(zones_demandees, e=None, n=3):
    """Zones les plus proches (à vol d'oiseau) des zones demandées, hors elles-mêmes, qui ont des lots disponibles
    répondant aux mêmes critères (surface, prix, budget) : à proposer quand la zone demandée n'en a pas."""
    e = e or EntreeLots()
    toutes = {z["zone_id"]: z for z in q("SELECT zone_id, nom_fr, gouvernorat_fr, lat, lng FROM v_pub_zones")}
    points = [(float(toutes[z]["lat"]), float(toutes[z]["lng"])) for z in zones_demandees
              if z in toutes and toutes[z]["lat"] is not None and toutes[z]["lng"] is not None]
    candidates = [z for z in _zones_retenues(e.model_copy(update={"zones": [], "gouvernorats": []}))
                  if z not in zones_demandees and toutes.get(z, {}).get("lat") is not None]
    if not points or not candidates:
        return []
    sql, p = _sql_filtres(e, candidates)
    proches = []
    for r in q("SELECT l.zone_id, COUNT(*) n" + sql + " GROUP BY l.zone_id", *p):
        z = toutes[r["zone_id"]]
        km = min(_km(pt, (float(z["lat"]), float(z["lng"]))) for pt in points)
        proches.append(Ailleurs(gouvernorat=z["gouvernorat_fr"], zone=z["nom_fr"], zone_id=z["zone_id"], km=round(km),
                                nombre=int(r["n"])))
    return sorted(proches, key=lambda a: a.km)[:n]


def _ailleurs(e, zones_demandees, n=3):
    """Aucun lot dans le lieu demandé : les gouvernorats les plus proches (zone la plus proche, à vol d'oiseau) qui en
    ont avec les mêmes critères (surface, prix, budget, régime, proximité)."""
    toutes = {z["zone_id"]: z for z in q("SELECT zone_id, gouvernorat_fr, gouvernorat_code, lat, lng FROM v_pub_zones")}
    points = [(float(toutes[z]["lat"]), float(toutes[z]["lng"])) for z in zones_demandees
              if z in toutes and toutes[z]["lat"] is not None and toutes[z]["lng"] is not None]
    if not points:
        return []
    exclus = {toutes[z]["gouvernorat_code"] for z in zones_demandees if z in toutes}
    candidates = [z for z in _zones_retenues(e.model_copy(update={"zones": [], "gouvernorats": []}))
                  if toutes[z]["gouvernorat_code"] not in exclus]
    if not candidates:
        return []
    sql, p = _sql_filtres(e, candidates)
    par_gouv = {}
    for r in q("SELECT l.zone_id, COUNT(*) n" + sql + " GROUP BY l.zone_id", *p):
        z = toutes[r["zone_id"]]
        if z["lat"] is None or z["lng"] is None:
            continue
        km = min(_km(pt, (float(z["lat"]), float(z["lng"]))) for pt in points)
        g = par_gouv.setdefault(z["gouvernorat_fr"], {"km": km, "nombre": 0})
        g["km"], g["nombre"] = min(g["km"], km), g["nombre"] + int(r["n"])
    proches = sorted(par_gouv.items(), key=lambda x: x[1]["km"])[:n]
    return [Ailleurs(gouvernorat=g, km=round(v["km"]), nombre=v["nombre"]) for g, v in proches]


def chercher_lots(e: EntreeLots) -> ResultatLots:
    # Les zones sont choisies d'abord, puis les lots sont lus dans la seule vue des lots : joindre la vue des zones
    # (qui compte ses lots) ferait tout recalculer pour chaque lot.
    filtres = e.model_dump(exclude_none=True, exclude_defaults=True)
    retenu = None
    if e.lieu:
        l0, options = lieu_unique(e.lieu)
        if l0 is None:
            return ResultatLots(nombre_total=None, lots=[], zones_prix_non_publie=[], filtres=filtres,
                                lieux_a_proposer=options, sources=[SOURCE_BASE])
        retenu = f"{l0.type} {l0.nom}"
        e = e.model_copy(update={"zones": e.zones + ([l0.id] if l0.type == "zone" else []),
                                 "gouvernorats": e.gouvernorats + (l0.gouvernorats if l0.type != "zone" else [])})
    zones = _zones_retenues(e)
    if not zones:
        return ResultatLots(nombre_total=0, lots=[], zones_prix_non_publie=[], filtres=filtres, lieu_retenu=retenu,
                            ailleurs=(zones_proches_avec_lots(e.zones, e) if retenu and retenu.startswith("zone ")
                                      else _ailleurs(e, _zones_du_lieu(e)) if retenu else []), sources=[SOURCE_BASE])
    sql, p = _sql_filtres(e, zones)
    par_zone = q(f"SELECT l.zone_id, MAX(l.zone_fr) zone, MAX({PRIX} IS NULL) sans_prix, COUNT(*) n, "
                 f"MIN(l.surface_m2) smin, MAX(l.surface_m2) smax, MIN(l.surface_m2 * {PRIX}) tmin, "
                 f"MAX(l.surface_m2 * {PRIX}) tmax" + sql + " GROUP BY l.zone_id", *p)
    prix = PRIX
    ordre = {"prix_total": f"{prix} IS NULL, l.surface_m2 * {prix}, l.surface_m2",
             "prix_m2": f"{prix} IS NULL, {prix}, l.surface_m2", "surface": "l.surface_m2"}[e.tri]
    rows = q("SELECT l.lot_id, l.lot_num, l.zone_id, l.zone_fr, l.surface_m2, l.prix_m2_dt, l.prix_m2_dernier_publie_dt, "
             "l.a_confirmer" + sql
             + f" ORDER BY {ordre} LIMIT %s", *p, e.limite)
    gouv = {r["zone_id"]: r["gouvernorat_fr"] for r in q("SELECT zone_id, gouvernorat_fr FROM v_pub_zones")} if rows else {}
    lots = []
    for r in rows:
        pm2 = r["prix_m2_dt"] if r["prix_m2_dt"] is not None else r["prix_m2_dernier_publie_dt"]
        selon = ("prix actuel de l'AFI" if r["prix_m2_dt"] is not None else
                 "dernier prix publié par l'AFI (ancienne carte, 25/11/2026), à confirmer" if pm2 is not None else None)
        lots.append(Lot(lot_id=r["lot_id"], numero=r["lot_num"], zone_id=r["zone_id"], zone=r["zone_fr"],
                        gouvernorat=gouv.get(r["zone_id"], ""), surface_m2=nombre(r["surface_m2"]), prix_m2_dt=nombre(pm2),
                        prix_total_dt=nombre(r["surface_m2"] * pm2) if pm2 is not None else None, prix_selon=selon,
                        a_confirmer=bool(r["a_confirmer"])))
    total = int(sum(r["n"] for r in par_zone))
    a_preciser = ([] if total == 0 else
                  (["surface"] if e.surface_min_m2 is None and e.surface_max_m2 is None else []) +
                  (["budget"] if e.budget_max_dt is None and e.prix_max_m2_dt is None else []))
    def extreme(f, cle):
        v = [r[cle] for r in par_zone if r[cle] is not None]
        return nombre(f(v)) if v else None
    etendue = {"surface_min_m2": extreme(min, "smin"), "surface_max_m2": extreme(max, "smax"),
               "prix_total_min_dt": extreme(min, "tmin"), "prix_total_max_dt": extreme(max, "tmax")} if par_zone else {}
    zt = sorted(par_zone, key=lambda r: -r["n"])
    return ResultatLots(nombre_total=total, lots=lots,
                        zones_prix_non_publie=[r["zone_id"] for r in par_zone if r["sans_prix"]],
                        ailleurs=(zones_proches_avec_lots(e.zones, e) if retenu.startswith("zone ") else _ailleurs(e, zones))
                        if total == 0 and retenu else [], a_preciser=a_preciser,
                        zones_trouvees=[ZoneTrouvee(zone_id=r["zone_id"], zone=r["zone"], nombre=int(r["n"])) for r in zt],
                        etendue=etendue, filtres=filtres, lieu_retenu=retenu, sources=[SOURCE_BASE])
