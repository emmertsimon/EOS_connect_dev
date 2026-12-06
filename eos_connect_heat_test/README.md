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

A. Ladegrenze an Home Assistant · B. Ladekurve aus Stützpunkten, genau geplant ·
C. Akkuverschleiß pro kWh

Quellstand: Integrations-Branch `stack/integration` (Merge der Themen-Branches `pr/*`).

- Wird auf dem HA-Host lokal gebaut (dauert einige Minuten).
- Eigene Datenbank, eigener Slug: das develop-Add-on bleibt unangetastet.
- `boot: manual`, Port außen 8082.
- Nie gleichzeitig mit dem develop- oder stabilen EOS-Add-on laufen lassen:
  beide würden den Wechselrichter und dieselben MQTT-Entitäten steuern.
