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

A. Ladegrenze an Home Assistant · B. Ladekurve aus Stützpunkten, genau geplant ·
C. Akkuverschleiß pro kWh

Quellstand: Integrations-Branch `stack/integration` (Merge der Themen-Branches `pr/*`).

- Wird auf dem HA-Host lokal gebaut (dauert einige Minuten).
- Eigene Datenbank, eigener Slug: das develop-Add-on bleibt unangetastet.
- `boot: manual`, Port außen 8082.
- Nie gleichzeitig mit dem develop- oder stabilen EOS-Add-on laufen lassen:
  beide würden den Wechselrichter und dieselben MQTT-Entitäten steuern.
