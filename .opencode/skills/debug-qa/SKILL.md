---
name: debug-qa
description: Reproduce defects, inspect logs and traces, run focused tests, classify flaky failures, and verify outputs or regressions. Use when diagnosing incidents or validating a fix.
---

# Debug and QA

Cette skill est propriétaire du diagnostic et de la preuve. Playwright est utilisé ici pour tester une application et diagnostiquer son comportement, jamais pour collecter des données de sites tiers.

## Invariants testables

1. Chaque incident possède un identifiant, un résultat attendu, un résultat observé, un environnement et des étapes de reproduction.
2. Capturer les logs, traces, versions et artefacts avant toute correction ou nouvelle tentative.
3. Reproduire le défaut avant de modifier le code ; si la reproduction échoue, déclarer `not_reproduced` avec les conditions testées.
4. Exécuter d'abord les tests sans retry ; tout succès après retry est marqué `flaky`, jamais `passed_first_try`.
5. Tout retry possède un plafond configuré et conserve le résultat du premier essai.
6. Une correction doit être vérifiée par le test de reproduction et par les tests de non-régression pertinents.
7. Ne jamais déclarer une vérification réussie sans commande exécutée, statut de sortie et artefact ou log associé.

## Workflow

1. Établir le symptôme, l'attendu, l'observé et les préconditions.
2. Collecter logs, stack traces, versions, traces Playwright et sorties pertinentes.
3. Réduire le cas à une reproduction minimale ; séparer erreur déterministe, intermittente et environnementale.
4. Lancer les tests ciblés sans retry, puis les tests de régression.
5. Si un retry est nécessaire, utiliser un maximum explicite et conserver les résultats par tentative.
6. Transmettre à `code` la cause probable, les fichiers concernés et le test reproductible ; ne pas corriger silencieusement le code.
7. Valider le résultat après correction et produire le rapport avec preuves et éléments non résolus.

## Playwright : périmètre diagnostic

- Utiliser des locators fondés sur rôles, labels ou contrats utilisateur.
- Préférer les attentes automatiques Playwright aux pauses arbitraires.
- Utiliser les traces pour examiner les étapes, snapshots DOM, erreurs et réseau.
- Distinguer `passed`, `flaky`, `failed` et `skipped` selon le rapport du runner.
- Commandes de base : `npx playwright test --retries=0` puis `npx playwright show-trace <trace.zip>`.

## Critères de Done

- Reproduction et environnement documentés, ou impossibilité de reproduire explicitement consignée.
- Cause racine confirmée ou hypothèses séparées des faits.
- Test ciblé et tests de non-régression exécutés.
- Résultat structuré conforme à `schemas/qa-report.schema.json`.
- Les retries et artefacts sont conservés sans masquer un échec initial.

## Contrats et fichiers

- Rapport d'incident et de test : `schemas/qa-report.schema.json`.
- Vérification structurée : `node scripts/validate-qa-report.mjs <rapport.json>`.
- Exemple : `fixtures/qa-report.example.json`.

## Limites et délégation

- REFUSE de modifier le code de production dans le cadre du diagnostic ; délègue la correction à `code`.
- REFUSE l'extraction de données de sites tiers ; délègue à `automation-scraping`.
- REFUSE de considérer un retry réussi comme une réussite au premier essai.
- REFUSE les diagnostics fondés uniquement sur une supposition du modèle sans reproduction ou artefact.
- Ne possède pas le pipeline de rendu : délègue les défauts de composition à `media-motion`, puis vérifie le fichier produit.
