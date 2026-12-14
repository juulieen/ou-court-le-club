# Changelog

Historique des évolutions notables. Format inspiré de
[Keep a Changelog](https://keepachangelog.com/fr/). Dates en `AAAA-MM-JJ`.

## [Non publié]

### Ajouté
- **Adhérents : la liste des membres connus se synchronise avec HelloAsso**
  (2026-12-10). Chaque run ajoute aux `known_members` de la config les
  adhésions de la saison lues sur l'API de l'association (mêmes clés que la
  synchro des anniversaires). Un nouvel adhérent est donc reconnu dans les
  listes d'inscrits dès le lendemain, sans retoucher `config.yml` ni le secret
  `CONFIG_YML`. Ajouts seulement : un renouvellement tardif, ou un adhérent qui
  paie hors HelloAsso, ne disparaît pas de la liste ; la config garde son rôle
  de base. Aucun nom n'est journalisé (dépôt et logs publics) ; sans clé
  configurée, le run utilise la config seule, comme avant.
- **Anniversaires des adhérents** (2026-12-09). À la demande du bureau, le
  notifieur poste le matin d'un anniversaire un message dans le groupe
  WhatsApp du bureau (« Ce dimanche 20 décembre, c'est l'anniversaire de… »),
  qui souhaite ensuite sur le groupe général. La liste se met à jour chaque
  jour depuis les adhésions HelloAsso de la saison (clé API de l'association)
  et ne garde que le jour et le mois ; elle vit sur le serveur du notifieur,
  jamais dans le dépôt. Un nouvel adhérent est signalé pour l'ajouter aux
  membres connus du scraper.
- **Homonymes : « 10 membres (dont 2 à confirmer) »** (2026-12-09). Un inscrit
  trouvé par son nom seul (champ club vide ou rempli autrement) reste affiché
  et marqué « (?) » sur sa fiche, mais les compteurs disent désormais combien
  sont certains : la stat « Coureurs » et le message WhatsApp n'annoncent plus
  que les membres confirmés par le club, et le récap du notifieur fait de même
  (« à confirmer » quand aucun ne l'est). Le flux public, qui ne publie pas
  cette information, ne change pas.
- Carte : **relief détaillé en France** (2026-11-20). Jusqu'au zoom 15,
  ~1,7 m par point (relevés IGN), au lieu de ~13 m : ravines, éboulis et
  replats se voient en montagne. Hors de France, au-delà du zoom 12, le
  relief du zoom 12 est agrandi en douceur au lieu de laisser un trou.
- Carte : **relief auto-hébergé et plus précis** (2026-11-19). Altitudes
  Mapterhorn servies par map.juulieen.fr (planète en vue large, Europe de
  l'Ouest jusqu'à ~13 m par point) à la place des tuiles Terrarium d'AWS :
  les vallons et escarpements de la Vienne se voient au zoom, les crêtes des
  Alpes sont plus nettes. Préchargé pendant le logo comme le fond.
- Carte : **fond auto-hébergé** à la place de MapTiler (2026-11-19). Tuiles
  Protomaps servies par map.juulieen.fr (planète en vue large, Europe de
  l'Ouest en détail), thème « juulieen » publié dans le dépôt public
  `juulieen/map` : terre crème, forêts vertes discrètes en vue large, relief,
  noms plus lisibles. Plus de clé ni de quota. La vue d'arrivée de l'intro
  pèse environ 0,5 Mo de fond au lieu de 2 Mo ; ses tuiles, lues par plages
  dans le fichier PMTiles, sont gardées en mémoire pendant le logo.
- Carte : pendant le logo d'ouverture, **préchargement des tuiles de la vue
  d'arrivée** du vol, avec une barre de chargement ; le logo attend qu'elles
  soient là (25 s au plus) pour qu'on atterrisse sur une carte complète,
  même en 4G lente (2026-11-19).
- Carte : **logo du club à l'ouverture**, le temps que le globe reçoive son
  fond de carte (au moins 1,2 s, au plus 25 s), puis il s'efface en
  grossissant ; le tour du globe commence après lui. MapLibre est chargé en
  `defer` : le logo s'affiche sans attendre ses 800 Ko (2026-11-19).
- Carte : lien **Site du club** (runevent86.fr) en bas de la liste, à côté
  des mentions légales. Il aide aussi Google à découvrir le site du club,
  dont deux pages n'étaient pas encore indexées (2026-11-13).
- **Vue club : « lieu faux ? »** (2026-11-06). Sur la fiche d'une course, on
  tape la bonne commune et la course est replacée tout de suite (service
  `notify.py serve`, `POST /api/lieux`, fichier public `lieux.json` sans nom
  de membre). Le pipeline applique la correction à chaque run, édition
  suivante comprise.
- Alerte ntfy pour chaque lieu trouvé automatiquement, avec le lien de la
  fiche, pour le vérifier d'un coup d'œil.
- Njuko : Les Mulhousiennes à Mulhouse.

### Modifié
- Njuko : une adresse de course refusée par l'API (supprimée, brouillon,
  terminée) n'est plus redemandée chaque jour, mais après une semaine (ou
  deux mois si elle n'existe plus). La moitié des ~2600 adresses connues
  sont mortes : les valider toutes prenait 9 min par run et chargeait l'API
  de Njuko pour rien (2026-11-10).
- Chrono-Start : une page d'événement sans liste d'inscrits n'est rouverte
  qu'au bout d'une semaine environ (~600 des ~630 pages, ouvertes chaque
  jour jusque-là, 15 à la fois, sur un site derrière Cloudflare). 5 accès
  simultanés au lieu de 15 (2026-11-10).
- Carte : l'intro (globe puis vol vers les courses) se joue à chaque
  chargement, plus seulement à la première visite (2026-11-05).

### Corrigé
- **Les courses manuelles ne se contaminent plus entre elles** (2026-12-14).
  Une course manuelle n'a pas d'URL : les trois partageaient donc la même
  entrée de cache (`""`), et le cache resservait les données d'une seule
  (membres, ville) pour les autres. Quand l'entrée était fraîche, la ville de
  la dernière course du `config.yml` écrasait celle des autres : le Marathon
  de la Côte d'Amour (La Baule) s'est retrouvé à Aulus-les-Bains au run de
  8 h 30, avec les coordonnées du Trail de la Cascade d'Ars. Les courses
  manuelles sont maintenant reconstruites depuis la config à chaque run et ne
  sont plus mises en cache ; l'ancienne entrée vide est supprimée au
  chargement.
- **Corrida des Tanneurs : le point est revenu sur la carte** (2026-12-14).
  Le correctif de géocodage saisi sur le nom de commune seul (« Lavausseau »)
  était ignoré dès que la plateforme écrivait le département à côté
  (« Lavausseau (86) », « Lavausseau, Vienne ») : la course à venir (3 membres)
  avait perdu ses coordonnées au run du matin. Le géocodage essaie désormais
  aussi la commune sans son département avant de conclure qu'il ne sait pas.
- **Choc des Guerriers : la fiche affiche de nouveau sa ville**
  (2026-12-14). Cette course Njuko archivée n'a pas d'adresse dans l'API et
  restait sans lieu (point correct, mais carte sans ville) : la table des
  lieux Njuko la place à L'Isle-d'Espagnac (16).
- **Dépendances du frontend à jour (alertes Dependabot)** (2026-12-10).
  `sharp` 0.34.5 → 0.35.6 (3 alertes hautes : librsvg, libheif, libvips — il
  traite les tuiles OSM téléchargées pendant le build), `astro` 7.4.0 →
  7.4.14 (XSS par injection d'attribut) et `satori` 0.26 → 0.64.3
  (échappement SVG des images og, dessinées avec les noms de courses issus
  du scraping) ; `fflate` passe à 0.7.5 au passage. Build vérifié (123
  pages, 122 images og, rendu inchangé). Restent 3 alertes modérées
  `css-what`, transitives par `svgo` (dépendance d'Astro), qui épingle
  `^7.0.0` alors que le correctif est en 8.1.0 : sans correctif en amont
  pour l'instant, et sans chemin d'exploitation ici (optimisation de SVG au
  build, sur nos propres fichiers).
- **Sports'N Connect : 96 courses découvertes au lieu de 10, inscrits de
  nouveau lisibles** (2026-12-09). Le site ne met plus qu'une dizaine
  d'épreuves dans sa page (les ~195 autres n'existent que dans son API, sans
  pagination utilisable), et n'y met plus la liste des participants : la
  découverte rendait 10 courses et aucun inscrit n'était trouvé, quel que
  soit l'événement. La découverte et la lecture passent maintenant par l'API
  publique (`/editions/search`, puis `public-participants-list` paginé), qui
  rend aussi le club — l'appariement par club et par nom refonctionne. Une
  liste masquée par l'organisateur répond 403 « not public » : liste vide,
  pas panne (19 épreuves sur 96, qui ne pinguent plus à tort).
- **OnSinscrit : les sous-domaines versionnés ne vident plus la liste des
  inscrits** (2026-12-09). L'affiche du portail porte une version de copie
  (`corrida-des-tanneurs-2026-v1620377354.jpg`) et la découverte en faisait un
  sous-domaine : celui-ci répond une liste vide alors que le sous-domaine
  simple donne les inscrits (Corrida des Tanneurs affichait 2 membres au lieu
  de 3, et 3 autres courses à venir étaient concernées). La version est
  retirée du slug.
- **Une même course inscrite sur deux plateformes n'est plus affichée deux
  fois** (2026-12-09). Le doublon n'était cherché qu'à l'intérieur d'une même
  plateforme : le Semi-Marathon du Massif Forestier apparaissait sur IPITOS
  *et* sur Njuko. La comparaison porte maintenant sur toutes les plateformes,
  par date et par lieu (moins de 2 km), avec un nom qui se recoupe ou, pour
  deux sous-domaines d'une même plateforme, des inscrits communs.
- **Les courses passées avec membres ne disparaissent plus** (2026-12-09).
  Le filtre « inscrits actuels » s'appliquait à tout l'historique : 44 courses
  archivées étaient retirées de la page parce qu'un de leurs inscrits n'est
  plus adhérent aujourd'hui. Il ne vaut plus que pour les courses à venir —
  une course passée garde les inscrits qu'elle avait ce jour-là.
- **Triathlon et VTT écartés, titres et lieux normalisés** (2026-12-09).
  La carte affichait « BIKE AND FOURME FESTIVAL » (épreuves VTT) et le
  Triathlon de Gérardmer comme des courses du club : triathlon, duathlon,
  VTT, gravel et cyclo sont maintenant écartés des sorties (l'archive les
  garde). Les titres perdent leurs tabulations et espaces parasites, les
  lieux reviennent à « Ville (16) » (« Jarnac, Charente », « Poitiers, 86 -
  Vienne »), et l'ASICS SaintéLyon est typé trail comme le donne la
  plateforme.
- **`lieux.json` en 404 n'est plus annoncé comme une panne** (2026-11-30).
  Le fichier des corrections de lieu n'existe qu'à partir de la première
  correction envoyée depuis la vue club ; la CI le lisait à chaque run et
  criait « corrections de lieu indisponibles » sur un simple 404, tous les
  jours depuis des semaines. Un 404 est maintenant le cas vide normal, et une
  vraie panne réseau (le serveur est chez Julien : deux timeouts en dix jours)
  est retentée une fois avant d'être signalée.
- **Protiming : découverte et lecture des inscrits réparées** (2026-11-30).
  Le site a changé sa fiche de course le 24 novembre : plus de `<h3>` pour le
  nom, date dans un `<time datetime>` découpé en « 04 » / « déc », commune
  dans un attribut `title` — la découverte ne lisait plus rien et rendait
  0 course depuis six runs (alerte « scraper à vérifier »). La liste des
  inscrits a aussi perdu sa colonne Dossard (Épreuve, Nom, Catégorie, Club…),
  donc la lecture par position mettait la catégorie à la place du nom et
  « à déposer » à la place du club : aucun membre n'était trouvé même quand
  la liste s'affichait. Nom, date et commune se lisent maintenant à la forme,
  et les colonnes à leur en-tête. Vérifié : 211 courses découvertes (contre 0),
  filtre club et appariement des membres OK.
- **Deux courses avec membres replacées sur la carte** (2026-11-30).
  Lavausseau (86), commune déléguée de Boivre-la-Vallée, n'existe plus comme
  commune BAN et Nominatim en rend deux points (limite administrative et
  village) : entrée `OVERRIDES` sur le village. « La Course des Pères Noel »
  (njuko, 19 décembre, 7,5 km) est celle de Saint-Benoît (86), comme l'an
  dernier : entrée dans `_EVENT_LOCATIONS`.
- **Protiming et Chrono-Start bloqués par Cloudflare au hasard** (2026-11-19).
  `cloudscraper` tire un navigateur au hasard à chaque run, et Cloudflare en
  refuse environ 6 sur 10 depuis les serveurs GitHub : Protiming est revenu
  à 0 course les 17, 18 et 19 novembre (alerte « Découverte muette »), et
  une partie des listes Chrono-Start échouait sans rien dire. Les deux
  plateformes envoient maintenant toujours le même navigateur récent ;
  `cloudscraper` n'est plus utilisé.
- **Une liste illisible n'efface plus la course de la carte** (2026-11-19).
  Un 403 ou un délai dépassé était enregistré comme « aucun membre » : la
  course disparaissait pendant deux jours, sans message (aucune course
  Chrono-Start avec membres les 15, 16 et 17 novembre). Le run garde
  maintenant le dernier résultat connu, réessaie au run suivant et signale
  les pages illisibles par plateforme (« Scrape en échec », « Découverte
  incomplète »), dans le résumé GitHub et sur ntfy.
- Chrono-Start : chaque page est réessayée 3 fois ; une distance illisible
  fait échouer la course au lieu d'en retirer les membres ; une page de liste
  inconnue ou un tableau sans colonne Club est signalé au lieu de rendre
  0 membre ; les relais (colonne « Equipe ») sont lus ; l'API WordPress est
  réessayée et une liste d'événements incomplète n'efface plus la mémoire
  des pages sans liste.
- **Chrono-Start : 4 pages d'événement sur 5 perdues chaque jour**
  (2026-11-19). Au-delà de 3 accès simultanés, chrono-start.com répond 503 :
  avec 5, 501 des 637 pages échouaient, sans un mot, d'où 59 à 138 courses
  avec liste selon les jours au lieu de toutes. La découverte n'ouvre plus
  que 2 pages à la fois.
- Trail Insolite de Ligugé absent de la carte : OnSinscrit donne
  « Insolite Liguge » comme ville. Lieu forcé à Ligugé (86) (2026-11-11).
- Protiming : 0 course depuis le 6 novembre, le site est passé derrière
  Cloudflare et refuse les serveurs GitHub (403). Les requêtes passent par
  `cloudscraper`, comme Chrono-Start (2026-11-09).
- Runs trop longs les 8 et 9 novembre (2026-11-09). Les courses sans membre
  sont revérifiées entre 36 et 60 h, selon la course, au lieu de 48 h pour
  toutes : après le run du 5 qui en avait revérifié 3033, elles arrivaient
  toutes à échéance le même jour. Le scraping s'arrête aussi 38 min après le
  début du run, découverte comprise, pour que le cache soit toujours
  enregistré (le run du 8 avait été coupé à 50 min sans l'enregistrer).
- Sportips : nom et date lus séparément sur la page d'accueil. Le nom
  contenait la date et « Inscription » (« 20/03/2027LES FOULEES VICHYSSOISES
  2027Inscription ») et la course n'avait pas de date, donc pas de lieu
  trouvable (2026-11-06). Archive réparée au run suivant.
- **Géocodage strict** (2026-11-06). Le lieu donné par la plateforme doit
  désigner une commune existante, du même nom, dans le département annoncé ;
  sinon pas de point plutôt qu'un point faux. 12 courses de l'archive étaient
  à des centaines de km (Grenoble près de Paris, Landas en Corse, La Ronde de
  Noël à La Réunion). Les coordonnées sont recalculées à chaque run, archive
  comprise.
- **Courses sans lieu (Njuko)** (2026-11-06) : le nom de la course n'est plus
  géocodé (il tombait sur des rues homonymes). Le lieu est cherché sur le web
  (Exa + modèle gratuit OpenRouter, validé par la BAN), une fois par
  événement, et la carte indique « lieu trouvé automatiquement ».
- **Carte : cadrage initial** (2026-11-05). Une course passée à La Réunion
  faisait dézoomer la carte jusqu'à l'océan Indien. Le cadrage suit
  maintenant les courses affichées et ignore celles à plus de 1500 km du gros
  des courses.
- Géocodage : Foulées Saint Julien à Saint-Julien-l'Ars (Vienne), et non à
  Josselin (Morbihan). OnSinscrit écrit « Saint Julien Lars ».
- **Récap mensuel : noms en « Prénom Nom »** (2026-11-03). Le récap de
  novembre affichait « DUPONT Jean » : seule la casse des noms de course était
  normalisée. `_display_member_name()` remet le prénom devant et le nom en
  casse normale (« Jean Dupont »).
- Njuko : lieux de la Radiance Mutuelle LUT By Night (Lyon) et du Trail du
  Ventoux (Bédoin), absents du récap, puis des Grands Trails d'Auvergne
  (Aubusson-d'Auvergne).
- **Courses en double** (2026-11-03) : OnSinscrit sert « Sur la trace des
  cagouilles » sous deux sous-domaines, la course s'affichait deux fois.
  `_drop_duplicate_events()` fusionne les fiches de même plateforme, même date
  et ≥ 2 membres identiques (archive comprise).
- Njuko : log « Liste des inscrits masquée » quand l'organisateur cache les
  noms (Marathon de la Côte d'Amour : à ajouter à la main dans `config.yml`).

### Supprimé
- `klikego._search_by_names` (code mort : la recherche par nom de Klikego
  répond en 500 depuis longtemps).
- `notify.py list/build/mark/clear` et la file `notifications_queue.json`,
  que plus rien n'alimentait depuis le récap mensuel.

### Ajouté
- **Carte : effet « wow »** (2026-11-04).
  - Intro à la première visite : globe en plein écran, vol vers les courses,
    puis cascade des marqueurs et des arcs partis du club.
  - Marqueurs dessinés : la forme dit le type (sommet = trail, panneau =
    route), la couleur dit la date ; les regroupements superposent les formes.
  - Fond outdoor allégé : sentiers, courbes de niveau, villages et points
    d'intérêt n'apparaissent qu'en zoomant.
  - « Rejouer la saison » (septembre → août) : carte immobile, courses du mois
    mises en avant puis réduites en points, pause / ×2 / barre de temps,
    saison précédente, bilan.
  - Visite guidée « Découvrir la carte » (bouton « ? », proposée une fois
    après l'intro).
- **Carte mobile : cadrage au-dessus du panneau du bas** : les courses ne sont
  plus cachées dessous (vue d'ensemble, lien direct, clic sur un regroupement).
- **Vue club : « ✕ pas un membre » en un clic** (2026-10-17). La fiche d'une
  course propose d'exclure un inscrit marqué « (?) » (et de le rétablir).
  Service `notify.py serve` (conteneur `runevent86-exclusions`, derrière
  `/api/*` du vhost tailnet-only) : exclusions privées en noms complets,
  version publique dérivée avec le seul nom public opt-in (ou `null` pour un
  anonyme). Le récap mensuel applique aussi les exclusions.
- **Alertes ntfy depuis la CI** : les avertissements du scrape (plateforme
  muette, courses sans lieu) sont envoyés sur le topic ntfy quand la liste
  change (nouveaux / résolus), et un échec du workflow est signalé. L'état
  précédent vit dans `data/races.json` (clé `warnings`, jamais publiée) :
  ajouter un chemin à `actions/cache` changerait sa version et perdrait
  l'archive des courses passées.
- **Vue club : inscrits à vérifier marqués « (?) »** (2026-10-17). Chaque
  `Member` retient `by_name` (trouvé par le nom seul, champ club vide ou
  différent — d'où viennent les homonymes). `races_private.json` porte la
  liste `by_name` par course ; la vue club (`courses.juulieen.fr`) suffixe
  ces noms de « (?) » dans les cartes, popups et fiches, avec une note
  explicative. Rien n'est filtré automatiquement (le club court parfois
  loin), et le flux public ne change pas. Njuko n'ayant plus de champ club,
  tous ses inscrits sont marqués.
- **Vue club tailnet-only avec noms complets** (`courses.juulieen.fr`) : le
  pipeline génère `races_private.json` (schéma public, `first_names` = noms
  complets de tous les membres actuels) dans l'artifact `scraper-data` ;
  le job `deploy-private` de `scrape.yml` (runner self-hosted ASUS) le dépose
  dans le dossier servi par un vhost caddy bindé tailnet (`bind
  100.117.235.23` — depuis Internet le catch-all répond 404, aucune auth
  nécessaire) — **les deux sites sont mis à jour par la même CI**. Le cron
  `notify.py fetch-private` (11h35) reste en filet de sécurité. Le frontend
  bascule automatiquement dessus quand l'appareil est sur le tailnet
  (badge « vue club » dans le pied de la sidebar).
- **Notifications de courses** (`scrapers/notify.py` commande `send`) : détecte
  les nouvelles courses à venir avec des membres et poste un message vers
  l'API Beeper Desktop du T14 (via Tailscale). Lien vers « Où court le club »
  (deep-link `#race/<id>`). Dry-run par défaut, cible « Note to self ».
- **Conteneur notifieur** (`deploy/notify/`) : image Docker + cron supercronic
  (11h30 Europe/Paris) déployée sur l'ASUS.
- **Token Beeper** stocké ~30 jours avec rappel avant expiration
  (`notify.py token`), et commande `notify.py test`.
- **`cache_cli repair-archive`** : re-scrape les métadonnées des courses archivées
  sans date ni coordonnées. Les courses passées sortent de la découverte, donc un
  correctif de scraper ne les atteint jamais autrement ; les membres archivés ne
  sont pas touchés. Répare l'archive **locale** ; côté CI, passer par le nouvel
  input `repair_archive` du workflow `scrape.yml` (`races_archive.json` n'a pas de
  chemin d'upload, et `ci clear --all` l'effacerait).
- **Hook de vérification avant push** (`scripts/verify-before-push.sh` +
  `docs-internal/verify-checklist.md`) : force la revue (code, /simplify, doc,
  flows, RGPD) via sous-agents avant chaque `git push`.

### Corrigé
- **Sportips : moins de « (?) » à tort.** La recherche par nom relit le
  champ club renvoyé par l'API : un membre qui a bien rempli son club n'est
  plus marqué comme trouvé par le nom seul.
- **Njuko : lieu et date des courses** (2026-10-17). L'API publique des
  éditions n'expose aucune adresse : la plupart des courses Njuko n'avaient
  pas de lieu (rien dans le récap WhatsApp) et étaient placées d'après leur
  nom, parfois très loin (Trail de Barbâtre à Reims, Épopée Royale à Tours,
  Trails du Pignada à Mimizan). Nouvelle table `njuko._EVENT_LOCATIONS`
  (fragment du nom de l'événement → « Ville (dép.) », valable pour toutes
  les éditions), appliquée aussi aux courses passées de l'archive. Un
  avertissement (`::warning::` en CI) liste les courses avec membres restées
  sans lieu. Les dates étaient aussi **décalées d'un jour** : `startDate`
  est minuit heure de Paris exprimé en UTC (`2026-11-07T23:00Z` = 8/11) ;
  on convertit en heure de Paris, en gardant le jour de l'édition si une
  épreuve a lieu ce jour-là (Poitiers-Futuroscope : le marathon du dimanche,
  pas le 10 km du vendredi), sinon le jour de la première épreuve. Les
  courses passées se corrigent avec `repair-archive --all --platform njuko`
  (nouvelle option ; en CI, input `repair_platform` du workflow).

### Modifié
- **Astro 5 → 7** (frontend) : build identique (mêmes fichiers ; HTML plus
  compact). Requiert Node ≥ 22.22 : la CI passe en Node 24 (LTS).
- **Notifieur : 3 essais par jour** (11h30, 18h, 21h) : si le T14 dort à
  11h30, le récap part le soir même. Rappels et alertes de token limités à
  un par jour (`token_reminded` / `token_alerted` dans `notified.json`).
- **Actions GitHub sur Node 24** (versions majeures minimales : checkout v5,
  setup-python v6, cache v5, upload-artifact v6, download-artifact v7,
  setup-node v5, configure-pages v6, upload-pages-artifact v5,
  deploy-pages v5) — fin de l'avertissement « Node.js 20 is deprecated ».
- **Notifications groupées en récap mensuel** (`scrapers/notify.py send`,
  demande de Maxime — Team com 2026-09-20) : un seul message par mois,
  envoyé **le dernier jour du mois**, regroupant toutes les courses à venir
  avec membres, au lieu d'un message par nouvelle course et par nouvel
  inscrit. Le mois annoncé est persisté dans `notified.json` (`last_period`,
  l'ancien `last_digest` est converti à la lecture). Le récap affiche les **noms complets de
  tous les membres** (groupe privé) : source = artifact GitHub `scraper-data`
  via un PAT fine-grained (`GH_TOKEN`, secret `RUNEVENT86_NOTIFY_GH_TOKEN`),
  repli sur le flux public (prénoms opt-in) s'il est absent.
- **Récap court et fiable** (2026-10-17) : celui de fin septembre n'est
  jamais parti (T14 injoignable le 30/09, l'envoi n'était tenté que ce
  jour-là). Désormais :
  - une ligne par course du mois annoncé, les suivantes réduites à un
    compte, un seul lien vers la carte (les messages longs se perdaient
    dans le groupe) ;
  - rattrapage : nouvel essai chaque jour jusqu'au 7 du mois annoncé
    (`DIGEST_CATCHUP_DAYS`) ;
  - alertes hors Beeper via `ALERT_URL` (topic ntfy, secret
    `RUNEVENT86_NOTIFY_ALERT_URL`) tant que le token est expiré ou quand un
    récap dû échoue ;
  - rappel d'expiration du token quotidien dès J-7 (au lieu de J-3) ;
  - `notify.py test` envoie un aperçu du récap vers « Note to self »
    uniquement (refusé si `BEEPER_REMINDER_CHAT_ID` est vide).
- **Flux calendrier `.ics` : tout l'historique** (`scrapers/main.py
  generate_ics`) : les courses passées ne sont plus filtrées — l'agenda
  sert aussi d'historique du club (demande Julien 2026-09-26). Les abonnés
  verront les éditions passées apparaître rétroactivement.
- **Carte limitée aux adhérents actuels** (`scrapers/main.py save_data`,
  demande Julien 2026-09-26) : seuls les inscrits présents dans
  `known_members` sont conservés (listes et compteurs) ; une course dont
  plus aucun inscrit détecté n'est adhérent disparaît de toutes les sorties
  (carte, `.ics`, récap WhatsApp). L'archive brute conserve l'historique
  intégral — le filtre est réversible via `config.yml`.

### Supprimé
- **Correction des homonymes par réaction 🚫** (`notify.py reactions` + cron
  2h) : incompatible avec les messages groupés. `exclusions.json` reste servi
  par caddy et filtré côté frontend, mais s'édite désormais à la main.

### Corrigé
- **IPITOS : dates, lieux et distances enfin exploitables.** La découverte lisait
  `div.nom`/`div.dt` alors que `live.ipitos.com` expose `div.name`/`div.date` : le
  nom absorbait la date (« Tout Poitiers Courtvendredi 10 avril 2026 ») et les 21
  courses IPITOS arrivaient sans date, dont 13 sans coordonnées — invisibles sur la
  carte et exclues du filtre « À venir ». Le scraper lit désormais l'en-tête
  `<Epreuve>` du `.clax` (nom, ville, date ISO, parcours, type), qui fait autorité.
- **Identités des membres canonicalisées.** Les plateformes renvoyaient la même
  personne sous plusieurs graphies (`ROMAIN RICHARD`, `Romain RICHARD`,
  `RICHARD\xa0Romain`), gonflant le décompte à 85 coureurs distincts pour 36 réels.
  Chaque nom détecté est replié sur son orthographe de `config.yml`.
- **Alerte sur les plateformes muettes.** Un site refondu répond HTTP 200 sans
  correspondre aux sélecteurs : la découverte rend 0 course sans lever d'erreur
  et le run reste vert — c'est ainsi que Protiming est passé inaperçu plusieurs
  jours. La phase 1 récapitule désormais les plateformes qui n'ont rien trouvé,
  et remonte l'avertissement dans le résumé du run GitHub Actions (`::warning::`)
  plutôt que de le noyer dans le log.
- **Protiming : découverte muette depuis la refonte du site.** `protiming.fr` a
  été reconstruit en SPA Tailwind : `/Runnings/liste/…` redirige vers `/events`
  et `div.panel-container` a disparu, donc la découverte trouvait **0 course**
  — sans erreur ni exception, le run restait vert. Réécriture sur les nouvelles
  routes (`/events?page={N}`, `/events/{id}-{slug}/runners`) : **242 courses**
  redécouvertes, et le filtre serveur `?club=` restaure le matching par champ
  club, qui capte les membres absents de `known_members`.
- **Klikego : lieux parasités sur les cartes « Dernière minute ».** La découverte
  prenait le premier `div` dont le texte ressemblait à « Ville, Département (XX) »,
  or `select("div")` renvoie les parents avant les feuilles et le texte concaténé
  d'un parent satisfait le motif tout autant : le lieu devenait « Dernière
  minute20 sept. 2026TRAIL DES GORGES…Montbron, 16 », non géocodable (course
  absente de la carte) ou géocodé de travers (Pons projeté dans le Cantal). Seuls
  les `div` feuilles sont désormais retenus. Le lieu issu de la découverte prime
  aussi sur celui d'une entrée de cache, pour réparer sans attendre l'expiration
  du TTL.
- **Le site ne dépend plus du chargement de la carte.** `loadData()` était
  accroché à `map.on("load")` : sans clé MapTiler valide, le style ne chargeait
  jamais et la page entière restait vide — pas seulement le fond de carte. Les
  données se chargent désormais en parallèle ; seules les couches de la carte
  attendent le style (`whenMapReady()`). Sans clé, repli sur le style libre
  MapLibre pour rester testable en local.
- **Géocodage** : `Laval` (Mayenne, pas les Alpes-Maritimes), `Magné`
  (Deux-Sèvres, pas la Haute-Vienne) et `BaillaRun` (Saint-Georges-lès-Baillargeaux)
  ajoutés aux `OVERRIDES`.
- Déploiement `skip_scrape` : l'étape de build tolère un `races.ics` absent.
