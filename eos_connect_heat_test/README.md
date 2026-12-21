# EOS connect develop + Heizung (PR 368)

Test-Add-on: `ohAnd/EOS_connect` develop 0.3.43.424 (inkl. #368 und #383) mit den zehn
vorbereiteten Themen-PRs obendrauf, so wie sie zu ohAnd gehen sollen:

1. Feldfixes aus dem Heiztest (eine Uhr pro Lauf, eine Mitternacht, Freigabe nur bei echtem
   Lauf, Restwärme zum günstigsten Preis, Verlust erst nach genug Fenstern, COP-Steigung)
2. Zwei WP-Sensoren (`cop_air_sensor`, `circuit_sensor`)
3. Modulierende Wärmepumpe (Leistungskurve, Teillast-COP, `planned_power_w`)
4. Soft-/Hard-Limit für Speicher: unter `soft_limit_temp_c` wird nur noch das nächste Fenster
   (bzw. `soft_limit_hours`) freigegeben, mit dem Bedarf bis Ziel und ohne Preisgrenze – der
   Optimierer sieht eine normale Last und nimmt die günstigsten Slots darin. Keine
   Pflichtladung mehr im Solver. Unter `frost_protection_temp_c` sofort; 0,3 K Hysterese,
   Fühlerausfall bis 15 min überbrückt
5. Hauslernen aus den eigenen 12-h-Vorhersagen
6. Startkosten (`start_wear_ct`, `start_loss_kwh`)
7. Lauf über Neustart und Viertelstundenende halten
8. Stundenraster ab 24 h (curve.29, nur Heiztest): die ersten 24 h plant der Optimierer
   weiter in Viertelstunden, danach in ganzen Stunden (an der Uhr ausgerichtet). Das
   Ergebnis geht wieder je Viertelstunde hinaus; Mindestlaufzeit und Tagesgrenzen zählen
   als Dauer. Nachgerechnet mit der echten Anfrage vom 06.12. (15 Uhrzeiten): Ø 13,3 → 5,5 s,
   max 34 → 13 s; der Plan der nächsten 6 h kostet nicht messbar mehr (0–0,02 €)
9. curve.30 (nur Heiztest):
   - COP-Bilanz (Raumheizung mit Wärmemengenzähler): die gelernte COP-Gerade wird über die
     letzten 7 Tage gleichmäßigen Laufs (ab 30 min nach Start, Abtauen eingeschlossen) auf die
     gezählte Wärme skaliert (0,7–1,1); `model.cop_balance` zeigt Faktor und Bilanz. Ein Zähler,
     der im Lauf leicht fällt (Abtauen), zählt als negative Wärme statt als Reset – auch im
     Hauslernen.
   - Verdichtergruppe: Lasten mit gleicher `exclusive_group` (Heizen + Warmwasser) übergeben
     ohne Start; Ruhezeit gilt erst, wenn die ganze Gruppe steht; jeder Wechsel kostet 2 ct
     (gegen zerstückelte Ladungen).
   - PV-Boost (`pv_boost_temp_c`, 0 = aus): Warmwasser darf über das Ziel bis zu dieser
     Temperatur, aber nur aus vorhergesagtem PV-Überschuss je Viertelstunde und mit einem Wert
     zwischen Einspeisung und Akku – der Akku wird zuerst voll. Im Totband startet die Ladung
     dafür allein; die Freigabe heißt dann „pv boost - heating past target on surplus“.
10. curve.31 (nur Heiztest): Spülmaschine & Co. (Lasten mit Energiemenge und Frist)
   - Die Frist (`deadline_hours`) erreicht jetzt auch den Optimierer: Slots danach sind für
     ihn gesperrt. Bisher galt sie nur im Ersatzplaner – am 12.12. plante der Optimierer eine
     bis 04:45 fällige Spülmaschine auf 20:00 am nächsten Abend. Nach Mitternacht wird die
     Frist auf das neue Raster umgerechnet (vorher einen Tag zu spät, auch im Ersatzplaner).
     Speicher (Warmwasser, Heizen) bleiben unverändert.
   - Lasten mit Ein/Aus (Mindestlaufzeit oder Startkosten): der Wert zählt nur bis zum
     Bedarf, dafür darf der Lauf ihn um weniger als einen Schritt überschreiten. Vorher war
     der Bedarf eine harte Obergrenze bei 10 €/kWh Wert: der Solver füllte zuerst möglichst
     viel Energie darunter und schaute erst dann auf den Preis. Der angebrochene aktuelle
     Slot (19:51:43 → 41 Wh) war der einzige Schritt, der noch passte – 41 ct Wert gegen 6 ct
     Preis, Start sofort statt nachts. Nachgestellt mit den Preisen vom 12.12.: vorher Start
     19:45, jetzt 01:45–04:45 (mit Frist) bzw. 03:45 (ohne), unabhängig von der Minute im Slot.

11. curve.32 (nur Heiztest): Warmwasser lernt Zapfen und plant eine Ladung
   - Der Speicher lernt Ruheverlust und Zapfprofil getrennt (`draw_profile`), in Kelvin am
     Speicherfühler: Ruheverlust aus den ruhigen Stunden (pro K über Raum), Zapfen je
     Uhrzeit-Stunde als gewichteter Median der Tage (nicht Mittelwert: ein Bad an einem
     Abend macht nicht jeden Abend dazu), Wärme pro Kelvin aus den Ladungen mit
     Wärmemengenzähler. Bisher steckte alles im einen Verlustkoeffizienten (am Heiztest
     5,6 statt 0,7 W/(m²K)): erwartet ~1,5 K/h rund um die Uhr, echt 0,2 K/h nachts plus
     ~7 K Zapfen am Tag. Nachgerechnet auf 10 Tagen (jeder Zeitpunkt nur mit den Daten
     davor): Speicher in +6/+12/+24 h vorher im Mittel 4,8/8,1/13,3 K zu kalt
     vorhergesagt, jetzt 1,1/1,5/1,4 K daneben (eher etwas zu warm); das Unterschreiten
     von 43 °C bis 24 h voraus im Median auf 0,1–1,3 h genau, nie mehr als 1 h zu früh.
   - Geplant wird nur noch die nächste Ladung: ab dem Slot, in dem der Speicher unter
     Ziel − Totband fällt (dort startet die WP selbst, Bosch eco+ ~43 °C → Totband 9),
     bis das Soft-Limit-Fenster bzw. das Hard-Limit fällig wird; ohne Preisgrenze, der
     Solver nimmt den günstigsten Slot darin. Bleibt der Speicher den ganzen Horizont
     darüber, wird nichts geplant – keine Blöcke mehr für Ladungen, die nie kommen. Eine
     laufende Ladung ist die nächste Ladung. Ab zwei Tagen Daten aktiv,
     `learn_draws: false` schaltet zurück.
   - Verdichtergruppe: Ist der Slot dem Partner gegeben, der dann keinen Bedarf hat
     (Warmwasser noch zu warm), läuft eine schon laufende Heizung weiter („running on -
     the group partner planned here has no demand“) statt für nichts zu stoppen (16.12.
     13:30). Startet nie etwas.
12. curve.33 (nur Heiztest): Übergabe Warmwasser → Heizen zählt als Start
   - Neu `stops_on_handover` (Verdichtergruppe, Experte): Der WP-Regler stoppt den
     Verdichter, wenn diese Last fertig ist und der Gruppenpartner übernimmt – beim Bosch
     nach jeder Warmwasserladung. Der folgende Lauf des Partners zählt dann im Plan als
     Start (Verschleiß + Startverlust), die andere Richtung (Heizen → Warmwasser) bleibt
     eine Übergabe ohne Start. Folge: Das Warmwasser landet am Ende eines Heizlaufs statt
     davor. Am Heiztest bei wp_warmwasser einschalten.
   - Live 16.12. (Plan WW 14:45 → Heizen 15:30) und 17.12. (Plan WW 05:15 bzw. 08:30 →
     Heizen direkt danach): je zwei Verdichterstarts, wo einer reicht. Aus ist das LP
     unverändert wie curve.32.
13. curve.34 (nur Heiztest): Übergabe Heizen → Warmwasser ohne Lücke, Regler-Stopps erkennen
   - Läuft eine Last der Verdichtergruppe und ist der Partner geplant, jetzt (oder in der
     Viertelstunde, die gleich beginnt) zu übernehmen, aber noch nicht freigegeben, bleibt
     die laufende Last freigegeben („running on - handing over to the group partner“),
     bis der Partner frei ist; gesperrt wird sie mit der Entscheidung danach. Eine
     Antwort (~3 min) lang sind beide frei – die WP schaltet mit laufendem Verdichter um.
     Nicht nach einer Last mit `stops_on_handover` (der Regler stoppt dort ohnehin),
     höchstens 10 min, startet nie etwas.
   - Live 18.12.: Der Viertelstunden-Lauf endete 22:29:59 mit Warmwasser ab 22:30. Die
     Heizung wurde 22:29:59 gesperrt, das Warmwasser erst mit der nächsten Antwort um
     22:33:03 freigegeben; der Bosch stoppte 22:30:48 und startete 22:36 neu fürs
     Warmwasser – ein Start, den kein Plan enthielt.
   - Regler-Stopp erkennen (`detect_controller_stop`, Experte, Raumheizung/Speicher):
     Liest der Leistungszähler einer freigegebenen Last bei zwei Blicken ≥ 2,5 min
     auseinander nichts (≤ max(Standby-Schwelle, 50 W)), ohne dass der Gruppenpartner
     den Verdichter hat, nach den ersten 10 min der Freigabe und nicht in den 35 min
     nach einer Warmwasserladung, hat der WP-Regler gestoppt. Dann gilt die Last für den
     Optimierer als aus: Weiterlaufen kostet einen Start, die Mindestlaufzeit hält die
     Freigabe nicht mehr. Der nächste Plan wägt Neustart gegen Pause ab; eine Pause
     sperrt die Freigabe, der Regler startet dann nicht von selbst neu. Abtauen zieht
     Leistung und ist kein Stopp. Startet nie etwas.
   - Vorlauf, Vorlauf-Soll und Rücklauf (`flow_temp_sensor`, `flow_target_sensor`,
     `return_temp_sensor`, optional): mit jedem Stopp im Log
     („the controller stopped the compressor while released (flow above target; …)“),
     in jeder Journalzeile unter `controller` und in der Lastansicht unter
     `controller_watch` (letzte Stopps mit Ursache). Ursache „flow above target“, wenn
     der Vorlauf beim Stopp ≥ 1 K über Soll lag.
   - Live 18.12.: Plan 0–0,5 kW (Raum 22 °C), Vorlauf 31,9 °C bei Soll 28, Rücklauf
     28,8 °C, drei Stopps 18:34/20:01/21:24 mit Neustart nach 40–60 min – der Optimierer
     sah die ganze Zeit eine laufende WP und wog nie eine Pause ab.
   - Tests: `tests/test_group_handover_hold.py` (7, u. a. der Abend des 18.12.),
     `tests/test_controller_watch.py` (12).
14. curve.35 (nur Heiztest): ein Busausfall ist kein Regler-Stopp
   - Live 21.12.: Der EMS-Bus fiel 10:05–10:09 und 10:17–10:28 aus. Der Leistungszähler
     (ein Template auf dem Bus) las die ganze Zeit 0 W, der Verdichter lief mit ~1 kW
     weiter. Erkannt wurden zwei „Stopps“ (10:06, 10:18; Vorlauf, Soll und Rücklauf
     unlesbar), EOS plante ab stehender WP, sperrte um 10:24 und stoppte damit einen
     Lauf, der bis 13 Uhr geplant war.
   - Jetzt zählt ein Blick nur, wenn die Maschine lesbar ist: Kann einer der
     eingetragenen Fühler (Vorlauf, Vorlauf-Soll, Rücklauf, neu `compressor_sensor`)
     nicht gelesen werden, sagt der Blick nichts, und die Bestätigung beginnt von vorn –
     ein Stopp braucht zwei lesbare Blicke in Folge. Log einmal pro Ausfall:
     „controller data unreadable (…) - no stop is judged until it is back“ /
     „controller data readable again“.
   - `compressor_sensor` (optional, Experte, z. B. `binary_sensor.boiler_hpcompon`):
     „on“ heißt läuft, egal was der Zähler liest (beendet auch einen erkannten Stopp);
     „off“ überlässt es dem Zähler; unlesbar = Blick zählt nicht.
   - Journal (`controller`) und Lastansicht (`controller_watch`) zeigen zusätzlich
     `compressor_on` und `unseen` (die gerade unlesbaren Fühler).
   - Tests: `tests/test_controller_watch.py` (+8, u. a. die zwei Ausfälle des 21.12.).

A. Ladegrenze an Home Assistant · B. Ladekurve aus Stützpunkten, genau geplant ·
C. Akkuverschleiß pro kWh

Quellstand: Integrations-Branch `stack/integration` (Merge der Themen-Branches `pr/*`).

- Wird auf dem HA-Host lokal gebaut (dauert einige Minuten).
- Eigene Datenbank, eigener Slug: das develop-Add-on bleibt unangetastet.
- `boot: manual`, Port außen 8082.
- Nie gleichzeitig mit dem develop- oder stabilen EOS-Add-on laufen lassen:
  beide würden den Wechselrichter und dieselben MQTT-Entitäten steuern.
