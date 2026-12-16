# Steuerregeln

Die App rechnet **nur** nach den Regeln in dieser Liste. Jede Regel hat eine ID, die im Code und in den Tests
genannt wird. Beträge stehen zusätzlich je Steuerjahr in der Satz-Tabelle der App (eine Stelle für alle Zahlen).

Status: ✅ bestätigt (Quelle gefunden) · ⚠️ zu prüfen (mit Steuerberater/Lohnsteuerhilfeverein bestätigen)

Kein Ersatz für Steuerberatung. Stand der Recherche: 2026-12-14 (Steuerjahr 2026), 2026-12-15 (Steuerjahr 2027), 2026-12-16 (Homeoffice), nur Inland.

## Ausgangslage (Auftraggeber)
- Arbeitnehmer, Werbungskosten (Anlage N). Erste Tätigkeitsstätte: Büro am Arbeitgebersitz.
- Eigene Mietwohnung am Wohnort → **doppelte Haushaltsführung** seit Beschäftigungsbeginn 15.09.2026.
- BahnCard 100 vom Arbeitgeber gestellt und als steuerpflichtiger Fahrtkostenzuschuss voll versteuert (10/2026).
- Derzeit keine Dienstreisen; Regeln dafür sind trotzdem vorgesehen.

## Steuerjahr 2027
Alle Beträge der Tabellen unten gelten **unverändert auch 2027** (VP-01 bis VP-03: 14 € / 28 € / 5,60 € / 11,20 €;
DHF-02: 1.000 €; DHF-04 und AW-01: 0,38 € ab km 1, unbefristet seit dem Steueränderungsgesetz 2025; DR-01: 0,30 €).
Status ✅ nach Ratgeber-Quellen mit Stand 11/12-2026 [16]–[19]; ein BMF-Schreiben für 2027 lag bei der Recherche
nicht vor. Offen: Einkommensteuerreformgesetz 2027 (Entwurf ohne Anhebung der Pauschalen laut [16]) – bei
Erscheinen des BMF-Schreibens erneut prüfen (docs/betrieb.md, „Jährlich: Steuersätze prüfen“).

## Doppelte Haushaltsführung (DHF)
| ID | Regel | Wert 2026 | Status | Quelle |
|---|---|---|---|---|
| DHF-01 | Voraussetzung: eigener Hausstand außerhalb des Orts der ersten Tätigkeitsstätte, finanzielle Beteiligung (> 10 % der laufenden Kosten), Unterkunft am Arbeitsort | – | ✅ | [1], [2] |
| DHF-02 | Unterkunftskosten am Arbeitsort (Inland): tatsächliche Kosten, höchstens je Monat | 1.000 € | ✅ | [1], [3] |
| DHF-03 | Verpflegungspauschalen nur in den ersten 3 Monaten nach Beginn der DHF | 15.09.–14.12.2026 | ✅ | [2], [4] |
| DHF-04 | Eine Familienheimfahrt pro Woche, Entfernungspauschale je Entfernungskilometer | 0,38 € ab km 1 | ✅ | [2], [5] |
| DHF-06 | Familienheimfahrt zählt in der Kalenderwoche (ISO) der Rückfahrt; zweite Rückfahrt derselben Woche nicht angesetzt | – | – (fachlich, folgt aus DHF-04) | [2] |
| DHF-07 | Unterkunftskosten zählen im Monat der Anreise (für die Monatsgrenze DHF-02) | – | – (fachlich) | – |
| DHF-05 | Statt Pauschale höhere tatsächliche Kosten öffentlicher Verkehrsmittel für Familienheimfahrten | – | ⚠️ | – |

## Verpflegung
| ID | Regel | Wert 2026 | Status | Quelle |
|---|---|---|---|---|
| VP-01 | Abwesenheit > 8 h, sowie An- und Abreisetag bei Übernachtung | 14 € | ✅ | [4], [6] |
| VP-02 | Abwesenheit 24 h (voller Kalendertag) | 28 € | ✅ | [4], [6] |
| VP-03 | Kürzung bei gestellter Mahlzeit: Frühstück 20 %, Mittag-/Abendessen je 40 % der 24-h-Pauschale | 5,60 € / 11,20 € | ✅ | [6], [7] |
| VP-04 | Kürzung nur, wenn Arbeitgeber (oder Dritter auf dessen Veranlassung) die Mahlzeit stellt; selbst gebucht und bezahlt → keine Kürzung | – | ✅ | [7], [8] |
| VP-07 | Kürzungen höchstens bis zur Höhe der Pauschalen des Aufenthalts (nie negativ) | – | ✅ | [7] |
| VP-05 | Steuerfreie Erstattung des Arbeitgebers wird abgezogen (derzeit 0 €) | – | ✅ | [9] |
| VP-06 | Dienstreise: Pauschale höchstens 3 Monate am selben Einsatzort | – | ✅ | [9] |

## Unterkunft / Hotelrechnung
| ID | Regel | Status | Quelle |
|---|---|---|---|
| UK-01 | Separat ausgewiesenes Frühstück ist nicht absetzbar (mit der Verpflegung abgegolten) | ✅ | [8] |
| UK-02 | Rechnung „inkl. Frühstück“ ohne Betrag: Übernachtung um 20 % der 24-h-Pauschale (5,60 €) je Nacht kürzen | ⚠️ | – |
| UK-03 | City Tax / Beherbergungsabgabe gehört zu den Unterkunftskosten | ⚠️ | – |
| UK-04 | Zimmer für mehrere Personen bei privater Mitreise: nur Kosten eines Einzelzimmers | ⚠️ | – |
| UK-05 | Ein Aufenthalt kann mehrere Belege haben (z. B. Zimmer über Buchungsportal, City Tax im Hotel) | – (fachlich) | – |

## Wege zur Arbeit und BahnCard
| ID | Regel | Wert 2026 | Status | Quelle |
|---|---|---|---|---|
| AW-01 | Wege Unterkunft → erste Tätigkeitsstätte: Entfernungspauschale je Arbeitstag und Entfernungskilometer | 0,38 € ab km 1 | ✅ | [5] |
| AW-02 | Bürotage automatisch = alle Tage nach dem Anreisetag bis einschließlich Abreisetag (Anreisetag gehört zur Hinfahrt); je Woche von Hand änderbar | – | ⚠️ | – (Annahme der App) |
| BC-01 | Vom Arbeitgeber gestellte, voll versteuerte BahnCard 100 gilt als eigener Aufwand und ist beruflich ansetzbar | 4.899 € | ⚠️ | [10], [11] |
| BC-02 | Kein Doppelansatz: BahnCard-Kosten und Pauschalen für dieselben Fahrten nicht zusammen; App zeigt beide Varianten, Auswahl durch den Nutzer | – | – (fachlich) | – |
| BC-03 | Selbst gekaufte BahnCard 100: voll absetzbar im Zahlungsjahr, wenn sich die Karte beruflich amortisiert; private Nutzung dann unerheblich | – | ✅ | [12], [13] |
| BC-04 | Amortisation zusätzlich über die Gültigkeit der Karte (z. B. 15.09.–14.09. des Folgejahres; Wochen mit Rückfahrt in der Gültigkeit) – nur Anzeige neben BC-03; angesetzt wird die Karte unverändert im Zahlungsjahr (§ 11 EStG). Welcher Zeitraum zählt, ist offen | – | ⚠️ | – (offene Frage, Steuerberater) |

## Homeoffice (Tagespauschale)
| ID | Regel | Wert 2026/2027 | Status | Quelle |
|---|---|---|---|---|
| HO-01 | Tagespauschale je Tag, an dem überwiegend in der häuslichen Wohnung gearbeitet und die erste Tätigkeitsstätte nicht aufgesucht wird (§ 4 Abs. 5 Satz 1 Nr. 6c EStG); kein Arbeitszimmer nötig | 6 € | ✅ | [20], [21], [22] |
| HO-02 | Kein Homeoffice-Tag an An-, Abreise- oder Bürotagen einer erfassten Woche (auch gebuchter Wochen) – dort wird die erste Tätigkeitsstätte aufgesucht | – | – (folgt aus HO-01) | [20] |
| HO-03 | Höchstbetrag im Kalenderjahr (210 Tage) | 1.260 € | ✅ | [20], [21], [22] |
| HO-04 | Vorschlag der App: Mo–Fr ab Beginn der doppelten Haushaltsführung, ohne Tage erfasster Wochen, ohne als „ohne Aufenthalt“ bestätigte Wochen (Urlaub) und ohne Feiertage (Bundesland in den Grunddaten, Standard Hessen = Arbeitsort). Gezählt werden nur je Monat bestätigte Tage | – | – (Hilfe der App, keine Steuerregel) | – |

## Dienstreise (derzeit nicht genutzt)
| ID | Regel | Wert 2026 | Status | Quelle |
|---|---|---|---|---|
| DR-01 | Pkw je gefahrenem Kilometer | 0,30 € | ✅ | [14] |

## Belege
| ID | Regel | Status | Quelle |
|---|---|---|---|
| BL-01 | Belegvorhaltepflicht seit 2017: Belege nicht einreichen, aufbewahren und auf Anforderung vorlegen; App löscht nie automatisch | ✅ | [15] |
| BL-02 | Echte Belege und Lohnabrechnungen gehören nicht ins Repository; Tests nutzen erfundene Belege | – (Projektregel) | – |

## Quellen
1. [Haufe: Doppelte Haushaltsführung](https://www.haufe.de/id/beitrag/doppelte-haushaltsfuehrung-HI2347283.html)
2. [finanzamt24: Doppelte Haushaltsführung 2026](https://www.finanzamt24.de/ratgeber/arbeitnehmer-werbungskosten/doppelte-haushaltsfuehrung-absetzen-so-geht-s-2026/)
3. [Haufe: Jahreswechsel 2025/2026 – Unterkunftskosten DHF](https://www.haufe.de/id/beitrag/jahreswechsel-20252026-lohnsteuerliche-aenderungen-624-unterkunftskosten-bei-einer-doppelten-haushaltsfuehrung-im-ausland-HI17106598.html)
4. [lohnsteuer-kompakt: Unterkunft/Verpflegung DHF](https://www.lohnsteuer-kompakt.de/texte/2025/140/unterkunft_sonstiges)
5. [ADAC: Entfernungspauschale 2026](https://www.adac.de/rund-ums-fahrzeug/auto-kaufen-verkaufen/autokosten/pendlerpauschale/)
6. [Emundts & Stoffels: Verpflegungsmehraufwand 2026](https://www.steuerberater-es.de/wissen/verpflegungsmehraufwand/)
7. [Haufe: Kürzung bei Gestellung von Mahlzeiten](https://www.haufe.de/id/beitrag/reisekosten-inland-fuer-arbeitnehmer-verpflegungskosten-42-kuerzung-der-verpflegungspauschale-bei-gestellung-von-mahlzeiten-HI11281876.html)
8. [hrworks: Kürzung der Verpflegungspauschale – Regel und Sonderfälle](https://www.hrworks.de/news/kuerzung-der-verpflegungspauschale-regel-und-sonderfaelle/)
9. [Buhl/WISO: Reisekosten in der Steuererklärung](https://www.buhl.de/steuer/ratgeber/reisekosten/)
10. [Haufe: BMF zu Jobtickets und BahnCard](https://www.haufe.de/personal/entgelt/bmf-zur-nutzung-von-jobtickets-und-gestellung-einer-bahncard_78_497858.html)
11. [helpster: Geldwerter Vorteil der BahnCard 100](https://www.helpster.de/geldwerter-vorteil-der-bahncard-100-wissenswertes-fuer-die-steuererklaerung_145211)
12. [IWW: FG Nürnberg, Urteil vom 09.08.2017](https://www.iww.de/ssp/quellenmaterial/id/211085)
13. [Betriebs-Berater: BahnCard 100 als vorweggenommene Werbungskosten](https://betriebs-berater.ruw.de/steuerrecht/urteile/Aufwendungen-fuer-Bahncard-100-als-vorweggenommene-Werbungskosten-17868)
14. [Petitionsausschuss 2025: Wegstreckenentschädigung](https://epetitionen.bundestag.de/petitionen/_2025/_12/_04/Petition_191546.abschlussbegruendungpdf.pdf)
15. [Finanzamt BW: Belegvorhaltepflicht](https://finanzamt-bw.fv-bwl.de/,Lde/Startseite/Service/Welche+Belege+fuer+Werbungskosten_+Sonderausgaben+und+Aussergewoehnliche+Belastungen+muss+ich+bei+Abgabe+der+Einkommensteuererklaerung+vorlegen_)
16. [steigum: Verpflegungsmehraufwand 2027 im Inland](https://www.steigum.de/ratgeber/verpflegungsmehraufwand-inland-2027)
17. [mein-nettogehalt: Pendlerpauschale 2027](https://mein-nettogehalt.de/pendlerpauschale-2027/)
18. [rechner-portal: Doppelte Haushaltsführung (Unterkunftsgrenze 2027)](https://rechner-portal.de/finanzen/steuern/doppelte-haushaltsfuehrung-rechner)
19. [mileagepilot: Dienstreise-Kilometersatz 2026/2027](https://mileagepilot.com/de/dienstreise-kilometerpauschale)
20. [Haufe: Arbeitszimmer – Tagespauschale](https://www.haufe.de/id/beitrag/arbeitszimmer-4-tagespauschale-HI15404471.html)
21. [Bund der Steuerzahler: Werbungskosten-ABC](https://www.steuerzahler.de/service/wissenswertes/werbungskosten-abc/)
22. [Bund der Steuerzahler BW: Arbeitnehmer-News März 2026](https://steuerzahler.de/fileadmin/user_upload/LV_Baden-W%C3%BCrttemberg/BdSt_AN_News_fuer_Arbeitnehmer_Maerz_2026_Pendlerpauschale.pdf)
