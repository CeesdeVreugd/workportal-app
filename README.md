# WorkPortal – De Vreugd Productietechniek

Versie 2 (1.1.0) · Python (Flask) · SQLite · Docker

Modules: Klanten & projecten · Service & onderhoud · Druktestregistratie ·
Calculatie · Na-calculatie · Kenniscentrum · Beheer (gebruikers, functierollen, rechten).

## Mappen

```
workportal-app-V2/          <- inhoud van de zip (bestanden staan direct in de root)
├── publiceren.cmd          <- naar GitHub publiceren
├── Dockerfile
├── docker-compose.yml      <- stack voor Portainer
├── docker-entrypoint.sh
├── requirements.txt
├── wsgi.py
└── workportal/             <- de applicatie
    ├── *.py                <- modules
    ├── templates/          <- schermen
    └── static/             <- css, js, logo's
```

Alle gegevens (database, foto's, PDF's, back-ups) staan in het Docker-volume
`workportal-data` (in de container: `/data`). Updaten via "Pull and redeploy"
laat die gegevens staan. Databasewijzigingen worden bij het opstarten
automatisch en zonder dataverlies doorgevoerd.

## Installeren (zelfde werkwijze als Cheese Stock Manager)

1. Pak de zip uit en zet de bestanden in de hostmap / Git-repository
   `WorkPortal` en push naar Git.
2. Portainer → Stacks → Add stack → **Repository** → kies de Source van deze repo.
   Stacknaam: `workportal`.
3. Environment variables invullen in de Portainer-UI:

| Variabele | Verplicht | Voorbeeld / uitleg |
|---|---|---|
| `APP_URL` | ja | `https://workportal.devreugd-pt.nl` |
| `ADMIN_EMAIL` | ja | E-mailadres van de eerste beheerder (wordt bij de eerste start aangemaakt) |
| `ADMIN_NAME` | nee | `Cees de Vreugd` |
| `SECRET_KEY` | ja | Lange willekeurige tekst (min. 40 tekens). Niet meer wijzigen: anders is iedereen uitgelogd |
| `GRAPH_TENANT_ID` | ja* | Directory (tenant) ID van de app-registratie |
| `GRAPH_CLIENT_ID` | ja* | Application (client) ID van de app-registratie |
| `GRAPH_CLIENT_SECRET` | ja* | Client secret (de *Value*, niet het Secret ID) |
| `MAIL_FROM` | ja* | Mailbox waaruit verstuurd wordt, bijv. `noreply@devreugd-pt.nl` |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` / `SMTP_SECURITY` | nee | Alleen als alternatief voor de app-registratie |
| `PA_SHAREPOINT_URL` | nee | HTTP-URL van de flow "Document naar SharePoint" |
| `PA_NACALC_URL` | nee | HTTP-URL van de flow "Na-calculatie ophalen" |
| `PA_SECRET` | nee | Gedeelde sleutel; de app stuurt hem mee als header `x-workportal-key` |

\* Zonder mailinstellingen werkt de app in **testmodus**: de inlogcode verschijnt dan in het
containerlog (Portainer → Containers → `workportal-app` → Logs).

4. Klik op Deploy the stack. Controle: `https://<adres>/health` geeft `{"status":"ok"}`.
5. Nginx Proxy Manager → Proxy Host toevoegen:
   - Domain: `workportal.devreugd-pt.nl` (DNS moet naar het publieke IP wijzen)
   - Forward Hostname: `workportal-app`, Forward Port: `3000`, scheme `http`
   - SSL: Let's Encrypt, **Force SSL**, HTTP/2 aan
   - Tabblad Advanced (voor grote foto-uploads):
     `client_max_body_size 60m;`
6. Inloggen met `ADMIN_EMAIL` → code uit de mail (of het log) → pincode instellen.
   Daarna in **Beheer** de gebruikers aanmaken met hun functierol.

## Publiceren / updaten

1. Pak de nieuwe zip uit in `WorkPortal-App` (bijv. `WorkPortal-App\workportal-app-V2`).
2. Dubbelklik op **`publiceren.cmd`** in die map. Het script:
   - haalt de eerste keer de repository `https://github.com/CeesdeVreugd/workportal-app.git`
     op in de hostmap `WorkPortal-App\WorkPortal`;
   - kopieert de nieuwe bestanden naar de hostmap (oude bestanden worden opgeruimd);
   - commit en pusht naar GitHub.
3. Portainer → stack `workportal` → **Pull and redeploy** (met "Re-pull image and redeploy").
   Gegevens blijven staan.

## E-mail via app-registratie (Microsoft 365)

WorkPortal verstuurt mail (inlogcodes, werkbonnen, herinneringen) via Microsoft Graph.

1. [Microsoft Entra-beheercentrum](https://entra.microsoft.com) → Identiteit → Toepassingen →
   **App-registraties** → Nieuwe registratie. Naam: `WorkPortal`, alleen deze organisatie,
   geen redirect-URI.
2. **API-machtigingen** → Machtiging toevoegen → Microsoft Graph → **Toepassingsmachtigingen** →
   `Mail.Send` → toevoegen → **Beheerderstoestemming verlenen**.
3. **Certificaten en geheimen** → Nieuw clientgeheim (bijv. 24 maanden). Kopieer direct de
   *Waarde*. Zet een herinnering in de agenda voor de vervaldatum.
4. Noteer van het Overzicht: *Toepassings-id (client)* en *Map-id (tenant)*.
5. Maak (of kies) een mailbox om uit te versturen, bijv. `noreply@devreugd-pt.nl`
   (een gedeelde mailbox zonder licentie volstaat).
6. Vul in Portainer in: `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CLIENT_SECRET`, `MAIL_FROM`
   en doe **Update the stack**.
7. WorkPortal → Beheer → Instellingen → **Testmail naar mij**.

Aanbevolen (IT): beperk de app zodat hij alleen uit die ene mailbox mag versturen
(Exchange Online: *RBAC for Applications* of `New-ApplicationAccessPolicy`). Zonder beperking
mag een app met `Mail.Send` uit elke mailbox in de organisatie mailen.

Lukt versturen niet, dan staat de reden in het containerlog
(`E-mail via Microsoft 365 mislukt ...`). Veelvoorkomend: geen beheerderstoestemming,
verkeerde secret (Secret ID i.p.v. Waarde) of `MAIL_FROM` bestaat niet.

## SharePoint: projectmappen koppelen

WorkPortal koppelt projecten aan de mappen in `Projecten/<Klantmap>/<ordernummer>-<omschrijving>`:

- Een nieuwe ordermap (8 cijfers, streepje, omschrijving) wordt binnen ~3 minuten een project,
  bij de relatie die aan de klantmap is gekoppeld. Bestaat het nummer al, dan wordt het gekoppeld.
- Een project dat in WorkPortal wordt aangemaakt krijgt zo'n map in de klantmap. De bestaande
  Power Automate-flow herkent die en kopieert het sjabloon en plaatst de Teams-post.
- Monteurs zien de projectmap alleen-lezen in WorkPortal (project, ticket en druktest) en hebben
  geen SharePoint-toegang nodig. Werkbonnen en druktestrapporten gaan direct in de projectmap.

**Eenmalig door IT (zelfde app-registratie `WorkPortal`):**

1. App-registratie → **API-machtigingen** → Microsoft Graph → **Toepassingsmachtigingen** →
   `Sites.Selected` → toevoegen → **Beheerderstoestemming verlenen**.
   (`Sites.Selected` geeft zelf nog nergens toegang; alleen tot sites uit stap 2.)
2. Geef de app **schrijfrecht op de site** waar de Projecten-map staat. Met PnP PowerShell:
   ```powershell
   Connect-PnPOnline -Url https://<tenant>.sharepoint.com/sites/<site> -Interactive -ClientId <PnP-app-id>
   Grant-PnPAzureADAppSitePermission -AppId <client-id van WorkPortal> -DisplayName "WorkPortal" `
     -Site https://<tenant>.sharepoint.com/sites/<site> -Permissions Write
   ```
   Of in Graph Explorer (als beheerder, met toestemming `Sites.FullControl.All`):
   `GET https://graph.microsoft.com/v1.0/sites/<tenant>.sharepoint.com:/sites/<site>` → neem `id`, dan
   `POST https://graph.microsoft.com/v1.0/sites/<id>/permissions` met body
   `{"roles":["write"],"grantedToIdentities":[{"application":{"id":"<client-id>","displayName":"WorkPortal"}}]}`.

**Daarna:**

3. Portainer: `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CLIENT_SECRET` invullen → Update the stack.
   Laat `MAIL_FROM` leeg zolang `Mail.Send` nog niet is goedgekeurd: dan blijven de inlogcodes
   in het containerlog staan en werkt SharePoint al wel.
4. WorkPortal → Beheer → **SharePoint** → plak de link van de Projecten-map (adresbalk van de
   browser) → **Verbinden en synchroniseren**. Kies of bestaande ordermappen als *actief* of
   *afgerond* project binnenkomen.
5. Controleer onder *Klantmappen zonder relatie* welke mappen niet automatisch op naam zijn
   herkend en koppel ze aan de juiste relatie.

Foutmelding 403 bij verbinden = stap 2 ontbreekt of is voor een andere site gedaan.

## Orders uit Komdex (actievenster "Nieuwe orders")

Komdex maakt bij een nieuwe order een map aan op de server. De Docker-VM zit in een ander VLAN, dus
WorkPortal leest die map niet zelf uit. Het script `scripts/komdex-orders.ps1` draait als geplande taak
op een server die wél bij de Komdex-map kan en stuurt elke 5 minuten de lijst met ordermappen via HTTPS
naar WorkPortal (alleen lezen, er wordt niets gewijzigd).

1. Bedenk een lange willekeurige sleutel (bijv. 40 tekens) en zet die in Portainer als `KOMDEX_KEY`
   → Update the stack.
2. Kopieer `scripts/komdex-orders.ps1` naar de server (bijv. `C:\Scripts\`) en vul bovenin in:
   `$OrderMap` (de Komdex-ordermap), `$Sleutel` (= `KOMDEX_KEY`) en eventueel `$Jaren`
   (aantal recente jaarmappen dat wordt bekeken, standaard 2).
3. Test: `powershell -ExecutionPolicy Bypass -File C:\Scripts\komdex-orders.ps1`. In
   `komdex-orders.log` staat `OK: … ordermappen`. De eerste keer worden alle bestaande mappen alleen
   onthouden; pas mappen die daarna verschijnen komen in het actievenster.
4. Taakplanner: elke 5 minuten, "uitvoeren ongeacht of gebruiker is aangemeld", account met leesrecht.
5. De server moet `https://workportal.devreugd-pt.nl` kunnen bereiken. Staat er in Nginx Proxy Manager een
   IP-toegangslijst op de host, voeg dan het IP van deze server toe.

Nieuwe mappen verschijnen onder **Orders → Nieuwe orders** (en op het dashboard). Gebruikers met de rol
Verkoop-Inkoop-WVB of Directie krijgen een push-/mailmelding. Daar kies je **order** of **project**, de klant
en de omschrijving; WorkPortal maakt dan de map in de klantmap in SharePoint:

- Project: direct een map `<ordernummer>-<omschrijving>` → Power Automate zet het sjabloon erin en plaatst de Teams-post.
- Order: géén map, tot iemand op de orderpagina op **Ordermap aanmaken** klikt; dan
  ook `<ordernummer>-<omschrijving>` (sinds V64 altijd met streepje, bijv. `20260148-Ontwerp, levering en aanpassen spuitjes`).
  Of iets een project of order is, onthoudt WorkPortal zelf; de mapnaam bepaalt dat niet meer. Oude ordermappen met
  een spatie blijven gewoon werken.

Ordertypes (Leeg, Offerte, Particulier, Handel, Service / onderhoud, Engineering, Speciaal Machinebouw,
Constructie/Plaatwerk, Leidingwerk, WBSO, Garantie, Intern, Standaard Machine - PalletRotator) staan
onderaan **Orders → Nieuwe orders** met per type: Project, Order of Vragen. Controleer die instelling eenmalig.

Bij projecten en orders kun je **gespreksnotities** vastleggen (datum, soort, met wie, notitie en eventueel
een actiedatum; open acties staan op je dashboard). In de lijsten kun je met vinkjes meerdere projecten
in één keer omzetten naar order, of andersom.

Controleer eenmalig dat de Power Automate-flow een map als `20260138 Omschrijving` níet oppakt.

**Orderbon: automatisch verwerken.** Staat er in de ordermap een PDF met "orderbon" in de naam (de
orderbon uit Komdex), dan stuurt het script die mee. WorkPortal leest ordernummer, ordertype, omschrijving,
klant, uitvoerder, order- en leverdatum en de werkomschrijving uit. Is het ordertype bekend als project of
order (in te stellen onderaan **Orders → Nieuwe orders**, of met het vinkje "voortaan automatisch" bij het
goedzetten) en is de klant bekend met een klantmap, dan maakt WorkPortal het project of de order zelf aan,
met map. Anders komt hij in het actievenster, met de gegevens van de bon al ingevuld. Een melding gaat pas
de deur uit als er na 10 minuten nog steeds actie nodig is. De werkomschrijving en de orderbon zijn te zien
bij het project/de order en bij gekoppelde servicetickets. Ook bestaande ordermappen (van vóór de koppeling) waar een orderbon
in staat, komen in WorkPortal: als order of project volgens het ordertype (onbekend = order), zonder map in
SharePoint en zonder melding. Het overzicht van alle mappen staat onder **Beheer → DC01**.

### Vinkjes op de orderbon
Bij "Ordereigenschappen" leest WorkPortal de vinkjes Vaste prijs, Geleverd, Afgesloten, Afgefactureerd en Vervallen
(in de PDF kleine plaatjes; een vinkje = donkere pixels). Ze staan bij de order/het project (Ordergegevens), in het
actievenster, in Beheer > DC01 en bij de na-calculatie ("Geen vaste prijs (regie)" als dat vinkje ontbreekt).
Wordt de orderbon in de map opnieuw opgeslagen (andere datum/grootte), dan haalt het script hem opnieuw op en worden
de vinkjes bijgewerkt; er wordt dan niet opnieuw geprint.

### Na-calculatie uit de ordermap
Staat er in een ordermap op DC01 een Excel waarvan de naam begint met **Nacalculatie** (ook de schrijfwijze
*Nacacalculatie*; .xlsx/.xlsm), dan stuurt het script de nieuwste daarvan mee en leest WorkPortal hem in als
na-calculatie van die order (zelfde import als handmatig uploaden). Een gewijzigd of nieuwer bestand wordt opnieuw
ingelezen; een onleesbaar bestand wordt onthouden en niet elke run opnieuw geprobeerd. Maximaal 20 per run, zodat
de eerste keer niet alles tegelijk komt. Overzicht en "opnieuw ophalen": Beheer > DC01, filter *Met na-calculatie*.
Werk hiervoor `komdex-orders.ps1` op DC01 bij (de instellingen bovenaan blijven gelijk).

## 3D-modellen

Module **3D-modellen** (rechten: Lezen = bekijken en meten, Bewerken = uploaden, Beheer = verwijderen).
Menu **Uitvoering → 3D-viewer**, en het blok *3D-modellen* bij elk project, elke order en elk serviceticket.

**Waar staan de modellen?**
- In SharePoint: alle 3D-bestanden in de map **1 Tekeningen** van de project-/ordermap (ook in submappen).
  De naam van die submap is aan te passen onder Beheer → SharePoint. Bestaat de map niet, dan wordt de hele
  projectmap doorzocht.
- Uploaden in WorkPortal: bij een project/order met SharePoint-map gaat het bestand naar **1 Tekeningen** in
  SharePoint; bij een project/order zonder map en bij een serviceticket wordt het in `/data/uploads` bewaard.
  Een ticket toont ook de modellen van het gekoppelde project.
- Via **3D-viewer → Bestand van deze computer openen** bekijk je een bestand zonder het te uploaden.

**Formaten:** STEP (.step/.stp, AP203/AP214 met kleuren), IGES (.iges/.igs), STL, OBJ en 3MF.
Maximaal 60 MB per upload (Nginx `client_max_body_size 60m`); bij een groter bestand geeft WorkPortal een
nette melding. Bestanden die al in SharePoint staan mogen groter zijn (ze worden gestreamd).

**De viewer:** draaien/zoomen/pannen (muis of vingers), standaardaanzichten (passend, voor, boven, rechts),
doorsnede langs X/Y/Z met schuif en omdraaien, onderdelen tonen/verbergen of één onderdeel isoleren,
randen, orthografisch, volledig scherm, en meten:
- **Punt–punt:** afstand plus ΔX/ΔY/ΔZ in mm.
- **Vlak–vlak:** klik twee vlakken; het hele vlak wordt herkend en gemarkeerd. Evenwijdig → loodrechte afstand,
  anders de hoek plus de kleinste afstand tussen de twee vlakken.
- **Lijn–lijn:** klik vlak bij twee rechte randen; de rand wordt over de volle lengte herkend. Evenwijdig → afstand
  tussen de lijnen, anders de hoek plus de kleinste afstand tussen de randen.
- **Diameter:** één klik op een ronde rand (bijv. het kopvlak van een buis of de rand van een gat) of op het ronde
  vlak zelf geeft Ø en R. Bij een deel van een cirkel (afronding, boog) wordt de radius getoond.
Alleen echte randen tellen bij het meten: de hulplijnen tussen de facetten van een rond vlak zijn niet aan te klikken
(een ronde rand of rond vlak meet je met Diameter). Alleen de gekozen meting staat in beeld; de laatste 10 staan in
de lijst en zijn met een klik weer te tonen.
Op een groot scherm staat de onderdelenboom altijd rechts (met doorsnede of metingen eronder).

**Grote bestanden op het apparaat:** modellen vanaf een instelbare grootte (Beheer > SharePoint, standaard 10 MB)
worden één keer gedownload (met voortgang in %) en in de opslag van de browser op de pc, telefoon of iPad bewaard
(Cache Storage). Daarna opent de viewer ze vanaf het apparaat. De sleutel bevat de versie uit SharePoint (cTag/eTag),
dus een gewijzigde STEP wordt automatisch opnieuw opgehaald en de oude versie opgeruimd. Op de pagina 3D-viewer
staat wat er op dit apparaat bewaard is, met een knop om alles te verwijderen. Een browser mag niet zomaar in een
eigen map op C:\ schrijven; de opslag staat in het browserprofiel op het apparaat. In een privévenster of bij een
volle schijf wordt het model gewoon rechtstreeks geladen.
Werkt op pc, tablet en telefoon (op de telefoon opent het paneel onderin).

**Techniek (geen licentiekosten):** [Online3DViewer](https://github.com/kovacsv/Online3DViewer) 0.18 (MIT,
three.js ingebouwd) staat in `workportal/static/3d/o3dv.min.js`. STEP/IGES worden gelezen met
occt-import-js 0.0.24 (OpenCascade, WASM; LGPL-2.1 met uitzondering, licenties in dezelfde map). Die bestanden
staan in de repository in `workportal/static/3d/occt/` en worden door WorkPortal zelf geserveerd (geen CDN in de
browser). Ontbreken ze, dan probeert `scripts/fetch_3d_libs.py` ze tijdens `docker build` op te halen. Zonder die
bestanden werken STL/OBJ/3MF wel, STEP/IGES niet (de 3D-viewer-pagina meldt dat).

Opent een model niet, dan toont de viewer de reden plus de technische melding van de lezer (ophalen mislukt,
geen vlakken in het bestand, of de STEP-lezer kan het bestand niet verwerken).

**Niet mogelijk (buiten scope):**
- SolidWorks (.sldprt/.sldasm) en eDrawings (.easm/.eprt/.edrw) kunnen niet worden geopend. Exporteer vanuit
  SolidWorks als **STEP AP214** met **Export face/edge properties** aan, dan blijven de kleuren behouden.
- Exact meten van gatdiameters en radiussen: er wordt gemeten op het beeldmodel (driehoeken). De diameter wordt
  door de hoekpunten gepast en is daardoor nauwkeurig, maar blijft een benadering van de CAD-maat. De doorsnede is open (geen dichte snijvlakken).

**Grote STEP-bestanden op de server omzetten:** STEP/IGES vanaf de ingestelde grootte (Beheer > SharePoint) worden
één keer op de server omgezet naar GLB met Node.js + dezelfde OpenCascade-lezer (`scripts/step2glb.js`, zit in de
container). Dat gebeurt zodra iemand het model opent of na een upload, op de
achtergrond, één model tegelijk (max. 30 min per model, `WP3D_CONVERT_TIMEOUT`; geheugen `WP3D_NODE_HEAP_MB`).
Het resultaat staat in `/data/3d-cache` (na 120 dagen niet gebruikt opgeruimd) en opent daarna voor iedereen in
seconden, ook op telefoon en iPad. Een gewijzigde STEP in SharePoint krijgt een nieuwe versie en wordt opnieuw
omgezet. Lukt omzetten niet (bijv. te weinig geheugen), dan leest de browser de STEP zoals voorheen.
Veiligheid: de container heeft een geheugengrens (`WP_MEM_LIMIT`, standaard `2g`, zonder swap). Vraagt een model
meer, dan stopt alleen het omzetten; WorkPortal, Nginx en Portainer blijven draaien. Omzetten draait met lage
prioriteit, alleen als iemand het model opent (of na upload), en alleen voor bestanden tot `WP3D_CONVERT_MAX_MB`
(standaard 150). Is een poging halverwege afgebroken, dan wordt dat model 6 uur niet opnieuw geprobeerd.
Helemaal uitzetten: `WP3D_CONVERT=0` in de stack.

**Hele grote samenstellingen: 3MF naast de STEP.** Een STEP groter dan `WP3D_STEP_MAX_MB` (standaard 80 MB) wordt
niet meer ingelezen; de viewer vraagt om vanuit SolidWorks ook een 3MF op te slaan (Opslaan als → 3D Manufacturing
Format) met dezelfde naam in dezelfde map. Staat die er, dan opent "Bekijk 3D" bij de STEP automatisch de 3MF
(`?step=1` forceert de STEP). Let op: SolidWorks zet in de 3MF alleen kleuren als de uiterlijken meegaan.

**Oriëntatie:** knop "Boven: Y/Z" in de werkbalk wisselt welke as omhoog wijst (Y, Z, -Y, -Z). Standaard Z voor
3MF/STL/OBJ en Y voor STEP/IGES; de keuze wordt per bestand en per bestandstype onthouden op het apparaat.
**Soepel draaien:** bij grote modellen tekent de viewer tijdens slepen/zoomen in lagere resolutie en bij stilstand
weer scherp.

## Back-ups

- Elke nacht om 02:00 maakt de app een kopie van de database in `/data/backups`
  (laatste 14 bewaard).
- Beheer → Instellingen → "Database-back-up downloaden" voor een directe kopie.
- Voor een volledige back-up ook de map `/data/uploads` (foto's en PDF's) meenemen,
  bijvoorbeeld het volume `workportal-data` met de bestaande back-upoplossing van IT.

## Power Automate-flows

**Document naar SharePoint** (trigger: *When an HTTP request is received*, methode POST)
- Body-velden: `bestandsnaam`, `map`, `projectnummer`, `type`, `inhoudBase64`
- Controleer eerst of header `x-workportal-key` gelijk is aan `PA_SECRET`.
- Actie *SharePoint – Create file*: map = `map`, naam = `bestandsnaam`,
  inhoud = `base64ToBinary(triggerBody()?['inhoudBase64'])`.
- *Response* met status 200.

**Na-calculatie ophalen** (trigger: *When an HTTP request is received*, POST)
- Body-veld: `ordernummer`; controleer header `x-workportal-key`.
- Actie *File System – Get file content* (via de on-premises data gateway) op het
  regie-exportbestand van die order in de ERP-map.
- *Response* met status 200 en body
  `{"bestandsnaam": "...xlsx", "inhoudBase64": "@{base64(body('Get_file_content'))}"}`.

Zonder deze flows werkt alles ook: PDF's zijn te downloaden in de app en de
regie-Excel kan handmatig worden geüpload bij Na-calculatie.

## Rechten

Per functierol en module: **Geen · Lezen · Bewerken · Beheer** (Beheer = ook verwijderen).
Relaties, Projecten en Orders zijn aparte modules met eigen rechten.
Aan te passen in Beheer → Rechten per functierol. Een gebruiker kan meerdere functierollen
hebben; per module geldt dan het hoogste recht van die rollen. Per gebruiker kunnen extra rechten
worden gegeven. Een gebruiker met "Beheerder" aangevinkt heeft overal alle rechten.

## Inloggen

E-mailadres → code van 6 cijfers per mail (10 minuten geldig) → pincode per apparaat.
Elke 14 dagen opnieuw een e-mailcode (instelbaar). Na 5 foute pincodes is weer een
e-mailcode nodig. Na 12 uur vergrendelt de app automatisch (instelbaar).


## Printen via Printix
Orderbonnen kunnen automatisch (nieuwe orders uit DC01) of met de hand (Beheer > DC01 of de knop *Printen* bij een
order/project) naar een A4-printer in Printix. WorkPortal gebruikt de Printix Cloud Print API:
1. Printix Administrator: maak bij de Cloud Print API een set API-gegevens (client ID en secret). Vereist Printix
   Premium; Secure Print mag niet op "Alle gebruikers moeten veilig printen" staan (gebruik groepen).
2. Portainer (stack): `PRINTIX_TENANT_ID`, `PRINTIX_CLIENT_ID`, `PRINTIX_CLIENT_SECRET`. Het secret alleen in Portainer.
3. WorkPortal > Beheer > Printen: printer kiezen, aantal, dubbelzijdig/kleur, automatisch printen aan, testpagina.
Bestaande ordermappen worden nooit automatisch geprint; elke orderbon hoogstens één keer automatisch.

## PDF's
PDF's (rapporten, werkbonnen, orderbonnen, PDF's in de projectmap) openen in een eigen scherm met terug-knop,
downloaden en "in nieuw venster" (om te printen). Op Android opent de PDF-app van de telefoon.


## Na-calculatie: Excel-calculatie en Standaard machine
- **Calculatie uit Excel:** bij een na-calculatie kan het eigen calculatieblad (Excel met 'Tabblad 01', 'Tabblad 02',
  kolommen Aantal / Prijs per stuk / marge / Totaal / Inclusief marge) worden geüpload. De onderdelen (Engineering,
  Inkopen incl. koopdelen, Werkplaats, Besturing, Transport, Montage) worden automatisch aan de items gekoppeld; de
  koppeling is aan te passen. Geldt voor alle imports van dezelfde order. Een gekozen WorkPortal-calculatie gaat voor.
- **Standaard machine / productieorder (bijv. PalletRotator):** interne productieorder, alleen om de kostprijs per
  machine te bepalen. Bovenaan kies je de soort (automatisch bij ordertype met "Standaard Machine" én klant De Vreugd Productietechniek; een verkooporder Standaard Machine aan een andere klant wordt gewoon vaste prijs of regie) en het aantal
  gebouwde machines; er wordt dan niet met een calculatie vergeleken. Per item: **Basis** (in elke machine, gedeeld
  door het aantal machines), **Versie** (onderdelen voor een type, bijv. K13/EPT; eigen aantal; zit in de
  machineprijs) of **Optie** (bijv. safety / cold storage; eigen aantal; apart boeken). Machines/uitvoeringen = basis
  + gekozen versies. Kostprijs per stuk → orderregel productieorder en kostprijs materiaalregel verkooporder;
  verkoopprijs per stuk → verkooporder. Bedragen met een klik te kopiëren. Geen winstbeoordeling.
- **Regie (geen vaste prijs):** staat op de orderbon geen vinkje bij *Vaste prijs*, dan is de order regie: de winst is
  de marge uit de regels (verkoopwaarde − kostprijs), er is geen 'extra bovenop de marge'. Automatisch via de vinkjes
  van de orderbon, of te kiezen bij Soort na-calculatie.
- Overzicht gesorteerd op ordernummer, nieuwste boven.

## Telefoonweergave
- Op een telefoon (iPhone of Android-telefoon; een tablet telt niet als telefoon) is alles compacter: kleinere letters, knoppen, invoervelden en kaarten.
- Onder **Beheer > Instellingen > Modules op de telefoon** kies je welke modules op de telefoon beschikbaar zijn. Standaard staat **Calculatie** uit; Na-calculatie staat aan.
- Een module die uitstaat verdwijnt op de telefoon uit het menu, de onderbalk en het dashboard. Wie de link toch opent, ziet de melding "niet beschikbaar op de telefoon". Staat Calculatie uit, dan toont de onderbalk **Na-calc.** in plaats van Calculatie.
- Op de pc en de tablet blijft alles gewoon beschikbaar (volgens de rechten).

## Inkoopfacturen (crediteuren)
- Eén factuurkaart per inkoopfactuur: de PDF, de uitgelezen gegevens (leverancier, factuurnummer, datums, bedragen,
  inkooporder ERP, omschrijving), de status, het gesprek en een logboek van wie wat wanneer deed.
- **Binnenkomst:** WorkPortal haalt elke 5 minuten de PDF-bijlagen op uit **factuur@devreugd-pt.nl** (Microsoft Graph,
  alleen lezen; in de mailbox verandert niets). Aanzetten onder **Beheer > Instellingen > Inkoopfacturen uit de mailbox**.
  Daarnaast kun je PDF's uploaden. Dezelfde PDF of hetzelfde factuurnummer van dezelfde leverancier wordt niet dubbel aangemaakt.
  De leverancier wordt onthouden per afzenderadres.
- **Statussen:** Nieuw → Verwerkt in ERP (administratie) → Verwerkt in SnelStart (boekhouding). Afwijzen kan iedereen met
  het recht Bewerken (directie, administratie, werkvoorbereiding), altijd met een reden. Status terugzetten kan ook.
- **Vraag stellen aan…** een collega: die krijgt een melding (push en mail) en antwoordt in WorkPortal; de vraagsteller krijgt het antwoord terug.
- **Voor de boekhouding:** een opmerking met dat vinkje komt in het filter "Voor de boekhouding" en kan worden afgehandeld.
- Filters: Alles open, Nieuw, Naar SnelStart, Vraag open, Wacht op mij, Voor de boekhouding, Afgewezen, Afgerond, Alle.
- Rechten (module "Inkoopfacturen"): standaard administratie Bewerken, directie Beheer, Verkoop-Inkoop-WVB Bewerken;
  engineering en werkplaats geen toegang. Aan te passen onder Beheer > Rechten. Wie in SnelStart boekt (boekhouding)
  krijgt toegang via zijn bestaande rol of een extra recht per gebruiker; er komen geen rollen bij.
- **Rollen liggen vast** (IT-strategie): Administratie, Directie, Verkoop-Inkoop-WVB, Engineering, Werkplaats-Service.
  Nieuwe modules krijgen rechten binnen deze rollen; voeg geen rollen toe.
- **Mailbox-recht instellen (eenmalig):** de bestaande app-registratie (GRAPH_CLIENT_ID) krijgt in Entra de
  toepassingsmachtiging **Mail.Read** (met beheerderstoestemming). Beperk dat tot alleen de factuurmailbox met een
  ApplicationAccessPolicy in Exchange Online (zie hieronder), zodat WorkPortal geen andere mailboxen kan lezen.
  ```powershell
  Connect-ExchangeOnline
  New-DistributionGroup -Name "WorkPortal mailboxen" -Type Security -PrimarySmtpAddress workportal-mailboxen@devreugd-pt.nl
  Add-DistributionGroupMember -Identity "WorkPortal mailboxen" -Member factuur@devreugd-pt.nl
  New-ApplicationAccessPolicy -AppId <GRAPH_CLIENT_ID> -PolicyScopeGroupId workportal-mailboxen@devreugd-pt.nl -AccessRight RestrictAccess -Description "WorkPortal: alleen factuurmailbox"
  Test-ApplicationAccessPolicy -Identity factuur@devreugd-pt.nl -AppId <GRAPH_CLIENT_ID>
  ```
  Let op: de afzender van WorkPortal-mails (MAIL_FROM) moet dan ook in die groep, anders werkt mailen niet meer.

## Tickets: zoekvelden, snel toevoegen en notities
- Klant, locatie, machine, contactpersoon, project en "toegewezen aan" zijn **zoekvelden**: typ een deel van de naam
  (ook serienummer of plaats). Ook bij Projecten/Orders, de Komdex-inbox en een nieuwe calculatie is de klant een zoekveld.
- Locatie, machine en contactpersoon tonen **alleen wat bij de gekozen klant hoort**; zonder klant staat er "Kies eerst een klant".
  Bij opslaan controleert WorkPortal dit ook (een machine van een andere klant wordt niet gekoppeld).
- Staat het er niet tussen? Kies in de lijst **"+ … toevoegen"**: klant, locatie, machine of contactpersoon wordt meteen
  aangemaakt (gekoppeld aan de gekozen klant) en ingevuld. Kan iedereen met Bewerken op Service of Relaties.
- Bij een ticket kun je naast bezoeken ook **notities** plaatsen (eigen notities bewerken/verwijderen; Beheer kan alles).
- **Adres zoeken:** bij een nieuwe locatie (ook in het snel-toevoegen-venster) en bij een relatie staat "Adres zoeken":
  typ postcode + huisnummer of straat en plaats, klik **Zoek adres** en kies; adres, postcode en plaats worden ingevuld
  (Nederlandse adressen via de PDOK Locatieserver van de overheid, gratis). Bij locaties staat "Op de kaart" en bij een
  ticket "Route" (Google Maps) naar het adres van de locatie, of anders van de klant.
- Bovenaan elk ticket staat altijd een **adresbalk** met het adres van de locatie (of anders van de klant) en een knop
  **Route**. Is er geen adres, dan staat er "Geen adres bekend" met een knop om het bij de klant in te vullen.
  Het adres staat ook bij Gegevens en in de ticketlijst (op de telefoon onder de omschrijving).
- Een **bezoek verwijderen** kan met het prullenbakje bij het bezoek of onderaan het bewerkscherm van het bezoek
  (met foto's). Een ondertekend bezoek kan alleen iemand met Beheer op Service verwijderen; het komt in de historie.

## Bestanden slepen naar de project-/ordermap
- In de map van een project of order (knop Projectmap/Ordermap) sleep je bestanden in het vak; laat los op een submap
  om ze daarin te zetten. Of klik **Bestanden toevoegen**. Bestaat de naam al, dan maakt SharePoint er "naam 1.pdf" van
  (er wordt niets overschreven). Max. 65 MB per bestand (MAX_UPLOAD_MB). Kan iedereen met Bewerken op Projecten/Orders,
  Service of Druktesten. Mappen zelf slepen kan niet, alleen bestanden.

## Certificaten mailen
- In de map **7 Certificaten** (elke map met "certificaten" in de naam) staat **Certificaten mailen**; in de projectmap
  ook een knop **Mailen** bij die map. Je vinkt de certificaten aan (ook uit submappen), past de tekst aan en verstuurt.
- Het adres komt van de contactpersoon van de order/het project (T.a.v. op de orderbon, gezocht bij de contactpersonen
  van de klant); anders het algemene e-mailadres van de klant. Kopie aan jezelf staat standaard aan.
- Afzender: Beheer › Instellingen › "Afzender bij certificaten mailen" (leeg = MAIL_FROM), met de handtekening van
  Werkvoorbereiding. De mail komt in de gespreksnotities (soort E-mail) en de historie.
- Bijlagen samen tot 3 MB gaan direct. Groter (tot ±30 MB) vraagt in Entra het extra toepassingsrecht **Mail.ReadWrite**
  voor de app-registratie (WorkPortal maakt dan een concept met de bijlagen en verstuurt dat).
- In de adresbalk van een ticket staat naast Route een knop **Delen**: op telefoon/tablet opent het deelmenu (WhatsApp,
  mail, berichten …) met klant, locatie, adres en een kaartlink; op de pc wordt het adres met kaartlink gekopieerd.

## Tickets (V67)
- **Type ticket:** Storing, Service & onderhoud, Garantie, Inspectie, Overig (bovenaan het ticketformulier; ook filter in de lijst).
- **Afsluiten zonder handtekening:** bij een bezoek "Afronden zonder handtekening" (met optionele reden, ticket meteen
  afsluiten aangevinkt), of in het bezoekformulier de knop "Afronden zonder handtekening". De werkbon vermeldt dan
  "Niet ondertekend – afgerond op …". Een ticket zonder bezoek sluit je met **Ticket afsluiten** bovenaan.
- **Foto's:** naast "Foto maken" (camera) staat overal **Uit galerij** (bezoek en druktesten).
- De status **Gefactureerd** is vervallen; bestaande tickets met die status staan nu op Afgerond. Het lijstfilter heet "Afgerond".

## PDF-viewer (V68)
- De PDF-viewer in WorkPortal toont alle pagina's onder elkaar (met PDF.js, meegeleverd in static/pdfjs, Apache-2.0).
  Een iPhone/iPad liet in het oude venster alleen de eerste pagina zien, waardoor bijv. de handtekening op pagina 2
  van een werkbon ontbrak. Met + en − zoom je in en uit; downloaden en openen in een nieuw venster blijven bovenin.

## Kenniscentrum: Leidingen, pompen & CIP (V69)
Kenniscentrum › **Leidingen, pompen & CIP** (rekent direct in de browser, ook op de telefoon):
- **Leidinginhoud:** regels met buis (DIN 11850 reeks 2: 13 t/m 204, inch-OD of eigen binnendiameter) en lengte,
  plus overige inhoud (tank, wisselaar) → liters; met debiet ook de vul-/rondgangtijd.
- **Snelheid & debiet:** debiet → snelheid of gewenste snelheid → debiet, met Reynoldsgetal en een kleur per toepassing
  (CIP ≥ 1,5 m/s; water/sap/melk 1–2,5; concentraat 0,5–1,5; beslag/viskeus 0,2–1; zuigleiding ≤ 1). Tabel met de
  snelheid in alle DIN-maten bij hetzelfde debiet. Media met richtwaarden (water, CIP-loog/-zuur, sap, melk,
  concentraat, beslag, eigen) – dichtheid en viscositeit aan te passen.
- **Pomp & drukverlies:** Darcy-Weisbach (RVS 0,002 mm), bochten/T-stukken/kleppen, hoogteverschil en extra drukverlies
  (wisselaar, filter, sproeibol) → opvoerhoogte, hydraulisch en asvermogen en een motorvoorstel.
- **CIP / reinigen:** minimaal pompdebiet voor de gewenste snelheid in de grootste leiding, sproeibol (l/min per m
  tankomtrek), rondgangtijd, liters voorraadloog/-zuur voor de gewenste concentratie en spoelwater.
- **Verpompen:** tijd bij een debiet of benodigd debiet voor een tijd, met snelheidscontrole.
- **Opslaan & PDF:** geef een naam en koppel aan een project/order of ticket; daar staat de berekening onder
  "Berekeningen" (openen en verder rekenen, of PDF).

## Aantekeningen (productie-opmerkingen) bij projecten en orders (V70)

Vervangt het losse Word-bestand met screenshots. Op het project/de order staat de kaart **Aantekeningen**.

- **Afbeelding**: *Screenshot maken* (Chrome/Edge op de computer: kies het venster van bijvoorbeeld SolidWorks of een heel scherm, daarna sleep je een kader zoals bij het Knipprogramma), *Foto maken*, *Uit galerij / bestand*, plakken met Ctrl+V (bijv. na Windows+Shift+S), slepen, of *Leeg vel*. In de 3D-viewer van een project zit een knop **Aantekening** die het huidige beeld meeneemt.
  - Kies bij Screenshot liefst een **venster**; WorkPortal blijft dan in beeld en het venster wordt op de achtergrond vastgelegd (een geminimaliseerd venster kan niet). Bij een heel scherm krijg je 3 seconden om naar het programma te gaan.
  - Op telefoon/tablet bestaat schermopname in de browser niet; daar foto of galerij gebruiken.
- **Markeren**: pijl, tekst, kader, cirkel, lijn, pen en genummerde punten; zes kleuren, drie diktes, terug (Ctrl+Z), bijsnijden, wissen.
- **Tekst eronder**, **actie bij** (krijgt alleen een pushmelding, geen e-mail), **status** Nieuw / In behandeling / Afgerond. Afronden kan alleen met een stukje tekst "wat is er gedaan".
- Rechten: aanmaken/bewerken met bewerkrecht op Projecten/Orders. Degene bij wie de actie ligt (ook de werkplaats) mag afronden. Open acties staan op het dashboard onder *Aantekeningen met een actie voor mij*.
- **SharePoint**: bij elke wijziging wordt `Productie-opmerkingen <nummer>.pdf` bijgewerkt in de projectmap onder `3 …` / `2 …` (de eerste map die met 3 begint, daarin de eerste die met 2 begint; bestaan ze niet, dan worden `3 Documenten` / `2 Productie opmerkingen` aangemaakt).

## Foto's in mappen 4 t/m 8 (V70)

In submappen van de projectmap waarvan de naam met 4, 5, 6, 7 of 8 begint (en alles daaronder):

- foto's staan als raster met miniaturen (SharePoint maakt die zelf); tik voor groot beeld, vegen of pijltjes voor de volgende, *Origineel* en downloaden;
- knoppen **Foto maken** (camera, naam wordt `Foto <datum tijd>.jpg`) en **Uit galerij** (meerdere tegelijk) zetten de foto's direct in die map.

### V71
- **Foto's verwijderen** in de fotomappen (4 t/m 8): open de foto in groot beeld en tik op het prullenbakje. De foto gaat naar de prullenbak van SharePoint (daar 93 dagen terug te halen). Wie foto's mag toevoegen, mag ze ook weghalen; mappen kunnen hier niet verwijderd worden.
- **Groot beeld** ook voor de afbeelding van een aantekening; tik nog eens om in te zoomen (ook in de fotomappen).
- **Terugknop** op elk scherm (links boven, ook op de telefoon): terug naar het vorige scherm; kwam je van een formulier, dan één niveau omhoog.

## Excel bekijken (V74)
Excel-bestanden (`.xlsx`, `.xlsm`, `.xltx`, `.csv`) in de project-/ordermap openen in een eigen viewer binnen WorkPortal, met terugknop, tabbladen onderin, zoomknoppen en vaste kolom-/rijkoppen. Alleen lezen; de waarden zijn zoals Excel ze het laatst heeft berekend (formules worden niet opnieuw gerekend). Opmaak die meekomt: kolombreedtes, samengevoegde cellen, vet/cursief, tekst- en vulkleuren, getal-, procent- en euronotatie. Afbeeldingen (logo's, productfoto's) staan op hun plek; grote foto's worden verkleind, EMF/WMF-plaatjes en grafieken kan de browser niet tonen. Verborgen tabbladen, rijen en kolommen worden niet getoond. Grote tabbladen: eerste 2000 rijen × 80 kolommen. Het oude `.xls`-formaat kan niet in de viewer (downloadknop). De downloadknop opent op de telefoon het deelmenu (bijv. openen in de Excel-app), zodat je de app niet verlaat.

## Afdrukken uit de projectmap (V77)
Achter elke PDF (en foto: jpg/png, wordt automatisch een PDF van één pagina) in de project-/ordermap staat een printerknop, en in de PDF-viewer rechtsboven. Je kiest printer, aantal, pagina's (alle, de pagina die in de PDF-viewer in beeld is, of bijv. `1-3, 5` / `8-`), dubbelzijdig en kleur (standaard = Beheer > Printen). De laatst gekozen printer wordt per apparaat onthouden. In Beheer > Printen vink je aan uit welke printers gekozen kan worden (niets aangevinkt = alle); de standaardprinter blijft voor orderbonnen. Iedereen die de map mag zien, mag afdrukken.

**Printlogboek** (Beheer > Printen, onderaan): wie, wanneer en wat er is afgedrukt (map/bestand, aantal, dubbelzijdig/kleur, printer, Printix-job), ook orderbonnen (knop bij de order, Beheer > DC01 en automatisch bij binnenkomst) en mislukte pogingen. Alles staat ook in het algemene logboek.

## Wisselen van gebruiker op een gedeeld apparaat (V81)
Op een tablet of pc die door meerdere mensen wordt gebruikt: knop **Andere gebruiker** (op het pincodescherm, in de bovenbalk op de pc en onder *Meer* op de telefoon). Je kiest je naam en voert je eigen pincode in. Een nieuwe gebruiker voeg je toe met *Andere gebruiker toevoegen*: eenmalig een code per e-mail en een eigen pincode; daarna staat hij in de lijst. Iedere gebruiker heeft op het apparaat zijn eigen pincode en verificatie (elke 14 dagen opnieuw een e-mailcode). *Mij van dit apparaat halen* verwijdert alleen jezelf; de anderen blijven staan. Er worden maximaal 8 gebruikers per apparaat onthouden.

### Vergrendelen (V83)
- **Andere gebruiker / slotje**: vergrendelt altijd; terug kan alleen met je pincode.
- **App of venster sluiten** (kruisje rechtsboven, of de app wegvegen op de telefoon): bij het opnieuw openen is de pincode nodig. Let op: een nieuw tabblad of venster dat je zelf opent geldt ook als "opnieuw openen".
- **Geen activiteit**: na het ingestelde aantal minuten (Beheer > Instellingen, standaard 30, 0 = uit) wordt WorkPortal vergrendeld, ook als de app op de achtergrond stond. Daarnaast blijft "Altijd opnieuw pincode na (uren)" gelden.

## Gespreksnotities (V85)
- **Aanwezig van de klant** (vrije tekst, meerdere namen met komma's; suggesties uit de contactpersonen) en **Aanwezig van De Vreugd** (aanvinken; standaard staat de maker aangevinkt).
- **Reageren** onder elke notitie: iedereen die het project/de order mag zien (ook de werkplaats) kan reageren. De maker van de notitie krijgt een pushmelding (geen e-mail). Eigen reacties kun je verwijderen.
- Datumvelden staan op de iPhone nu even breed en links uitgelijnd zoals de andere velden.
- **Afvinkpunten** (V87): tik op *☐ Afvinkpunt*; er verschijnt direct een vinkvakje op de regel. Na Enter krijgt de volgende regel ook een vakje; Enter op een leeg vakje (of Backspace aan het begin) haalt het weg. In de notitie kan iedereen die het project mag zien de punten afvinken. *Annuleren* sluit het formulier zonder op te slaan.

## Servicebezoek: niets meer kwijt (V88)
- Tekst en foto's van een bezoek worden tijdens het invullen **op het apparaat bewaard**. Valt de app weg, wordt hij vergrendeld of herstart de telefoon, dan staat bij terugkomst alles er weer ("Concept teruggezet"). Het concept verdwijnt pas als het opslaan gelukt is (of met *Concept weggooien*).
- **Foto's tellen op**: meerdere keren *Foto maken* of *Uit galerij* voegt toe in plaats van te vervangen; met × haal je een foto weg vóór het opslaan.
- Zolang je bezig bent (typen, tikken) blijft de sessie open; na het maken van een foto wordt niet meer om de pincode gevraagd.
- Op de telefoon verdwijnt de menubalk onderin zolang het toetsenbord open is. Datum staat over de volle breedte; uren, reistijd en kilometers staan onderaan.
- (V89) Foto's worden op de telefoon verkleind (max. 2000 px, ±200 kB) vóór het versturen; opslaan toont een voortgangsbalk en de pagina blijft staan tot alles binnen is. Lukt het niet (geen bereik, vergrendeld), dan blijft alles bewaard. Lege of onleesbare foto's worden geweigerd met een melding. Tik op een foto (ook vóór het opslaan) voor groot beeld.
- (V91) **Foto's bij notities**: bij ticketnotities en gespreksnotities kun je foto's maken of uit de galerij kiezen (verkleind, met groot beeld). Ook voor notities wordt een concept bewaard. Het notitieformulier bij een ticket staat standaard dichtgeklapt.
- (V92) **Werkbon versturen** ook zonder handtekening: na *Afronden zonder handtekening* opent direct het verstuurscherm (aan/cc/kopie aan mij, onderwerp, tekst, SharePoint), en bij elk afgerond bezoek staat een knop *Versturen*. Laatst verstuurd naar/op staat bij het bezoek.
- (V93) **Nooit meer iets kwijt**: elk invulformulier met tekst (tickets, projecten, notities, druktesten, aantekeningen …, niet in Beheer) bewaart tijdens het typen een concept op het apparaat. Bij een aantekening wordt ook de afbeelding met pijlen en tekst bewaard. Bij terugkomst staat alles er weer; na een geslaagd opslaan verdwijnt het concept.

## V94 – Knoppen bij een servicebezoek
- Per bezoek: kop (datum, monteur, uren), daaronder de statuslabels (getekend / afgerond zonder handtekening, verstuurd, SharePoint) en een aparte knoppenbalk.
- Open bezoek: "Handtekening & afronden" als hoofdknop over de volle breedte (mobiel), daaronder Bewerken, Werkbon en verwijderen; "Afronden zonder handtekening" eronder.
- Afgerond bezoek: Werkbon en Versturen naast elkaar, prullenbak rechts.

## V95 – Kop van Aantekeningen in een project
- Titel "Aantekeningen" met daaronder de teller (x open · y totaal).
- Knoppenbalk: "+ Aantekening" (hoofdknop), PDF en "Alles (n)"; op de telefoon even breed naast elkaar onder de titel, op de computer rechts.

## V96 – Dashboard, Word-viewer en bijlagen bij gespreksnotities
- Dashboard: "Aantekeningen met een actie voor mij" toont de eerste 3; knop "Toon alle n" klapt de rest uit.
- Word-viewer (`/word?src=…`, `docview.py`): .docx-bestanden lezen binnen de app (projectmappen in SharePoint én bijlagen overal), met terug-knop en "Opslaan/delen".
  Eigen omzetter zonder extra pakketten: koppen, opmaak, lijsten/nummering, tabellen (samengevoegde cellen, arcering), afbeeldingen, kop-/voettekst, voetnoten, links (alleen http/mailto/tel).
  Oude .doc-bestanden: melding + downloadknop. Gedeelde bronlader `_viewer_src()` voor Excel- en Word-viewer.
- Bijlagen tonen overal als nette regels met type-icoon; PDF, Word en Excel openen in de viewer, andere typen downloaden.
- Gespreksnotities: "Bestand bijvoegen" (Word, Excel, PDF, tekening, e-mail …). Bijlagen worden als concept op het apparaat bewaard tot opslaan gelukt is (IndexedDB, `KEY:att`, tot 40 MB).
  Bij bewerken: huidige foto's/bijlagen aanvinken om te verwijderen (`del_file`). Extra toegestane typen: .xlsm, .docm, .rtf, .odt, .ods, .pptx, .ppt, .msg, .eml, .igs, .iges.

## V97 – Genegeerde ordermappen
- Oorzaak: een ordermap die op "Negeren" is gezet, haalt nooit meer de orderbon op (ook niet als die er later in komt).
- Komt er na het negeren toch een orderbon in de map, dan wordt de map automatisch weer opgepakt (status "nieuw") en de orderbon opgehaald en verwerkt.
- Orders > Inbox > Laatst verwerkt: knop "Niet meer negeren" bij genegeerde mappen.
- Beheer > DC01: filter "Genegeerd"; "Orderbon opnieuw ophalen" zet geselecteerde genegeerde mappen ook terug.

## V98 – Genegeerde ordermap: orderbon toch ophalen
- V97 leunde op de orderbon-gegevens in de mappenlijst; een oudere versie van komdex-orders.ps1 op DC01 stuurt die niet mee, waardoor een genegeerde map nooit werd opgepakt.
- Nu vraagt WorkPortal het script ook om de orderbon van genegeerde mappen (laatste 60 dagen, nog geen orderbon). Staat er een orderbon in, dan stuurt het script die op; WorkPortal pakt de map dan weer op (status "nieuw"), verwerkt de bon en print hem (als automatisch printen aan staat).

## V99 – Orderbon-ontvangst robuuster en zichtbaar
- Een orderbon die bij het uitlezen of verwerken een fout geeft, laat het script niet meer vastlopen: de fout staat als melding bij de map in Beheer > DC01.
- Bij ontvangst wordt direct "Orderbon '…' ontvangen" vastgelegd; blijft die melding staan, dan liep het verwerken mis.
- Beheer > DC01 status: "Om orderbon gevraagd" (aantal mappen bij laatste run) en "Laatste orderbon binnen" (tijd + ordernummer).
- scripts/komdex-orders.ps1: elke orderbon apart afgevangen en fouten met map in het logboek (optioneel bijwerken op DC01; $Sleutel opnieuw invullen).

## V100 – Script komdex-orders.ps1: logboek
- Oorzaak dat er sinds 18-10 geen orderbonnen meer binnenkwamen: het logbestand werd groter dan 1 MB; het inkorten (Get-Content | Set-Content op hetzelfde bestand) gaf "bestand in gebruik", waardoor het script na de mappenlijst stopte en de orderbonnen nooit verstuurde.
- Log-functie: eerst inlezen, dan overschrijven, en fouten bij het loggen worden genegeerd. Moet op DC01 worden bijgewerkt.

## V101 – Meldingen over orders die nog goed gezet moeten worden
- Beheer > DC01 > "Meldingen": kies per persoon wie een melding krijgt als een nieuwe ordermap na 10 minuten nog in het actievenster staat, en of dat push + e-mail of alleen push is.
- Instellingen `komdex_notify_users` (JSON-lijst met gebruikers-id's) en `komdex_notify_email`; zonder instelling blijft de standaard (rol verkoop/directie).
- De melding noemt nu ook de reden (bijv. onbekend ordertype of klant niet herkend).

## V102 – Inkoopfacturen: mailbox geweigerd (403)
- Bij een geweigerde mailbox haalt WorkPortal eerst één keer een nieuw Graph-token (een net toegevoegd recht zit niet in een bewaard token, dat tot een uur geldig is).
- Blijft het 403, dan zegt de melding welke rechten de app-registratie nu heeft en of Mail.Read ontbreekt of Exchange (ApplicationAccessPolicy) de mailbox tegenhoudt.

## V103 – Inkoopfacturen: beter uitlezen, leverancier uit de relaties, statussen
- **Bedragen:** ook totalen die als tabel onder een kopje staan ("Totaal € excl. btw" met het bedrag eronder) worden gelezen (op positie in de PDF). Incl./excl. worden niet meer verwisseld.
- **Inkoopnummer** (veld "Inkoopnummer", was "Inkooporder ERP"): begint altijd met 4 cijfers (4267, 4267-0, 4268-20260101), gezocht achter o.a. "Uw referentie", "Uw ordernr.", "PO number", "Your reference", "Bestellnummer"; anders elk "4xxx-2026xxxx".
- **Factuurdatum** ook bij "Documentdatum". Leveranciersnaam uit de kop (zonder KvK/BTW-tekst).
- **Leverancier uit de relaties** (`match_supplier`): controleert naam op de factuur, e-maildomein afzender, website/e-mail op de factuur, postcode, telefoonnummer en eerdere facturen van hetzelfde adres. Alleen bij een overtuigende match (≥2 kenmerken, het e-maildomein, of een lange unieke naam) wordt de relatie gekoppeld; bij twijfel tussen twee relaties niet. Eigen adres/De Vreugd wordt overgeslagen. Migratie 23: `invoices.supplier_id`, `invoices.supplier_match`.
- Detailscherm: leverancier kiezen uit een lijst met leveranciers; groen "Uit de relaties · herkend op …" of oranje "Niet gevonden in de relaties". Knop **Opnieuw uitlezen** (per factuur, overschrijft) en in het overzicht (Beheer-recht: alleen lege velden en leverancier aanvullen bij openstaande facturen).
- **Statussen:** Nieuw, Verwerkt in Komdex, Verwerkt buiten Komdex om (nieuw, status `buiten`), Verwerkt in SnelStart; direct te kiezen (ook terug). De knoppen "Verwerkt in ERP" + "en volgende →" zijn vervangen door een statuskeuze.

## V104 – Inkoopfacturen: leverancier beter herkennen
- Oorzaak (Fabory): de naamvergelijking haalde "Nederland" en "BV" weg, waardoor alleen "fabory" overbleef; een korte naam alleen telde niet als zeker, en de relatie heeft geen e-mail/website/postcode.
- Nieuw: de **volledige naam** letterlijk op de factuur (bijv. "Fabory Nederland BV") telt als zeker; en een **e-maildomein dat bij de naam past** (verkoopnl@fabory.com ↔ "Fabory …") ook.
- Een leveranciersnaam als "Invoice ." of "Factuur" wordt vervangen door de naam uit de kop van de factuur.
- Bedrag excl.: "BTW basis" / "grondslag" gaat vóór "Subtotaal" (vracht/toeslagen staan vaak onder het subtotaal).

## V105 – Inkoopfacturen: zoekveld voor de leverancier
- Het veld Leverancier is een zoekveld in de relaties (zoekt in naam, plaats en e-mail; leveranciers bovenaan). Gekozen relatie = gekoppeld (`supplier_id`, "handmatig gekozen").
- Staat de leverancier er niet in: "+ … toevoegen als nieuwe leverancier" maakt direct een relatie aan (type leverancier, met e-mail en website voor het herkennen van volgende facturen). Mag ook met alleen het recht Inkoopfacturen bewerken.
- De oude keuzelijst van de browser (die ook namen toonde die niet begonnen met wat je typte) is weg.

## V106 – Inkoopfacturen: één kaart per mail en beter uitlezen
- **Eén kaart per mail.** De PDF die het meest op een factuur lijkt (factuurnummer, bedrag, bestandsnaam) wordt de factuur; algemene voorwaarden en andere bestanden komen als "Andere bijlagen uit de mail" op dezelfde kaart (openen in de viewer).
  Bestaande losse kaarten uit dezelfde mail worden automatisch samengevoegd (bij het ophalen en bij "Opnieuw uitlezen"), zolang ze nog Nieuw zijn en er niets bij is gezet.
- **Uitlezen:** "TOTAAL IN EUR", "excl. BTW"/"incl. BTW" als kolomkop, "BTW basis", factuurnummer/-datum in een tabel onderaan ("Fact.nr.", "Fact. datum"), btw-bedrag (ook als kolom) om een ontbrekend of verkeerd incl.-bedrag te berekenen, vervaldatum uit de betalingstermijn ("binnen 14 dagen", "30 dagen netto").
- **Leverancier:** e-maildomein of website die bij de naam past (bmn-bv.nl ↔ "BMN …", ook als afkorting), en bij dubbele relaties voorrang voor de relatie waarvan de naam bij het domein past of die al eerder facturen had.
- **Opnieuw uitlezen (overzicht):** werkt nu ook verkeerd uitgelezen waarden bij; wat iemand zelf heeft aangepast blijft staan.
- Veld "Omschrijving" weg.

## V107 – Inkoopfacturen: lange facturen en meer opmaak
- Facturen met meerdere pagina's: de eerste twee én de laatste twee pagina's worden gelezen (de totalen staan op de laatste); eerder alleen pagina 1–3.
- Factuurnummer moet een cijfer bevatten (niet meer "Klantnummer" uit de kolom ernaast); staat het nummer onder het kopje ("Refnr. / Invoice number"), dan wordt het daar gevonden.
- "EINDBEDRAG", "Netto EUR …" en "B.T.W. 21,00 % …" worden herkend; ontbreekt incl., dan excl. + btw.

## V108 – Inkoopfacturen: euroteken en meer opmaak
- Euroteken in de velden Bedrag incl./excl. btw.
- "FACTUUR N° FLL A6665966" (ook met spatie en letters), datum na de plaatsnaam ("'s-Hertogenbosch, 02 oktober 2026"), "Vervaldag".
- "Totaal BTW 21,00 %" wordt niet meer als totaalbedrag gezien; kolom "Totaal" naast "Excl. BTW"/"Bedrag BTW" wel (gecontroleerd met de btw).
- Een kopje over twee kolommen ("BTW | Bedrag") telt niet meer als één kopje; waarden moeten echt onder het kopje staan.

## V109 – Inkoopfacturen: IMS-opmaak
- Bedrag op een totaalregel = het laatste bedrag op die regel; gewichten (KG), percentages en aantallen tellen niet mee ("gewicht/factuurbedrag 341,308 KG 1.719,54" → 1.719,54).
- "btw 21,00 % over 1.421,11  298,43": grondslag (excl.) = bedrag na "over", btw = laatste bedrag.
- "onze factuur / datum  1260695561 / 08.10.2026": factuurnummer én factuurdatum samen (gaat vóór een orderdatum elders op de factuur).

## V110 – Inkoopfacturen: toeslagen in het excl.-bedrag
- Staan er na het nettobedrag nog toeslagen (milieu, tol, vracht), dan klopt "Nettobedrag" niet als excl. WorkPortal controleert nu: totaal − btw past bij het btw-tarief → dat is het excl.-bedrag (Westfalen: 224,58 + 15,00 + 5,00 = 244,58).
- Grondslag na "van" op de btw-regel ("BTW 21 % van 244,58 51,36").
- Vervaldatum uit "Betalingstermijn: tot 06.11.2026".

## V111 – Vervaldatum standaard 30 dagen
- Staat er geen vervaldatum of betalingstermijn op de factuur, dan wordt de vervaldatum factuurdatum + 30 dagen (in het logboek: "niet op de factuur: factuurdatum + 30 dagen"). Een gevonden vervaldatum of termijn gaat altijd voor.

## V112 – Inkoopfacturen: datums zonder kopje ervoor
- "Vervaldatum" als kopje met de datum eronder wordt gelezen (Gaasbeek: 13-11-2026).
- Factuurdatum zonder kopje (losse datum in de kop, bijv. rechts naast het debiteurnummer): de eerste datum die geen verval-, lever-, order- of periodedatum is.

## V113 – Inkoopfacturen: streepjes, ij/y en naam van de afzender
- Sommige PDF's gebruiken een ander streepje (‑ – —) of een harde spatie: "15‑10‑2026" en "4288‑20260000" werden daardoor niet herkend (Heleon: datum leeg, inkoopnummer alleen "4288"). Alle streepjes en spaties worden nu eerst gelijkgemaakt.
- Leverancier: website op de factuur die precies de naam is (waayenbergcoatings.nl ↔ "Waayenberg Coatings") telt als zeker; ook de naam van de afzender van de mail ("Digitale factuur van Waaijenberg Coatings BV") wordt gebruikt; ij en y gelden als gelijk.

## V114 – Inkoopfacturen: statusbalk en statuskeuze
- Voortgangsbalk met splitsing: Binnengekomen → óf Verwerkt in Komdex (boven) óf Verwerkt buiten Komdex om (onder) → Verwerkt in SnelStart. De gekozen weg kleurt groen, de andere wordt grijs.
- Statuskaart: Nieuw, dan "stap 2 – kies één van de twee" (Komdex of buiten Komdex; nooit allebei), dan Verwerkt in SnelStart. Na SnelStart blijft zichtbaar welke weg genomen is.
- Afgewezen: status "Afgewezen door <naam>" (met datum en reden), ook in het overzicht; "Afwijzing intrekken" zet hem terug naar Nieuw.
- Migratie 24: `invoices.route` ('komdex' of 'buiten').

## V115 – Inkoopfacturen: bredere pagina, vrije volgorde, Engelse totalen
- Factuurpagina over de volle breedte; PDF-kolom breder en hoger. Voortgangsbalk lager en over de hele breedte.
- Komdex en SnelStart zijn twee losse stappen in willekeurige volgorde: Komdex óf buiten Komdex om (nog eens tikken = uit) en SnelStart aan/uit. Allebei gedaan = Afgerond. Eerst SnelStart → status "In SnelStart, nog Komdex" (filter "Nog in Komdex"). "Nieuw" zet alles terug.
- Engelse facturen: "To pay in EUR", "Total due", "Grand total"; 0,00 telt niet ("To pay: 0,00" na vooruitbetaling); grondslag na "VAT on …" (Oceanz: excl. 168,80, incl. 204,25).

## V116 – Inkoopfactuur iets smaller
- Factuurpagina maximaal 1640 px breed (was de volle breedte); PDF : gegevens = 1,3 : 1.

## V117 – Voortgangsbalk in volgorde van afhandelen
- Drie stappen op één lijn: 1 Binnengekomen, 2 en 3 eerst leeg. De eerste status die gegeven wordt (Komdex, buiten Komdex om of SnelStart) komt bij 2; bij 3 staat wat nog moet ("Nog: verwerken in SnelStart" / "Nog: Komdex (of buiten Komdex om)"), en na afhandelen wat als tweede gedaan is. Volgorde op tijdstip (erp_at / snelstart_at).

## V118 – Inkoopfacturen: kopjes en waarden in een andere letter
- Bij facturen waar de kopjes kleiner zijn dan de waarden en dicht op elkaar staan (Heleon) haalde de standaard tekst-indeling de regels door elkaar ("F D O P a a e rd …"). Nu wordt ook een strakkere regel-indeling gelezen (reserve), en zoekt WorkPortal de waarde rechts van het kopje op ongeveer dezelfde hoogte.
- Tekens die de PDF niet kan vertalen ("(cid:16)") tussen cijfers worden als streepje gelezen.
- Inkoopnummer ook op positie (rechts van "Uw referentie"), zodat het volledige nummer (4288-20260000) wordt genomen.

## V119 – Heleon: zacht afbreekstreepje
- Getest op de echte PDF: Heleon gebruikt in datums en nummers het "zachte afbreekstreepje" (U+00AD). V113 haalde dat teken weg, waardoor 15‑10‑2026 → 15102026 en 4288‑20260000 → 428820260000 werd. Het wordt nu als gewoon streepje gelezen: factuurdatum 15-10-2026, vervaldatum 14-11-2026, inkoopnummer 4288-20260000.
- Reserve-leveranciersnaam slaat regels als "Debiteurnr. : …", straat + huisnummer en "Afleveradres" over.

## V120 – Inkoopfacturen: leverancier mailen vanaf de kaart
- Knop **Mail leverancier** in het gesprek: Aan (voorgevuld met het e-mailadres van de relatie, de vorige ontvanger of de afzender van de factuur; geen no-reply), Cc, onderwerp, bericht, "Factuur-PDF meesturen", "Kopie naar mij".
- Verstuurd vanuit de factuurmailbox (Beheer › Instellingen, standaard factuur@devreugd-pt.nl) met de naam van de verzender + "Crediteurenadministratie" in de handtekening. Vereist het recht Mail.Send op die mailbox (zelfde app-registratie; staat er een ApplicationAccessPolicy, dan moet factuur@ in de groep).
- In het onderwerp staat `[WP-F<nummer>]`. Bij het ophalen van de mailbox worden mails met die code (dus elke "RE:", van wie dan ook) als **reactie leverancier** in het gesprek van die kaart gezet, alleen het nieuwe deel van de tekst; bijlagen komen bij "Andere bijlagen". Wie de mail verstuurde krijgt een pushmelding.
- Het ophalen leest nu alle nieuwe mails in de inbox (niet alleen met bijlage); mails zonder bijlage en zonder code worden overgeslagen.
- Leverancier herkennen: alleen "De Vreugd Productietechniek" (onszelf) wordt overgeslagen, andere "De Vreugd"-bedrijven (Transport) niet; ons eigen adresblok (t.a.v., Edisonring) telt niet mee; relaties van het type klant tellen minder zwaar.
- Migratie 25: `invoice_notes.mail_meta`.

## V121 – Mail aan leverancier in dezelfde mailwisseling
- Kwam de factuur per mail binnen, dan is de mail vanaf de kaart een **antwoord op die mail** (Graph `reply`, recht Mail.Send): onderwerp exact "RE: <onderwerp van de factuurmail>", en in Outlook hangt hij onder de binnengekomen mail. Geen code meer in het onderwerp.
- Reacties van de leverancier in diezelfde mailwisseling (conversationId) komen in het gesprek van de kaart, ook zonder code. Bij geüploade facturen (geen mail) blijft de code `[WP-F…]` in het onderwerp nodig.
- Migratie 26: `invoices.mail_conv` (wordt voor nieuwe mails bij binnenkomst opgeslagen, voor oudere bij het eerste antwoord opgehaald).

## V122 – Mails uit het gesprek verwijderen
- Prullenbak bij elke mail (verstuurd of reactie) in het gesprek, en bij je eigen opmerkingen (Beheer: alle opmerkingen; een afwijzing niet). Na bevestigen weg uit het gesprek, met een regel in het logboek.
- Alleen in WorkPortal: de mail blijft in Outlook (factuur@) staan; bijlagen van een reactie blijven bij de kaart.

## V123 – Reactie van de leverancier beantwoorden
- Onder elke reactie van een leverancier in het gesprek: **Beantwoorden**. Het mailformulier opent met "Antwoord aan <naam>", Aan = de afzender van die reactie, onderwerp "RE: …" van die mail (vast), PDF standaard niet mee.
- Verstuurd als antwoord op dát bericht (Graph `reply`), dus in dezelfde mailwisseling in Outlook; ook de volgende reactie komt weer op de kaart. In het gesprek staat bij de verstuurde mail waarop hij een antwoord was.
- Reacties bewaren nu het bericht-id (`msg_id` in `mail_meta`); bij oudere reacties zonder id wordt geantwoord op de oorspronkelijke factuurmail.

## V124 – Inkoopfacturen: vraag intrekken, slepen, intern/extern
- Verwijder je een vraag aan een collega uit het gesprek, dan verdwijnt ook "Vraag open bij …" (en de melding bij die collega). Nieuwe knop **Vraag intrekken** in de gele balk.
- **Slepen naar Komdex:** boven de PDF een blok met de bestandsnaam ("Leverancier Factuurnummer.pdf"); sleep dat naar Komdex, de Verkenner, het bureaublad of een mail. Werkt in Chrome en Edge (DownloadURL). Ook "Andere bijlagen" zijn te slepen. Pakt Komdex het niet direct, sleep dan eerst naar het bureaublad.
- Mail aan leverancier: Aan is standaard het adres waar de factuurmail vandaan kwam; knopjes om te wisselen naar het adres van de relatie of de vorige ontvanger.
- Gesprek gesplitst in **Intern – vragen en opmerkingen** (collega's, vraag stellen, voor de boekhouding) en **Extern – leverancier** (mails, beantwoorden, mail leverancier).

## V125 – Venster na statuswijziging
- Na het wijzigen van de status verschijnt een venster: wat er gewijzigd is, de status van de factuur, en de knoppen **Door naar volgende factuur →** (met leverancier, nummer en status van die factuur), **Op deze kaart blijven** en **Naar het overzicht**.
- "Volgende" = de oudste openstaande factuur zonder open vraag die nog dezelfde stap nodig heeft (na Komdex: nog geen Komdex; na SnelStart: nog niet in SnelStart); anders de oudste openstaande. Zijn er geen meer, dan staat dat erin.
- Bij vernieuwen van de pagina komt het venster niet opnieuw.

## V126 – Annuleren
- Knop **Annuleren** bij een interne opmerking, een mail aan de leverancier (ook bij beantwoorden), een vraag aan een collega en bij afwijzen. Annuleren leegt het formulier (ook het bewaarde concept) en klapt het blok dicht; bij beantwoorden ga je terug naar de kaart.
- Algemeen bruikbaar: `<button type="button" data-cancel [data-cancel-href]>`.

## V127 (1.74.0)
- Inkoopfacturen: interne opmerking zit nu achter de knop "Opmerking plaatsen…" (naast "Vraag stellen aan collega…"); bij een openstaande vraag aan jou staat "Antwoord geven…" direct open. Annuleren klapt hem weer dicht.
- Terug-link (kruimelpad) boven aan de pagina's: pijltje netjes in lijn met de tekst.

## V128 (1.75.0)
- Inkoopfacturen: is er al mail met de leverancier, dan wordt "Mail leverancier" de knop "Antwoord allen": antwoord op de allerlaatste mail, in dezelfde mailwisseling, aan de afzender met iedereen die erop stond in Cc (ons eigen factuuradres eruit). "Nieuwe mail in plaats daarvan" blijft mogelijk.
- Reacties van leveranciers bewaren nu ook de Aan/Cc-lijst (voor Antwoord allen).
- Gegevens-formulier van een factuur maakt geen (onterecht) concept meer; de concept-melding zegt nu waarvan het concept is.

## V129 (1.76.0)
- Inkoopfacturen: komt een factuur (uit de mailbox) op Afgerond (Komdex + SnelStart), dan vraagt WorkPortal de boekhouding of de mail – met alle mails uit dezelfde mailwisseling, ook reacties en onze verzonden mails – naar de map "01-Verwerkt" mag.
  - Wie afrondt en bij de boekhouding hoort, krijgt de vraag direct in het venster "Door naar volgende factuur / Op deze kaart blijven" (vinkje staat standaard aan).
  - De andere boekhouders krijgen een pushmelding; op de factuurkaart staat een gele balk "Ja, verplaatsen / Nee, laten staan". Bij "Nee" kan later nog "Alsnog naar 01-Verwerkt".
  - Beheer > Instellingen: mapnaam en wie de vraag krijgt (standaard: rol administratie). Bestaat de map niet, dan komt hij onder Postvak IN.
  - Nodig in Entra (app-registratie): toepassingsrecht Mail.ReadWrite met beheerderstoestemming. Zonder dat recht: melding in het logboek en de balk "opnieuw proberen".
  - Mails in Verwijderde items en Concepten blijven staan. Na verplaatsen worden de bewaarde bericht-id's bijgewerkt, zodat Antwoord allen blijft werken.
- Database-migratie 27: invoices.mail_archive.

## V130 (1.77.0)
- Inkoopfacturen: de vraag "mail naar 01-Verwerkt?" gaat naar één verantwoordelijke boekhouder, te kiezen in Beheer > Instellingen (losse keuze, los van de rollen; de rollen blijven ongewijzigd). Alleen die persoon krijgt de melding, de vraag in het venster en de gele balk, en mag hem beantwoorden.
- Niemand gekozen: iedereen met beheerrechten op inkoopfacturen kan het doen, zonder melding.

## V131 (1.78.0)
- Inkoopfacturen: de Outlook-categorieën van de factuurmail worden uitgelezen en getoond (met de kleur uit Outlook) in het overzicht onder de status en op de factuurkaart bovenaan ("Outlook: …").
  - Bijgewerkt bij elk ophalen van de mailbox (elke 5 minuten / knop Postvak ophalen) voor openstaande facturen en facturen van de laatste 30 dagen. Alleen lezen: er wordt in Outlook niets veranderd.
  - Categorieën: recht Mail.Read (is er al). Kleuren: recht MailboxSettings.Read (toepassingsrecht, beheerderstoestemming); zonder dat recht worden de categorieën grijs getoond en staat de reden bij Beheer > Instellingen.
- Database-migratie 28: invoices.mail_categories.

## V132 (1.79.0)
- Inkoopfacturen: facturen die via een facturatieplatform binnenkomen (bijv. mail@klantmail.snelstart.nl, Exact, Moneybird, e-Boekhouden, Visma, AFAS …) werden gekoppeld aan de leverancier van een eerdere factuur van hetzelfde adres. Zo'n gedeeld adres telt niet meer mee; de leverancier komt dan uit de factuur zelf (naam, website, postcode, telefoon) en de naam van de afzender in de mail.
- "Opnieuw uitlezen" maakt een koppeling die alleen op dat gedeelde adres berustte los.

## V133 (1.80.0)
- Inkoopfacturen: de knop "Door naar volgende factuur" in het venster na een statuswijziging gaf "Niet gevonden" (404) door een fout in de link (sinds V129). Opgelost.

## V134 (1.81.0)
- Inkoopfacturen: de tellers bovenaan tellen nu per boeking: "Nog in Komdex" (nieuw + al in SnelStart) en "Nog in SnelStart" (nieuw + al in/buiten Komdex), met eronder hoeveel daarvan de andere stap al hebben. Eerder telde "Nieuw" een factuur niet meer mee zodra hij alleen in SnelStart was geboekt.
- Filters "Nog in Komdex" en "Nog in SnelStart" tonen dezelfde facturen als de tellers.

## V135 (1.82.0)
- Microsoft-koppeling: wordt een recht geweigerd (403), dan haalt WorkPortal één keer een vers token op – een net toegekend recht (Mail.ReadWrite, MailboxSettings.Read) werkt dan meteen, zonder herstart.
- Categoriekleuren: na een mislukte poging wordt het bij elke ophaalronde opnieuw geprobeerd (niet pas na een uur).
- Beheer > Instellingen: overzicht welke rechten de koppeling heeft (Mail.Read, Mail.Send, Mail.ReadWrite, MailboxSettings.Read) met "opnieuw controleren".

## V136 (1.83.0)
- Inkoopfacturen: krijgt een factuur in WorkPortal een status, dan krijgt de factuurmail in Outlook de bijbehorende categorie (Verwerkt in Komdex, Verwerkt buiten Komdex om, Verwerkt in SnelStart, Afgewezen). Terugzetten haalt de categorie weer weg. Categorieën die iemand zelf in Outlook heeft gegeven (en die niet in het lijstje staan) blijven staan.
- Beheer > Instellingen: per status de Outlook-categorie kiezen uit de categorielijst van de mailbox (met kleur). Niet ingesteld: WorkPortal kiest op naam (bevat "Komdex", "buiten", "SnelStart", "afgewezen").
- Gebeurt op de achtergrond, vóór het verplaatsen naar 01-Verwerkt. Recht: Mail.ReadWrite. Lukt het niet, dan staat de reden in het logboek van de factuur.

## V137 (1.84.0)
- Inkoopfacturen: de tellers "Nog in Komdex" en "Nog in SnelStart" hebben de kleur van de Outlook-categorie die bij die stap hoort (Beheer > Instellingen); zonder categorie Komdex groen en SnelStart oranje.

## V138 (1.85.0)
- Inkoopfacturen: extra Outlook-categorie "Vraag uitstaand": de factuurmail krijgt hem zolang er een vraag bij een collega openstaat (intern) of onze laatste mail aan de leverancier nog niet beantwoord is (extern). Bij het antwoord, intrekken of afwijzen gaat hij eraf.
- De categorie wordt nu na élke wijziging op een factuurkaart bijgewerkt (status, vraag, antwoord, mail, afwijzen) en als er een reactie van de leverancier binnenkomt.
- Raden op naam herkent nu ook "vraag" (bijv. "VRAAG in Workportal").

## V139 (1.86.0)
- Inkoopfacturen: knop "Categorieën ophalen" (naast "Mailbox nu ophalen", voor beheer) haalt de categorielijst met kleuren en de categorieën van de factuurmails direct opnieuw uit Outlook.
- Beheer > Instellingen, bij Outlook-categorie per status: "Categorieën opnieuw ophalen" en "Categorieën toepassen op openstaande facturen" (zet bij alle openstaande en recente factuurmails de categorie volgens de huidige status, op de achtergrond).

## V140 (1.87.0)
- Inkoopfacturen: WorkPortal en de factuurmail lopen gelijk. Zet iemand in Outlook een statuscategorie (bijv. "Geboekt Snelstart" of "Verwerkt in KOMDEX"), dan neemt WorkPortal die status bij de volgende ophaalronde over (logboek: "Status overgenomen uit Outlook"). Afgewezen via Outlook kan ook (reden: "Afgewezen via de Outlook-categorie"). Wordt het zo afgerond, dan komt de vraag "mail naar 01-Verwerkt?" zoals gewoonlijk.
- Een categorie weghalen in Outlook zet de status niet terug; terugzetten gaat in WorkPortal (dan gaat de categorie in Outlook ook weg).
- De statuscategorieën worden niet meer naast de status getoond (dat waren dubbele statussen); alleen overige categorieën uit Outlook blijven zichtbaar.

## V141 (1.88.0)
- Inkoopfacturen: teller "Vraag open" in geel.

## V142 (1.89.0)
- Inkoopfacturen: teller "Vervalt binnen 7 dagen" in (helder) rood.

## V143 (1.90.0)
- Inkoopfacturen: tussenstap **Af te ronden door boekhouder**. Zijn Komdex (of buiten Komdex om) en SnelStart klaar – in WorkPortal of via de Outlook-categorie – dan staat de factuur op "Af te ronden door boekhouder". Pas als de boekhouder afrondt, wordt het "Afgerond".
  - Boekhouder: gele balk op de kaart ("Afronden, mail laten staan" / "Afronden en mail verplaatsen"; bij een geüploade factuur alleen "Afronden"), of in het venster na de statuswijziging (vinkjes "Factuur afronden" en "Mail naar 01-Verwerkt").
  - Anderen zien "Af te ronden door <naam boekhouder>". De boekhouder krijgt een pushmelding.
  - Voortgangsbalk met een 4e stap; filter "Af te ronden"; "Alles open" telt ze mee, "Afgerond" niet.
  - Wat al afgerond was blijft afgerond (migratie 29).
- Status in het overzicht en op de kaart als losse stappen onder elkaar, elk in de kleur van zijn Outlook-categorie (Verwerkt in Komdex, Verwerkt in SnelStart, Vraag open, Vraag bij leverancier, Af te ronden …).
- Categoriekleuren zoals de nieuwe Outlook ze toont: Perzik (oranje), Pruimenpaars (buiten Komdex om), Lichtgroen, Hemelsblauw (vraag), Zilver.

## V144 (1.91.0)
- Inkoopfacturen: een mail aan de leverancier zet "Vraag bij leverancier" open. Die blijft open (ook als er een reactie komt) tot iemand op **Vraag bij leverancier afronden** klikt (balk bovenaan, in de statuskaart en bij Extern). Dat komt als regel in het gesprek met de leverancier.
- Zolang die vraag openstaat: geen status geven, niet afwijzen en niet afronden (knoppen grijs; ook op de server tegengehouden). Statussen uit Outlook worden dan niet overgenomen.
- Met een open interne vraag kan de boekhouder niet afronden.
- Teller en filter "Vraag open" tellen ook vragen bij de leverancier mee. De Outlook-categorie "VRAAG in Workportal" volgt dit.
- Database-migratie 30: invoices.ext_question (bestaande facturen waarvan onze laatste mail nog onbeantwoord is, staan op open).

## V145 (1.92.0)
- Inkoopfacturen: staat er een vraag bij de leverancier open, dan kan de boekhouder (Beheer > Instellingen) wel "Verwerkt in SnelStart" zetten; de andere statussen en afronden blijven geblokkeerd tot de vraag is afgerond.

## V146 (1.93.0)
- Inkoopfacturen: de Outlook-categorie komt nu op álle mails die bij de factuur horen: de factuurmail, de reacties van de leverancier en onze verzonden mails (de hele mailwisseling, ook Verzonden items; niet in Verwijderde items/Concepten).
- "Verwerkt in Komdex" en "Verwerkt buiten Komdex om" (zetten, uitzetten of terug naar Nieuw) mag alleen de boekhouder (Beheer > Instellingen) of wie beheerrechten op inkoopfacturen heeft (Beheer > Rechten). Voor anderen zijn die knoppen grijs; ook op de server tegengehouden.

## V147 (1.94.0)
- Correctie op V146: niet Komdex maar **Verwerkt in SnelStart** (zetten, uitzetten, of terug naar Nieuw als SnelStart al gezet was) mag alleen de boekhouder of wie beheerrechten op inkoopfacturen heeft. Komdex / buiten Komdex om kan weer iedereen met bewerkrechten.

## V148 (1.95.0)
- Menu: het getal bij Inkoopfacturen is nu wat de ingelogde gebruiker zelf nog moet doen (met uitleg bij aanwijzen):
  - iedereen: vragen die aan jou gesteld zijn;
  - de boekhouder (Beheer > Instellingen): + nog boeken in SnelStart + af te ronden;
  - anderen met bewerkrecht: + nog verwerken in Komdex (zonder open vraag).

## V149 (1.96.0)
- Inkoopfacturen op de telefoon:
  - knoppen bovenaan in een net raster: "Mailbox nu ophalen" over de volle breedte, daaronder de andere twee aan twee;
  - filterknoppen op één regel om opzij te schuiven;
  - in de lijst staat de status (gekleurde stappen) onder de leverancier, zodat niets meer wordt afgekapt;
  - op de factuurkaart: voortgang onder elkaar, knop "Factuur bekijken" netjes uitgelijnd, het sleepblok (alleen nuttig op de computer) verborgen.

## V150 (1.97.0)
- Dashboard: de balk "… nieuwe inkoopfacturen binnengekomen" is weg (het menu toont al wat je zelf nog moet doen). De balk voor vragen die op jouw antwoord wachten blijft.

## V151 (1.98.0)
- Inkoopfacturen: op de computer stond de status sinds V149 dubbel (ook naast de leverancier). Opgelost: op de computer alleen in de kolom Status, op telefoon/tablet onder de leverancier.

## V152 (1.99.0)
- SnelStart B2B-API voorbereid (alleen lezen): nieuwe module `snelstart.py` (token met de koppelingssleutel, abonnementssleutel in de header, token wordt bewaard en vernieuwd).
- docker-compose / Portainer: `SNELSTART_SUBSCRIPTION_KEY` (Primaire sleutel uit het Developer Portal) en `SNELSTART_CLIENT_KEY` (SnelStart Web > Koppelingen > Maatwerk). Optioneel `SNELSTART_API_BASE` (standaard https://b2bapi.snelstart.nl/v2).
- Beheer > Instellingen > Koppelingen & status: regel "SnelStart" en knop **SnelStart-verbinding testen** (logt in en leest de administratiegegevens en één relatie; er wordt niets gewijzigd).

## V153 (2.0.0)
- Inkoopfacturen: stuurt een collega een factuur door naar factuur@ (afzender is een eigen adres, of onderwerp begint met FW/Fwd/Doorst./TR/WG), dan haalt WorkPortal de oorspronkelijke afzender uit de doorgestuurde mail ("Van: … <adres>" / "From: …"):
  - dat adres wordt de afzender van de factuurkaart (leverancier herkennen, standaard "Aan" bij mailen); de collega staat erbij als "doorgestuurd door";
  - mailen naar de leverancier gaat dan als nieuwe mail aan dat adres met onderwerp "RE: <oorspronkelijk onderwerp>" (niet als antwoord op de doorgestuurde mail, anders kreeg de collega hem);
  - de naam van de collega wordt nooit meer als leverancier gebruikt.
- Bestaande kaarten van doorgestuurde mails: "Opnieuw uitlezen" herkent de doorgestuurde afzender alsnog.
- Database-migratie 31: invoices.mail_fwd_by.

## V154 (2.1.0) – veiligheidsronde
- **Bestanden serveren:** alleen PDF, JPG/PNG/GIF/WebP/BMP en platte tekst openen nog in de browser, en alleen als de inhoud echt zo'n bestand is. Al het andere (HTML, SVG, Office, onbekend) gaat altijd als download (`application/octet-stream`), met een `sandbox`-CSP. Zo kan een geüpload of gemaild bestand (bijv. een bijlage van een "leverancier") nooit als webpagina binnen WorkPortal draaien. Geldt ook voor bestanden uit SharePoint-mappen.
- **Doorsturen (open redirect):** alle `terug=`/`next=`/`naar=`-adressen via één controle (`safe_path`): geen `//andere-site`, `/\andere-site`, `javascript:` of stuurtekens. Daarnaast een vangnet op elke `Location`-header.
- **Beveiligingsheaders:** Content-Security-Policy op pagina's (scripts/stijlen alleen van WorkPortal zelf, geen externe verbindingen behalve PDOK-adreszoeker en Google Fonts), HSTS bij https, Permissions-Policy, Cross-Origin-Opener-Policy, `Cache-Control: no-store` op ingelogde pagina's; bestanden `private` gecachet.
- **Inloggen:** rem per IP-adres (inlogcodes aanvragen 20, codes invoeren 25, pincodes 30 per kwartier); codevergelijking in constante tijd.
- **Komdex-API:** na 20 foute sleutels per kwartier vanaf hetzelfde adres wordt alles geweigerd (ook de goede sleutel) en het wordt gelogd.
- **Uitvoer:** bevestigingsvensters met namen (bestandsnaam 3D-model, gebruikersnaam) via `tojson` – geen JavaScript-injectie via een naam. Excel-viewer: kleurwaarden uit het bestand worden gecontroleerd. Word-viewer: XML via defusedxml.
- **Container draait niet meer als root:** gebruiker `wp` (uid 10001); `/data` wordt bij de eerste start eenmalig aan die gebruiker gegeven (kan bij veel bestanden even duren).
- **Afhankelijkheden:** pypdf 3.17.4 → ≥ 6.12.2 (meerdere bekende DoS-lekken), pdfminer.six ≥ 20251230 vastgezet, defusedxml toegevoegd.
- `/health` geeft geen versienummer meer prijs. Pushmelding-links alleen binnen WorkPortal.
- Beheer > Instellingen waarschuwt bij een te korte SECRET_KEY / KOMDEX_KEY / PA_SECRET of als APP_URL geen https is.

## V155 (2.2.0)
- Inloggen: wordt er met een inlogcode een **nieuw apparaat** aan een account gekoppeld, dan krijgt de gebruiker direct een mail met datum/tijd, apparaat (bijv. "Safari op iPhone") en IP-adres, en de vraag contact op te nemen met de beheerder als hij dit niet was. Opnieuw verifiëren op een bekend apparaat geeft geen mail. Ook vastgelegd in het auditlog ("nieuw apparaat").
- Mijn account: apparaten met leesbare naam en koppeldatum.

## V156 (2.3.0)
- Inkoopfacturen: een opmerking voor de boekhouding die op **afgehandeld** staat, telt niet meer mee. De factuur verdwijnt dan uit het filter "Voor de boekhouding" (en de teller), en het paarse label "boekhouding" in de lijst gaat weg. Weer openzetten brengt hem terug. Afhandelen/openzetten komt in het logboek.

## V157 (2.4.0) – ticketbeheer
- Relaties: een nieuwe machine/installatie (en locatie, contactpersoon) toevoegen geeft nu een bevestiging, waardoor het formulier niet meer als "concept" blijft staan.
- Nieuw ticket: geen geplande datum meer (plannen gebeurt bij de bezoeken); ook bij Bewerken weg. Een bestaande plandatum blijft bewaard en wordt alleen nog getoond als hij er is.
- Nieuw ticket: sleepvak voor foto's, bestanden en mails (.eml/.msg). Een gesleepte .eml vult de korte omschrijving (onderwerp), "Gemeld door" (afzender) en de toelichting (tekst) in als die nog leeg zijn; de mail zelf wordt als bijlage bewaard.
- Ticket: twee blokken – **Notities intern** en **Notities klant**. Bij Notities klant mail je de klant vanuit het ticket (knop "Mail klant"; daarna "Antwoord allen" op de laatste mail), met bijlagen en "kopie naar mij". Onderwerp = het ticketnummer met [WP-T..], zodat het antwoord van de klant vanzelf (met bijlagen) bij het ticket komt; de toegewezen monteur en de verzender krijgen een melding.
- Beheer > Instellingen: mailbox voor service-mails (standaard de werkvoorbereiding-afzender) en "antwoorden van klanten ophalen" (elke 5 minuten; alleen mails met het ticketnummer, er wordt niets in de mailbox veranderd). De mailbox moet in de toegestane groep van de Microsoft-koppeling staan (Mail.Send + Mail.Read).
- Database-migratie 32: ticket_notes.kind/mail_meta, tickets.mail_conv.

## V158 (2.5.0)
- **E-mailviewer (.eml):** een .eml-bestand (bijlage bij een ticket, factuur, notitie, of in een project-/ordermap) opent in WorkPortal: onderwerp, van/aan/cc/datum, de tekst (HTML-mails netjes opgemaakt) en de bijlagen (PDF/foto openen, andere downloaden, of naar buiten slepen). Met terug- en downloadknop.
  - Veilig: de inhoud van de mail staat in een afgeschermd venster (geen scripts, geen toegang tot WorkPortal), afbeeldingen van internet worden niet geladen (ook geen verborgen leesbevestigingen); ingesloten afbeeldingen wel.
  - Outlook-.msg wordt (nog) niet weergegeven: downloaden en openen in Outlook.
- **Foto's naar buiten slepen:** foto's bij tickets, bezoeken, notities e.d. kun je nu als bestand slepen naar een Outlook-mail, een map of het bureaublad (Chrome/Edge).

## V159 (2.5.1)
- Slepen naar buiten (foto's, factuur-PDF, bijlagen): er wordt alleen nog het bestand meegegeven, geen link of afbeelding. Outlook plakte eerder een kapotte afbeelding ("Foto") in de tekst van de mail; nu wordt het een bijlage.

## V160 (2.6.0)
- E-mailviewer: alle bijlagen worden getoond. Eerder vielen foto's weg die Outlook een Content-ID geeft (alleen plaatjes die echt in de tekst/handtekening staan worden nu overgeslagen) en werden meegestuurde mails (doorsturen als bijlage) niet getoond.
  - Meegestuurde mail opent zelf weer in de viewer (met eigen bijlagen); Excel/Word-bijlagen openen in de Excel-/Word-viewer; PDF/foto openen; de rest downloaden. Alles ook naar buiten te slepen.
  - Outlook-"winmail.dat": melding dat de bijlagen daarin zitten (openen in Outlook).
- Nieuw ticket met een gesleepte .eml: de bijlagen uit de mail komen ook los bij het ticket (foto's als foto), logo's uit de handtekening niet.

## V161 (2.6.1)
- Slepen: bij bestanden zonder foto (factuur-PDF, bijlagen) gaat de link weer mee naast het bestand, zoals voor V159 – Komdex pakt de factuur daarmee op. Foto's blijven alleen als bestand (anders plakt Outlook een kapotte afbeelding).

## V162 (2.6.2)
- E-mailviewer: een PDF-bijlage opent in de PDF-viewer en een foto in een nieuwe fotoviewer (klik = inzoomen), allebei met terug- en downloadknop, in hetzelfde venster. Excel/Word en meegestuurde mails openden al in hun viewer.

## V163 (2.7.0)
- Inkoopfacturen: ook als de boekhouder zelf de laatste stap zet (bijv. Verwerkt in SnelStart), gaat de factuur eerst naar **Af te ronden**. Afronden kan alleen nog met de knop op de kaart: "Definitief afronden en mail naar 01-Verwerkt" of "Definitief afronden, mail laten staan". Het venster na een statuswijziging rondt niets meer af.
- Wordt een afgeronde factuur teruggezet (bijv. SnelStart of Komdex uit, of terug naar Nieuw), dan worden de mails die in 01-Verwerkt stonden automatisch teruggezet naar Postvak IN (logboek: "teruggezet uit map …"). Later opnieuw afronden verplaatst ze weer.
- Hersteld: mails van door een collega doorgestuurde facturen werden niet naar 01-Verwerkt verplaatst.

## V164 (2.8.0)
- Service: een bezoek dat al is afgetekend (of afgerond zonder handtekening) kan nog worden **aangevuld**: knop "Aanvullen" bij het bezoek → foto's toevoegen en bevindingen, werkzaamheden, materialen, uren e.d. aanpassen.
  - Vastgelegd: het bezoek krijgt het label "Aangevuld <datum>", de historie zegt wat er is aangevuld, en op de werkbon staat onder de handtekening "Aangevuld na het aftekenen op … door …" (de handtekening hoort bij de eerdere versie). Werkbon daarna eventueel opnieuw versturen.
  - Een afgetekend bezoek opnieuw laten tekenen of verwijderen via dit scherm kan niet (verwijderen blijft voor beheer via het ticket).
- Database-migratie 33: visits.amended_at/amended_by.

## V165 (2.9.0)
- Service, ticket: foto's en bijlagen bij het ticket kunnen worden **verwijderd** (kruisje op de foto / prullenbak bij de bijlage) en **naar een bezoek worden verplaatst** (deel-knop → kies het bezoek); dan komen ze op de werkbon.
- Foto's van een bezoek staan niet meer los op de ticketpagina, maar ingeklapt onder het bezoek ("Foto's & bijlagen van dit bezoek – staan op de werkbon"). Verwijderen kan daar zolang het bezoek niet is afgetekend; daarna alleen met Beheer (het bezoek krijgt dan het label Aangevuld).
- Relaties: veld **Taal werkbonnen en mails** (Nederlands, English, Deutsch, Français). Werkbon-PDF, bestandsnaam, onderwerp en tekst van de werkbonmail (ook na het tekenen) gaan in die taal. Bij Versturen kan een andere taal worden gekozen.
  - Komdex-import: heeft de export een kolom "Taal" (of Language), dan wordt die overgenomen (Engels/EN/English → en, enz.). De huidige export heeft die kolom niet; stel de taal dan in bij de relatie.
- Database-migratie 34: customers.language.

## V166 (2.9.1)
- Service: antwoorden van klanten op een ticketmail kwamen niet altijd binnen.
  - Ophalen staat nu standaard aan (de instelling kon uit raken bij het opslaan van Beheer > Instellingen) en kijkt bij de eerste keer 14 dagen terug, zodat gemiste antwoorden alsnog binnenkomen.
  - Er wordt in alle mappen van de service-mailbox gezocht, niet alleen in Postvak IN (voor als een regel of collega de mail al verplaatst heeft).
  - Valt [WP-T..] uit het onderwerp weg, dan wordt het ticketnummer (T-2026-0006) gebruikt.
  - Bij Notities klant staat of het ophalen werkt (laatste keer of de foutmelding) met een knop **Nu ophalen**.
- Database-migratie 35: svc_mail_on aan, svc_since opnieuw.

## V167 (2.9.2)
- Service, Notities klant:
  - Eigen mails (uit Verzonden items, of van een adres van De Vreugd) worden niet meer als "van de klant" opgehaald. De verkeerd opgehaalde worden bij het bijwerken opgeruimd (migratie 36).
  - Mails van klanten opgeschoond: geen classificatielabel (//GENERAL//EMPLOYEES//), geen disclaimer, geen dubbele <mailto:>-links. "Volledige mail tonen" laat de originele tekst zien.
  - Op de telefoon maken lange adressen en links de kaart niet meer breder dan het scherm.

## V168 (2.10.0)
- Service: **bezoek plannen** vanuit het ticket (knop "Bezoek plannen"): datum en monteur(s).
  - Monteurs krijgen een melding in WorkPortal; het ticket gaat van Nieuw naar Ingepland.
  - Optioneel "Klant een bevestiging mailen": mail met datum en monteur(s) in de taal van de relatie, met eventueel extra tekst, via het mailgesprek van het ticket (antwoorden komen bij Notities klant).
  - Op het ticket staat het geplande bezoek boven de bezoeken met Uitvoeren (opent "Bezoek vastleggen" met datum en monteurs ingevuld), Wijzigen en Verwijderen. Na het vastleggen is de planning afgehandeld.
  - Start: blok "Mijn planning" (komende 14 dagen en wat over datum is).
  - Service > Planning: overzicht per week (ook "Mijn planning"), met wat over datum is en nog niet is uitgevoerd.
- Database-migratie 37: visit_plans en visit_plan_users.

## V169 (2.10.1)
- Relaties:
  - Aparte knoppen **+ Locatie** en **+ Contactpersoon**; het formulier verschijnt pas na een klik.
  - Kop en knoppen van de blokken netjes uitgelijnd op de telefoon.
  - **Adres zoeken in het buitenland**: keuze Nederland/Buitenland bij "Adres zoeken". Vindt Nederland niets, dan zoekt WorkPortal vanzelf in het buitenland. Buitenlandse adressen komen via WorkPortal van OpenStreetMap (Photon, alleen de zoektekst wordt verstuurd); bij Plaats komt het land erbij (bijv. "Lyon, Frankrijk").

## V170 (2.10.2)
- Bezoek plannen:
  - Bij Monteur(s) staan alleen collega's met de functie Werkplaats-Service (administratie e.d. niet).
  - Optioneel een **extern bedrijf** (alleen leveranciers en klant-en-leveranciers) met een **contactpersoon** van dat bedrijf (ook direct nieuw toe te voegen). Zichtbaar op het ticket (met telefoonnummer) en in de planning; in de bevestiging aan de klant staat het bedrijf bij "door …".
  - Een planning kan ook alleen met een extern bedrijf (zonder eigen monteur).
- Telefoon: "Ticket afsluiten" is even breed als de andere knoppen; bij een lange bijlagenaam lopen de knoppen niet meer door de tekst.
- Database-migratie 38: visit_plans.ext_customer_id/ext_contact_id.

## V171 (2.10.3)
- Bevestiging van een gepland bezoek gaat **onder het onderwerp van het ticket**: als antwoord in het bestaande mailgesprek met de klant (anders "Ticket T-… [WP-T…]"), niet meer met een eigen onderwerp.
- Bij het plannen is de **taal** van de bevestiging te kiezen (standaard die van de relatie).

## V172 (2.10.4)
- Bezoek plannen: eerst kiezen **Interne monteur** of **Externe monteur**.
  - Intern: collega's met de functie Werkplaats-Service.
  - Extern: bedrijf (leverancier / klant-en-leverancier) en de monteur als contactpersoon van dat bedrijf (beide verplicht).
- In de bevestiging aan de klant staan **naam en telefoonnummer** van de monteur(s), bij een externe monteur ook het bedrijf.
- Gebruikers hebben een veld **Telefoon (mobiel)** (Beheer > Gebruikers); dat nummer gaat mee in de bevestiging. Bij het plannen staat "geen tel." als het ontbreekt.
- Database-migratie 39: users.phone.

## V173 (2.10.5)
- Gepland bezoek op het ticket netter: eigen kader met de dag voluit (bijv. "donderdag 5 november 2026"), per monteur naam en telefoonnummer (extern met het bedrijf eronder), wanneer de bevestiging naar de klant is gegaan en de knoppen op één rij.
- Bij het plannen gaat het ticket automatisch op **Ingepland** (ook vanuit "Wacht op onderdelen" of "In uitvoering").

## V174 (2.10.6)
- Bezoek plannen met een externe monteur: vinkje **Externe monteur mailen** (standaard aan). Hij krijgt een mail dat hij is ingepland, met datum, ticket, klant, adres, installatie, contactpersoon bij de klant en de melding, en (als de klant is gemaild) dat de klant is geïnformeerd en zijn naam en telefoonnummer heeft. Taal: die van zijn bedrijf. Kopie aan jezelf; antwoorden komen bij het ticket. Op het ticket komt een interne notitie dat hij is gemaild.

## V175 (2.10.7)
- Ticket: de **status wijzig je bovenaan** door op het statuslabel te tikken (keuzelijst). Het losse blok "Status" is weg.
- Bij Gegevens staat het eerstvolgende geplande bezoek.
- (Sinds V173: bij het plannen van een bezoek gaat het ticket automatisch op Ingepland.)

## V176 (2.10.8)
- Orders en projecten: knop **Order afronden** / **Project afronden** bovenaan de detailpagina (met waarschuwing als er nog open tickets zijn). Afgerond staat als label bij het nummer; met **Weer actief maken** zet je hem terug.

## V177 (2.11.0)
- Ticket, mail aan de klant: is de taal van de relatie niet Nederlands, dan typ je in een vak je tekst in het Nederlands, kiest de taal en klikt **Vertaal**. De vertaling komt in het vak eronder (aan te passen); alleen die gaat naar de klant. De Nederlandse tekst wordt bij de mail bewaard ("Nederlandse tekst" bij de notitie).
- Vertalen gaat via **DeepL**. Instellen: maak een DeepL API-account (DeepL API Free: 500.000 tekens per maand gratis), kopieer de API-sleutel en zet die in Portainer als omgevingsvariabele **DEEPL_KEY** (niet in GitHub). Zonder sleutel geeft de knop een melding.

## V178 (2.12.0)
- **Externe monteur rondt het bezoek zelf af** via een persoonlijke link (geen account nodig).
  - De link staat in de mail "Ingepland" aan de externe monteur (vinkje Externe monteur mailen bij het plannen), in de taal van zijn bedrijf.
  - Hij ziet alleen dit bezoek (ticket, klant, adres, installatie, contactpersoon, melding) en vult uren, reistijd, km, bevindingen, werkzaamheden, materialen en foto's in; de klant tekent op het scherm (of: klant niet aanwezig + reden).
  - Daarna werkt de link niet meer. Geldig t/m 2 dagen na de geplande datum; op het ticket: "Nieuwe link mailen" of "Intrekken". Andere datum of andere monteur = oude link vervalt.
  - Na afronden: melding (en mail) aan wie het heeft ingepland en de toegewezen collega; op het ticket staat het bezoek met "Ingevuld door de externe monteur" en de knop **Gecontroleerd, werkbon versturen**. Pas daarna gaat de werkbon (in de taal van de klant) naar de klant.
  - Veiligheid: sleutel van 256 bits, alleen de hash staat in de database; geen toegang tot de rest van WorkPortal; mislukte pogingen worden afgeremd; pagina wordt niet bewaard of geïndexeerd.
- Database-migratie 40.

## V179 (2.12.1)
- Service-mailbox netjes: elke mail die WorkPortal bij een ticket ophaalt (reacties van klanten en externe monteurs) wordt direct verplaatst naar de map **03 - WorkPortal**; gelezen of ongelezen blijft zoals het is.
  - Ook de mail waar je een ticket van maakt (gesleepte .eml) wordt, als hij in de service-mailbox staat, naar die map verplaatst en het mailgesprek aan het ticket gekoppeld.
  - Reacties die al bij tickets staan, worden bij de eerste ophaalronde na het bijwerken ook verplaatst.
  - Beheer > Instellingen: aan/uit en de naam van de map. Bestaat de map niet, dan komt hij onder Postvak IN.
  - Bewaarde bericht-id's worden bijgewerkt, zodat "Antwoord allen" in hetzelfde mailgesprek blijft werken; geen dubbele reacties na verplaatsen.

## V180 (2.12.2)
- Pagina van de externe monteur: wat hij invult (tekst, foto's én de handtekening) wordt tussentijds op zijn telefoon bewaard. Per ongeluk terug, verversen, de camera die de pagina herlaadt of geen bereik: bij terugkomen staat alles er weer ("Eerder ingevulde gegevens teruggezet", in zijn taal).
  - Waarschuwing bij weggaan van de pagina als er nog iets niet verstuurd is.
  - Foto's worden verkleind en met voortgang verstuurd; mislukt het versturen, dan blijft alles bewaard.
  - Na afronden een vaste bedankpagina (terug/verversen geeft geen foutmelding) en de bewaarde gegevens worden opgeruimd.

## V181 (2.12.3)
- Pagina van de externe monteur: knop **Tussentijds opslaan**. Tekst, foto's en handtekening worden op de server bewaard; de link blijft geldig en hij kan later verder, ook op een ander apparaat. Tussentijds opgeslagen foto's zijn weg te halen (×). Bij afronden gaat alles mee naar het bezoek.
- Op het ticket staat bij de planning wanneer de externe monteur tussentijds heeft opgeslagen.
- Database-migratie 41.

## V182 (2.12.4)
- Werkbon voor een klant met een andere taal: ook de **ingevulde teksten** (bevindingen, uitgevoerde werkzaamheden, gebruikte materialen, opmerking bij afronden) worden vertaald (DeepL, taal automatisch herkend).
  - Bij "Werkbon versturen" staan de vertalingen in aanpasbare vakken (met de Nederlandse tekst eronder); jouw aanpassingen komen op de werkbon. Knop "Opnieuw vertalen".
  - De vertaling wordt bewaard; verandert de Nederlandse tekst (bijv. aanvullen), dan wordt opnieuw vertaald.
  - Ook bij mailen direct na het tekenen. Zonder DEEPL_KEY blijft de Nederlandse tekst staan.
  - De melding van de klant zelf ("Reported issue") wordt niet vertaald.
- Database-migratie 42.

## V183 (2.12.5)
- Mailbox ophalen (inkoopfacturen, service): bij een tijdelijke fout van Microsoft (502/503/504 "UnknownError", 429 te druk) probeert WorkPortal het direct nog twee keer; lukt het dan nog niet, dan een leesbare melding in plaats van de ruwe foutcode (de planner probeert het na 5 minuten vanzelf opnieuw).
- Inkoopfacturen: knop **Voor SnelStart** naast het sleepvak. Downloadt de PDF als "Leverancier Factuurnummer.pdf"; sleep hem daarna vanuit de downloadlijst van de browser naar SnelStart. Slepen direct vanuit WorkPortal blijft werken naar Komdex, Outlook, de Verkenner en het bureaublad.

## V184 (2.13.0)
- Projecten en orders: blok **Actiepunten** – afvinklijst.
  - Per punt: omschrijving, toelichting, verantwoordelijke (krijgt melding + mail), streefdatum (over datum = rood), foto's.
  - Afvinken met opmerking en foto's als bewijs; de maker krijgt een melding. Weer open zetten kan.
  - Wie verantwoordelijk is mag zijn eigen punt afvinken, ook met alleen leesrechten op de module.
  - Start: blok "Mijn actiepunten".
- Projecten en orders: blok **Oplevering** – opleverdocument (afnamedocument / Document Receipt / Abnahmeprotokoll / PV de réception).
  - Ingevuld uit project, klant en de **regels van de Komdex-orderbon** (pos, aantal, eenheid, omschrijving); alles aan te passen, regels toevoegen/weghalen; taal standaard die van de relatie.
  - Beide partijen tekenen op het scherm (tablet/telefoon). Daarna: PDF bewaard, in de projectmap in SharePoint onder **3 Documenten**, optioneel gemaild aan de klant (in zijn taal).
  - Getekend = vast; "Kopie" maakt een nieuwe versie (-02, -03 …).
- Database-migratie 43.

## V185 (2.13.1)
- Inkoopfacturen: **creditfacturen** met een negatief bedrag.
  - Uitlezen herkent een creditnota/creditfactuur/credit note/Gutschrift/avoir aan het kopje, en negatieve bedragen in elke schrijfwijze: -123,45 · 123,45- · € -123,45 · -€ 123,45 · (123,45). Bedrag incl. en excl. worden dan allebei negatief. Ook "Creditnotanummer" / "Gutschrift Nr." wordt als factuurnummer gelezen.
  - Een gewone factuur met "creditnota" in de voorwaarden wordt niet als credit gezien.
  - In de lijst en op de kaart een label "Credit(factuur)"; bij de bedragen een ±-knop om het teken te wisselen (handig op de telefoon, daar heeft het cijfertoetsenbord geen minteken).

## V186 (2.13.2)
- Actiepunten: een afgevinkt punt wordt niet meer doorgestreept (groen vinkje blijft).

## V187 (2.13.3)
- Veiligheid:
  - Bestanden van actiepunten, opleverdocumenten en tussentijds opgeslagen bezoeken (externe monteur) zijn alleen te openen met rechten op Projecten/Orders resp. Service. Een onbekende bestandssoort is voortaan standaard dicht (alleen beheerders).
  - Pillow ≥ 12.3.0 (CVE-2026-59200) en pypdf ≥ 6.21.1 (CVE-2026-113786).
  - Alle routes nagelopen op rechten, publieke pagina's (externe monteur) op sleutel, CSRF en afremmen; geen nieuwe problemen gevonden.
- iPad: velden en knoppen passen zich aan de breedte van het blok aan (niet alleen aan het scherm), zodat smalle kolommen op een liggende iPad niet meer krap worden (factuurkaart, Instellingen, Na-calculatie e.d.). Factuurkaart op een liggende iPad: PDF en gegevens half-half. Lange meldingen in Beheer lopen niet meer buiten het scherm; tabbladen scrollen netjes.

## V188 (2.13.4)
- Werkbon: "Projectnummer" bij een ticket aan een project, "Ordernummer" bij een ticket aan een order (ook in EN/DE/FR).

## V189 (2.13.5)
- Projecten en orders: blok **Logboek** onderaan (wie wanneer wat): aanmaken, wijzigen (met welke velden), afronden/heropenen, omzetten, gespreksnotities (ook verwijderen), afvinkpunten, actiepunten, aantekeningen, 3D-modellen, opleverdocumenten, bestanden in de map, afdrukken en certificaten mailen. De laatste 15 zichtbaar, de rest via "Alles tonen".

## V268 (2.30.2)
- Telefoon: staan meldingen op dit apparaat nog niet aan, dan vraagt WorkPortal onderin het scherm "Meldingen aanzetten?" (Aanzetten / Niet nu; "Niet nu" vraagt na 7 dagen opnieuw). Ook als er wel toestemming is maar het apparaat niet is aangemeld.
- Mijn account: "Getal op het app-icoon" heet nu **Bureaubladmelding (badge)**, met uitleg waar het op de iPhone staat (Instellingen › Meldingen › WorkPortal › Badges).
- Vinkjes zijn overal even groot en staan bovenaan bij tekst over twee regels.

## V267 (2.30.1)
- Verkoopfacturen: alle PDF's openen in de WorkPortal-viewer (met terug-knop) in plaats van een los tabblad: werkbon "bekijken", bijlagen bij de mail (klaarzetten en verzonden), herinnerings-/aanmaningsbrieven. Foto-bijlagen openen in de afbeeldingsviewer.
- Factuurkaart: bij "Verzenden aan de klant" staan nu ook de meegestuurde bijlagen (bijv. de werkbon).
- Nieuwe macro partials/fileview.html (view_url): kiest de juiste viewer op bestandstype.

## V266 (2.30.0)
- **Getal op het app-icoon** (telefoon, WorkPortal op het beginscherm): aantal openstaande acties. Per gebruiker instelbaar bij Mijn account › Getal op het app-icoon. Keuzes: taken (nieuw/vandaag), inkoopfacturen voor jou, betalingsherinneringen van leveranciers, verkoopfacturen klaarzetten/goedkeuren, herinneringen klaar om te versturen, vervallen verkoopfacturen, nieuwe orders uit Komdex. Standaard: taken, inkoopfacturen voor jou, verkoopfacturen klaarzetten/goedkeuren.
- Bijgewerkt bij het openen van WorkPortal, elke 5 minuten zolang hij open is, en bij elke pushmelding (ook als de app dicht is). Badging API (navigator.setAppBadge); /api/badge geeft het aantal.
- Migratie 62: users.badge_sources.

## V265 (2.29.5)
- Verkoopfacturen: "Volgens de factuur-PDF" met de knop **PDF opnieuw uitlezen** staat nu ook op de verzendpagina (Nieuwe facturen), niet alleen op de factuurkaart.

## V264 (2.29.4)
- Verkoopfacturen: op de factuurkaart staat onder de klant wat de factuur-PDF zegt (klant op het factuuradres, ordernummer), met een knop **PDF opnieuw uitlezen**. Daarmee wordt een omgezette factuur direct bijgewerkt, zonder te wachten op de planner.

## V263 (2.29.3)
- Verkoopfacturen: is een factuur omgezet naar een andere klant (zelfde nummer, nieuwe PDF), dan volgt WorkPortal de PDF: klant (factuuradres) en ordernummer worden aangepast, het oude SnelStart-klantnummer vervalt. Staat de factuur nog bij klaarzetten of goedkeuren, dan wordt de mail opnieuw klaargezet voor de nieuwe klant (goedkeuring vervalt). Was hij al verzonden, dan komt er een waarschuwing in het logboek.
- Herkenning versie 10: alle factuur-PDF's worden na de update één keer opnieuw uitgelezen, zodat al omgezette facturen meteen goed staan.

## V262 (2.29.2)
- Aantekeningen: **logboek** onder het overzicht (alle aantekeningen van het project/de order) en onder elke aantekening (alleen die aantekening): aangemaakt, gewijzigd (welke onderdelen: titel, tekst, afbeelding, status van → naar, toegewezen aan), status gewijzigd (met de CADdossier-vraag), verwijderd en naar SharePoint gezet.

## V261 (2.29.1)
- Verkoopfacturen: bij het klaarzetten van een factuur voor een **service/onderhoud-order** (ordertype uit Komdex, of een serviceticket aan de order) met een **afgetekende werkbon** vraagt WorkPortal of de werkbon mee moet. "Bijvoegen" maakt de werkbon-PDF (in de taal van de klant) en zet hem als bijlage bij de mail; "Niet bijvoegen" sluit de vraag. Ter goedkeuring aanbieden kan pas als de vraag beantwoord is. Beide keuzes komen in het logboek.
- Migratie 61: sales_invoices.werkbon_answer.

## V260 (2.29.0)
- **Logboek in alle modules**, met één opmaak (partials/logboek.html): datum en naam links, tekst rechts; op de telefoon onder elkaar, lange teksten (mailadressen) breken netjes af; na 15 regels "Alles tonen".
  - Nieuw: Relaties (wijzigingen met welke velden, locaties, contactpersonen, installaties), Calculatie (aangemaakt, statuswijziging, opslaan – één regel per persoon per half uur), Nacalculatie (alle imports van de order, opmerkingen, calculatie-Excel), Kenniscentrum (artikelen en rekentools), 3D-viewer (uploads en verwijderingen), Komdex-koppeling in Beheer > DC01 (orderbonnen, na-calculaties, nieuwe ordermappen, relatielijst).
  - Bestaande logboeken (projecten/orders, service, druktesten, inkoop- en verkoopfacturen, taken) gebruiken nu dezelfde opmaak.
- Verkoopfacturen: **Herinnering opstellen** vanaf de factuur werkte niet als de factuur nog niet vervallen of uitgesteld was: het voorstel werd direct weer opgeruimd. Een zelf opgesteld voorstel blijft nu staan; bij een factuur die nog niet verstuurd is of op "niet aanmanen" staat, komt een duidelijke melding.

## V259 (2.28.8)
- Verkoopfacturen: elke factuur heeft een **Logboek** (onderaan de factuurkaart), dat ook na verzenden en betalen blijft staan: PDF ontvangen uit het DigiDossier, mail klaargezet (wat er is aangepast), bijlagen, klaargezet en ter goedkeuring aangeboden (door wie), goedgekeurd/teruggestuurd/ingetrokken (door wie), verzonden (aan wie), opgeslagen in SharePoint, herinneringen/aanmaningen, uitstel, betaald (Excel, SnelStart of handmatig).
- Migratie 60: tabel sales_invoice_log; de bestaande verzendhistorie wordt overgenomen.

## V258 (2.28.7)
- Printen: geeft Printix 401 (INVALID_TOKEN, de bewaarde sleutel is ingetrokken), dan meldt WorkPortal zich direct opnieuw aan en probeert het nog een keer.
- Geeft de aanmeldserver van Printix 502/503/504, dan nog twee keer proberen; lukt het niet, dan een duidelijke melding dat de storing bij Printix ligt.

## V257 (2.28.6)
- Printen: elke aanroep naar Printix heeft nu een time-out (5 s verbinden, 20 s antwoord). Reageert Printix niet, dan opent Beheer > Printen toch, met de foutmelding en een knop Opnieuw proberen; het afdrukvenster valt terug op de standaardprinter.
- Na een mislukte poging wordt Printix 2 minuten niet opnieuw geprobeerd, zodat niet elke pagina op de time-out wacht.

## V256 (2.28.5)
- Inkoopfacturen: na **Definitief afronden** door de boekhouder komt hetzelfde venster als bij een status geven, met drie keuzes: door naar de volgende af te ronden factuur, op de kaart blijven, of terug naar het overzicht met af te ronden facturen.

## V255 (2.28.4)
- Inkoopfacturen: de **hele mailwisseling** gaat weer samen naar 01-Verwerkt bij afronden (alles blijft bij elkaar), met één uitzondering: de factuurmail van een ándere factuur die nog niet is afgerond blijft in Postvak IN. Terugzetten (mailcontrole, automatische controle, heropenen) zet de hele wisseling terug.

## V254 (2.28.3)
- Mailcontrole: verplaatste mails worden eerst gezocht op **factuurnummer** en daarna op het **onderwerp** van de factuurmail (zoeken in de hele mailbox, voorkeur voor dezelfde afzender met bijlage), pas daarna via de mailwisseling en de ontvangsttijd.

## V253 (2.28.2)
- Mailcontrole: verplaatste mails worden nu eerst via de mailwisseling (conversationId) gezocht, daarna op ontvangsttijd (±2 minuten) met dezelfde afzender. Bovenaan staat hoeveel er zijn teruggevonden.

## V252 (2.28.1)
- Mailcontrole: mails die 'niet gevonden' werden zijn meestal met de hand verplaatst (Outlook geeft een verplaatste mail een nieuw id). WorkPortal zoekt ze nu op ontvangsttijd + afzender, werkt het id bij en toont ze in de juiste map. Bij de map 01-Verwerkt twee keuzes: **Als afgerond markeren** (alleen facturen die al in Komdex én SnelStart verwerkt zijn) of **Terug naar Postvak IN**.
- De automatische controle (elk half uur) zet alleen mails van de laatste 60 dagen terug, zodat oude, al afgehandelde facturen niet terug in Postvak IN komen.

## V251 (2.28.0)
- Inkoopfacturen › **Mailcontrole** (knop bovenaan, beheerders): per map in de factuurmailbox hoeveel mails er staan van facturen die nog open zijn of nog door de boekhouder afgerond moeten worden (Postvak IN, 01-Verwerkt, andere mappen, 'niet gevonden' = verwijderd, 'geen mail' = geüpload). Per map *Alle terug naar Postvak IN* (aan te vinken), met een regel in het logboek van elke kaart.

## V250 (2.27.9)
- Inkoopfacturen › mail naar 01-Verwerkt: elk half uur controle. Staat de mail van een factuur die nog níet door de boekhouder is afgerond in 01-Verwerkt (bijv. door een Outlook-regel of met de hand), dan gaat hij terug naar Postvak IN, met een regel in het logboek van de kaart. Bij het afronden gaan van onze eigen verzonden mails alleen die van déze factuur mee ([WP-F…]).

## V249 (2.27.8)
- Verkoopfacturen op de telefoon: de lijst past weer op het scherm (lange klantnamen lopen door op een volgende regel; bedrag en "x dg te laat" staan rechts in beeld, met "ter goedkeuring"/"klaar te zetten"). Zoekveld op een eigen regel onder jaar en Zoeken.

## V248 (2.27.7)
- Verkoopfacturen › Instellingen: knop **Controleren en opslaan** (altijd zichtbaar als de map gekoppeld is) en ook bij elke klik op *Opslaan*: ruimt een kale jaarmap ('2026') op naar 'Facturen 2026' en zet alle met WorkPortal verzonden facturen (terugwerkend) in de juiste jaarmap, met bijgewerkte links.

## V247 (2.27.6)
- Verkoopfacturen › SharePoint: de bestaande jaarmappen worden gebruikt (**Facturen 2026**, herkend op het jaartal); bestaat er geen, dan wordt hij in dezelfde opmaak aangemaakt. Herstel: de eerder aangemaakte map **2026** wordt opgeruimd: de facturen erin gaan naar Facturen 2026 (dubbele worden weggegooid), de lege map gaat naar de prullenbak en de links bij de facturen worden bijgewerkt.

## V246 (2.27.5)
- Verkoopfacturen › SharePoint terugwerkend: na het instellen van de map worden alle eerder met WorkPortal verzonden facturen meteen in de juiste jaarmap gezet. Bij Nieuwe facturen › Instellingen staat hoeveel er nog niet in SharePoint staan, met knop *Nu opslaan*; de planner doet het daarnaast elk kwartier vanzelf.

## V245 (2.27.4)
- Verkoopfacturen: zolang SnelStart/Excel nog niets over een factuur heeft gemeld, is de **nieuwste PDF leidend** voor bedrag, factuurdatum en vervaldatum (een opnieuw geëxporteerde, gecorrigeerde factuur overschrijft dus het oude bedrag; ook het openstaande bedrag). Daarnaast wordt het bedrag excl. btw uitgelezen en getoond ("€ 806,33 incl. btw · excl. € 666,39"). Eenmalig opnieuw uitlezen (PARSE_VERSION 9).

## V244 (2.27.3)
- Nieuwe facturen › ontvanger: WorkPortal leest nu ook het **werk-/afleveradres** van de factuur. Volgorde: factuur-e-mail van de relatie op het factuuradres → factuur-e-mail van de relatie op het werk-/afleveradres → algemeen e-mailadres van die relaties. Op de verzendpagina staat welke relatie en waarom. "Opslaan als factuur-e-mail" staat alleen standaard aan als het adres bij de relatie van het factuuradres hoort.
- Eenmalig opnieuw uitlezen van de factuur-PDF's (PARSE_VERSION 8).

## V243 (2.27.2)
- Verkoopfacturen › bedrag uit de PDF: het **eindtotaal** (de laatste regel 'Totaal …', niet 'excl./netto') in plaats van de eerste totaalregel. Eenmalig worden alle factuur-PDF's opnieuw uitgelezen (PARSE_VERSION 7); een bedrag dat eerder uit de PDF kwam wordt gecorrigeerd (bedragen uit SnelStart/Excel blijven staan).
- Verzendscherm: voortgangsbalk met korte stappen en namen op een tweede regel (geen overlappende tekst), "Goedkeuren x/y"; mailvoorbeeld met smallere labelkolom en CC-adressen onder elkaar.

## V242 (2.27.1)
- Verkoopfacturen: na verzenden wordt de factuur-PDF opgeslagen in SharePoint, in de map die is ingesteld bij Nieuwe facturen › Instellingen (*SharePoint-map voor verzonden facturen*, bijv. Administratie › Documents › 20-Debiteuren › 01-Uitgaande facturen), in een submap per jaar (factuurdatum; wordt aangemaakt) als Factuur_<nummer>.pdf. Mislukt het, dan probeert de planner het elk kwartier opnieuw; ook al verzonden facturen worden zo alsnog opgeslagen. Op de factuurkaart: link naar het bestand, of de fout met knop *Opslaan in SharePoint*.
- Let op: de app-registratie (Sites.Selected) heeft per site schrijfrecht nodig, dus ook op de site Administratie.
- Database: migratie 59 (sp_saved_at, sp_web_url, sp_error).

## V241 (2.27.0)
- Project-/ordermap: bij elke map en elk bestand een menu **⋯** met *Naam wijzigen* (bij een bestand blijft de extensie staan als je hem weglaat), *Verplaatsen naar* (lijst van alle mappen in de projectmap) en *Verwijderen* (map met inhoud of bestand; gaat naar de prullenbak van SharePoint, met bevestiging). Hoofdmappen (zoals 3 Documenten) kan alleen een beheerder verwijderen. Alles wordt gelogd.

## V240 (2.26.2)
- Project-/ordermap (SharePoint): knop **Nieuwe map** naast "Bestanden toevoegen" (voor wie bestanden mag toevoegen). De map komt in de map waar je staat; optioneel meteen openen. Ongeldige tekens worden geweigerd; bestaat de naam al, dan een melding. Wordt gelogd.

## V239 (2.26.1)
- Aantekeningen › afronden (ook via Bewerken met status Afgerond): eerst een venster "Single export CADdossier gedraaid?" met *Ja, gedraaid – afronden*, *Nee, eerst draaien* (niet afronden) of *Niet nodig (geen tekenwijziging)*. Het antwoord komt onder "Wat is er gedaan" (dus ook in de PDF) en in het logboek. Zonder antwoord weigert de server het afronden.

## V238 (2.26.0)
- Inkoopfacturen › **Neerleggen bij collega…** (bij het interne gesprek): kies een collega en schrijf wat er uitgezocht moet worden; standaard daarna door naar de volgende factuur. De factuur gaat uit de verwerkstroom: komt niet meer bij 'Volgende' na een status, telt niet mee bij 'Nog in Komdex/SnelStart' en staat bij het filter Vraag open (en bij 'Wacht op mij' voor de collega). Gele balk "Ligt bij … om uit te zoeken"; de collega klikt *Uitgezocht, terug naar …* (met toelichting), wie neerlegde kan *Terughalen*. Meldingen in de app.
- 'Volgende' slaat ook facturen met een open vraag bij de leverancier en betalingsherinneringen over.
- Database: migratie 58 (parked_with/by/at/note).

## V237 (2.25.3)
- Inkoopfacturen: meldingen (vragen, antwoorden e.d.) alleen nog in de app (pushmelding). Alleen als iemand geen werkende meldingen heeft aanstaan, gaat er een mail. Nieuw in notify_user: email="auto".

## V236 (2.25.2)
- Inkoopfacturen › interne vragen: de melding opent de factuur bij het interne gesprek, maar het antwoordvak staat niet meer vanzelf open (knop *Antwoord geven…*). De formulieren voor antwoord/opmerking en vraag stellen bewaren geen concept meer (er bleef een concept staan na versturen).
- *Vraag intrekken* alleen nog voor wie de vraag stelde (of de beheerder, als de vraag niet aan hemzelf is); wie de vraag krijgt ziet de knop niet.

## V235 (2.25.1)
- Inkoopfacturen › afronden: niet meer de hele mailwisseling naar 01-Verwerkt. Alleen de factuurmail zelf, de mails die aan de kaart gekoppeld zijn en onze eigen (verzonden) mails. Andere mails in hetzelfde 'gesprek' blijven staan: facturen met een eigen kaart (sommige facturatiesystemen zetten al hun mails in één gesprek) en vragen die nog niet aan de kaart hangen.
- Eenmalig na de update: factuurmails van kaarten die nog níet zijn afgerond maar wel in 01-Verwerkt staan, gaan terug naar Postvak IN (met een regel in het logboek van de kaart).

## V234 (2.25.0)
- Taken › **vaste (terugkerende) taken**. Bij Nieuwe taak "Vaste taak: herhalen" aanvinken: elke dag, elke werkdag, elke week (op gekozen dagen, eventueel om de x weken) of elke maand (op dag n of de laatste dag). Op de dag zelf maakt WorkPortal een gewone taak aan voor de uitvoerder (met tijd en herinnering), te herkennen aan "↻ vaste taak". Gemiste dagen (server uit): alleen de laatste keer.
- Nieuw tabblad **Vaste taken** met per reeks: ritme, voor wie, volgende keer. Openen om te wijzigen (geldt voor de volgende keren), te pauzeren/hervatten of te verwijderen (al aangemaakte taken blijven staan); met de laatste keren.
- Database: migratie 57 (task_series, tasks.series_id).

## V233 (2.24.0)
- Nieuwe facturen: **alle** ingestelde goedkeurders moeten goedkeuren; de knop heet *Goedkeuren*. Zodra de laatste goedkeurder akkoord geeft, wordt de factuur automatisch verzonden. Op de pagina staat per goedkeurder ✓ (met tijd) of "nog niet"; in de lijst "x/y". De blauwe teller telt alleen facturen die jij nog moet goedkeuren. Intrekken of terugsturen wist de goedkeuringen; *Opnieuw ter goedkeuring aanbieden* stuurt alleen een melding aan wie nog niet heeft goedgekeurd. Mislukt het verzenden, dan staat er *Opnieuw proberen te verzenden*.
- Inkoopfacturen: zoekterm en filter worden onthouden (ook na een statuswijziging of terug van een factuur). Leegmaken met het kruisje in het zoekveld.
- Database: migratie 56 (send_approvals).

## V232 (2.23.6)
- Nieuwe facturen: een verzonden factuur verdwijnt van het tabblad Nieuwe facturen en staat als **open** in het overzicht Facturen (status uit "WorkPortal (verzonden)" tot SnelStart/Excel iets anders meldt). Na goedkeuren ga je naar de factuurkaart.
- Overzicht Facturen: in de laatste kolom "verzonden dd-mm", of "ter goedkeuring" / "klaar te zetten".
- Database: migratie 55 zet al verzonden facturen met onbekende status op open.

## V231 (2.23.5)
- Nieuwe facturen › ter goedkeuring: geen invulscherm meer maar een **voorbeeld van de mail** zoals de klant hem krijgt (van, aan, CC incl. vaste CC, onderwerp, tekst met handtekening, bijlagen), de PDF ernaast en de knop **Goedkeuren** (plus Terugsturen). Ook na verzenden is de verstuurde mail zo terug te zien.
- Meldingen in deze stroom (klaarzetten, goedkeuren, teruggestuurd, verzonden) alleen nog in de app (pushmelding + blauwe teller), geen e-mail.

## V230 (2.23.4)
- Nieuwe facturen: verzenden gaat altijd via de ingestelde goedkeurders (geen direct verzenden meer). Knop "Versturen · ter goedkeuring aanbieden"; daarna ligt de mail vast (niet meer aan te passen) en zijn er alleen nog: *Goedkeuring intrekken en aanpassen* en *Opnieuw ter goedkeuring aanbieden* (nieuwe melding aan de goedkeurders, alleen zolang niet verzonden). Goedkeurders zien daarnaast *Goedkeuren en verzenden* en *Terugsturen met opmerking*. Verzonden wordt precies de mail zoals die is aangeboden.

## V229 (2.23.3)
- Nieuwe facturen: bij "Ter goedkeuring aanbieden" krijgen álle ingestelde controleurs een melding (ook wie de factuur zelf klaarzette), en elke controleur kan goedkeuren. De vier-ogenbeperking is eraf.

## V228 (2.23.2)
- Nieuwe facturen verzenden: nieuwe standaardtekst ("In de bijlage kunt u de factuur van onze verleende diensten (of geleverde producten) vinden…"), ook in het Engels, Duits en Frans. Knop "Standaardtekst terugzetten" op de verzendpagina.

## V227 (2.23.1)
- Nieuwe facturen verzenden: de ontvanger komt uit de relatie van de klantnaam bij het factuuradres op de factuur (factuur-e-mail, anders het algemene e-mailadres van die relatie). Op de verzendpagina staat welke relatie dat is, met "Opnieuw ophalen uit de relatie".
- Vaste CC bij elke verzonden factuur (instelling *Altijd in CC* op het tabblad Nieuwe facturen; standaard boekhouding@, wim@ en cees@). Het veld CC op de verzendpagina heet nu *Extra CC*.
- Facturen die bij de update (migratie 54) op Klaar te zetten kwamen, krijgen hun voorstel (adres, onderwerp, tekst) bij het openen.

## V226 (2.23.0)
- Verkoopfacturen › nieuw tabblad **Nieuwe facturen**. Een nieuwe factuur uit het DigiDossier (factuurdatum niet ouder dan 30 dagen) komt op *Klaar te zetten*; de klaarzetters krijgen een melding. Zij vullen ontvanger (factuur-e-mail van de relatie, uit de factuur of de contactpersoon), CC, onderwerp en tekst aan (NL/EN/DE/FR), kunnen extra bijlagen toevoegen en bieden de factuur *ter goedkeuring* aan.
- De controleurs krijgen een melding en kiezen **Goedkeuren en verzenden** (mail vanaf administratie@ met de factuur-PDF en bijlagen) of **Terugsturen** met een reden. Vier ogen: wie klaarzet keurt niet zelf goed, tenzij er geen andere controleur is. Zonder controleurs kan direct verzonden worden.
- Instellingen (beheer debiteuren) op het tabblad: wie klaarzet (leeg = rol administratie) en wie goedkeurt.
- Factuurkaart: blok "Verzenden aan de klant" (stand, of met de hand *Klaarzetten om te verzenden*). Verloop per factuur zichtbaar.
- Een factuur die nog niet is verzonden komt niet in een herinnering.
- Tabbladen: Facturen | Nieuwe facturen | Herinneringen versturen | Verstuurde herinneringen. Menu: blauwe teller voor klaar te zetten/goed te keuren.
- Database: migratie 54 (verzendvelden); facturen die het afgelopen etmaal binnenkwamen (met PDF, factuurdatum ≤ 14 dagen oud) staan meteen op Klaar te zetten.

## V225 (2.22.5)
- Menu (desktop): de rode tellers staan altijd rechts uitgelijnd en schuiven niet meer over de tekst (bijv. Inkoopfacturen 107); te lange menunamen worden afgekapt met …

## V224 (2.22.4)
- Debiteuren: antwoorden op herinneringen gaan in de mailbox van administratie@ naar de map **100-WorkPortal** (instelling deb_reply_folder; '-' = in Postvak IN laten). Eenmalig worden antwoorden die al in WorkPortal staan daarheen verplaatst. Lukt verplaatsen niet, dan staat de reden in het gesprek ("Let op: …"). Vervangt het terugzetten naar Postvak IN uit V223.

## V223 (2.22.3)
- Projectmap: bestanden uit de map met "Machineveiligheid" in de naam (bijv. 3 Documenten/2 Machineveiligheids documenten) mailen, net als certificaten: knop "Mailen" bij de map en "Machineveiligheidsdocumenten mailen" in de map; aanvinken, tekst aanpassen, naar de contactpersoon; vastgelegd bij de gespreksnotities.
- Debiteuren: antwoorden op herinneringen blijven in Postvak IN van administratie@ (niet meer naar de servicemap "03 - WorkPortal"). Eenmalig worden antwoorden die al verplaatst waren teruggezet naar Postvak IN. Instelling deb_reply_folder (leeg = laten staan).

## V222 (2.22.2)
- Opleverdocumenten (afnamedocumenten) gaan in SharePoint naar `3 Documenten/3 Opleverdocumten - restpuntenlijsten e.d` (de bestaande map die met "3" begint; anders wordt hij aangemaakt). Een kopie die los in 3 Documenten staat wordt opgeruimd.
- Eenmalig bij de start: bestaande opleverdocumenten die los in 3 Documenten staan worden naar die map verplaatst (instelling oplev_sp_moved).

## V221 (2.22.1)
- Debiteuren › herinneringen: antwoorden zonder [WP-H..] in het onderwerp en buiten de mailwisseling (bijv. "Automatic reply: Herinnering factuur 20260160" van een crediteurenafdeling) komen nu ook in het gesprek. Herkend op het herinneringsnummer (H-jjjj-nnnn) in het onderwerp, of op hetzelfde onderwerp (zonder RE:/Automatic reply:/Automatisch antwoord: e.d.) van een herinnering uit de laatste 120 dagen: bij één factuur (met factuurnummer) ook vanaf een ander adres, anders alleen van hetzelfde maildomein.
- Al gemiste antwoorden: in het gesprek op "Nu ophalen" klikken (kijkt 30 dagen terug).

## V220 (2.22.0)
- Inkoopfacturen › zelflerend uitlezen. Op de factuurkaart staat naast "Gegevens opslaan" de knop **Leren**: de gegevens worden opgeslagen en per veld wordt voor deze leverancier onthouden waar de waarde in de PDF staat (achter een kopje op dezelfde regel, onder een kopje, of op een vaste plek). Volgende facturen van die leverancier worden eerst zo uitgelezen; daarna pas het gewone uitlezen.
- Onder een geleerd veld staat "✓ geleerd · achter ‘…’". In het logboek staat wanneer een factuur met geleerde regels is uitgelezen.
- Nieuw tabblad **Geleerd** (Facturen | Herinneringen | Geleerd): per leverancier wat er geleerd is, hoe vaak gebruikt, met wissen.
- Werkt ook bij "Opnieuw uitlezen". De leverancier moet aan een relatie gekoppeld zijn.
- Database: migratie 53 (extract_rules).

## V219 (2.21.4)
- Inkoopfacturen: PDF's waarin vette tekst als dubbel over elkaar gedrukte letters staat (o.a. Loxam: "FFaaccttuuuurr NNrr..") worden nu goed uitgelezen: factuurnummer, totaal incl. en excl. (subtotaal) worden gevonden. Bestaande kaarten: knop "Opnieuw uitlezen".

## V218 (2.21.3)
- Inkoopfacturen › herinnering: kaart sterk vereenvoudigd. Geen statuschips, geen voortgangsbalk, geen formulier met bedrag/leverancier/inkoopnummer meer. Alleen de gele herinneringsbalk (Afgewerkt / Is geen herinnering), de PDF en de secties Intern (vragen/opmerkingen) en Extern (mail met leverancier).

## V217 (2.21.2)
- Betalingsherinneringen van leveranciers (Inkoopfacturen > Herinneringen):
  - **Geen statussen meer:** geen voortgangsbalk en geen Nieuw / Verwerkt in Komdex / Verwerkt in SnelStart / Afwijzen. Er is alleen **Afgewerkt** (met eventueel een opmerking), en daarmee ben je klaar.
  - **Geen inkoopnummer:** dat wordt niet uitgelezen of getoond. Outlook-categorieën worden niet gezet of overgenomen.
  - **Map 02-Aanmaningen:** de mail gaat bij binnenkomst meteen naar de map **02-Aanmaningen** in de factuurmailbox. Dat gebeurt ook bij 'Is een herinnering' en bij herinneringen die eerder al gemarkeerd waren en nog openstaan.

## V216 (2.21.1)
- Inkoopfacturen heeft nu twee echte tabbladen: **Facturen** en **Herinneringen** (met teller), net als bij Verkoopfacturen.
  - **Herinneringen staan helemaal apart.** Ze komen niet meer voor op het tabblad Facturen, ook niet bij Alle of bij zoeken.
  - **Tabblad Herinneringen:** Af te werken / Afgehandeld / Alle, direct zoeken, en per herinnering de status van de bijbehorende factuur (bijv. in SnelStart sinds …) en wie hem heeft afgehandeld.
  - Vanuit een herinnering ga je terug naar het tabblad Herinneringen. Na 'Afgehandeld' ga je meteen door naar de volgende.

## V215 (2.21.0)
- **Inkoopfacturen: betalingsherinneringen van leveranciers apart.**
  - **Herkennen:** een herinnering/aanmaning (onderwerp van de mail, of 'Betalingsherinnering' / 'Herinnering' / 'Aanmaning' / 'Reminder' in de kop van de PDF) wordt geen gewone factuurkaart. Hij komt in het nieuwe tabblad **Herinneringen**, gekoppeld aan de factuur met hetzelfde nummer.
  - **Op de kaart:** een gele balk met de status van de bijbehorende factuur (bijv. al in SnelStart), en de knoppen **Afgehandeld** (met opmerking, daarna door naar de volgende) en **Is geen herinnering**.
  - **Handmatig:** op een gewone kaart staat **Is een herinnering**.
  - **Waar ze (niet) staan:** herinneringen tellen niet mee in Alles open / Nog in SnelStart enz. De boekhouder ziet de open herinneringen wel in zijn teller. Bij Alle en bij zoeken staan ze erbij, met het label 'Herinnering'.
  - **Bestaande kaarten:** kaarten met herinnering/aanmaning in het onderwerp worden eenmalig gemarkeerd. Al afgeronde kaarten gelden als afgehandeld.
- **Verkoopfactuur-kaart in dezelfde indeling als een inkoopfactuur:**
  - statusbalk: gefactureerd → vervaldatum → herinnering → betaald;
  - statuslabel rechtsboven;
  - links de PDF, rechts Gegevens, Herinneren en aanmanen en Notitie.
- Databasemigratie 52.

## V214 (2.20.2)
- Omschrijving uit de orderbon:
  - **Knop:** wijkt de omschrijving van de nieuwste orderbon af van die van het project of de order, dan staat er bovenaan een balk met de knop **Overnemen (en map hernoemen)**. Dat is handig voor orderbonnen die al binnen waren vóór V213.
  - **Automatisch:** bij een nieuwe orderbon wordt de omschrijving ook overgenomen als hij nooit met de hand in WorkPortal is gewijzigd (via Bewerken). Eerst gebeurde dat alleen als hij gelijk was aan de vorige orderbon.

## V213 (2.20.1)
- **Gewijzigde orderbon** voor een bestaand project of een bestaande order:
  - **Velden:** wat Komdex wijzigt, wordt overgenomen (omschrijving, leverdatum/-week, uitvoerder, referentie, contactpersoon, ordertype, werkomschrijving). Dat geldt alleen als het veld in WorkPortal nog gelijk was aan de vorige orderbon; wat iemand zelf heeft aangepast, blijft staan. Lege velden worden zoals altijd aangevuld.
  - **Omschrijving gewijzigd:** het project/de order krijgt de nieuwe naam en de **map in SharePoint wordt hernoemd**.
  - **Logboek:** in het logboek van het project staat wat er is bijgewerkt.
  - **Opnieuw printen:** staat automatisch printen aan, dan wordt een gewijzigde orderbon (andere inhoud) opnieuw geprint met '(gewijzigd)' in de titel. Hetzelfde bestand opnieuw opgeslagen geeft geen nieuwe afdruk.
- **Inkoopfacturen uitlezen:**
  - **Al betaalde factuur** ('Payments -216,00', 'Amount due 0,00'): het bedrag is nu het factuurtotaal in plaats van 0.
  - **Engelse datums** zoals 'Nov 15, 2026' worden herkend.
  - **Geen btw** (verlegd / reverse charge / 0%): excl. = incl.

## V212 (2.20.0)
- **Inkoopfacturen: archief ophalen** (beheer, knop 'Archief ophalen'). WorkPortal haalt de facturen op die al in de map **01-Verwerkt** van de factuurmailbox staan, vanaf een gekozen datum (standaard 1 januari vorig jaar).
  - **Status:** ze krijgen de status Afgerond (Komdex en SnelStart). Staat de Outlook-categorie Afgewezen erop, dan Afgewezen. De categorieën Komdex en buiten Komdex om worden overgenomen.
  - **Hoe het loopt:** op de achtergrond, ongeveer 20 mails per minuut, nieuwste eerst, met een voortgangsbalk en een knop Stoppen / Verder.
  - **Veilig:** er verandert niets in de mailbox en dubbele facturen worden overgeslagen.
- **Zoeken in één keer:**
  - Zoeken zonder gekozen filter zoekt in alle facturen, ook afgerond en uit het archief. Dat geldt voor inkoop- en verkoopfacturen.
  - Inkoopfacturen: elk woord moet ergens voorkomen (leverancier, factuurnummer, inkoopnummer, omschrijving, onderwerp, afzender, bedrag of datum).
- **Direct zoeken:** de lijst filtert al tijdens het typen. Met het kruisje in het zoekveld is de zoekopdracht meteen weg. Dit werkt bij Inkoopfacturen, Verkoopfacturen en Herinneringen.

## V211 (2.19.2)
- Herinneringen: knop **Annuleren** bij Antwoord allen / Mail klant, Notitie, Opnieuw versturen en Uitstellen. De ingevulde tekst wordt leeggemaakt en het formulier gaat dicht.

## V210 (2.19.1)
- Herinnering > gesprek: de knop heet **Antwoord allen** zodra de klant heeft geantwoord, zoals bij service.
  - Aan = afzender van de laatste mail van de klant; Cc = iedereen die er verder op stond, behalve onze eigen mailbox.
  - Het antwoord gaat in dezelfde mailwisseling. Zonder antwoord van de klant heet de knop 'Mail klant'.
- In het gesprek staan cc en 'opnieuw verstuurd' bij de verstuurde mails.

## V209 (2.19.0)
- **Herinneringen zijn nu een eigen onderdeel met een nummer** (H-2026-0001, H-2026-0002, …), gekoppeld aan de facturen die erin staan.
  - Het nummer komt bij het versturen. Het staat in het onderwerp, op de PDF-brief en in de bestandsnaam.
  - Bestaande verstuurde herinneringen krijgen alsnog een nummer.
- **Verkoopfacturen heeft drie tabbladen:**
  - **Facturen**;
  - **Te versturen** (de voorstellen, met teller);
  - **Herinneringen**: alle verstuurde herinneringen met nummer, klant, facturen (met 'betaald'), datum, nog open en antwoorden van de klant. Met filters en zoeken; klik voor het mailgesprek.
- **Opnieuw versturen** (directie): op de herinnering, met hetzelfde nummer en dezelfde tekst. De brief wordt bijgewerkt met de facturen die nu nog openstaan. Het staat in het gesprek als 'mail aan klant'.
- Facturenoverzicht: nieuwe kolom **Termijn**, met 'nog 4 dagen', 'vandaag' of 'x dg vervallen'.
- De eerste zin van de mailtekst is grammaticaal netter bij meerdere facturen (alle talen).
- Databasemigratie 51 (dunning_letters.number).

## V208 (2.18.2)
- **Mailgesprek bij een herinnering**, zoals bij de servicetickets. Na het versturen staat elke herinnering/aanmaning als gesprek in WorkPortal: de verstuurde mail (met bijlagen), de antwoorden van de klant en jullie antwoorden en notities.
  - **Antwoorden ophalen:** het onderwerp krijgt [WP-H..] erbij. Antwoorden van de klant (ook met bijlagen) worden elke 5 minuten uit de mailbox van de afzender (administratie@) opgehaald en naar de WorkPortal-map verplaatst, net als bij service. De verstuurder krijgt een melding.
  - **Vanuit WorkPortal:** 'Antwoorden' stuurt een antwoord in dezelfde mailwisseling. Met 'Notitie' leg je bijvoorbeeld een telefoongesprek vast.
  - **Waar je het vindt:** bij de factuur onder 'Herinneren en aanmanen' en onder 'Laatst verstuurd', met het aantal antwoorden van de klant.
- Nodig in Microsoft 365: de app mag de mailbox van administratie@ lezen (Mail.Read, en Mail.ReadWrite voor verplaatsen), net als bij de service-mailbox.
- Databasemigratie 50 (dunning_messages).

## V207 (2.18.1)
- Herinnering/aanmaning (PDF-brief): **alle openstaande facturen** van de klant staan erin, ook die nog niet vervallen zijn, met een kolom **Vervallen** ('37 dagen' in rood, of 'nog niet'). Onderaan staat het totaal openstaand en 'waarvan vervallen'.
- Uitstellen staat niet meer standaard open, maar onder de knop **Uitstellen** (op de factuur en bij de voorstellen).

## V206 (2.18.0)
- **Herinneren en aanmanen per klant**, net als de herinneringen uit het ERP: één voorstel per klant met alle vervallen facturen van die klant.
  - Je kunt facturen aan- en uitvinken (ook andere vervallen facturen van de klant) en de soort kiezen. Met 'Tekst opnieuw' wordt de mailtekst bijgewerkt.
  - Bij het versturen gaat er een **PDF-brief** mee zoals jullie voorbeeld: factuuradres met T.a.v., overzicht van de openstaande facturen (nummer, omschrijving uit 'Onze ref.', datum, vervaldatum, bedrag, openstaand) met het totaal, betaalverzoek met IBAN en de Metaalunievoorwaarden. Dit alles in de taal van de klant (NL/EN/DE/FR).
  - **Bijlagen:** de brief en de factuur-PDF's. 'Brief bekijken' toont de PDF vooraf. Verstuurde brieven worden bewaard en zijn terug te zien.
  - **Uitstellen** geldt voor alle facturen in de brief. 'Niet aanmanen' zet je per factuur.
- **Verkoopfacturen bij projecten/orders** zijn alleen zichtbaar voor de rollen directie en administratie.
- **Factuur-PDF:** alle pagina's worden gelezen (het totaal en de vervaldatum staan op de laatste pagina van lange facturen). De vervaldatum in de Amerikaanse volgorde wordt goed gelezen. Alle PDF's worden eenmalig opnieuw uitgelezen.
- **Klant koppelen:** beter op naam (met en zonder rechtsvorm, verkorte naam). Elk uur, en direct na het verwerken van de relatie-PDF, worden facturen zonder klant opnieuw gekoppeld. Het klantnummer SnelStart uit de Excel wordt ingevuld bij de relatie als dat nog leeg is.
- **Beheer > DC01:** de drie tabbladen hebben hetzelfde statusblok: koppeling (actief/stil), laatste run en de volledige map op DC01.
- Databasemigratie 49. **Zet de nieuwe scripts\komdex-orders.ps1 op DC01** (en vul $Sleutel weer in).

## V205 (2.17.1)
- Verkoopfacturen: de vervaldatum ontbrak bij oudere facturen.
  - **Oorzaak:** daarop staat de datum in de Amerikaanse volgorde ('betaling voor 11-16-2025' = 16 november). WorkPortal kiest nu de lezing die na de factuurdatum valt.
  - **Geen vervaldatum op de factuur:** dan rekent WorkPortal met de betalingstermijn ('binnen 30 dagen', '14 dagen netto'), en anders met 30 dagen. Bij de factuur staat dan '(berekend …)'.
- Factuur die op betaald ging voordat het bedrag bekend was: bij 'Betaald' staat nu het factuurbedrag in plaats van '–'.
- Bij het bijwerken worden alle opgeslagen factuur-PDF's eenmalig opnieuw uitgelezen.

## V204 (2.17.0)
- **Relaties uit het Komdex-rapport 'Relatie Overzicht' (PDF)** in plaats van de Excel.
  - **Ophalen:** het script op DC01 pakt de nieuwste PDF uit `GedeeldeMap\Komdex relatie's export` ($RelatieMap) en stuurt hem alleen als hij nieuw of gewijzigd is.
  - **Wat wordt overgenomen:** naam, bezoekadres, postcode, plaats, telefoon, algemeen e-mail en **factuur-e-mail** (voor herinneringen en aanmaningen).
  - **Wat blijft staan:** type, groep, taal en notities blijven zoals ze in WorkPortal staan.
  - **Komdex is leidend:** wat in Komdex gewijzigd is sinds de vorige keer, wordt overgenomen bij relaties die al aan het Komdex-ID gekoppeld zijn. Nieuwe relaties worden automatisch toegevoegd (instelling).
  - **Twijfelgevallen:** lijkt een nieuwe Komdex-relatie op een bestaande relatie zonder Komdex-ID, dan blijft die staan om te beoordelen (koppelen of apart).
- Beheer > DC01 heeft een derde tabblad **Relaties**: status, resultaat van de laatste PDF, 'te beoordelen', instelling, 'Opnieuw ophalen en verwerken' en handmatig inlezen.
- Relaties > Importeren accepteert nu ook de PDF.
- **Zet de nieuwe scripts\komdex-orders.ps1 op DC01** (en vul $Sleutel weer in).

## V203 (2.16.3)
- DigiDossier: herinneringen en aanmaningen in een factuurmap worden niet meer als factuur opgehaald.
  - Het script kiest de PDF zonder 'herinnering/aanmaning/sommatie/reminder/mahnung/rappel' in de naam, liefst met 'factuur/invoice' erin, en daarvan de nieuwste.
  - WorkPortal controleert ook de tekst: begint de PDF met 'Herinnering' of 'Aanmaning', dan wordt de factuur niet vervangen.
- De herinneringen die al in het DigiDossier staan (uit het ERP verstuurd), staan bij de factuur onder 'Al herinnerd'. Ze tellen mee: WorkPortal begint dan niet opnieuw met een eerste herinnering, maar gaat verder vanaf het volgende niveau en de datum van de laatste.
- Bij het bijwerken worden alle opgeslagen PDF's eenmalig opnieuw uitgelezen. Blijkt een opgeslagen PDF een herinnering, dan wordt de echte factuur opnieuw opgehaald.
- Databasemigratie 48 (sales_invoices.dossier_reminders). **Zet de nieuwe scripts\komdex-orders.ps1 op DC01** (en vul $Sleutel weer in).

## V202 (2.16.2)
- Verkoopfacturen: de klant werd op Engelse facturen niet gevonden ('Invoiceadres:' / 'Invoice address:'). Dat wordt nu herkend, net als 'Attn:' en 'payment before'.
- Wordt de klantnaam niet herkend bij de relaties (bijv. 'NewCold Piacenza S.R.L.'), dan neemt WorkPortal de klant van de order of het project uit 'Our reference'.
- Na het bijwerken leest WorkPortal alle opgeslagen factuur-PDF's eenmalig opnieuw uit. In Beheer > DC01 > Facturen kan dat ook met 'Opnieuw uitlezen' voor de geselecteerde facturen.

## V201 (2.16.1)
- DigiDossier: het script vindt nu ook facturen die anders zijn opgeslagen: een PDF dieper in de factuurmap, of een PDF direct in de jaarmap (oudere jaren). In het logboek op DC01 staat per jaar hoeveel factuurmappen het script ziet. **Zet de nieuwe scripts\komdex-orders.ps1 op DC01** (en vul $Sleutel weer in).
- Beheer > DC01 > Facturen: tabel per jaar met het aantal mappen op DC01, het aantal in WorkPortal en het aantal met PDF, plus een jaarfilter.
- Verkoopfacturen: jaarfilter in het overzicht.
- Herinneren en aanmanen: bij een voorstel zonder factuur-e-mail staat een vinkje 'Dit adres opslaan als factuur-e-mail bij de relatie'. Het adres wordt dan ook ingevuld bij de andere voorstellen voor die klant.

## V200 (2.16.0)
- Verkoopfacturen: **herinneren en aanmanen** (Verkoopfacturen > Herinneren en aanmanen).
  - **Voorstellen:** elk uur maakt WorkPortal voorstellen voor open facturen die aan de beurt zijn: herinnering na 7 dagen, aanmaning na 21 en laatste aanmaning na 35 dagen over de vervaldatum (aanpasbaar). Tussen twee brieven zit minstens een week.
  - **Melding:** de directie (beheer op debiteuren) krijgt een melding. Op het dashboard staat een balk zolang er voorstellen klaarstaan.
  - **Goedkeuren:** aan, onderwerp en tekst zijn aan te passen. Goedkeuren en versturen mag alleen de directie; administratie kan opstellen en opslaan.
  - **Zelf opstellen:** op de factuur kies je herinnering, aanmaning of laatste aanmaning en klik je 'Opstellen'.
  - **Taal:** de brief komt in de taal van de relatie (NL/EN/DE/FR), met IBAN.
  - **Versturen:** vanaf administratie@devreugd-pt.nl (aanpasbaar) met de handtekening van Administratie, met de factuur-PDF als bijlage.
  - **Controle in SnelStart:** vlak voor versturen wordt in SnelStart gecontroleerd of de factuur al betaald is (als gekoppeld). Is hij betaald, dan gaat de brief niet weg en staat de factuur op betaald.
  - **Uitstellen:** 1 week, 2 weken, 1 maand of tot een datum, met reden. Daarnaast 'Niet aanmanen' en 'Op betaald zetten'. Per factuur zie je welke brieven verstuurd zijn.
- **Relaties:** nieuw veld **Factuur-e-mail**. Herinneringen gaan naar dat adres; staat het er niet, dan het e-mailadres van de factuur zelf, anders vul je het in bij het voorstel.
- Databasemigratie 47 (customers.invoice_email, uitstel/niet aanmanen per factuur, dunning_letters).
- Nodig in Microsoft 365: de app-registratie moet mogen versturen vanaf administratie@ (Mail.Send, adres in de ApplicationAccessPolicy-groep).

## V199 (2.15.4)
- Verkoopfacturen: het PDF-icoontje in de lijst was veel te groot en liep over de klantnaam heen. Nu is het klein, naast het factuurnummer.
- DigiDossier: het script haalt facturen op vanaf 2020 (instelling $FactuurVanaf), in plaats van alleen dit jaar en vorig jaar. Per run worden nu 50 PDF's opgehaald, de nieuwste eerst. **Zet de nieuwe scripts\komdex-orders.ps1 op DC01** (en vul $Sleutel weer in).

## V198 (2.15.3)
- Beheer > DC01 heeft nu twee tabbladen: **Orders** (zoals het was) en **Facturen**.
  - Status: laatste run, aantal factuurmappen, met PDF, wacht nog op PDF, laatste PDF, niet leesbaar, klant niet herkend.
  - Lijst met factuurmappen: pad, PDF met bedrag, klant, order en open/betaald. Filters en zoeken.
  - Selectie 'PDF opnieuw ophalen'.

## V197 (2.15.2)
- Facturen uit het DigiDossier: WorkPortal gaf een 500-fout als hetzelfde factuurnummer in meer dan één map voorkwam. Nu kiest WorkPortal per factuurnummer één map: de map die precies het nummer als naam heeft, anders de map met de nieuwste PDF. De nieuwste facturen komen het eerst.
- Gaat er bij het verwerken toch iets mis, dan stuurt WorkPortal de reden terug. Het script op DC01 zet die in het logboek, in plaats van alleen '500'. Zet daarvoor ook de nieuwe scripts\komdex-orders.ps1 op DC01 (en vul $Sleutel weer in).

## V196 (2.15.1)
- Verkoopfacturen: het uitlezen van de factuur-PDF is afgestemd op onze eigen factuur. WorkPortal haalt eruit: factuurnummer, factuurdatum ('20 maart 2026'), vervaldatum ('betaling voor 19-04-2026'), totaal incl. btw, de klant (linkerkolom onder Factuuradres), T.a.v. en 'Onze ref.'. Ook Engelse, Duitse en Franse teksten worden zo goed mogelijk herkend.
- 'Onze ref.' koppelt de factuur aan de order of het project. Op de order/het project staat een blok Verkoopfacturen met de status (alleen zichtbaar met recht debiteuren). Op de factuur staat een link naar de order.
- Databasemigratie 46 (sales_invoices: project_id, order_no, attn).

## V195 (2.15.0)
- Nieuwe module **Verkoopfacturen (debiteuren)**, met recht 'debiteuren'. Standaard: administratie bewerken, directie beheer, de andere rollen geen toegang (aanpasbaar in Beheer).
  - Overzicht van de openstaande facturen: totaal, vervallen, ouderdom (1-30 / 31-60 / 61-90 / 90+ dagen), filters Open, Vervallen, Nog niet in overzicht, Betaald en zoeken. Per factuur: gegevens, PDF, notitie en andere open facturen van dezelfde klant. In het menu een teller met het aantal vervallen facturen.
  - **Excel importeren** ('Openstaande verkoopfacturen' uit SnelStart). Je ziet eerst een voorbeeld (nieuw, gewijzigd, gaat op betaald) en pas daarna wordt het toegepast. Wat in de lijst staat, staat op open. Wat eerder open stond en niet meer in de lijst staat, gaat op betaald. De klant wordt gekoppeld via het debiteurnummer, anders via de naam.
  - **SnelStart** (alleen lezen): zodra SNELSTART_SUBSCRIPTION_KEY en SNELSTART_CLIENT_KEY in Portainer staan, worden de openstaande posten elk uur automatisch opgehaald (en met de knop 'Nu uit SnelStart'). De Excel-import blijft als reserve.
  - **DigiDossier DC01**: het script komdex-orders.ps1 kijkt nu ook in `D:\Shares\Komdex\Administraties\DeVreugd\DigiDossier\facturen` (dit jaar en vorig jaar, per factuurmap de nieuwste PDF) en stuurt de PDF's naar WorkPortal, hooguit 25 per keer. WorkPortal leest uit de PDF wat het kan (datums, bedrag, factuur-e-mail) als dat nog niet uit SnelStart of Excel bekend is.
- Databasemigratie 45 (sales_invoices, sales_imports).
- **Op DC01:** zet de nieuwe versie van scripts\komdex-orders.ps1 in C:\Scripts (vul $Sleutel weer in). Controleer of het pad in $FactuurMap klopt.

## V194 (2.14.2)
- Opleverdocument: bij tekenen en bij 'Mailen' staat standaard het e-mailadres van de contactpersoon van de order of het project ingevuld (T.a.v. van het document, anders de contactpersoon uit de order). De naam wordt opgezocht bij de contactpersonen van de relatie, ook als die als 'K. Achternaam' op de order staat. Pas als er geen contactpersoon gevonden wordt, komt het algemene adres van de relatie erin.

## V193 (2.14.1)
- iPad (app op beginscherm): de bovenbalk en het menu schoven onder de statusbalk (tijd, batterij). Er is nu ruimte boven de bovenbalk en het menu. Op pc en in de browser verandert er niets.

## V192 (2.14.0)
- Nieuwe module **Taken** (menu, onderbalk op de telefoon en blok 'Mijn taken' op het dashboard). Voor iedere gebruiker, geen modulerecht nodig.
  - Taak voor jezelf of voor een collega, met datum, tijd en notitie.
  - Herinnering: op het tijdstip, 15 min, 1 uur of 1 dag van tevoren, of een eigen moment. Je krijgt een melding op telefoon/pc en, als je dat aanvinkt, ook een mail. Zonder tijd komt de herinnering om 08:00. Op de taak kun je de herinnering uitstellen (over 1 uur of morgen 08:00).
  - Doorgeven aan een collega, met notitie. Die krijgt een melding en een mail. Wie doorgeeft, houdt de taak in 'Uitgezet'. De maker krijgt een melding als de taak wordt doorgegeven of afgerond.
  - Weergaven: Mijn taken (te laat / vandaag / morgen / deze week / later / zonder datum), Uitgezet en Afgerond. De geschiedenis per taak laat zien wie wat deed.
  - Knop 'Taak' op een ticket en op een project/order: de taak wordt daaraan gekoppeld.
  - Alleen de maker, de uitvoerder en wie de taak eerder had, kunnen een taak zien.
- Databasemigratie 44 (tasks, task_log).

## V191 (2.13.7)
- Gespreksnotitie verwijderen werkte niet: de knop Verwijderen in 'Bewerken' sloeg de notitie opnieuw op. Oorzaak: het automatische concept-opslaan verstuurde altijd naar het opslaan-adres en negeerde de knop. Nu gaat elke knop met een eigen actie (ook bij tickets) naar de juiste plek.

## V190 (2.13.6)
- Mails aan de klant vanuit een ticket met een project/order: het onderwerp krijgt het nummer erbij, bijv. "Ticket T-2026-0004 – Order 20260138" of "Werkbon T-2026-0004 – … – Project 20260101" (in de taal van de klant: Order/Project, Auftrag/Projekt, Commande/Projet). Geldt voor mail klant, werkbon versturen, werkbon na tekenen, bevestiging planning en de mail aan de externe monteur.
