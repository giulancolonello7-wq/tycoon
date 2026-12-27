---
name: agent-routing
description: Route tasks to the appropriate specialist skill or agent, define bounded delegations, validate task/result contracts, and maintain provenance-aware project memory. Use when selecting skills, coordinating subagents, or handing off work.
---

# Agent routing

Le socle global reste responsable du format des skills, de leur découverte OpenCode, des permissions générales et de la journalisation commune. Ne redéfinis pas ces règles ici.

## Périmètre et routage

| Besoin dominant | Skill propriétaire | Sortie attendue |
|---|---|---|
| Architecture, implémentation, refactoring, typing, review | `code` | Diff et vérifications |
| Reproduction, logs, traces, tests, validation de résultat | `debug-qa` | Rapport d'incident et preuves |
| Collecte autorisée via API/HTML/navigateur/OCR | `automation-scraping` | Export brut avec provenance |
| Composition et production vidéo/motion | `media-motion` | Rendu média et rapport technique |
| Analyse de métriques normalisées et création éditoriale | `growth-content` | Analyse et contenus sourcés |
| Scènes, niveaux et scripts Roblox/Luau | `game-luau` | Fichiers `.luau` et preuve Studio |

Choisir une seule skill principale. Ajouter un sous-agent uniquement si une tâche est indépendante, délimitée et vérifiable. Une tâche qui traverse plusieurs domaines est découpée en lots avec un propriétaire explicite pour chaque lot.

## Invariants testables

1. Chaque tâche déléguée possède un `task_id`, un objectif, des entrées, des critères d'acceptation et un propriétaire (`skill`).
2. Le nom de la skill transmis doit appartenir au catalogue déclaré dans `routing.yaml`; ne jamais inventer un nom d'outil ou d'agent.
3. Chaque délégation fixe `max_tool_calls` et `max_delegation_depth`; aucune délégation récursive ne peut dépasser ces budgets.
4. Un seul agent possède le droit de modifier un fichier donné pendant un même lot de travail.
5. Le contexte transmis ne contient que les fichiers, faits, contraintes et preuves nécessaires à la sous-tâche.
6. Un résultat n'est intégré que si `task_id` correspond et si `status`, `evidence` et `unresolved` respectent `result.schema.json`.
7. Toute mémoire persistante indique source, date, niveau de confiance et statut (`confirmed`, `assumption` ou `superseded`); une hypothèse n'est jamais promue en fait sans preuve.

## Workflow

1. Extraire objectif, contraintes, fichiers concernés et critères de Done.
2. Choisir la skill propriétaire à partir de `routing.yaml`; en cas d'ambiguïté, demander une clarification ou créer un lot de diagnostic `debug-qa`.
3. Vérifier les permissions et outils réellement disponibles dans la configuration OpenCode du projet.
4. Préparer une enveloppe conforme à `task.schema.json`; attribuer les fichiers à un seul propriétaire.
5. Déléguer avec budgets bornés et demander une réponse conforme à `result.schema.json`.
6. Valider le résultat, vérifier les preuves, intégrer uniquement les éléments nécessaires et consigner les décisions durables avec provenance.

## Critères de Done

- La tâche et le résultat passent les contrôles de contrat.
- Aucun nom d'agent, outil ou skill inexistant n'a été invoqué.
- Les budgets d'appels et de profondeur sont respectés.
- Aucun fichier n'a été modifié par deux propriétaires concurrents.
- Les décisions persistées sont sourcées et distinguent faits et hypothèses.

## Contrats et fichiers

- Enveloppe d'entrée : `schemas/task.schema.json`.
- Résultat : `schemas/result.schema.json`.
- Catalogue d'affectation : `config/routing.yaml`.
- Vérification locale : `node scripts/validate-contract.mjs task|result <fichier.json>`.

## Limites et délégation

- REFUSE d'implémenter une fonctionnalité, de diagnostiquer un bug ou de collecter des données à la place du spécialiste ; délègue respectivement à `code`, `debug-qa` ou `automation-scraping`.
- REFUSE d'inventer les outils, permissions, modèles, agents ou fonctions de mémoire disponibles ; vérifie la configuration réelle.
- REFUSE les boucles d'auto-délégation et la mémoire sans provenance.
- Ne définit pas les règles génériques de sécurité, de permissions ou de découverte : elles appartiennent au socle commun OpenCode.
