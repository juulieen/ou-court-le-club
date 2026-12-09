// RunEvent86 — "Ou court le club ?" — MapLibre GL
import { BASEMAP_STYLE, LABEL_FONT, setupBasemap } from "./basemap";
import * as fx from "./mapfx";
import { addMarkerImages, normalizeType, TEXT_OFFSET } from "./markers";
import { setupSeason, type Season } from "./season";
import { setupTour, type Tour } from "./tour";

declare const maplibregl: any;

(function () {
  "use strict";

  const BASE_URL = (window as any).__BASE_URL__ || "/";

  const WHATSAPP_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z"/></svg>';

  const SITE_URL = window.location.origin + BASE_URL;

  let map: any;
  let allRaces: any[] = [];
  // Vue club : courses dont tous les membres ont été exclus. Hors carte et
  // liste, mais leur fiche reste ouvrable (#race/<id>) pour pouvoir rétablir.
  let hiddenRaces: any[] = [];
  let isPrivateView = false;
  let raceGroups: any[] = []; // grouped by event (multi-edition)
  // Derniers groupes effectivement rendus (= filtres courants). setupMapLayers
  // s'en sert pour amorcer la source : sur un deep-link #race/{id}, renderAll()
  // sort en mode detail et ne peut pas reajuster la source apres coup.
  // hasRendered distingue « pas encore rendu » de « rendu, mais vide ».
  let renderedGroups: any[] = [];
  let hasRendered = false;
  let currentPopup: any = null;
  let detailMode = false;
  let season: Season = { playing: () => false, stop: () => {} };
  const counterIntervals: Record<string, ReturnType<typeof setInterval>> = {};

  // --- HTML escaping ---
  function escapeHtml(str: string): string {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  // Vue club : un inscrit trouvé par son nom seul (champ club vide ou autre)
  // peut être un homonyme — on le marque « (?) » pour vérification. Affichage
  // seulement : first_names reste intact pour le filtre membre et les
  // exclusions. Le flux public n'a pas de by_name, rien n'est marqué.
  const UNVERIFIED_MARK = " (?)";
  function shownNames(race: any): string[] {
    const byName = new Set<string>(race?.by_name || []);
    return (race?.first_names || []).map((n: string) =>
      byName.has(n) ? n + UNVERIFIED_MARK : n,
    );
  }

  function truncateNames(names: string[], max: number): string {
    if (!names || !names.length) return "";
    if (names.length <= max) return names.join(", ");
    return names.slice(0, max).join(", ") + ` +${names.length - max}`;
  }

  // Membres trouvés par le nom seul (champ club vide ou différent) : peut être
  // un homonyme. Le flux public n'en publie aucun, le décompte y reste donc
  // entier ; seule la vue club sait lesquels restent à confirmer.
  function unconfirmedNames(race: any): string[] {
    if (!race || !Array.isArray(race.by_name)) return [];
    // Dans les bulles de carte, first_names porte déjà la marque « (?) ».
    const shown = new Set<string>(
      (race.first_names || []).map((n: string) => String(n).replace(UNVERIFIED_MARK, "")),
    );
    return (race.by_name as string[]).filter((n: string) => shown.has(n));
  }

  // Nombre de membres certains (les matches au nom seul ne le sont pas).
  function confirmedCount(race: any): number {
    return Math.max(0, (race?.member_count || 0) - unconfirmedNames(race).length);
  }

  // « 10 membres (dont 2 à confirmer) », « 1 membre à confirmer »…
  // adjective : « inscrit » (accordé automatiquement) ou vide.
  function memberPhrase(race: any, adjective = ""): string {
    const total = race?.member_count || 0;
    const unconfirmed = unconfirmedNames(race).length;
    const confirmed = Math.max(0, total - unconfirmed);
    const s = (n: number) => (n > 1 ? "s" : "");
    const adj = (n: number) => (adjective ? ` ${adjective}${s(n)}` : "");
    if (!unconfirmed) return `${confirmed} membre${s(confirmed)}${adj(confirmed)}`;
    if (!confirmed) return `${total} membre${s(total)}${adj(total)} à confirmer`;
    return `${total} membre${s(total)}${adj(total)} (dont ${unconfirmed} à confirmer)`;
  }

  function buildWhatsAppUrl(name: string, dateStr: string, race: any, raceId: string): string {
    const dateFormatted = dateStr
      ? new Date(dateStr + "T00:00:00").toLocaleDateString("fr-FR", {
          day: "numeric", month: "short", year: "numeric",
        })
      : "";
    const link = raceId ? `${SITE_URL}#race/${encodeURIComponent(raceId)}` : SITE_URL;
    // On n'annonce que les membres certains : un homonyme n'est pas une
    // inscription du club.
    const memberCount = confirmedCount(race);
    const text = `\u{1F3C3} ${name}${dateFormatted ? " \u2014 " + dateFormatted : ""} \u2014 ${memberCount} membre${memberCount > 1 ? "s" : ""} du club inscrit${memberCount > 1 ? "s" : ""} !\n${link}`;
    return `https://wa.me/?text=${encodeURIComponent(text)}`;
  }

  function getCountdownLabel(dateStr: string): string | null {
    if (!dateStr) return null;
    const raceDate = new Date(dateStr + "T00:00:00");
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const diffDays = Math.round((raceDate.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
    if (diffDays < 0 || diffDays > 7) return null;
    if (diffDays === 0) return "Aujourd'hui";
    if (diffDays === 1) return "Demain";
    return `J-${diffDays}`;
  }

  // --- Intro (globe qui tourne, puis plongée sur les courses) ---
  // "spinning" : le globe tourne en attendant données et style ; "flying" :
  // vol vers les courses ; "done" : vue normale. Un clic sur « Passer » ou un
  // geste sur la carte saute directement à la vue finale.
  let introState: "spinning" | "flying" | "done" = fx.shouldPlayIntro() ? "spinning" : "done";
  // Début du tour de globe visible : quand le logo s'efface.
  let introStart = performance.now();
  let splashGone: Promise<void> = Promise.resolve();
  // Tuiles de la vue d'arrivée téléchargées (ou abandonnées) : le logo les
  // attend. Résolue par le préchargement, une fois les courses connues.
  let landingLoaded = () => {};
  const landing = new Promise<void>((resolve) => (landingLoaded = resolve));
  let stopSpin = () => {};
  let tour: Tour;

  // Plein écran pour l'intro et le film de la saison : le panneau glisse hors
  // de l'écran (ordinateur) ou se replie (mobile), puis revient.
  let immersive = false;
  let savedSheet: string | null = null;
  function setImmersive(on: boolean) {
    if (on === immersive) return;
    immersive = on;
    document.body.classList.toggle("immersive", on);
    if (window.innerWidth > 768) return;
    const sidebar = document.getElementById("sidebar")!;
    const snaps = (window as any).__sidebarSnap;
    if (on) {
      savedSheet = sidebar.style.transform;
      if (snaps) sidebar.style.transform = `translateY(${snaps().peek}px)`;
    } else {
      // Sans position mémorisée (intro : panneau pas encore placé), mi-hauteur.
      sidebar.style.transform = savedSheet || (snaps ? `translateY(${snaps().half}px)` : "");
      savedSheet = null;
    }
  }

  function skipIntro() {
    if (introState === "done") return;
    const wasFlying = introState === "flying";
    introState = "done";
    stopSpin();
    setImmersive(false);
    fx.hideSplash();
    document.getElementById("intro-skip")?.remove();
    if (wasFlying) {
      map.stop(); // déclenche moveend, donc la cascade
      fitBounds(shownRaces(), 0);
    }
  }

  function setupIntro() {
    if (introState !== "spinning") return;
    stopSpin = fx.startSpin(map);
    splashGone = fx.hideSplashWhenReady(map, landing).then(() => {
      introStart = performance.now();
    });
    const btn = document.createElement("button");
    btn.id = "intro-skip";
    btn.type = "button";
    btn.textContent = "Passer l'intro";
    btn.addEventListener("click", skipIntro);
    document.body.appendChild(btn);
    ["mousedown", "touchstart", "wheel"].forEach((ev) => map.once(ev, skipIntro));
  }

  // Cadre la carte sur les courses, puis lance la cascade (points + arcs).
  function revealRaces() {
    fx.hideForReveal(map);
    if (detailMode) {
      // Lien direct vers une course : la carte est déjà centrée dessus.
      fx.playReveal(map);
      return;
    }
    const intro = introState === "spinning";
    let started = false;
    const start = () => {
      if (started) return;
      started = true;
      if (introState === "flying") skipIntro();
      fx.playReveal(map);
      // Après l'intro : on propose la visite guidée (une fois, cf. tour.offer).
      if (intro) setTimeout(() => tour.offer(), 3500);
    };
    const fly = () => {
      if (introState === "spinning") {
        stopSpin();
        introState = "flying";
      }
      map.once("moveend", start);
      setTimeout(start, intro ? 9000 : 1500); // filet si moveend ne vient pas
      // Le panneau revient à l'atterrissage (skipIntro) : on cadre déjà pour lui.
      fitBounds(shownRaces(), introState === "flying" ? 5500 : 0, true);
    };
    // Laisse le globe tourner au moins 1,5 s une fois le logo parti : sinon
    // l'intro passe inaperçue.
    if (intro)
      splashGone.then(() =>
        introState === "spinning"
          ? setTimeout(fly, Math.max(0, introStart + 1500 - performance.now()))
          : fly(), // intro passée pendant le logo
      );
    else fly();
  }

  // Visite guidée : panneau visible (déplié ; à mi-hauteur sur mobile).
  // Renvoie le délai de la transition à attendre avant de mesurer.
  function prepareTour(): number {
    if (season.playing()) season.stop();
    const sidebar = document.getElementById("sidebar")!;
    if (window.innerWidth <= 768) {
      const snaps = (window as any).__sidebarSnap;
      if (snaps) sidebar.style.transform = `translateY(${snaps().half}px)`;
      sidebar.classList.remove("collapsed");
      return 350;
    }
    if (sidebar.classList.contains("collapsed")) {
      document.getElementById("sidebar-toggle")!.click();
      return 350;
    }
    return 0;
  }

  // Bouton « ? » de la visite guidée, sous les autres contrôles de la carte.
  function tourControl() {
    const el = document.createElement("div");
    el.className = "maplibregl-ctrl maplibregl-ctrl-group tour-ctrl";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tour-btn";
    btn.title = "Découvrir la carte";
    btn.setAttribute("aria-label", "Découvrir la carte");
    btn.textContent = "?";
    btn.addEventListener("click", () => tour.start());
    el.appendChild(btn);
    return { onAdd: () => el, onRemove: () => el.remove() };
  }

  // --- Init ---
  function init() {
    const intro = introState === "spinning";
    setupBasemap();
    map = new maplibregl.Map({
      container: "map",
      // Fond auto-hébergé (map.juulieen.fr, thème juulieen), voir basemap.ts.
      style: BASEMAP_STYLE,
      center: intro ? [-35, 32] : [0.34, 46.58],
      zoom: intro ? 1.2 : 6,
      maxZoom: 17,
      // Pas de fondu à l'apparition des symboles : quand la caméra bouge à
      // chaque image (film de la saison), le fondu repart sans cesse et les
      // marqueurs restent invisibles.
      fadeDuration: 0,
    });
    fx.setupGlobe(map);
    setupIntro();

    map.addControl(new maplibregl.NavigationControl(), "top-right");

    setupSidebar();
    if (introState === "spinning") setImmersive(true);
    tour = setupTour(prepareTour);
    setupLegalModal();
    setupCalendarModal();
    window.addEventListener("hashchange", handleRoute);

    // Les données se chargent en parallèle du style : si le style ne répond
    // jamais (clé absente ou invalide), la liste, les stats et les filtres
    // restent utilisables. Avant, tout était accroché à map.on("load") et le
    // site entier restait vide.
    loadData();
  }

  // Exécute fn dès que le style de la carte est prêt (immédiatement s'il l'est
  // déjà). Réservé aux opérations qui exigent un style chargé : addSource et
  // addLayer lèvent "Style is not done loading".
  function whenMapReady(fn: () => void) {
    if (map.isStyleLoaded()) fn();
    else map.once("load", fn);
  }

  // Membres masqués par réaction 🚫 (homonymes), maintenus par le notifieur
  // et servis par le caddy de l'ASUS. Format : {members: [{race, name}]} —
  // on retire le prénom de first_names et on décrémente member_count ; la
  // course ne disparaît que si son compteur tombe à 0. L'ancien format
  // {excluded: [raceId]} (masquage de course entière) reste supporté.
  // Best-effort : si indisponible, on affiche tout (rien de masqué par erreur).
  const EXCLUSIONS_URL =
    import.meta.env.PUBLIC_EXCLUSIONS_URL ||
    "https://run.juulieen.fr/exclusions.json";

  // Vue club (noms complets de tous les membres actuels) : même schéma que le
  // flux public, servi par le vhost tailnet-only courses.juulieen.fr. Hors
  // tailnet le fetch échoue (ou 404 via le catch-all caddy) et on retombe
  // silencieusement sur le flux public.
  const PRIVATE_DATA_URL =
    import.meta.env.PUBLIC_PRIVATE_DATA_URL ||
    "https://courses.juulieen.fr/races.json";
  // Vue club : exclusions en noms complets et service d'écriture, sur le même
  // vhost tailnet-only (le service publie lui-même la version publique).
  const PRIVATE_BASE = PRIVATE_DATA_URL.replace(/[^/]*$/, "");
  const PRIVATE_EXCLUSIONS_URL = PRIVATE_BASE + "exclusions.json";
  const EXCLUSIONS_API_URL = PRIVATE_BASE + "api/exclusions";
  // Lieux corrigés depuis la vue club (« lieu faux ? ») : sans nom de membre,
  // donc publics, à côté d'exclusions.json. {races: {id: {location, lat, lng}}}
  const LIEUX_URL = EXCLUSIONS_URL.replace(/[^/]*$/, "lieux.json");
  const LIEUX_API_URL = PRIVATE_BASE + "api/lieux";

  // --- Data loading ---
  function loadData() {
    Promise.all([
      fetch(`${BASE_URL}data/races.json`, { cache: "no-cache" }).then((r: Response) =>
        r.json(),
      ),
      fetch(EXCLUSIONS_URL, { cache: "no-cache" })
        .then((r: Response) => r.json())
        .catch(() => ({ members: [], excluded: [] })),
      fetch(PRIVATE_DATA_URL, {
        cache: "no-cache",
        signal: (AbortSignal as any).timeout?.(4000),
      })
        .then((r: Response) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch(PRIVATE_EXCLUSIONS_URL, {
        cache: "no-cache",
        signal: (AbortSignal as any).timeout?.(4000),
      })
        .then((r: Response) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch(LIEUX_URL, { cache: "no-cache", signal: (AbortSignal as any).timeout?.(4000) })
        .then((r: Response) => (r.ok ? r.json() : null))
        .catch(() => null),
    ])
      .then(([publicData, publicExcl, privateData, privateExcl, lieux]: [any, any, any, any, any]) => {
        const data =
          privateData && privateData.races ? privateData : publicData;
        isPrivateView = data === privateData;
        if (isPrivateView) {
          document.getElementById("private-badge")?.removeAttribute("hidden");
        }
        // Vue club : exclusions en noms complets. Public : noms publics, ou
        // name null pour un inscrit anonyme (on décompte sans rien retirer).
        const excl = isPrivateView ? privateExcl : publicExcl;
        const excludedRaces = new Set<string>(excl?.excluded || []);
        const exByRace = new Map<string, { names: Set<string>; anon: number }>();
        for (const e of excl?.members || []) {
          if (!e?.race) continue;
          if (!exByRace.has(e.race)) exByRace.set(e.race, { names: new Set(), anon: 0 });
          const ex = exByRace.get(e.race)!;
          if (e.name) ex.names.add(e.name);
          else ex.anon += 1;
        }
        const fixes = lieux?.races || {};
        const races = (data.races || []).map((raw: any) => {
          // Lieu corrigé à la main : visible tout de suite, sans attendre le run.
          const r = fixes[raw.id] ? applyLocationFix(raw, fixes[raw.id]) : raw;
          const ex = exByRace.get(r.id);
          if (!ex || excludedRaces.has(r.id)) return r;
          const names: string[] = r.first_names || [];
          const removed = names.filter((n) => ex.names.has(n));
          return {
            ...r,
            first_names: names.filter((n) => !ex.names.has(n)),
            excluded_names: removed,
            member_count: Math.max(0, (r.member_count || 0) - removed.length - ex.anon),
          };
        });
        const visible = (r: any) => r.member_count > 0 && !excludedRaces.has(r.id);
        allRaces = races.filter(visible);
        hiddenRaces = isPrivateView ? races.filter((r: any) => !visible(r)) : [];
        raceGroups = groupEditions(allRaces);
        updateLastUpdated(data.last_updated);
        updateStats(allRaces);
        populateMemberFilter(allRaces);
        renderAll();
        handleRoute();
        whenMapReady(() => {
          setupMapLayers();
          // Réapplique les filtres courants à la source fraîchement créée.
          renderAll();
          if (introState === "spinning") prefetchLanding();
          else landingLoaded();
          revealRaces();
          season = setupSeason({
            map,
            races: () => allRaces,
            toGeoJSON: (races) => buildGeoJSON(groupEditions(races)),
            restore: renderAll,
            reframe: () => fitBounds(shownRaces(), 900),
            padding: viewPadding,
            immersive: setImmersive,
            onTour: () => tour.start(),
            canStart: () => !detailMode && introState === "done",
          });
          map.addControl(tourControl(), "top-right");
        });
      })
      .catch((err: Error) => {
        console.error("Erreur chargement donnees:", err);
        landingLoaded(); // pas de vue d'arrivée à attendre
        document.getElementById("race-list")!.innerHTML =
          '<div class="empty-state"><div class="empty-icon">&#128683;</div>Impossible de charger les donnees</div>';
      });
  }

  // --- Member filter ---
  function populateMemberFilter(races: any[]) {
    const select = document.getElementById("filter-member") as HTMLSelectElement;
    const nameSet = new Set<string>();
    let hasAnonymous = false;
    for (const race of races) {
      const names = race.first_names || [];
      names.forEach((n: string) => nameSet.add(n));
      if (race.member_count > names.length) hasAnonymous = true;
    }
    const sorted = [...nameSet].sort((a, b) => a.localeCompare(b, "fr"));
    // Reset options (keep first default)
    while (select.options.length > 1) select.remove(1);
    for (const name of sorted) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      select.appendChild(opt);
    }
    if (hasAnonymous) {
      const opt = document.createElement("option");
      opt.value = "__anonymous__";
      opt.textContent = "Autres membres";
      select.appendChild(opt);
    }
  }

  // --- Group editions of the same event ---
  function groupEditions(races: any[]) {
    const groups: Record<string, any[]> = {};
    for (const r of races) {
      // Strip trailing year to get base name
      const base = r.name.replace(/\s*\d{4}\s*$/, "").trim().toLowerCase();
      // Group by base name + approximate location
      const locKey = r.lat != null && r.lng != null
        ? `${Math.round(r.lat * 100)},${Math.round(r.lng * 100)}`
        : "nocoords";
      const key = `${base}|${locKey}`;
      if (!groups[key]) groups[key] = [];
      groups[key].push(r);
    }

    // Sort editions by date (newest first) within each group
    const result: any[] = [];
    for (const editions of Object.values(groups)) {
      editions.sort((a: any, b: any) => (b.date || "").localeCompare(a.date || ""));
      result.push({
        latest: editions[0],
        editions: editions,
        isMulti: editions.length > 1,
      });
    }
    return result;
  }

  // --- Stats ---
  function updateStats(races: any[]) {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const thisMonthEnd = new Date(today.getFullYear(), today.getMonth() + 1, 0);
    const upcoming = races.filter(
      (r: any) => r.date && new Date(r.date + "T00:00:00") >= today
    ).length;
    const thisMonth = races.filter(
      (r: any) => r.date && new Date(r.date + "T00:00:00") >= today && new Date(r.date + "T00:00:00") <= thisMonthEnd
    ).length;
    // Unique runners: count distinct first_names + anonymous members.
    // Les membres trouvés par le nom seul (homonymes possibles) ne sont pas
    // comptés : un coureur certain de moins vaut mieux qu'un faux de plus.
    const nameSet = new Set<string>();
    let anonymousCount = 0;
    for (const r of races) {
      if (!r.date || new Date(r.date + "T00:00:00") < today) continue;
      const unconfirmed = new Set(unconfirmedNames(r));
      (r.first_names || []).forEach((n: string) => {
        if (!unconfirmed.has(n)) nameSet.add(n);
      });
      const anon = r.member_count - (r.first_names || []).length;
      if (anon > 0) anonymousCount = Math.max(anonymousCount, anon);
    }
    const uniqueRunners = nameSet.size + anonymousCount;
    animateCounter("stat-upcoming", upcoming);
    animateCounter("stat-this-month", thisMonth);
    animateCounter("stat-runners", uniqueRunners);
  }

  function animateCounter(id: string, target: number) {
    const el = document.getElementById(id);
    if (!el) return;
    if (counterIntervals[id]) { clearInterval(counterIntervals[id]); delete counterIntervals[id]; }
    if (target === 0) { el.textContent = "0"; return; }
    let current = 0;
    const step = Math.max(1, Math.floor(target / 20));
    counterIntervals[id] = setInterval(() => {
      current += step;
      if (current >= target) {
        current = target;
        clearInterval(counterIntervals[id]);
        delete counterIntervals[id];
      }
      el.textContent = String(current);
    }, 30);
  }

  // --- Temporal classification ---
  function getTemporality(dateStr: string) {
    if (!dateStr) return "future";
    const raceDate = new Date(dateStr + "T00:00:00");
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const diffDays = (raceDate.getTime() - today.getTime()) / (1000 * 60 * 60 * 24);
    if (diffDays < 0) return "past";
    if (diffDays <= 7) return "this-week";
    if (diffDays <= 30) return "this-month";
    return "future";
  }

  const TEMPORALITY_COLORS = ["#aaaaaa", "#E53935", "#F57C20", "#6B2D5B"];
  // Proximité de la date (plus grand = plus proche) : couleur des regroupements.
  const URGENCY: Record<string, number> = { past: 0, future: 1, "this-month": 2, "this-week": 3 };

  // Décalage des bulles selon leur côté : l'icône dépasse ~30 px au-dessus du lieu.
  const POPUP_OFFSET = {
    top: [0, 4], "top-left": [0, 4], "top-right": [0, 4],
    bottom: [0, -32], "bottom-left": [0, -32], "bottom-right": [0, -32],
    left: [14, -16], right: [-14, -16], center: [0, -16],
  };

  function getColor(temp: string) {
    switch (temp) {
      case "past": return "#aaaaaa";
      case "this-week": return "#E53935";
      case "this-month": return "#F57C20";
      default: return "#6B2D5B";
    }
  }

  // --- Map layers ---
  function setupMapLayers() {
    map.addSource("races", {
      type: "geojson",
      data: buildGeoJSON(hasRendered ? renderedGroups : raceGroups),
      cluster: true,
      clusterMaxZoom: 8,
      clusterRadius: 18,
      clusterProperties: {
        sum_members: ["+", ["get", "member_count"]],
        // Instant d'apparition du cluster dans la cascade : son premier point.
        min_reveal: ["min", ["get", "reveal_at"]],
        // Pour dessiner le regroupement : types contenus et date la plus proche.
        n_trail: ["+", ["case", ["==", ["get", "race_type"], "trail"], 1, 0]],
        n_route: ["+", ["case", ["==", ["get", "race_type"], "route"], 1, 0]],
        max_urgency: ["max", ["get", "urgency"]],
      },
    });

    // Icônes : forme = type de course, couleur = date (voir markers.ts).
    addMarkerImages(map, TEMPORALITY_COLORS);

    // Regroupements : deux formes qui se chevauchent selon les types contenus,
    // à la couleur de la course la plus proche ; nombre de courses en pastille.
    const clusterColor = ["match", ["get", "max_urgency"],
      3, TEMPORALITY_COLORS[1], 2, TEMPORALITY_COLORS[2], 1, TEMPORALITY_COLORS[3],
      TEMPORALITY_COLORS[0],
    ];
    const clusterKind = ["case",
      ["==", ["get", "n_trail"], 0], "route",
      ["==", ["get", "n_route"], 0], "trail",
      "mixed",
    ];
    map.addLayer({
      id: "clusters",
      type: "symbol",
      source: "races",
      filter: ["has", "point_count"],
      layout: {
        "icon-image": ["concat", "mk-cluster-", clusterKind, "-", clusterColor],
        "icon-anchor": "bottom",
        "icon-allow-overlap": true,
        "icon-ignore-placement": true,
      },
    });
    map.addLayer({
      id: "cluster-count",
      type: "symbol",
      source: "races",
      filter: ["has", "point_count"],
      layout: {
        "icon-image": ["concat", "mk-pill-", clusterColor],
        "icon-text-fit": "width",
        "icon-text-fit-padding": [0, 4, 0, 4],
        "icon-allow-overlap": true,
        "icon-ignore-placement": true,
        "text-field": "{point_count}",
        "text-font": [LABEL_FONT],
        "text-size": 10,
        "text-offset": [2.2, -3.6],
        "text-allow-overlap": true,
        "text-ignore-placement": true,
      },
      paint: { "text-color": clusterColor },
    });

    // Une course : sommet (trail), panneau (route) ou losange, nombre de
    // coureurs dessus. Un peu plus grand pour les épreuves à plusieurs éditions.
    const pointLayout = {
      "icon-image": ["concat", "mk-", ["get", "race_type"], "-", ["get", "color"]],
      "icon-anchor": "bottom",
      "icon-size": ["case", ["get", "is_multi"], 1.15, 1],
      "icon-allow-overlap": true,
      "icon-ignore-placement": true,
      "text-field": ["to-string", ["get", "member_count"]],
      "text-font": [LABEL_FONT],
      "text-size": 11,
      "text-offset": ["match", ["get", "race_type"],
        "trail", ["literal", TEXT_OFFSET.trail],
        "route", ["literal", TEXT_OFFSET.route],
        ["literal", TEXT_OFFSET.autre],
      ],
      "text-allow-overlap": true,
      "text-ignore-placement": true,
    };
    map.addLayer({
      id: "race-points",
      type: "symbol",
      source: "races",
      filter: ["!", ["has", "point_count"]],
      layout: pointLayout,
      paint: { "text-color": "#fff" },
    });

    // Badge « ×N » en haut à droite des épreuves à plusieurs éditions.
    map.addLayer({
      id: "edition-badge",
      type: "symbol",
      source: "races",
      filter: ["all", ["!", ["has", "point_count"]], ["get", "is_multi"]],
      layout: {
        "text-field": ["concat", "\u00D7", ["to-string", ["get", "edition_count"]]],
        "text-font": [LABEL_FONT],
        "text-size": 9,
        "text-offset": [1.9, -3.6],
        "text-allow-overlap": true,
        "text-ignore-placement": true,
      },
      paint: {
        "text-color": "#F57C20",
        "text-halo-color": "#fff",
        "text-halo-width": 1.5,
      },
    });

    // Arcs club → courses, sous les marqueurs.
    fx.addArcLayers(map, "clusters");
    // Couches du film de la saison (vides le reste du temps).
    fx.addSeasonLayers(map, "clusters", pointLayout);
    for (const layer of ["clusters", "cluster-count", "race-points"]) {
      const key = layer === "race-points" ? "reveal_at" : "min_reveal";
      fx.registerReveal(layer, "icon-opacity", 1, key, false);
      fx.registerReveal(layer, "text-opacity", 1, key, false);
    }

    // --- Interactions ---

    // Click cluster -> zoom in
    map.on("click", ["clusters", "cluster-count"], async (e: any) => {
      const features = map.queryRenderedFeatures(e.point, { layers: ["clusters", "cluster-count"] });
      if (!features.length) return;
      const clusterId = features[0].properties.cluster_id;
      const zoom = await map.getSource("races").getClusterExpansionZoom(clusterId);
      map.easeTo({ center: features[0].geometry.coordinates, zoom: zoom + 1, offset: centerOffset() });
    });

    // Click individual point -> popup with all editions
    map.on("click", "race-points", (e: any) => {
      if (!e.features || !e.features.length) return;
      const coords = e.features[0].geometry.coordinates.slice();
      const p = e.features[0].properties;

      while (Math.abs(e.lngLat.lng - coords[0]) > 180) {
        coords[0] += e.lngLat.lng > coords[0] ? 360 : -360;
      }

      // Parse editions JSON
      let editions: any[] = [];
      try {
        editions = JSON.parse(p.editions_json);
      } catch (_) {
        editions = [{
          name: p.name, date: p.date, member_count: p.member_count,
          first_names: [], platform: p.platform, url: p.url, color: p.color,
        }];
      }

      let popupHtml: string;
      if (editions.length > 1) {
        // Multi-edition: show timeline
        const title = escapeHtml(p.name.replace(/\s*\d{4}\s*$/, "").trim());
        const timelineHtml = editions.map((ed: any) => {
          const dateFormatted = ed.date
            ? new Date(ed.date + "T00:00:00").toLocaleDateString("fr-FR", {
                day: "numeric", month: "short", year: "numeric",
              })
            : "?";
          const temp = getTemporality(ed.date);
          const color = getColor(temp);
          const linkHtml = ed.url
            ? `<a class="popup-link" href="${escapeHtml(ed.url)}" target="_blank" rel="noopener">${escapeHtml(ed.platform)} &rarr;</a>`
            : "";
          const namesHtml = ed.first_names && ed.first_names.length
            ? `<div class="timeline-names">${escapeHtml(truncateNames(ed.first_names, 3))}</div>`
            : "";
          return `
            <div class="timeline-item">
              <div class="timeline-dot" style="background: ${escapeHtml(color)}"></div>
              <div class="timeline-content">
                <div class="timeline-year">${escapeHtml(dateFormatted)}</div>
                <div class="timeline-members">${escapeHtml(memberPhrase(ed))} ${linkHtml}</div>
                ${namesHtml}
              </div>
            </div>`;
        }).join("");

        popupHtml = `
          <div class="race-popup">
            <div class="popup-title" style="border-left: 3px solid ${escapeHtml(p.color)}; padding-left: 10px">${title}</div>
            <div class="popup-meta">${escapeHtml(p.location || "")}</div>
            <div class="popup-edition-badge">${editions.length} editions</div>
            <div class="timeline">${timelineHtml}</div>
            <a class="share-btn whatsapp-btn popup-whatsapp" href="${escapeHtml(buildWhatsAppUrl(p.name.replace(/\s*\d{4}\s*$/, "").trim(), editions[0].date, editions[0], editions[0].id || p.id))}" target="_blank" rel="noopener">${WHATSAPP_SVG} Partager</a>
          </div>`;
      } else {
        // Single edition
        const ed = editions[0];
        const dateFormatted = ed.date
          ? new Date(ed.date + "T00:00:00").toLocaleDateString("fr-FR", {
              weekday: "long", day: "numeric", month: "long", year: "numeric",
            })
          : "Date inconnue";
        const membersHtml = ed.member_count > 0
          ? `<div class="popup-members-count">${escapeHtml(memberPhrase(ed, "inscrit"))}</div>`
          : "";
        const namesHtml = ed.first_names && ed.first_names.length
          ? `<div class="popup-names">${escapeHtml(truncateNames(ed.first_names, 3))}</div>`
          : "";
        const linkHtml = ed.url
          ? `<a class="popup-link" href="${escapeHtml(ed.url)}" target="_blank" rel="noopener">Voir sur ${escapeHtml(ed.platform)} &rarr;</a>`
          : "";

        popupHtml = `
          <div class="race-popup">
            <div class="popup-title" style="border-left: 3px solid ${escapeHtml(ed.color || p.color)}; padding-left: 10px">${escapeHtml(ed.name)}</div>
            <div class="popup-meta">${escapeHtml(dateFormatted)}${p.location ? " \u2014 " + escapeHtml(p.location) : ""}</div>
            ${membersHtml}
            ${namesHtml}
            ${linkHtml}
            <a class="share-btn whatsapp-btn popup-whatsapp" href="${escapeHtml(buildWhatsAppUrl(ed.name, ed.date, ed, ed.id || p.id))}" target="_blank" rel="noopener">${WHATSAPP_SVG} Partager</a>
          </div>`;
      }

      if (currentPopup) currentPopup.remove();
      // Les icônes sont posées au-dessus du lieu : la bulle s'ouvre au-dessus d'elles.
      currentPopup = new maplibregl.Popup({ offset: POPUP_OFFSET, maxWidth: "300px" })
        .setLngLat(coords)
        .setHTML(popupHtml)
        .addTo(map);
    });

    // Cursor
    ["clusters", "cluster-count", "race-points"].forEach((layer: string) => {
      map.on("mouseenter", layer, () => { map.getCanvas().style.cursor = "pointer"; });
      map.on("mouseleave", layer, () => { map.getCanvas().style.cursor = ""; });
    });

  }

  function buildGeoJSON(groups: any[]) {
    const geojson = {
      type: "FeatureCollection",
      features: groups
        .filter((g: any) => g.latest.lat != null && g.latest.lng != null)
        .map((g: any) => {
          const r = g.latest;
          const totalMembers = g.editions.reduce((s: number, e: any) => s + e.member_count, 0);
          // For color: use latest future edition, or latest overall
          const futureEd = g.editions.find((e: any) => getTemporality(e.date) !== "past");
          const colorRef = futureEd || r;

          // Build compact editions data for popup
          const editionsData = g.editions.map((e: any) => ({
            id: e.id || "",
            name: e.name,
            date: e.date || "",
            member_count: e.member_count,
            by_name: unconfirmedNames(e),
            first_names: shownNames(e),
            platform: e.platform || "",
            url: e.url || "",
            color: getColor(getTemporality(e.date)),
          }));

          return {
            type: "Feature",
            geometry: { type: "Point", coordinates: [r.lng, r.lat] },
            properties: {
              id: r.id,
              name: r.name,
              date: r.date || "",
              location: r.location ? r.location + (r.location_auto ? " (lieu trouvé automatiquement)" : "") : "",
              platform: r.platform || "",
              url: r.url || "",
              member_count: g.isMulti ? totalMembers : r.member_count,
              color: getColor(getTemporality(colorRef.date)),
              race_type: normalizeType(colorRef.race_type || r.race_type),
              urgency: URGENCY[getTemporality(colorRef.date)],
              temporality: getTemporality(colorRef.date),
              is_multi: g.isMulti,
              edition_count: g.editions.length,
              editions_json: JSON.stringify(editionsData),
            },
          };
        }),
    };
    fx.assignRevealOrder(geojson.features);
    return geojson;
  }

  // duration : durée du vol en ms (0 = saut direct ; absent = animation par défaut).
  // asIfShown : cadrer pour le panneau affiché, même s'il est encore masqué.
  function fitBounds(races: any[], duration?: number, asIfShown = false) {
    // MapLibre lit `"duration" in options` : une clé à undefined donnerait NaN.
    const anim = duration === undefined ? {} : { duration, essential: true };
    const valid = withoutOutliers(races.filter((r: any) => r.lat != null && r.lng != null));
    if (valid.length === 0) return;
    if (valid.length === 1) {
      map.flyTo({ center: [valid[0].lng, valid[0].lat], zoom: 10, offset: centerOffset(), pitch: 0, bearing: 0, ...anim });
      return;
    }
    const bounds = new maplibregl.LngLatBounds();
    valid.forEach((r: any) => bounds.extend([r.lng, r.lat]));
    map.fitBounds(bounds, { padding: viewPadding(asIfShown), maxZoom: 12, pitch: 0, bearing: 0, ...anim });
  }

  // Précharge les tuiles de la vue où le vol de l'intro va se poser : mêmes
  // courses et mêmes marges que fitBounds(shownRaces(), …, true).
  function prefetchLanding() {
    const valid = withoutOutliers(shownRaces().filter((r: any) => r.lat != null && r.lng != null));
    const points = valid.map((r: any) => [r.lng, r.lat] as [number, number]);
    fx.prefetchLanding(map, points, viewPadding(true), points.length === 1 ? 10 : 12).then(landingLoaded);
  }

  // Écarte les courses lointaines (outre-mer, étranger) : une seule course à
  // La Réunion faisait dézoomer la carte jusqu'à l'océan Indien. On garde les
  // courses à moins de 1500 km de la médiane, si c'est au moins la moitié.
  function withoutOutliers(races: any[]) {
    if (races.length < 3) return races;
    const median = (xs: number[]) => xs.slice().sort((a, b) => a - b)[Math.floor(xs.length / 2)];
    const lat0 = median(races.map((r: any) => r.lat));
    const lng0 = median(races.map((r: any) => r.lng));
    const km = (r: any) => {
      const dx = (r.lng - lng0) * Math.cos((lat0 * Math.PI) / 180);
      return Math.hypot(dx, r.lat - lat0) * 111;
    };
    const near = races.filter((r: any) => km(r) < 1500);
    return near.length >= races.length / 2 ? near : races;
  }

  // Courses affichées (filtre en cours), à défaut toutes : c'est ce qu'on cadre.
  function shownRaces() {
    return renderedGroups.length ? renderedGroups.map((g: any) => g.latest) : allRaces;
  }

  // Décalage du centre vers la partie visible, pour viser un point. On évite
  // l'option `padding` des vols : MapLibre la garde sur la carte et l'ajoute
  // ensuite aux marges de chaque fitBounds.
  function centerOffset(): [number, number] {
    const p = viewPadding();
    return [(p.left - p.right) / 2, (p.top - p.bottom) / 2];
  }

  // Marges de la partie de carte que l'interface ne cache pas : le panneau à
  // gauche sur ordinateur ; sur mobile, la légende en haut et le panneau du bas,
  // qui recouvre la moitié de l'écran. Les cadrages visent ce qui reste visible.
  function viewPadding(asIfShown = false) {
    if (window.innerWidth > 768) {
      const hidden = (immersive && !asIfShown) || document.getElementById("sidebar")!.classList.contains("collapsed");
      return { top: 60, bottom: 60, left: hidden ? 60 : 420, right: 60 };
    }
    const legend = document.getElementById("legend");
    // Les marqueurs sont ancrés par le bas : on laisse la hauteur d'une icône.
    const top = (legend ? legend.getBoundingClientRect().bottom : 10) + 36;
    const bottom = Math.max(16, window.innerHeight - sheetTop(asIfShown) + 16);
    // Garder au moins 120 px de carte, même panneau déplié.
    const excess = Math.max(0, top + bottom + 120 - window.innerHeight);
    return { top, bottom: bottom - excess, left: 24, right: 24 };
  }

  // Bord haut du panneau mobile une fois arrivé (pas pendant sa transition).
  function sheetTop(asIfShown = false) {
    const sidebar = document.getElementById("sidebar")!;
    const h = sidebar.offsetHeight;
    const snaps = (window as any).__sidebarSnap;
    if (asIfShown && immersive && snaps) return sidebar.offsetTop + snaps().half;
    const inline = /translateY\((-?[\d.]+)px\)/.exec(sidebar.style.transform);
    const shift = inline ? parseFloat(inline[1]) : sidebar.classList.contains("collapsed") ? h - 70 : h * 0.45;
    return sidebar.offsetTop + shift;
  }

  // --- Rendering ---
  let activeFilter = "upcoming"; // "upcoming", "recent", "all"

  function matchesDistance(distances: number[], range: string) {
    if (!range || !distances || !distances.length) return !range;
    const [minStr, maxStr] = range.split("-");
    if (range === "42+") {
      return distances.some((d: number) => d >= 42);
    }
    const min = parseFloat(minStr);
    const max = parseFloat(maxStr);
    return distances.some((d: number) => d >= min && d <= max);
  }

  function renderAll() {
    if (season.playing()) season.stop(); // un filtre touché interrompt la saison
    if (detailMode) return;
    const dateFrom = (document.getElementById("date-from") as HTMLInputElement).value;
    const dateTo = (document.getElementById("date-to") as HTMLInputElement).value;
    const filterType = (document.getElementById("filter-type") as HTMLSelectElement).value;
    const filterDist = (document.getElementById("filter-distance") as HTMLSelectElement).value;
    const filterMember = (document.getElementById("filter-member") as HTMLSelectElement).value;
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const todayStr = today.toISOString().slice(0, 10);

    // "Recentes" = 3 months ago to today
    const threeMonthsAgo = new Date(today);
    threeMonthsAgo.setMonth(threeMonthsAgo.getMonth() - 3);
    const threeMonthsAgoStr = threeMonthsAgo.toISOString().slice(0, 10);

    let filtered = allRaces.filter((r: any) => {
      // Quick filter buttons
      if (activeFilter === "upcoming" && r.date && r.date < todayStr) return false;
      if (activeFilter === "recent" && r.date && (r.date >= todayStr || r.date < threeMonthsAgoStr)) return false;
      // Date range filters
      if (dateFrom && r.date < dateFrom) return false;
      if (dateTo && r.date > dateTo) return false;
      // Type filter
      if (filterType && r.race_type !== filterType) return false;
      // Distance filter
      if (filterDist && !matchesDistance(r.distances, filterDist)) return false;
      // Member filter
      if (filterMember) {
        const names = r.first_names || [];
        if (filterMember === "__anonymous__") {
          if (r.member_count <= names.length) return false;
        } else {
          if (!names.includes(filterMember)) return false;
        }
      }
      return true;
    });

    const filteredGroups = groupEditions(filtered);
    renderedGroups = filteredGroups;
    hasRendered = true;

    // Update stats to reflect current filter
    updateStats(filtered);

    // Update map source
    const source = map.getSource("races");
    if (source) {
      const geojson = buildGeoJSON(filteredGroups);
      source.setData(geojson);
      fx.updateArcs(map, geojson.features);
    }

    renderList(filteredGroups);
    updateFilterBadge();
  }

  function updateFilterBadge() {
    const badge = document.getElementById("filter-badge");
    if (!badge) return;
    let count = 0;
    if (activeFilter !== "all") count++;
    if ((document.getElementById("filter-type") as HTMLSelectElement).value) count++;
    if ((document.getElementById("filter-distance") as HTMLSelectElement).value) count++;
    if ((document.getElementById("filter-member") as HTMLSelectElement).value) count++;
    if ((document.getElementById("date-from") as HTMLInputElement).value) count++;
    if ((document.getElementById("date-to") as HTMLInputElement).value) count++;
    badge.textContent = String(count);
    badge.style.display = count > 0 ? "inline-block" : "none";
  }

  function renderList(groups: any[]) {
    const list = document.getElementById("race-list")!;
    const today = new Date();
    today.setHours(0, 0, 0, 0);

    // Sort: groups with upcoming editions first, then by nearest date
    const sorted = [...groups].sort((a: any, b: any) => {
      const aFutureEd = a.editions.find((e: any) => e.date && new Date(e.date + "T00:00:00") >= today);
      const bFutureEd = b.editions.find((e: any) => e.date && new Date(e.date + "T00:00:00") >= today);
      if (aFutureEd && !bFutureEd) return -1;
      if (!aFutureEd && bFutureEd) return 1;
      const aDate = aFutureEd ? new Date(aFutureEd.date + "T00:00:00") : new Date(a.latest.date + "T00:00:00");
      const bDate = bFutureEd ? new Date(bFutureEd.date + "T00:00:00") : new Date(b.latest.date + "T00:00:00");
      if (aFutureEd && bFutureEd) return aDate.getTime() - bDate.getTime();
      return bDate.getTime() - aDate.getTime();
    });

    if (sorted.length === 0) {
      list.innerHTML = '<div class="empty-state"><div class="empty-icon">&#128270;</div>Aucune course trouvee</div>';
      return;
    }

    list.innerHTML = sorted
      .map((group: any) => {
        const r = group.latest;
        // Use future edition for temporality if available
        const futureEd = group.editions.find((e: any) => getTemporality(e.date) !== "past");
        const displayEd = futureEd || r;
        const temp = getTemporality(displayEd.date);

        const dateFormatted = displayEd.date
          ? new Date(displayEd.date + "T00:00:00").toLocaleDateString("fr-FR", {
              day: "numeric", month: "short", year: "numeric",
            })
          : "?";

        const totalMembers = group.editions.reduce((s: number, e: any) => s + e.member_count, 0);
        const displayName = group.isMulti
          ? r.name.replace(/\s*\d{4}\s*$/, "").trim()
          : r.name;

        const editionBadge = group.isMulti
          ? `<span class="edition-badge">${group.editions.length} ed.</span>`
          : "";

        const memberLabel = memberPhrase(group.isMulti ? displayEd : r);

        const firstNames = shownNames(group.isMulti ? displayEd : r);
        const namesLine = firstNames.length
          ? `<div class="race-names">${escapeHtml(truncateNames(firstNames, 3))}</div>`
          : "";

        const countdownLabel = getCountdownLabel(displayEd.date);
        const countdownBadge = countdownLabel
          ? `<span class="countdown-badge">${escapeHtml(countdownLabel)}</span>`
          : "";

        const VALID_RACE_TYPES = ["trail", "route", "autre"] as const;
        const safeRaceType = VALID_RACE_TYPES.includes(r.race_type) ? r.race_type : "";
        const typeBadge = safeRaceType && safeRaceType !== "autre"
          ? `<span class="type-badge type-${safeRaceType}">${escapeHtml(safeRaceType)}</span>`
          : "";
        const distLabel = r.distances && r.distances.length
          ? r.distances.map((d: number) => `${d}km`).join(", ")
          : "";

        const shareUrl = buildWhatsAppUrl(displayName, displayEd.date, group.isMulti ? displayEd : r, displayEd.id || r.id);

        return `
        <div class="race-card" data-id="${escapeHtml(r.id)}" data-temp="${escapeHtml(temp)}" data-lng="${escapeHtml(String(r.lng))}" data-lat="${escapeHtml(String(r.lat))}">
          <div class="race-name">${escapeHtml(displayName)} ${editionBadge} ${typeBadge}</div>
          <div class="race-meta">
            <span class="date">${escapeHtml(dateFormatted)}</span>
            ${countdownBadge}
            <span class="location">${escapeHtml(displayEd.location || r.location || "")}</span>
            ${distLabel ? `<span class="dist">${escapeHtml(distLabel)}</span>` : ""}
            <span class="member-badge">${memberLabel}</span>
          </div>
          ${namesLine}
          <div class="race-actions">
            <a class="share-btn whatsapp-btn" href="${escapeHtml(shareUrl)}" target="_blank" rel="noopener" title="Partager sur WhatsApp" onclick="event.stopPropagation()">${WHATSAPP_SVG}</a>
          </div>
        </div>`;
      })
      .join("");
  }

  // --- Sidebar ---
  function setupSidebar() {
    const sidebar = document.getElementById("sidebar")!;
    const toggle = document.getElementById("sidebar-toggle")!;
    const header = document.getElementById("sidebar-header")!;
    const iconClose = document.getElementById("toggle-close") as HTMLElement;
    const iconOpen = document.getElementById("toggle-open") as HTMLElement;

    toggle.addEventListener("click", () => {
      sidebar.classList.toggle("collapsed");
      const collapsed = sidebar.classList.contains("collapsed");
      iconClose.style.display = collapsed ? "none" : "block";
      iconOpen.style.display = collapsed ? "block" : "none";
      setTimeout(() => map.resize(), 350);
    });

    header.addEventListener("click", () => {
      if (window.innerWidth <= 768) {
        sidebar.classList.toggle("collapsed");
        setTimeout(() => map.resize(), 350);
      }
    });

    // --- Mobile bottom sheet drag ---
    if (window.innerWidth <= 768) {
      // Snap positions: translateY in px
      // peek = only header, half = ~55% visible, full = nearly all
      function getSnapPositions() {
        const h = sidebar.offsetHeight;
        const vh = window.innerHeight;
        return {
          full: 0,
          half: Math.max(0, h - vh * 0.55),
          peek: h - 70,
        };
      }
      // Also expose for fitBounds padding
      (window as any).__sidebarSnap = getSnapPositions;

      let startY = 0;
      let startTranslate = 0;
      let currentTranslate = 0;
      let isDragging = false;
      let dragStartTime = 0;

      function getTranslateY(): number {
        const matrix = new DOMMatrixReadOnly(getComputedStyle(sidebar).transform);
        return matrix.m42;
      }

      function snapTo(position: number) {
        sidebar.classList.remove("dragging", "collapsed");
        sidebar.style.transform = `translateY(${position}px)`;
        currentTranslate = position;
        setTimeout(() => map.resize(), 350);
      }

      header.addEventListener("touchstart", (e: TouchEvent) => {
        isDragging = true;
        dragStartTime = Date.now();
        startY = e.touches[0].clientY;
        startTranslate = getTranslateY();
        sidebar.classList.add("dragging");
        sidebar.classList.remove("collapsed");
      }, { passive: true });

      header.addEventListener("touchmove", (e: TouchEvent) => {
        if (!isDragging) return;
        const snaps = getSnapPositions();
        const deltaY = e.touches[0].clientY - startY;
        let newTranslate = startTranslate + deltaY;
        newTranslate = Math.max(snaps.full, Math.min(newTranslate, snaps.peek));
        sidebar.style.transform = `translateY(${newTranslate}px)`;
        currentTranslate = newTranslate;
      }, { passive: true });

      header.addEventListener("touchend", () => {
        if (!isDragging) return;
        isDragging = false;
        sidebar.classList.remove("dragging");

        const snaps = getSnapPositions();
        const elapsed = Date.now() - dragStartTime;
        const velocity = (currentTranslate - startTranslate) / Math.max(elapsed, 1);

        // Fast swipe
        if (Math.abs(velocity) > 0.4) {
          if (velocity > 0) {
            snapTo(currentTranslate > snaps.half ? snaps.peek : snaps.half);
          } else {
            snapTo(currentTranslate < snaps.half ? snaps.full : snaps.half);
          }
        } else {
          // Snap to nearest
          const positions = [snaps.full, snaps.half, snaps.peek];
          positions.sort((a, b) => Math.abs(currentTranslate - a) - Math.abs(currentTranslate - b));
          snapTo(positions[0]);
        }
      }, { passive: true });

      // Initialize at half
      // (Pas pendant l'intro plein écran : le panneau reviendra à sa fin.)
      setTimeout(() => { if (!immersive) snapTo(getSnapPositions().half); }, 100);
    }

    // Quick filter buttons
    document.querySelectorAll(".filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        activeFilter = (btn as HTMLElement).dataset.filter || "upcoming";
        renderAll();
      });
    });

    // Date filters (debounced)
    let filterTimeout: ReturnType<typeof setTimeout>;
    function debouncedRender() {
      clearTimeout(filterTimeout);
      filterTimeout = setTimeout(renderAll, 150);
    }
    document.getElementById("date-from")!.addEventListener("change", debouncedRender);
    document.getElementById("date-to")!.addEventListener("change", debouncedRender);
    document.getElementById("filter-type")!.addEventListener("change", debouncedRender);
    document.getElementById("filter-distance")!.addEventListener("change", debouncedRender);
    document.getElementById("filter-member")!.addEventListener("change", debouncedRender);

    // Mobile: filter panel toggle
    const filterToggle = document.getElementById("filter-toggle");
    const filtersPanel = document.getElementById("filters");
    if (filterToggle && filtersPanel) {
      filterToggle.addEventListener("click", () => {
        filtersPanel.classList.toggle("filters-open");
        filterToggle.classList.toggle("active");
      });
    }

    // Mobile: date filter toggle
    const dateToggle = document.getElementById("date-toggle");
    const datesPanel = document.getElementById("filter-dates-panel");
    if (dateToggle && datesPanel) {
      dateToggle.addEventListener("click", () => {
        datesPanel.classList.toggle("dates-open");
        dateToggle.classList.toggle("active");
        dateToggle.textContent = datesPanel.classList.contains("dates-open") ? "- Dates" : "+ Dates";
      });
    }

    // Event delegation for race cards -> open detail view
    document.getElementById("race-list")!.addEventListener("click", (e: Event) => {
      const card = (e.target as HTMLElement).closest(".race-card") as HTMLElement | null;
      if (!card) return;
      const raceId = card.dataset.id;
      if (raceId) {
        window.location.hash = `race/${raceId}`;
      }
    });
  }

  // --- Routing ---
  // --- Exclusions (vue club) ---
  // Boutons « pas un membre » pour les inscrits trouvés par le nom seul, et
  // « rétablir » pour ceux déjà exclus.
  function exclusionControls(race: any): string {
    const suspects = (race.by_name || []).filter((n: string) =>
      (race.first_names || []).includes(n),
    );
    const excluded: string[] = race.excluded_names || [];
    if (!suspects.length && !excluded.length) return "";
    const btn = (name: string, exclude: boolean, label: string) =>
      `<button class="exclusion-btn" data-name="${escapeHtml(name)}" data-exclude="${exclude ? "1" : "0"}">${escapeHtml(label)}</button>`;
    const rows = [
      ...suspects.map((n: string) =>
        `<li><span>${escapeHtml(n)}</span>${btn(n, true, "✕ pas un membre")}</li>`),
      ...excluded.map((n: string) =>
        `<li class="excluded"><s>${escapeHtml(n)}</s>${btn(n, false, "rétablir")}</li>`),
    ];
    return `<ul class="exclusion-list">${rows.join("")}</ul>`;
  }

  function toggleExclusion(race: any, name: string, exclude: boolean, btn: HTMLButtonElement) {
    btn.disabled = true;
    // text/plain : requête « simple », sans preflight CORS.
    fetch(EXCLUSIONS_API_URL, {
      method: "POST",
      headers: { "Content-Type": "text/plain" },
      body: JSON.stringify({ race: race.id, name, exclude }),
    })
      .then((r: Response) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        applyExclusionLocally(race, name, exclude);
        showRaceDetail(race.id);
      })
      .catch((err: Error) => {
        console.error("Exclusion impossible:", err);
        btn.disabled = false;
        btn.textContent = "échec, réessayer";
      });
  }

  function applyLocationFix(race: any, fix: any) {
    if (!fix || typeof fix.lat !== "number" || typeof fix.lng !== "number") return race;
    return { ...race, location: fix.location, lat: fix.lat, lng: fix.lng, location_auto: false };
  }

  // --- Lieu faux (vue club) ---
  function locationControls(race: any): string {
    return `<details class="location-fix"><summary>lieu faux ?</summary>
      <form class="location-fix-form">
        <input name="location" type="text" required maxlength="100" placeholder="Commune (dép.), ex. Mulhouse (68)" aria-label="Bonne commune" />
        <button type="submit">Corriger</button>
      </form>
      <div class="location-fix-msg" role="status"></div>
    </details>`;
  }

  function submitLocationFix(race: any, form: HTMLFormElement) {
    const input = form.querySelector("input") as HTMLInputElement;
    const btn = form.querySelector("button") as HTMLButtonElement;
    const msg = form.parentElement!.querySelector(".location-fix-msg") as HTMLElement;
    btn.disabled = true;
    msg.textContent = "…";
    // text/plain : requête « simple », sans preflight CORS.
    fetch(LIEUX_API_URL, {
      method: "POST",
      headers: { "Content-Type": "text/plain" },
      body: JSON.stringify({ race: race.id, location: input.value }),
    })
      .then((r: Response) => r.json().then((body: any) => ({ ok: r.ok, body })))
      .then(({ ok, body }: { ok: boolean; body: any }) => {
        if (!ok || !body.lieu) throw new Error(body.error || "échec");
        Object.assign(race, applyLocationFix(race, body.lieu));
        raceGroups = groupEditions(allRaces);
        renderAll();
        showRaceDetail(race.id);
      })
      .catch((err: Error) => {
        btn.disabled = false;
        msg.textContent = err.message || "échec, réessayer";
      });
  }

  // Reflète la réponse du service sans recharger (le flux est déjà en mémoire).
  function applyExclusionLocally(race: any, name: string, exclude: boolean) {
    const names: string[] = race.first_names || [];
    const excluded: string[] = race.excluded_names || [];
    if (exclude) {
      race.first_names = names.filter((n) => n !== name);
      race.excluded_names = [...excluded, name];
      race.member_count = Math.max(0, race.member_count - 1);
    } else {
      race.first_names = [...names, name];
      race.excluded_names = excluded.filter((n) => n !== name);
      race.member_count += 1;
    }
    const pool = [...allRaces, ...hiddenRaces];
    allRaces = pool.filter((r: any) => r.member_count > 0);
    hiddenRaces = pool.filter((r: any) => r.member_count <= 0);
    raceGroups = groupEditions(allRaces);
    updateStats(allRaces);
    populateMemberFilter(allRaces);
    renderAll();
  }

  function handleRoute() {
    const hash = window.location.hash;
    const match = hash.match(/^#race\/(.+)$/);
    if (match && allRaces.length > 0) {
      const raceId = decodeURIComponent(match[1]);
      showRaceDetail(raceId);
    } else if (allRaces.length > 0 && detailMode) {
      showDefaultView();
    }
  }

  function showRaceDetail(raceId: string) {
    const race =
      allRaces.find((r: any) => r.id === raceId) ||
      hiddenRaces.find((r: any) => r.id === raceId);
    if (!race) {
      history.replaceState(null, "", window.location.pathname);
      if (detailMode) showDefaultView();
      return;
    }

    season.stop();
    detailMode = true;

    const dateFormatted = race.date
      ? new Date(race.date + "T00:00:00").toLocaleDateString("fr-FR", {
          weekday: "long", day: "numeric", month: "long", year: "numeric",
        })
      : "Date inconnue";

    const temp = getTemporality(race.date);
    const countdownLabel = getCountdownLabel(race.date);
    const countdownBadge = countdownLabel
      ? `<span class="countdown-badge">${escapeHtml(countdownLabel)}</span>`
      : "";

    const typeBadge = race.race_type && race.race_type !== "autre"
      ? `<span class="type-badge type-${escapeHtml(race.race_type)}">${escapeHtml(race.race_type)}</span>`
      : "";

    const distLabel = race.distances && race.distances.length
      ? race.distances.map((d: number) => `${d} km`).join(", ")
      : "";

    const detailNames = shownNames(race);
    const namesHtml = detailNames.length
      ? `<div class="detail-names">${escapeHtml(detailNames.join(", "))}</div>` +
        (detailNames.some((n) => n.endsWith(UNVERIFIED_MARK))
          ? `<div class="detail-names-note">(?) trouvé par le nom seul, sans le club : peut être un homonyme</div>`
          : "")
      : "";
    const exclusionHtml = isPrivateView ? exclusionControls(race) : "";
    const locationFixHtml = isPrivateView ? locationControls(race) : "";

    const linkHtml = race.url
      ? `<a class="detail-link" href="${escapeHtml(race.url)}" target="_blank" rel="noopener">S'inscrire sur ${escapeHtml(race.platform)} &rarr;</a>`
      : "";

    const shareUrl = buildWhatsAppUrl(race.name, race.date, race, raceId);

    const html = `
      <div class="race-detail" data-temp="${escapeHtml(temp)}">
        <button class="detail-back" id="detail-back">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M15 18l-6-6 6-6"/></svg>
          Retour
        </button>
        <h2 class="detail-title">${escapeHtml(race.name)}</h2>
        <div class="detail-badges">${typeBadge} ${countdownBadge}</div>
        <div class="detail-meta">
          <div class="detail-date">${escapeHtml(dateFormatted)}</div>
          <div class="detail-location">${escapeHtml(race.location || "")}${race.location_auto ? ` <span class="location-auto" title="La plateforme ne donne pas le lieu : il a été trouvé par une recherche web et peut être approximatif.">· lieu trouvé automatiquement</span>` : ""}</div>
          ${locationFixHtml}
          ${distLabel ? `<div class="detail-distances">${escapeHtml(distLabel)}</div>` : ""}
        </div>
        <div class="detail-members">
          <span class="member-badge">${escapeHtml(memberPhrase(race, "inscrit"))}</span>
        </div>
        ${namesHtml}
        ${exclusionHtml}
        ${linkHtml}
        <div class="detail-actions">
          <a class="share-btn whatsapp-btn" href="${escapeHtml(shareUrl)}" target="_blank" rel="noopener">${WHATSAPP_SVG} Partager sur WhatsApp</a>
        </div>
      </div>`;

    document.getElementById("race-list")!.innerHTML = html;

    document.querySelector<HTMLFormElement>(".location-fix-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      submitLocationFix(race, e.currentTarget as HTMLFormElement);
    });

    document.querySelectorAll<HTMLButtonElement>(".exclusion-btn").forEach((btn) =>
      btn.addEventListener("click", () =>
        toggleExclusion(race, btn.dataset.name || "", btn.dataset.exclude === "1", btn),
      ),
    );

    document.getElementById("detail-back")!.addEventListener("click", () => {
      history.pushState(null, "", window.location.pathname);
      showDefaultView();
    });

    // Hide filters in detail mode
    const filters = document.getElementById("filters");
    const filterToggle = document.getElementById("filter-toggle");
    if (filters) {
      filters.classList.remove("filters-open");
      filters.style.display = "none";
    }
    if (filterToggle) filterToggle.style.display = "none";

    // Mobile: snap to half (avant le vol, qui cadre au-dessus du panneau)
    if (window.innerWidth <= 768) {
      const sidebar = document.getElementById("sidebar")!;
      sidebar.classList.remove("collapsed");
      if ((window as any).__sidebarSnap) {
        const snaps = (window as any).__sidebarSnap();
        sidebar.style.transform = `translateY(${snaps.half}px)`;
      }
    }

    // Zoom map to race
    if (race.lat != null && race.lng != null) {
      map.flyTo({ center: [race.lng, race.lat], zoom: 13, duration: 800, offset: centerOffset(), pitch: 0, bearing: 0 });
    }
  }

  function showDefaultView() {
    if (!detailMode) return;
    detailMode = false;

    // Restore filters
    const filters = document.getElementById("filters");
    const filterToggle = document.getElementById("filter-toggle");
    if (filters) filters.style.display = "";
    if (filterToggle) filterToggle.style.display = "";

    renderAll();
    fitBounds(shownRaces());
  }

  function updateLastUpdated(ts: string) {
    if (!ts) return;
    const el = document.getElementById("last-updated");
    if (el) {
      const d = new Date(ts);
      el.textContent =
        "Maj " +
        d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" }) +
        " " +
        d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
    }
  }

  // --- Legal modal ---
  function setupLegalModal() {
    const link = document.getElementById("legal-link")!;
    const modal = document.getElementById("legal-modal")!;
    const close = modal.querySelector(".modal-close")!;

    link.addEventListener("click", (e: Event) => {
      e.preventDefault();
      modal.classList.remove("hidden");
    });
    close.addEventListener("click", () => modal.classList.add("hidden"));
    modal.addEventListener("click", (e: Event) => {
      if (e.target === modal) modal.classList.add("hidden");
    });
    document.addEventListener("keydown", (e: KeyboardEvent) => {
      if (e.key === "Escape") modal.classList.add("hidden");
    });
  }

  // --- Calendar (.ics) subscription modal ---
  function setupCalendarModal() {
    const btn = document.getElementById("calendar-btn");
    const modal = document.getElementById("calendar-modal");
    if (!btn || !modal) return;
    const close = modal.querySelector(".modal-close")!;

    // Build the feed URL from the deployed location (robust to the base path)
    const base = (window as any).__BASE_URL__ || "/";
    const httpsUrl = window.location.origin + base.replace(/\/?$/, "/") + "races.ics";
    const webcalUrl = httpsUrl.replace(/^https?:/, "webcal:");

    const subscribe = document.getElementById("calendar-subscribe") as HTMLAnchorElement | null;
    const download = document.getElementById("calendar-download") as HTMLAnchorElement | null;
    if (subscribe) subscribe.href = webcalUrl;
    if (download) { download.href = httpsUrl; download.setAttribute("download", "courses-run-event-86.ics"); }

    btn.addEventListener("click", () => modal.classList.remove("hidden"));
    close.addEventListener("click", () => modal.classList.add("hidden"));
    modal.addEventListener("click", (e: Event) => {
      if (e.target === modal) modal.classList.add("hidden");
    });
    document.addEventListener("keydown", (e: KeyboardEvent) => {
      if (e.key === "Escape") modal.classList.add("hidden");
    });
  }

  // --- Start ---
  document.addEventListener("DOMContentLoaded", init);
})();
